import hashlib
import io
import json
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import idempotency
from app.core.config import settings
from app.core.database import get_async_db
from app.core.queue import queue_service
from app.core.storage import storage_service
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.identity.tenancy import is_unset_store_id, require_optional_store_for_org
from app.modules.catalog.models import Store, CatalogImport, Product, ProductVersion
from app.modules.catalog.schemas import (
    CatalogImportCreateRequest,
    CatalogImportResponse,
    CatalogImportStatusResponse,
    ProductResponse,
    URLImportCreateRequest,
    URLImportJobResponse,
    URLImportJobStatusResponse,
)
from app.modules.catalog.service import (
    create_import_job,
    execute_direct_file_ingestion,
    create_url_import_job,
    get_url_import_job_details,
    process_url_import_batch,
)
from app.modules.audit.models import AuditResult, Issue
from app.modules.audit.schemas import IssueResponse

# 1. Catalog Ingestion Router
catalog_router = APIRouter(prefix="/catalogs", tags=["Catalog Ingestion"])

# 2. Products Master Router
products_router = APIRouter(prefix="/products", tags=["Catalog & Products"])


# ==============================================================================
# Step 2.1: S3 File Intake & Ingestion API (Blueprint Section 09)
# ==============================================================================

@catalog_router.post("/imports", response_model=CatalogImportResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_catalog_import(
    request: CatalogImportCreateRequest,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """
    Blueprint Section 09 Contract: POST /v1/catalogs/imports
    Validates file metadata, generates presigned S3 upload URL (900s),
    and initializes CatalogImport record in CREATED state.
    """
    # AUD-007: durable idempotency for catalog imports (identical replay returns the
    # existing job without re-enqueueing; conflicting payload -> 409).
    idem_decision = None
    if idempotency_key:
        idem_decision = await idempotency.begin(
            db,
            org_id=org_id,
            operation=idempotency.OP_CATALOG_IMPORT_CREATE,
            key=idempotency_key,
            request_fingerprint=idempotency.fingerprint_request(
                {
                    "filename": request.filename,
                    "content_type": request.content_type,
                    "file_size_bytes": request.file_size_bytes,
                    "store_id": str(request.store_id) if request.store_id else None,
                    "field_mapping": request.field_mapping or {},
                }
            ),
        )
        if idem_decision.replay:
            ref_id = (idem_decision.response_ref or {}).get("import_id")
            existing = None
            if ref_id:
                res = await db.execute(
                    select(CatalogImport).where(
                        CatalogImport.id == uuid.UUID(str(ref_id)),
                        CatalogImport.org_id == org_id,
                    )
                )
                existing = res.scalar_one_or_none()
            if existing is not None:
                replay_url = storage_service.generate_presigned_upload_url(
                    object_key=existing.object_key,
                    content_type=request.content_type or "text/csv",
                    expires_in=settings.S3_SIGNED_URL_EXPIRATION_SECONDS,
                )
                return CatalogImportResponse(
                    import_job_id=existing.id,
                    status=existing.status,
                    upload_url=replay_url,
                    expires_in_seconds=900,
                    poll_url=f"/v1/catalogs/imports/{existing.id}",
                    created_at=existing.created_at,
                )
            await idempotency.release(db, idem_decision.record)
            idem_decision = await idempotency.begin(
                db,
                org_id=org_id,
                operation=idempotency.OP_CATALOG_IMPORT_CREATE,
                key=idempotency_key,
                request_fingerprint=idem_decision.record.request_fingerprint,
            )

    try:
        catalog_import, upload_url = await create_import_job(
            db=db,
            org_id=org_id,
            filename=request.filename,
            content_type=request.content_type,
            file_size_bytes=request.file_size_bytes,
            store_id=request.store_id,
            field_mapping=request.field_mapping,
        )
    except ValueError as e:
        if idem_decision is not None:
            await idempotency.release(db, idem_decision.record)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception:
        if idem_decision is not None:
            await idempotency.release(db, idem_decision.record)
        raise

    if idem_decision is not None:
        await idempotency.complete(
            db, idem_decision.record, {"import_id": str(catalog_import.id)}
        )

    # Enqueue SQS worker job envelope
    queue_service.enqueue_import_job(
        envelope={
            "org_id": str(org_id),
            "correlation_id": idempotency_key or str(catalog_import.id),
            "retry_count": 0,
            "immutable_input_version": 1,
            "job_type": "CATALOG_IMPORT",
            "import_id": str(catalog_import.id),
            "store_id": str(catalog_import.store_id) if catalog_import.store_id else None,
            "object_key": catalog_import.object_key,
            "field_mapping": catalog_import.field_mapping,
        }
    )

    return CatalogImportResponse(
        import_job_id=catalog_import.id,
        status=catalog_import.status,
        upload_url=upload_url,
        expires_in_seconds=900,
        poll_url=f"/v1/catalogs/imports/{catalog_import.id}",
        created_at=catalog_import.created_at,
    )


@catalog_router.get("/imports", response_model=List[CatalogImportStatusResponse])
async def list_catalog_imports(
    limit: int = Query(20, ge=1, le=100),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    List ingestion jobs for active tenant.
    """
    stmt = (
        select(CatalogImport)
        .where(CatalogImport.org_id == org_id)
        .order_by(CatalogImport.created_at.desc())
        .limit(limit)
    )
    res = await db.execute(stmt)
    return res.scalars().all()


@catalog_router.get("/imports/{import_id}", response_model=CatalogImportStatusResponse)
async def get_catalog_import_status(
    import_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Blueprint Section 09 Contract: GET /v1/catalogs/imports/{id}
    Polls real-time ingestion state, total rows, processed rows, and row error ledger.
    """
    stmt = select(CatalogImport).where(
        CatalogImport.id == import_id, CatalogImport.org_id == org_id
    )
    res = await db.execute(stmt)
    catalog_import = res.scalar_one_or_none()

    if not catalog_import:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Catalog import '{import_id}' not found",
        )
    return catalog_import


@catalog_router.post("/imports/upload-direct", response_model=CatalogImportStatusResponse, status_code=status.HTTP_201_CREATED)
async def upload_direct_file(
    file: UploadFile = File(...),
    store_id: Optional[uuid.UUID] = None,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """
    Direct multipart streaming file intake for local execution and frontend file uploads.
    Streams CSV/XLSX without loading into memory, pipes to storage,
    runs column mapping, and stores immutable product snapshots.
    """
    filename = file.filename or "catalog.csv"
    ext = filename.split(".")[-1].lower() if "." in filename else ""
    if ext not in ["csv", "xlsx"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '.{ext}'. Supported formats: .csv, .xlsx",
        )

    # AUD-003: store must belong to the caller's org (no cross-tenant substitution)
    await require_optional_store_for_org(db, org_id, store_id)
    if is_unset_store_id(store_id):
        store_id = None

    import_id = uuid.uuid4()
    object_key = f"organizations/{org_id}/imports/{import_id}/raw.{ext}"

    # Initialize import record
    catalog_import = CatalogImport(
        id=import_id,
        org_id=org_id,
        store_id=store_id,
        source="direct_upload",
        object_key=object_key,
        status="CREATED",
        import_version=1,
    )
    db.add(catalog_import)
    await db.commit()

    # Stream file to storage and execute ingestion
    content_type = file.content_type or "text/csv"
    file_stream = file.file

    try:
        updated_import = await execute_direct_file_ingestion(
            db=db,
            import_id=import_id,
            file_stream=file_stream,
            filename=filename,
            content_type=content_type,
        )
        return updated_import
    except Exception as e:
        catalog_import.status = "FAILED"
        catalog_import.error_summary = [{"error_code": "INGESTION_ERROR", "error_message": str(e)}]
        await db.commit()
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


# ==============================================================================
# Solution Extension v1.1: URL Catalog Ingestion API (Section 05)
# ==============================================================================

async def run_background_url_batch(org_id: uuid.UUID, import_id: uuid.UUID):
    """Worker task executed asynchronously outside interactive request cycle."""
    from app.core.database import AsyncSessionLocal, get_async_db
    from app.main import app
    if get_async_db in app.dependency_overrides:
        override_fn = app.dependency_overrides[get_async_db]
        gen = override_fn()
        session = await gen.__anext__()
        try:
            await process_url_import_batch(db=session, org_id=org_id, import_id=import_id)
        finally:
            try:
                await gen.__anext__()
            except (StopAsyncIteration, Exception):
                pass
        return

    async with AsyncSessionLocal() as session:
        await process_url_import_batch(db=session, org_id=org_id, import_id=import_id)


@catalog_router.post(
    "/url-imports",
    response_model=URLImportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_url_import(
    request: URLImportCreateRequest,
    background_tasks: BackgroundTasks,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """
    Blueprint v1.1 Section 05 Contract: POST /v1/catalogs/url-imports
    Accepts 1 to 20 product page URLs.
    Validates protocol, applies SSRF defense guard, initializes CatalogImport in QUEUED state,
    and initializes individual URLImportItem records for partial batch resilience.
    Enqueues async background task for bounded fetching and structured extraction.
    """
    if not request.urls:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The 'urls' list cannot be empty.",
        )

    if len(request.urls) > 20:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Batch limit exceeded. A maximum of 20 URLs may be submitted per import job.",
        )

    try:
        catalog_import, url_items = await create_url_import_job(
            db=db,
            org_id=org_id,
            urls=request.urls,
            run_audit_after_import=request.run_audit_after_import,
            source_label=request.source_label,
            store_id=request.store_id,
            idempotency_key=idempotency_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    # Enqueue native FastAPI background extraction worker only for fresh jobs
    if catalog_import.status == "QUEUED":
        background_tasks.add_task(
            run_background_url_batch,
            org_id=org_id,
            import_id=catalog_import.id,
        )

    return URLImportJobResponse(
        url_import_id=catalog_import.id,
        status=catalog_import.status,
        total_urls=len(url_items),
        status_url=f"/v1/catalogs/url-imports/{catalog_import.id}",
        created_at=catalog_import.created_at,
    )


@catalog_router.post(
    "/url-imports/{import_id}/process",
    response_model=URLImportJobStatusResponse,
)
async def process_url_import_sync(
    import_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """
    Direct synchronous execution of extraction and normalization for a queued batch.
    Used for immediate demo workflows and deterministic integration test suites.

    AUD-002: uses the normal atomic claim (QUEUED job or expired lease only). It can no
    longer steal a live lease: if another worker/background task holds the job, this
    call returns the current job state without reprocessing.
    """
    try:
        await process_url_import_batch(
            db=db,
            org_id=org_id,
            import_id=import_id,
            claim_owner=f"sync-{uuid.uuid4().hex[:12]}",
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"URL import job '{import_id}' not found",
        )
    job_details = await get_url_import_job_details(db=db, org_id=org_id, import_id=import_id)
    if not job_details:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"URL import job '{import_id}' not found",
        )
    return job_details


@catalog_router.get(
    "/url-imports/{import_id}",
    response_model=URLImportJobStatusResponse,
)
async def get_url_import_status(
    import_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Blueprint v1.1 Section 05 Contract: GET /v1/catalogs/url-imports/{id}
    Retrieves real-time batch progress, overall state, total/succeeded/failed counts,
    and granular per-URL status items.
    """
    job_details = await get_url_import_job_details(db=db, org_id=org_id, import_id=import_id)
    if not job_details:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"URL import job '{import_id}' not found",
        )
    return job_details


# ==============================================================================
# Products Master Endpoints (Blueprint Section 09)
# ==============================================================================

@products_router.get("")
async def list_products(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    q: Optional[str] = Query(None, description="Search title/SKU/brand/external id"),
    store_id: Optional[uuid.UUID] = None,
    category: Optional[str] = None,
    data_source: Optional[str] = None,
    optimization_status: Optional[str] = None,
    min_score: Optional[float] = None,
    max_score: Optional[float] = None,
    has_issues: Optional[bool] = None,
    sort_by: str = Query("updated_at"),
    sort_dir: str = Query("desc"),
    workspace: bool = Query(False, description="Return SW-018 workspace payload with total"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    List products in tenant catalog. Use workspace=true for search/filter/sort + total (SW-018).
    """
    from app.modules.catalog.product_workspace import list_products_workspace, product_list_item

    if workspace or any(
        v is not None
        for v in (q, store_id, category, data_source, optimization_status, min_score, max_score, has_issues)
    ):
        products, total = await list_products_workspace(
            db,
            org_id=org_id,
            q=q,
            store_id=store_id,
            category=category,
            data_source=data_source,
            optimization_status=optimization_status,
            min_score=min_score,
            max_score=max_score,
            has_issues=has_issues,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            offset=offset,
        )
        items = [product_list_item(p) for p in products]
        if workspace:
            return {"items": items, "total": total, "limit": limit, "offset": offset}
        return items

    stmt = (
        select(Product)
        .options(selectinload(Product.versions))
        .where(Product.org_id == org_id)
        .offset(offset)
        .limit(limit)
    )
    res = await db.execute(stmt)
    products = res.scalars().all()

    output = []
    for p in products:
        snap = p.versions[0].source_snapshot if p.versions else {}
        output.append(
            ProductResponse(
                id=p.id,
                org_id=p.org_id,
                store_id=p.store_id,
                sku=p.sku,
                category=p.category,
                current_version_id=p.current_version_id,
                title=snap.get("title", ""),
                snapshot=snap,
            )
        )
    return output


@products_router.get("/{product_id}/detail")
async def get_product_workspace_detail(
    product_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """SW-018 product detail: versions, variants, issues, suggestions, publish history."""
    from app.modules.catalog.product_workspace import get_product_detail

    return await get_product_detail(db, org_id=org_id, product_id=product_id)


@products_router.post("/{product_id}/edits", status_code=status.HTTP_201_CREATED)
async def create_product_manual_edit(
    product_id: uuid.UUID,
    body: Dict[str, Any],
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """Create a new immutable product version from merchant edits (SW-018)."""
    from app.modules.catalog.product_workspace import create_manual_product_version

    version = await create_manual_product_version(
        db,
        org_id=org_id,
        product_id=product_id,
        patch=body.get("patch") or body,
        actor_id=str(auth.user.id) if auth else "soft-tenancy-local",
    )
    return {
        "product_id": product_id,
        "version_id": version.id,
        "version_seq": version.version_seq,
        "checksum": version.checksum,
    }


@products_router.post("/bulk/audit", status_code=status.HTTP_202_ACCEPTED)
async def bulk_audit_products(
    body: Dict[str, Any],
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.AUDIT_RUN)),
):
    """Enqueue durable CATALOG_AUDIT job for selected products (SW-018 / SW-030)."""
    from app.modules.jobs import service as job_service

    product_ids = body.get("product_ids") or []
    if not product_ids:
        raise HTTPException(status_code=400, detail="product_ids required")
    job = await job_service.create_job(
        db,
        org_id=org_id,
        job_type="CATALOG_AUDIT",
        payload={"product_ids": [str(x) for x in product_ids], "rule_set_version": body.get("rule_set_version")},
        progress_total=len(product_ids),
        created_by=str(auth.user.id) if auth else "soft-tenancy-local",
        items=[{"key": str(pid), "product_id": str(pid)} for pid in product_ids],
    )
    return {"job_id": job.id, "status": job.status, "job_type": job.job_type}


@products_router.get("/{product_id}", response_model=ProductResponse)
async def get_product(
    product_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Get a single product in tenant catalog by ID.
    Strict tenant boundary enforced: returns 404 if product does not belong to active org.
    """
    stmt = (
        select(Product)
        .options(selectinload(Product.versions))
        .where(Product.id == product_id, Product.org_id == org_id)
    )
    res = await db.execute(stmt)
    p = res.scalar_one_or_none()
    if not p:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product '{product_id}' not found",
        )
    snap = p.versions[0].source_snapshot if p.versions else {}
    return ProductResponse(
        id=p.id,
        org_id=p.org_id,
        store_id=p.store_id,
        sku=p.sku,
        category=p.category,
        current_version_id=p.current_version_id,
        title=snap.get("title", ""),
        snapshot=snap,
    )


@products_router.get("/{product_id}/issues", response_model=List[IssueResponse])
async def get_product_issues(
    product_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Blueprint Section 09 direct contract: GET /v1/products/{id}/issues
    Returns item-specific failure evidence, field path, severity, and rule version.
    """
    p_stmt = select(Product).where(Product.id == product_id, Product.org_id == org_id)
    p_res = await db.execute(p_stmt)
    product = p_res.scalar_one_or_none()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product '{product_id}' not found",
        )

    v_stmt = (
        select(ProductVersion)
        .where(ProductVersion.product_id == product.id)
        .order_by(ProductVersion.version_seq.desc())
    )
    v_res = await db.execute(v_stmt)
    latest_version = v_res.scalars().first()
    if not latest_version:
        return []

    i_stmt = (
        select(Issue)
        .join(AuditResult, AuditResult.id == Issue.audit_result_id)
        .where(AuditResult.product_version_id == latest_version.id)
        .order_by(Issue.created_at.desc())
    )
    i_res = await db.execute(i_stmt)
    return i_res.scalars().all()


@products_router.post("/seed-blueprint-fixtures", status_code=status.HTTP_201_CREATED)
async def seed_blueprint_demo_fixtures(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_SEED_DEMO)),
):
    """
    Explicit local/demo fixture seed only (SW-009).
    Disabled outside ENVIRONMENT=local to prevent merchant workspace contamination.
    """
    if settings.ENVIRONMENT != "local":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Demo catalog seeding is only available in local development. "
                "Import merchant CSV/URL data instead."
            ),
        )
    from app.modules.catalog.service import seed_catalog_fixtures_for_org
    created_ids = await seed_catalog_fixtures_for_org(db, org_id)
    return {
        "status": "seeded",
        "data_mode": "demo",
        "seeded_products": len(created_ids),
        "product_ids": created_ids,
    }
