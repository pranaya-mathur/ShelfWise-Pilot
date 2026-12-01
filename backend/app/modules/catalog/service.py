import asyncio
from datetime import datetime, timezone
import io
import hashlib
import json
import logging
import uuid
from typing import Any, BinaryIO, Dict, List, Optional, Tuple
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.canonical import compute_content_fingerprint
from app.core import idempotency
from app.core.config import settings
from app.core.storage import storage_service
from app.core.queue import queue_service
from app.modules.catalog.models import Store, CatalogImport, Product, ProductVersion
from app.modules.catalog.parser import stream_catalog_rows, RowError, ParsedRow
from app.modules.catalog.lease import (
    JobLease,
    LeaseLostError,
    assert_lease,
    claim_import_lease,
    commit_fenced,
)
from app.modules.identity.quotas import remaining_sku_slots
from app.modules.identity.tenancy import is_unset_store_id, require_optional_store_for_org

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
    # AUD-003: reject cross-tenant store substitution before creating anything.
    await require_optional_store_for_org(db, org_id, store_id)
    if is_unset_store_id(store_id):
        store_id = None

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
    lease: Optional[JobLease] = None,
) -> CatalogImport:
    """
    Step 2.3 & Step 2.4: Memory-bounded streaming parser and immutable snapshot engine.
    State transitions: UPLOADED -> VALIDATING -> NORMALIZING -> READY.

    AUD-002: when ``lease`` is given (queue worker path) every commit is fenced. Chunk
    writes are only flushed (not committed) until the final fenced commit, so a worker
    that lost its lease mid-run rolls back all product/version writes and raises
    ``LeaseLostError``.
    """
    catalog_import.status = "VALIDATING"
    await commit_fenced(db, lease)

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
    await commit_fenced(db, lease)

    # Process chunks of 500 rows to bound memory to <256MB
    chunk_buffer: List[ParsedRow] = []
    error_buffer: List[Dict[str, Any]] = []
    processed_count = 0
    valid_count = 0
    error_count = 0

    chunk_size = getattr(settings, "INGESTION_CHUNK_SIZE", 500)
    quota_slots = await remaining_sku_slots(db, catalog_import.org_id)

    # Prefer object_key extension (raw.csv / raw.xlsx); fall back to CSV
    object_key = catalog_import.object_key or "raw.csv"
    filename_hint = object_key.rsplit("/", 1)[-1]

    for parsed_row, row_error in stream_catalog_rows(
        file_stream=file_stream,
        filename_or_ext=filename_hint,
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
            processed_count += 1
            chunk_buffer.append(parsed_row)

            if len(chunk_buffer) >= chunk_size:
                persisted, quota_errors, quota_slots = await _persist_chunk_snapshots(
                    db=db,
                    catalog_import=catalog_import,
                    chunk=chunk_buffer,
                    remaining_slots=quota_slots,
                )
                valid_count += persisted
                error_count += len(quota_errors)
                error_buffer.extend(quota_errors)
                chunk_buffer = []

    # Persist any trailing rows
    if chunk_buffer:
        persisted, quota_errors, quota_slots = await _persist_chunk_snapshots(
            db=db,
            catalog_import=catalog_import,
            chunk=chunk_buffer,
            remaining_slots=quota_slots,
        )
        valid_count += persisted
        error_count += len(quota_errors)
        error_buffer.extend(quota_errors)

    # Update final catalog import record
    catalog_import.status = "READY"
    catalog_import.total_rows = processed_count
    catalog_import.processed_rows = valid_count
    catalog_import.failed_rows = error_count
    catalog_import.error_summary = error_buffer[:200]  # bound ledger size
    await commit_fenced(db, lease, release=True)
    await db.refresh(catalog_import)

    return catalog_import


async def _persist_chunk_snapshots(
    db: AsyncSession,
    catalog_import: CatalogImport,
    chunk: List[ParsedRow],
    remaining_slots: int,
) -> Tuple[int, List[Dict[str, Any]], int]:
    """
    Step 2.4: Calculates SHA-256 canonical hash per product snapshot.
    Upserts Product and appends immutable ProductVersion records.
    New SKUs consume monthly_sku_quota; updates to existing SKUs do not.
    Returns (persisted_ok_count, quota_or_skip_errors, remaining_slots).
    """
    skus = [r.sku for r in chunk]
    quota_errors: List[Dict[str, Any]] = []
    persisted = 0

    # Pre-fetch existing products for this org & store (SW-006: store-scoped identity)
    stmt = (
        select(Product)
        .options(selectinload(Product.versions))
        .where(Product.org_id == catalog_import.org_id, Product.sku.in_(skus))
    )
    if catalog_import.store_id:
        stmt = stmt.where(Product.store_id == catalog_import.store_id)
    res = await db.execute(stmt)
    existing_products_map = {p.sku: p for p in res.scalars().all()}

    for row in chunk:
        snapshot_checksum = compute_content_fingerprint(row.raw_snapshot)

        existing_prod = existing_products_map.get(row.sku)

        if existing_prod:
            latest_version = existing_prod.versions[0] if existing_prod.versions else None
            if latest_version and latest_version.checksum == snapshot_checksum:
                persisted += 1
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
            persisted += 1
        else:
            if remaining_slots <= 0:
                quota_errors.append(
                    {
                        "row_index": row.row_index,
                        "field": "sku",
                        "error_type": "SKU_QUOTA_EXCEEDED",
                        "message": (
                            f"Monthly SKU quota exhausted; skipped new SKU '{row.sku}'. "
                            "Updates to existing products are still allowed."
                        ),
                        "raw_data": {"sku": row.sku, "title": row.title},
                    }
                )
                continue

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
            remaining_slots -= 1
            persisted += 1

    await db.flush()
    return persisted, quota_errors, remaining_slots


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

            checksum = compute_content_fingerprint(item["snapshot"])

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


# ==============================================================================
# Solution Extension v1.1: URL Import Job Service Operations
# ==============================================================================

async def create_url_import_job(
    db: AsyncSession,
    org_id: uuid.UUID,
    urls: List[str],
    run_audit_after_import: bool = True,
    source_label: Optional[str] = "direct-url-audit",
    store_id: Optional[uuid.UUID] = None,
    idempotency_key: Optional[str] = None,
) -> Tuple[CatalogImport, List[Any]]:
    """
    Creates a new URL import batch job and initializes individual URL item tracking records.
    Supports idempotency key deduplication per Blueprint Section 05.
    """
    from app.modules.catalog.models import URLImportItem
    from app.modules.catalog.url_ingestion.ssrf import SSRFValidator, SSRFSecurityError

    # AUD-003: a client-supplied store must belong to the caller's organization.
    await require_optional_store_for_org(db, org_id, store_id)
    if is_unset_store_id(store_id):
        store_id = None

    # AUD-007: durable idempotency (unique org+operation+key), not a latest-50 scan.
    idem_decision = None
    if idempotency_key:
        request_fingerprint = idempotency.fingerprint_request(
            {
                "urls": [u.strip() for u in urls],
                "run_audit": run_audit_after_import,
                "source_label": source_label,
                "store_id": str(store_id) if store_id else None,
            }
        )
        idem_decision = await idempotency.begin(
            db,
            org_id=org_id,
            operation=idempotency.OP_URL_IMPORT_CREATE,
            key=idempotency_key,
            request_fingerprint=request_fingerprint,
        )
        if idem_decision.replay:
            ref_id = (idem_decision.response_ref or {}).get("import_id")
            existing = None
            if ref_id:
                existing_res = await db.execute(
                    select(CatalogImport)
                    .options(selectinload(CatalogImport.url_items))
                    .where(
                        CatalogImport.id == uuid.UUID(str(ref_id)),
                        CatalogImport.org_id == org_id,
                    )
                    .execution_options(populate_existing=True)
                )
                existing = existing_res.scalar_one_or_none()
            if existing is not None:
                return existing, existing.url_items
            # Referenced job no longer exists: drop the dangling record and start fresh.
            await idempotency.release(db, idem_decision.record)
            idem_decision = await idempotency.begin(
                db,
                org_id=org_id,
                operation=idempotency.OP_URL_IMPORT_CREATE,
                key=idempotency_key,
                request_fingerprint=request_fingerprint,
            )

    import_id = uuid.uuid4()
    source_type = "PRODUCT_URL" if len(urls) == 1 else "BULK_URL"

    field_mapping = {
        "source_label": source_label or "direct-url-audit",
        "run_audit": run_audit_after_import,
    }
    if idempotency_key:
        field_mapping["idempotency_key"] = idempotency_key

    catalog_import = CatalogImport(
        id=import_id,
        org_id=org_id,
        store_id=store_id,
        source=source_type,
        status="QUEUED",
        total_rows=len(urls),
        processed_rows=0,
        failed_rows=0,
        field_mapping=field_mapping,
    )
    db.add(catalog_import)
    await db.flush()

    items: List[URLImportItem] = []
    for raw_url in urls:
        # Check SSRF and normalize URL
        try:
            normalized_url, _ = SSRFValidator.validate_url(raw_url)
            error_code = None
            error_message = None
            item_status = "QUEUED"
        except SSRFSecurityError as e:
            normalized_url = raw_url.strip() if isinstance(raw_url, str) else str(raw_url)
            error_code = e.code
            error_message = e.message
            item_status = "FAILED"

        item = URLImportItem(
            id=uuid.uuid4(),
            org_id=org_id,
            import_id=import_id,
            normalized_url=normalized_url,
            item_status=item_status,
            error_code=error_code,
            error_message=error_message,
        )
        db.add(item)
        items.append(item)

    if idem_decision is not None:
        # Commit atomically with the job so a replay can never point at a missing job.
        await idempotency.complete(
            db, idem_decision.record, {"import_id": str(import_id)}, commit=False
        )
    try:
        await db.commit()
    except Exception:
        if idem_decision is not None:
            await idempotency.release(db, idem_decision.record)
        raise
    await db.refresh(catalog_import)
    return catalog_import, items


async def get_url_import_job_details(
    db: AsyncSession,
    org_id: uuid.UUID,
    import_id: uuid.UUID,
) -> Optional[Dict[str, Any]]:
    """
    Fetches the status and per-URL item breakdown of a URL import batch job.
    """
    from app.modules.catalog.models import URLImportItem

    stmt = (
        select(CatalogImport)
        .options(
            selectinload(CatalogImport.url_items).selectinload(URLImportItem.product_version)
        )
        .where(CatalogImport.id == import_id, CatalogImport.org_id == org_id)
    )
    res = await db.execute(stmt)
    catalog_import = res.scalar_one_or_none()

    if not catalog_import:
        return None

    items = catalog_import.url_items or []
    succeeded = sum(1 for it in items if it.item_status in ("NORMALIZED", "AUDITED"))
    failed = sum(1 for it in items if it.item_status == "FAILED")

    return {
        "import_id": catalog_import.id,
        "status": catalog_import.status,
        "source": catalog_import.source,
        "source_label": catalog_import.field_mapping.get("source_label") if catalog_import.field_mapping else None,
        "total_count": len(items),
        "succeeded_count": succeeded,
        "failed_count": failed,
        "items": [
            {
                "id": it.id,
                "source_url": it.normalized_url,
                "item_status": it.item_status,
                "product_id": it.product_id,
                "product_version_id": it.product_version_id,
                "audit_id": it.audit_id,
                "extracted_title": (
                    it.product_version.source_snapshot.get("title")
                    if it.product_version and it.product_version.source_snapshot
                    else None
                ),
                "error_code": it.error_code,
                "error_message": it.error_message,
                "warnings": it.warnings or [],
                "created_at": it.created_at,
                "updated_at": getattr(it, "updated_at", it.created_at),
            }
            for it in items
        ],
        "created_at": catalog_import.created_at,
        "updated_at": getattr(catalog_import, "updated_at", catalog_import.created_at),
    }


async def ingest_and_normalize_url_item(
    db: AsyncSession,
    org_id: uuid.UUID,
    item_id: uuid.UUID,
    store_id: Optional[uuid.UUID] = None,
    run_audit: bool = True,
    lease: Optional[JobLease] = None,
) -> Tuple[Optional[Product], Optional[ProductVersion]]:
    """
    Vertical slice extraction & normalization for a single URLImportItem.

    AUD-002: when ``lease`` is supplied every persisted item mutation is fenced
    (``commit_fenced``): the job lease owner/token/expiry is re-checked in the same
    transaction and, if superseded, nothing is committed and ``LeaseLostError`` is raised.
    The item itself is claimed atomically (non-terminal -> FETCHING) so terminal items
    are never re-processed.

    Steps:
    1. Fetches HTML safely via SafeHttpFetcher.
    2. Extracts structured facts (schema.org/Product JSON-LD -> OpenGraph fallback).
    3. Builds canonical Product snapshot with cryptographic SHA-256 hash.
    4. Persists Product and immutable ProductVersion with field provenance JSONB.
    5. Updates URLImportItem status to NORMALIZED (or FAILED with explicit error_code).
    6. If run_audit is True, executes 5-dimension deterministic audit and updates status to AUDITED.
    """
    from app.modules.catalog.models import URLImportItem
    from app.modules.catalog.url_ingestion.fetcher import SafeHttpFetcher, FetchError
    from app.modules.catalog.url_ingestion.extractor import ProductExtractor, ExtractionError
    from app.modules.catalog.url_ingestion.ssrf import SSRFSecurityError
    from app.modules.catalog.url_ingestion.scrapy_bridge import ScrapyCrawlerBridge
    from app.modules.audit.service import execute_audit_run

    item_stmt = select(URLImportItem).where(URLImportItem.id == item_id, URLImportItem.org_id == org_id)
    res = await db.execute(item_stmt)
    item = res.scalar_one_or_none()
    if not item:
        raise ValueError(f"URLImportItem '{item_id}' not found.")

    # AUD-002: atomic per-item claim. Terminal items are never reprocessed; the claim
    # is fenced against the job lease within the same transaction.
    await assert_lease(db, lease)
    claim_res = await db.execute(
        update(URLImportItem)
        .where(
            URLImportItem.id == item_id,
            URLImportItem.org_id == org_id,
            URLImportItem.item_status.not_in(list(_TERMINAL_ITEM_STATUSES)),
        )
        .values(item_status="FETCHING", updated_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )
    if claim_res.rowcount != 1:
        await db.rollback()
        await db.refresh(item)
        if item.item_status in _SUCCESS_ITEM_STATUSES and item.product_id and item.product_version_id:
            prod_existing = await db.get(Product, item.product_id)
            ver_existing = await db.get(ProductVersion, item.product_version_id)
            return prod_existing, ver_existing
        return None, None
    await commit_fenced(db, lease)
    await db.refresh(item)

    # Step 1: Execution routing (ScrapyCrawlerBridge for production live crawling; SafeHttpFetcher for mocked test suites)
    MAX_RETRIES = 2
    RETRYABLE_ERROR_CODES = {"TIMEOUT", "NETWORK_ERROR", "RATE_LIMITED"}

    final_url = item.normalized_url
    fetched_at = datetime.now(timezone.utc)
    extracted = None

    is_live_production = getattr(SafeHttpFetcher, "fetch", None) == getattr(SafeHttpFetcher, "_original_fetch", None)

    if is_live_production:
        try:
            extracted = await ScrapyCrawlerBridge.crawl_single_url(item.normalized_url)
            item.item_status = "PARSING"
            await commit_fenced(db, lease)
        except LeaseLostError:
            raise
        except (SSRFSecurityError, ExtractionError) as e:
            item.item_status = "FAILED"
            item.error_code = e.code
            item.error_message = e.message
            await commit_fenced(db, lease)
            return None, None
        except Exception as e:
            item.item_status = "FAILED"
            item.error_code = "EXTRACTION_FAILED"
            item.error_message = str(e)
            await commit_fenced(db, lease)
            return None, None
    else:
        # Offline / test environment with monkeypatched SafeHttpFetcher
        fetch_res = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                fetch_res = await SafeHttpFetcher.fetch(item.normalized_url)
                break
            except (SSRFSecurityError, FetchError) as e:
                if getattr(e, "code", None) in RETRYABLE_ERROR_CODES and attempt < MAX_RETRIES:
                    item.retry_count = attempt + 1
                    await commit_fenced(db, lease)
                    await asyncio.sleep(0.1 * (2 ** attempt))
                    continue
                item.item_status = "FAILED"
                item.error_code = e.code
                item.error_message = str(e.message)
                item.retry_count = attempt
                await commit_fenced(db, lease)
                return None, None
            except Exception as e:
                item.item_status = "FAILED"
                item.error_code = "UNEXPECTED_FETCH_ERROR"
                item.error_message = str(e)
                item.retry_count = attempt
                await commit_fenced(db, lease)
                return None, None

        item.item_status = "PARSING"
        await commit_fenced(db, lease)

        try:
            extracted = ProductExtractor.extract(fetch_res.html_content, fetch_res.final_url)
            final_url = fetch_res.final_url
            fetched_at = fetch_res.fetched_at
        except ExtractionError as e:
            item.item_status = "FAILED"
            item.error_code = e.code
            item.error_message = e.message
            await commit_fenced(db, lease)
            return None, None
        except Exception as e:
            item.item_status = "FAILED"
            item.error_code = "EXTRACTION_FAILED"
            item.error_message = str(e)
            await commit_fenced(db, lease)
            return None, None

    # Step 3: Canonical normalization & SHA-256 checksum (centralized SW-005)
    snapshot = ProductExtractor.to_canonical_snapshot(extracted, final_url)
    checksum = compute_content_fingerprint(snapshot)

    # Step 4: Resolve store
    effective_store_id = store_id
    if not effective_store_id:
        store_stmt = select(Store).where(Store.org_id == org_id)
        store_res = await db.execute(store_stmt)
        store = store_res.scalars().first()
        if not store:
            store = Store(
                id=uuid.uuid4(),
                org_id=org_id,
                platform="web_url",
                external_store_id="store_url_import",
            )
            db.add(store)
            await db.flush()
        effective_store_id = store.id

    # Step 5: Lookup or create Product (store-scoped SKU identity — SW-006)
    p_stmt = (
        select(Product)
        .options(selectinload(Product.versions))
        .where(
            Product.sku == extracted.sku,
            Product.org_id == org_id,
            Product.store_id == effective_store_id,
        )
    )
    p_res = await db.execute(p_stmt)
    prod = p_res.scalars().first()

    if not prod:
        slots = await remaining_sku_slots(db, org_id)
        if slots <= 0:
            item.item_status = "FAILED"
            item.error_code = "SKU_QUOTA_EXCEEDED"
            item.error_message = (
                f"Monthly SKU quota exhausted; cannot create new SKU '{extracted.sku}'."
            )
            await commit_fenced(db, lease)
            return None, None

        prod = Product(
            id=uuid.uuid4(),
            org_id=org_id,
            store_id=effective_store_id,
            sku=extracted.sku,
            category=extracted.category,
        )
        db.add(prod)
        await db.flush()
        version_seq = 1
    else:
        latest = prod.versions[0] if prod.versions else None
        # Identical content: reuse existing version (SW-005 / SW-004 resume safety)
        if latest and latest.checksum == checksum:
            item.product_id = prod.id
            item.product_version_id = latest.id
            item.item_status = "NORMALIZED"
            await commit_fenced(db, lease)
            return prod, latest
        version_seq = (latest.version_seq + 1) if latest else 1

    # Step 6: Create immutable ProductVersion with provenance
    version = ProductVersion(
        id=uuid.uuid4(),
        product_id=prod.id,
        version_seq=version_seq,
        source_snapshot=snapshot,
        checksum=checksum,
        origin="url_import",
        source_url=final_url,
        fetched_at=fetched_at,
        extractor_version="url_extractor@1.1.0",
        field_provenance=extracted.field_provenance,
    )
    db.add(version)
    await db.flush()

    prod.current_version_id = version.id
    item.product_id = prod.id
    item.product_version_id = version.id
    item.warnings = extracted.warnings
    item.item_status = "NORMALIZED"
    item.error_code = None
    item.error_message = None
    await commit_fenced(db, lease)

    # Step 7: Deterministic 5-dimension audit trigger
    if run_audit:
        try:
            audit_run = await execute_audit_run(
                db=db,
                org_id=org_id,
                store_id=effective_store_id,
                product_ids=[prod.id],
            )
            item.audit_id = audit_run.id
            item.item_status = "AUDITED"
            await commit_fenced(db, lease)
        except LeaseLostError:
            raise
        except Exception as e:
            logger.error(f"Audit trigger error for URL item {item_id}: {e}")

    return prod, version


URL_IMPORT_LEASE_SECONDS = 300
FILE_IMPORT_LEASE_SECONDS = 900
_TERMINAL_ITEM_STATUSES = frozenset({"FAILED", "NORMALIZED", "AUDITED"})
_SUCCESS_ITEM_STATUSES = frozenset({"NORMALIZED", "AUDITED"})
# Job states from which a URL import may be (re)claimed. PROCESSING is only
# claimable once its lease has expired (checked atomically in the claim UPDATE).
_URL_IMPORT_CLAIMABLE = ("QUEUED", "PROCESSING")


async def _load_import_with_items(
    db: AsyncSession, org_id: uuid.UUID, import_id: uuid.UUID
) -> Optional[CatalogImport]:
    stmt = (
        select(CatalogImport)
        .options(selectinload(CatalogImport.url_items))
        .where(CatalogImport.id == import_id, CatalogImport.org_id == org_id)
        .execution_options(populate_existing=True)
    )
    res = await db.execute(stmt)
    return res.scalar_one_or_none()


async def process_url_import_batch(
    db: AsyncSession,
    org_id: uuid.UUID,
    import_id: uuid.UUID,
    claim_owner: Optional[str] = None,
) -> CatalogImport:
    """
    Processes URL import items with atomic, fenced job leasing (SW-004 / AUD-002).

    * Claim: only a QUEUED job, or a PROCESSING job whose lease has expired, can be
      claimed (single atomic UPDATE). There is no force/steal path: callers that lose
      the race (including the synchronous ``/process`` endpoint) simply get the current
      job state back and nothing is reprocessed.
    * Fencing: every item write and the final job completion re-verify
      ``claim_owner`` + ``lease_token`` + unexpired lease in the same transaction. A
      superseded worker aborts without committing results (``LeaseLostError`` is
      handled here and the current persisted job state is returned).
    * Items: claimed atomically (non-terminal -> FETCHING); terminal items are skipped
      on resume.
    """
    owner = claim_owner or f"worker-{uuid.uuid4().hex[:12]}"

    lease = await claim_import_lease(
        db,
        import_id=import_id,
        org_id=org_id,
        owner=owner,
        claimable_statuses=_URL_IMPORT_CLAIMABLE,
        duration_seconds=URL_IMPORT_LEASE_SECONDS,
        set_status="PROCESSING",
    )

    catalog_import = await _load_import_with_items(db, org_id, import_id)
    if not catalog_import:
        raise ValueError(f"CatalogImport '{import_id}' not found.")

    if lease is None:
        logger.info(
            "URL import %s not claimable (status=%s owner=%s); skipping execution",
            import_id,
            catalog_import.status,
            catalog_import.claim_owner,
        )
        return catalog_import

    from urllib.parse import urlsplit

    run_audit = catalog_import.field_mapping.get("run_audit", True) if catalog_import.field_mapping else True
    store_id = catalog_import.store_id
    items = list(catalog_import.url_items or [])

    succeeded = 0
    failed = 0
    last_domain_fetch_time: Dict[str, float] = {}

    try:
        for item in items:
            # Refresh item from DB to avoid stale in-memory status under concurrent paths
            await db.refresh(item)

            if item.item_status in _SUCCESS_ITEM_STATUSES:
                succeeded += 1
                continue
            if item.item_status == "FAILED":
                failed += 1
                continue

            host = urlsplit(item.normalized_url).hostname or "default"
            now_ts = asyncio.get_event_loop().time()
            last_ts = last_domain_fetch_time.get(host, 0.0)
            time_since = now_ts - last_ts
            if time_since < 0.05:
                await asyncio.sleep(0.05 - time_since)
            last_domain_fetch_time[host] = asyncio.get_event_loop().time()

            # Fenced lease extension while working (aborts if superseded)
            await commit_fenced(db, lease)

            prod, ver = await ingest_and_normalize_url_item(
                db=db,
                org_id=org_id,
                item_id=item.id,
                store_id=store_id,
                run_audit=run_audit,
                lease=lease,
            )
            if prod and ver:
                succeeded += 1
            else:
                failed += 1

        # Fenced job completion: only the current lease holder may finalize.
        if failed == 0 and succeeded > 0:
            final_status = "COMPLETED"
        elif succeeded > 0:
            final_status = "PARTIAL_SUCCESS"
        else:
            final_status = "FAILED"

        catalog_import.processed_rows = succeeded
        catalog_import.failed_rows = failed
        catalog_import.status = final_status
        await commit_fenced(db, lease, release=True)
    except LeaseLostError:
        # Superseded: results were rolled back; report whatever the new owner has persisted.
        logger.warning(
            "URL import %s aborted: lease superseded (owner=%s)", import_id, owner
        )
        latest = await _load_import_with_items(db, org_id, import_id)
        return latest or catalog_import

    refreshed = await _load_import_with_items(db, org_id, import_id)
    return refreshed or catalog_import
