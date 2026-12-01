"""Commercial / revenue intelligence APIs (SW-043–047)."""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.commercial import analytics as analytics_svc
from app.modules.commercial import service
from app.modules.commercial.connectors import detect_capabilities
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.jobs import service as jobs_svc

router = APIRouter(prefix="/commercial", tags=["commercial"])


def _actor(auth) -> str:
    return str(auth.user.id) if auth else "soft-tenancy-local"


class SourceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    connector_type: str = "csv"
    config: Dict[str, Any] = Field(default_factory=dict)
    store_id: Optional[uuid.UUID] = None


class RowsIngest(BaseModel):
    rows: List[Dict[str, Any]] = Field(default_factory=list)
    idempotency_key: Optional[str] = None


@router.get("/connectors/capabilities")
async def connector_capabilities(
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return {
        t: detect_capabilities(t)
        for t in ("csv", "xlsx", "shopify_orders", "ga4", "gsc")
    }


@router.post("/sources", status_code=201)
async def create_source(
    body: SourceCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    try:
        src = await service.create_source(
            db,
            org_id=org_id,
            name=body.name,
            connector_type=body.connector_type,
            config=body.config,
            store_id=body.store_id,
            created_by=_actor(auth),
        )
        await db.commit()
        await db.refresh(src)
        return _source_out(src)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sources")
async def list_sources(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return [_source_out(s) for s in await service.list_sources(db, org_id)]


@router.post("/sources/{source_id}/ingest-csv")
async def ingest_csv(
    source_id: uuid.UUID,
    file: UploadFile = File(...),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    src = await service.get_source(db, org_id, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="source_not_found")
    raw = (await file.read()).decode("utf-8", errors="replace")
    result = await service.ingest_csv_text(db, org_id=org_id, source=src, csv_text=raw)
    await db.commit()
    return result


@router.post("/sources/{source_id}/ingest-rows")
async def ingest_rows(
    source_id: uuid.UUID,
    body: RowsIngest,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    src = await service.get_source(db, org_id, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="source_not_found")
    result = await service.upsert_metrics_from_rows(
        db,
        org_id=org_id,
        source=src,
        rows=body.rows,
        idempotency_key=body.idempotency_key,
    )
    await db.commit()
    return result


@router.post("/sources/{source_id}/sync")
async def sync_source(
    source_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """Enqueue a single authoritative COMMERCIAL_SYNC job (no inline duplicate execution)."""
    src = await service.get_source(db, org_id, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="source_not_found")
    job = await jobs_svc.create_job(
        db,
        org_id=org_id,
        job_type="COMMERCIAL_SYNC",
        payload={"source_id": str(source_id)},
        created_by=_actor(auth),
        idempotency_key=f"commercial-sync:{source_id}:{src.last_sync_at or 'initial'}",
        enqueue=True,
    )
    return {
        "job_id": str(job.id),
        "status": job.status,
        "source_id": str(source_id),
        "dispatch_failed": job.error_code == "DISPATCH_FAILED",
        "authoritative_execution": "worker",
    }


@router.post("/sources/{source_id}/disconnect")
async def disconnect_source(
    source_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    try:
        src = await service.disconnect_source(db, org_id=org_id, source_id=source_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await db.commit()
    await db.refresh(src)
    return _source_out(src)


@router.get("/revenue/overview")
async def revenue_overview(
    source_id: Optional[uuid.UUID] = None,
    days: int = Query(30, ge=1, le=365),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await analytics_svc.revenue_overview(db, org_id=org_id, source_id=source_id, days=days)


@router.get("/revenue/products/{product_id}")
async def product_revenue(
    product_id: uuid.UUID,
    source_id: Optional[uuid.UUID] = None,
    days: int = Query(30, ge=1, le=365),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await analytics_svc.product_performance(
        db, org_id=org_id, product_id=product_id, source_id=source_id, days=days
    )


@router.get("/impact-windows")
async def get_impact_windows(
    product_id: Optional[uuid.UUID] = None,
    window_days: int = Query(7, ge=1, le=60),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await analytics_svc.impact_windows(
        db, org_id=org_id, product_id=product_id, window_days=window_days
    )


@router.get("/diagnostics")
async def get_diagnostics(
    source_id: Optional[uuid.UUID] = None,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await analytics_svc.diagnostics_correlations(db, org_id=org_id, source_id=source_id)


def _source_out(s) -> dict:
    from app.modules.commercial.credentials import sanitize_config

    return {
        "id": str(s.id),
        "name": s.name,
        "connector_type": s.connector_type,
        "status": s.status,
        "capabilities": s.capabilities,
        "last_sync_at": s.last_sync_at,
        "store_id": str(s.store_id) if s.store_id else None,
        "config": sanitize_config(s.config),
        "last_error": s.last_error,
    }
