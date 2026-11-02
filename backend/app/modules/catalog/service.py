import io
import hashlib
import json
import logging
import uuid
from typing import Any, BinaryIO, Dict, List, Optional, Tuple
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.storage import storage_service
from app.core.queue import queue_service
from app.modules.catalog.models import Store, CatalogImport, Product, ProductVersion
from app.modules.catalog.parser import stream_csv_rows, RowError, ParsedRow

logger = logging.getLogger("catalog_service")


async def create_import_job(
    db: AsyncSession,
    org_id: uuid.UUID,
    filename: str,
    content_type: str,
    file_size_bytes: int,
    store_id: Optional[uuid.UUID] = None,
    field_mapping: Optional[Dict[str, str]] = None,
) -> Tuple[CatalogImport, str]:
    """
    Step 2.1: Creates S3 intake record, generates presigned PUT URL,
    and initializes CatalogImport in CREATED state.
    """
    # 1. Hard validation: size limit (50 MB)
    if file_size_bytes > settings.MAX_UPLOAD_SIZE_BYTES:
        raise ValueError(
            f"File size {file_size_bytes} bytes exceeds maximum allowed limit of {settings.MAX_UPLOAD_SIZE_BYTES} bytes (50 MB)."
        )

    # 2. Hard validation: extension
    ext = filename.split(".")[-1].lower() if "." in filename else ""
    if ext not in ["csv", "xlsx"]:
        raise ValueError(f"Unsupported file format '.{ext}'. Supported formats are: '.csv', '.xlsx'")

    import_id = uuid.uuid4()
    object_key = f"organizations/{org_id}/imports/{import_id}/raw.{ext}"

    # 3. Generate Presigned S3 PUT URL (15 min expiry per Blueprint Section 10)
    upload_url = storage_service.generate_presigned_upload_url(
        object_key=object_key,
        content_type=content_type or "text/csv",
        expires_in=settings.S3_SIGNED_URL_EXPIRATION_SECONDS,
    )

    # 4. Initialize CatalogImport in CREATED state
    catalog_import = CatalogImport(
        id=import_id,
        org_id=org_id,
        store_id=store_id,
        source="file_upload",
        object_key=object_key,
        field_mapping=field_mapping or {},
        status="CREATED",
        import_version=1,
    )
    db.add(catalog_import)
    await db.commit()
    await db.refresh(catalog_import)

    return catalog_import, upload_url


async def execute_direct_file_ingestion(
    db: AsyncSession,
    import_id: uuid.UUID,
    file_stream: BinaryIO,
    filename: str,
    content_type: str = "text/csv",
) -> CatalogImport:
    """
    Direct ingestion pipeline for multipart uploads or worker processing.
    Pipes stream to storage, then executes Step 2.3 & Step 2.4.
    """
    stmt = select(CatalogImport).where(CatalogImport.id == import_id)
    res = await db.execute(stmt)
    catalog_import = res.scalar_one_or_none()
    if not catalog_import:
        raise ValueError(f"Catalog import '{import_id}' not found")

    # 1. Save stream to storage & calculate overall file SHA-256
    file_bytes = file_stream.read()
    file_hash = hashlib.sha256(file_bytes).hexdigest()
    file_stream_rewound = io.BytesIO(file_bytes)

    storage_service.upload_fileobj(
        file_obj=file_stream_rewound,
        object_key=catalog_import.object_key,
        content_type=content_type,
    )

    catalog_import.status = "UPLOADED"
    catalog_import.checksum = file_hash
    await db.commit()

    # 2. Process ingestion through streaming parser and snapshot engine
    file_stream_for_parsing = io.BytesIO(file_bytes)
    return await process_ingestion_stream(
        db=db,
        catalog_import=catalog_import,
        file_stream=file_stream_for_parsing,
    )


async def process_ingestion_stream(
    db: AsyncSession,
    catalog_import: CatalogImport,
    file_stream: BinaryIO,
) -> CatalogImport:
    """
    Step 2.3 & Step 2.4: Memory-bounded streaming parser and immutable snapshot engine.
    State transitions: UPLOADED -> VALIDATING -> NORMALIZING -> READY.
    """
    catalog_import.status = "VALIDATING"
    await db.commit()

    # Ensure a fallback Store exists for the tenant if none specified
    if not catalog_import.store_id:
        store_stmt = select(Store).where(Store.org_id == catalog_import.org_id)
        store_res = await db.execute(store_stmt)
        store = store_res.scalars().first()
        if not store:
            store = Store(
                id=uuid.uuid4(),
                org_id=catalog_import.org_id,
                platform="csv",
                external_store_id="default_csv_store",
            )
            db.add(store)
            await db.flush()
        catalog_import.store_id = store.id

    catalog_import.status = "NORMALIZING"
    await db.commit()

    # Process chunks of 500 rows to bound memory to <256MB
    chunk_buffer: List[ParsedRow] = []
    error_buffer: List[Dict[str, Any]] = []
    processed_count = 0
    valid_count = 0
    error_count = 0

    chunk_size = getattr(settings, "INGESTION_CHUNK_SIZE", 500)

    for parsed_row, row_error in stream_csv_rows(
        file_stream=file_stream,
        field_mapping=catalog_import.field_mapping or {},
    ):
        if row_error:
            error_count += 1
            processed_count += 1
            error_buffer.append(
                {
                    "row_index": row_error.row_index,
                    "field": "sku",
                    "error_type": row_error.error_code,
                    "message": row_error.error_message,
                    "raw_data": row_error.raw_row,
                }
            )
        elif parsed_row:
            valid_count += 1
            processed_count += 1
            chunk_buffer.append(parsed_row)

            if len(chunk_buffer) >= chunk_size:
                await _persist_chunk_snapshots(
                    db=db,
                    catalog_import=catalog_import,
                    chunk=chunk_buffer,
                )
                chunk_buffer = []

    # Persist any trailing rows
    if chunk_buffer:
        await _persist_chunk_snapshots(
            db=db,
            catalog_import=catalog_import,
            chunk=chunk_buffer,
        )

    # Update final catalog import record
    catalog_import.status = "READY"
    catalog_import.processed_rows = processed_count
    catalog_import.valid_rows = valid_count
    catalog_import.error_rows = error_count
    catalog_import.row_error_ledger = error_buffer
    await db.commit()
    await db.refresh(catalog_import)

    return catalog_import


async def _persist_chunk_snapshots(
    db: AsyncSession,
    catalog_import: CatalogImport,
    chunk: List[ParsedRow],
) -> None:
    """
    Step 2.4: Calculates SHA-256 canonical hash per product snapshot.
    Upserts Product and appends immutable ProductVersion records.
    """
    skus = [r.sku for r in chunk]

    # Pre-fetch existing products for this org & store
    stmt = (
        select(Product)
        .options(selectinload(Product.versions))
        .where(Product.org_id == catalog_import.org_id, Product.sku.in_(skus))
    )
    res = await db.execute(stmt)
    existing_products_map = {p.sku: p for p in res.scalars().all()}

    for row in chunk:
        canonical_bytes = json.dumps(
            row.raw_snapshot,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        snapshot_checksum = hashlib.sha256(canonical_bytes).hexdigest()

        existing_prod = existing_products_map.get(row.sku)

        if existing_prod:
            latest_version = existing_prod.versions[0] if existing_prod.versions else None
            if latest_version and latest_version.checksum == snapshot_checksum:
                continue

            new_seq = (latest_version.version_seq + 1) if latest_version else 1
            new_version = ProductVersion(
                id=uuid.uuid4(),
                product_id=existing_prod.id,
                version_seq=new_seq,
                source_snapshot=row.raw_snapshot,
                checksum=snapshot_checksum,
                origin="csv_import",
            )
            db.add(new_version)
            await db.flush()
            existing_prod.current_version_id = new_version.id
            existing_prod.category = row.category
        else:
            new_prod = Product(
                id=uuid.uuid4(),
                org_id=catalog_import.org_id,
                store_id=catalog_import.store_id,
                sku=row.sku,
                category=row.category,
            )
            db.add(new_prod)
            await db.flush()

            new_version = ProductVersion(
                id=uuid.uuid4(),
                product_id=new_prod.id,
                version_seq=1,
                source_snapshot=row.raw_snapshot,
                checksum=snapshot_checksum,
                origin="csv_import",
            )
            db.add(new_version)
            await db.flush()

            new_prod.current_version_id = new_version.id
            existing_products_map[row.sku] = new_prod

    await db.flush()


async def seed_catalog_fixtures_for_org(db: AsyncSession, org_id: uuid.UUID) -> List[str]:
    """
    Seeds Blueprint representative catalog products for the organization.
    Ensures products and versions exist for quality audit evaluation.
    """
    s_stmt = select(Store).where(Store.org_id == org_id)
    s_res = await db.execute(s_stmt)
    store = s_res.scalars().first()
    if not store:
        store = Store(
            id=uuid.uuid4(),
            org_id=org_id,
            platform="shopify",
            external_store_id="shop_acme_demo_01",
        )
        db.add(store)
        await db.flush()

    demo_skus = [
        {
            "sku": "SKU-EB-001",
            "category": "Electronics > Audio > Headphones",
            "snapshot": {
                "sku": "SKU-EB-001",
                "title": "Wireless Earbuds 123",
                "description": "Great sound. Best quality.",
                "category": "Electronics > Audio > Headphones",
                "brand": "AcmeAudio",
                "model": "123",
                "material": "ABS plastic",
                "attributes": {
                    "material": "ABS plastic",
                    "form_factor": "In-ear",
                    "dimensions": "12cm",
                },
                "image_url": "https://cdn.example.com/products/earbuds-123.jpg",
            },
        },
        {
            "sku": "SKU-TS-002",
            "category": "Apparel > Clothing > Shirts",
            "snapshot": {
                "sku": "SKU-TS-002",
                "title": "Cotton Crewneck T-Shirt",
                "description": "100% organic cotton crewneck tee with ribbed collar and double-stitched hem.",
                "category": "Apparel > Clothing > Shirts",
                "brand": "AcmeApparel",
                "material": "100% Organic Cotton",
                "size": "Medium",
                "attributes": {
                    "material": "100% Organic Cotton",
                    "size": "M",
                    "color": "Navy Blue",
                },
                "image_url": "https://cdn.example.com/products/tshirt-navy.jpg",
            },
        },
        {
            "sku": "SKU-WT-003",
            "category": "Electronics > Wearables > Smartwatches",
            "snapshot": {
                "sku": "SKU-WT-003",
                "title": "Smart Fitness Watch",
                "description": "Waterproof fitness tracker with heart rate monitor and sleep tracking.",
                "category": "Electronics > Wearables > Smartwatches",
                "brand": "PulseTech",
                "attributes": {
                    "water_resistance": "5 ATM",
                    "battery_life": "7 days",
                    "connectivity": "Bluetooth 5.2",
                },
                "image_url": "https://cdn.example.com/products/smartwatch.jpg",
            },
        },
        {
            "sku": "SKU-KB-004",
            "category": "Computers > Accessories > Keyboards",
            "snapshot": {
                "sku": "SKU-KB-004",
                "title": "RGB Mechanical Keyboard - Blue Switches",
                "description": "Tactile mechanical gaming keyboard with customizable per-key RGB backlighting and detachable USB-C cable.",
                "category": "Computers > Accessories > Keyboards",
                "brand": "KeyMaster",
                "model": "KM-87",
                "attributes": {
                    "switch_type": "Blue Mechanical",
                    "layout": "Tenkeyless 87-key",
                    "connectivity": "USB-C Wired",
                },
                "image_url": "https://cdn.example.com/products/keyboard.jpg",
            },
        },
    ]

    created_ids = []
    for item in demo_skus:
        p_stmt = select(Product).where(Product.sku == item["sku"], Product.org_id == org_id)
        p_res = await db.execute(p_stmt)
        prod = p_res.scalar_one_or_none()

        if not prod:
            prod = Product(
                id=uuid.uuid4(),
                org_id=org_id,
                store_id=store.id,
                sku=item["sku"],
                category=item["category"],
            )
            db.add(prod)
            await db.flush()

            canonical_json = json.dumps(item["snapshot"], sort_keys=True)
            checksum = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

            version = ProductVersion(
                id=uuid.uuid4(),
                product_id=prod.id,
                version_seq=1,
                source_snapshot=item["snapshot"],
                checksum=checksum,
                origin="blueprint_fixture",
            )
            db.add(version)
            await db.flush()

            prod.current_version_id = version.id
            created_ids.append(str(prod.id))

    await db.commit()
    return created_ids
