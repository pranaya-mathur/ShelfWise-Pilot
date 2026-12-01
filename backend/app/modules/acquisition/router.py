"""Discovery and sync APIs (SW-016/017/020): /v1/discovery, /v1/sync."""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_db
from app.modules.acquisition import discovery as discovery_svc
from app.modules.acquisition import sync as sync_svc
from app.modules.acquisition.models import DataSource, DiscoveredUrl, DiscoverySession, SyncRun
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission, role_has_permission

discovery_router = APIRouter(prefix="/discovery", tags=["Website Discovery (SW-016/017)"])
sync_router = APIRouter(prefix="/sync", tags=["Data Sources & Sync (SW-020)"])


# ----------------------------------------------------------------------------- schemas

class DiscoveryCreate(BaseModel):
    seed_url: str = Field(..., min_length=8, max_length=2048)
    source_kind: str = Field("website", description="website | sitemap | collection")
    store_id: Optional[uuid.UUID] = None
    max_urls: Optional[int] = Field(None, ge=1, le=discovery_svc.HARD_MAX_URLS)
    max_pages: Optional[int] = Field(None, ge=1, le=discovery_svc.HARD_COLLECTION_MAX_PAGES)
    exclude_patterns: List[str] = Field(default_factory=list, max_length=50)
    run_now: bool = Field(False, description="Run discovery inline (dev/demo) instead of waiting for a worker")


class SelectionUpdate(BaseModel):
    select_ids: List[uuid.UUID] = Field(default_factory=list)
    deselect_ids: List[uuid.UUID] = Field(default_factory=list)
    select_classification: Optional[str] = None


class ConfirmRequest(BaseModel):
    run_audit: bool = True
    process_now: bool = Field(False, description="Process imports inline instead of via background task")


class DataSourceCreate(BaseModel):
    source_type: str
    name: str = Field(..., min_length=1, max_length=255)
    seed_url: Optional[str] = None
    store_id: Optional[uuid.UUID] = None
    sync_mode: str = "incremental"
    schedule_minutes: Optional[int] = None
    config: Dict[str, Any] = Field(default_factory=dict)


class DataSourcePatch(BaseModel):
    name: Optional[str] = None
    sync_mode: Optional[str] = None
    enabled: Optional[bool] = None
    schedule_minutes: Optional[int] = None
    clear_schedule: bool = False


class TriggerSync(BaseModel):
    mode: Optional[str] = None
    run_now: bool = False


def _actor(auth) -> str:
    return str(auth.user.id) if auth else "soft-tenancy-local"


def _session_out(s: DiscoverySession) -> Dict[str, Any]:
    return {
        "id": s.id,
        "source_kind": s.source_kind,
        "seed_url": s.seed_url,
        "seed_host": s.seed_host,
        "allowed_hosts": s.allowed_hosts,
        "status": s.status,
        "stats": s.stats or {},
        "error_code": s.error_code,
        "error_message": s.error_message,
        "durable_job_id": s.durable_job_id,
        "import_ids": s.import_ids or [],
        "created_at": s.created_at,
        "completed_at": s.completed_at,
        "confirmed_at": s.confirmed_at,
    }


def _url_out(u: DiscoveredUrl) -> Dict[str, Any]:
    return {
        "id": u.id,
        "url": u.url,
        "normalized_url": u.normalized_url,
        "classification": u.classification,
        "reason": u.reason,
        "source": u.source,
        "lastmod": u.lastmod,
        "selected": u.selected,
        "import_id": u.import_id,
        "missing_since": u.missing_since,
    }


def _ds_out(d: DataSource) -> Dict[str, Any]:
    return {
        "id": d.id,
        "source_type": d.source_type,
        "name": d.name,
        "seed_url": d.seed_url,
        "store_id": d.store_id,
        "sync_mode": d.sync_mode,
        "schedule_minutes": d.schedule_minutes,
        "enabled": d.enabled,
        "next_run_at": d.next_run_at,
        "last_run_at": d.last_run_at,
        "last_success_at": d.last_success_at,
        "last_full_sync_at": d.last_full_sync_at,
        "last_status": d.last_status,
        "config": d.config or {},
        "created_at": d.created_at,
    }


def _run_out(r: SyncRun) -> Dict[str, Any]:
    return {
        "id": r.id,
        "data_source_id": r.data_source_id,
        "mode": r.mode,
        "trigger": r.trigger,
        "status": r.status,
        "pages_fetched": r.pages_fetched,
        "items_seen": r.items_seen,
        "items_created": r.items_created,
        "items_updated": r.items_updated,
        "items_unchanged": r.items_unchanged,
        "items_failed": r.items_failed,
        "items_skipped_fingerprint": r.items_skipped_fingerprint,
        "missing_flagged": r.missing_flagged,
        "deletions_applied": r.deletions_applied,
        "pagination_complete": r.pagination_complete,
        "cursor_start": r.cursor_start,
        "cursor_end": r.cursor_end,
        "error_code": r.error_code,
        "error_message": r.error_message,
        "details": r.details or {},
        "durable_job_id": r.durable_job_id,
        "started_at": r.started_at,
        "completed_at": r.completed_at,
        "created_at": r.created_at,
    }


# ----------------------------------------------------------------------------- discovery

@discovery_router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_discovery(
    body: DiscoveryCreate,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """Validate the seed (SSRF + domain allowlist) and queue discovery. Nothing is imported until confirm."""
    options: Dict[str, Any] = {"exclude_patterns": body.exclude_patterns}
    if body.max_urls:
        options["max_urls"] = body.max_urls
    if body.max_pages:
        options["max_pages"] = body.max_pages
    session = await discovery_svc.create_discovery(
        db,
        org_id=org_id,
        seed_url=body.seed_url,
        source_kind=body.source_kind,
        store_id=body.store_id,
        options=options,
        created_by=_actor(auth),
        idempotency_key=idempotency_key,
    )
    if body.run_now:
        session = await discovery_svc.run_discovery(db, org_id=org_id, discovery_id=session.id)
    return _session_out(session)


@discovery_router.get("")
async def list_discoveries(
    limit: int = Query(20, ge=1, le=100),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    from sqlalchemy import select

    res = await db.execute(
        select(DiscoverySession).where(DiscoverySession.org_id == org_id).order_by(DiscoverySession.created_at.desc()).limit(limit)
    )
    return [_session_out(s) for s in res.scalars().all()]


@discovery_router.get("/{discovery_id}")
async def get_discovery(
    discovery_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return _session_out(await discovery_svc.get_discovery(db, org_id=org_id, discovery_id=discovery_id))


@discovery_router.post("/{discovery_id}/run")
async def run_discovery_now(
    discovery_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """Run (or re-run after failure) discovery inline. Safe against concurrent workers (atomic claim)."""
    return _session_out(await discovery_svc.run_discovery(db, org_id=org_id, discovery_id=discovery_id))


@discovery_router.get("/{discovery_id}/urls")
async def preview_urls(
    discovery_id: uuid.UUID,
    classification: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    rows, total = await discovery_svc.list_discovery_urls(
        db, org_id=org_id, discovery_id=discovery_id, classification=classification, limit=limit, offset=offset
    )
    return {"items": [_url_out(r) for r in rows], "total": total, "limit": limit, "offset": offset}


@discovery_router.patch("/{discovery_id}/selection")
async def patch_selection(
    discovery_id: uuid.UUID,
    body: SelectionUpdate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    return await discovery_svc.update_selection(
        db,
        org_id=org_id,
        discovery_id=discovery_id,
        select_ids=body.select_ids,
        deselect_ids=body.deselect_ids,
        select_classification=body.select_classification,
    )


@discovery_router.post("/{discovery_id}/confirm", status_code=status.HTTP_202_ACCEPTED)
async def confirm(
    discovery_id: uuid.UUID,
    body: ConfirmRequest,
    background_tasks: BackgroundTasks,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """Confirm the previewed selection: creates bounded URL-import batches via the hardened URL ingestion path."""
    from app.modules.catalog.router import run_background_url_batch
    from app.modules.catalog.service import process_url_import_batch

    result = await discovery_svc.confirm_discovery(
        db, org_id=org_id, discovery_id=discovery_id, run_audit=body.run_audit, created_by=_actor(auth)
    )
    for imp in result["import_ids"]:
        if body.process_now:
            await process_url_import_batch(db=db, org_id=org_id, import_id=uuid.UUID(imp))
        else:
            background_tasks.add_task(run_background_url_batch, org_id=org_id, import_id=uuid.UUID(imp))
    return result


# ----------------------------------------------------------------------------- data sources / sync

@sync_router.post("/data-sources", status_code=status.HTTP_201_CREATED)
async def create_data_source(
    body: DataSourceCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    if body.source_type == "shopify" and auth is not None and not role_has_permission(auth.role, Permission.STORE_CONNECT):
        # Shopify credentials/scopes are store-level: require the store-connect permission as well.
        raise HTTPException(status_code=403, detail="Missing: store.connect")
    ds = await sync_svc.create_data_source(
        db,
        org_id=org_id,
        source_type=body.source_type,
        name=body.name,
        seed_url=body.seed_url,
        store_id=body.store_id,
        sync_mode=body.sync_mode,
        schedule_minutes=body.schedule_minutes,
        config=body.config,
        created_by=_actor(auth),
    )
    return _ds_out(ds)


@sync_router.get("/data-sources")
async def list_data_sources(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return [_ds_out(d) for d in await sync_svc.list_data_sources(db, org_id=org_id)]


@sync_router.get("/data-sources/{data_source_id}")
async def get_data_source(
    data_source_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return _ds_out(await sync_svc.get_data_source(db, org_id=org_id, data_source_id=data_source_id))


@sync_router.patch("/data-sources/{data_source_id}")
async def patch_data_source(
    data_source_id: uuid.UUID,
    body: DataSourcePatch,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    patch = body.model_dump(exclude_unset=True)
    clear = patch.pop("clear_schedule", False)
    if clear:
        patch["schedule_minutes"] = None
    return _ds_out(await sync_svc.update_data_source(db, org_id=org_id, data_source_id=data_source_id, patch=patch))


@sync_router.post("/data-sources/{data_source_id}/sync", status_code=status.HTTP_202_ACCEPTED)
async def trigger_data_source_sync(
    data_source_id: uuid.UUID,
    body: TriggerSync,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    run = await sync_svc.trigger_sync(
        db,
        org_id=org_id,
        data_source_id=data_source_id,
        mode=body.mode,
        trigger="manual",
        created_by=_actor(auth),
        idempotency_key=idempotency_key,
    )
    if body.run_now:
        run = await sync_svc.execute_sync_run(db, org_id=org_id, run_id=run.id)
    return _run_out(run)


@sync_router.get("/runs")
async def list_runs(
    data_source_id: Optional[uuid.UUID] = None,
    limit: int = Query(50, ge=1, le=200),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return [_run_out(r) for r in await sync_svc.list_sync_runs(db, org_id=org_id, data_source_id=data_source_id, limit=limit)]


@sync_router.get("/runs/{run_id}")
async def get_run(
    run_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return _run_out(await sync_svc.get_sync_run(db, org_id=org_id, run_id=run_id))


@sync_router.post("/runs/{run_id}/execute")
async def execute_run_now(
    run_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """Run a queued sync inline (dev/demo). Atomic claim prevents double execution with a worker."""
    return _run_out(await sync_svc.execute_sync_run(db, org_id=org_id, run_id=run_id))


@sync_router.post("/schedules/tick")
async def tick_schedules(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """Queue due scheduled syncs for this organization (workers do this automatically every minute)."""
    runs = await sync_svc.run_due_schedules(db, org_id=org_id)
    return {"queued": [_run_out(r) for r in runs]}


@sync_router.post("/webhooks/shopify", include_in_schema=True)
async def shopify_webhook(
    request: Request,
    x_shopify_hmac_sha256: Optional[str] = Header(None, alias="X-Shopify-Hmac-Sha256"),
    x_shopify_shop_domain: Optional[str] = Header(None, alias="X-Shopify-Shop-Domain"),
    x_shopify_topic: Optional[str] = Header(None, alias="X-Shopify-Topic"),
    x_shopify_webhook_id: Optional[str] = Header(None, alias="X-Shopify-Webhook-Id"),
    db: AsyncSession = Depends(get_async_db),
):
    """Shopify product webhooks. Authenticated by HMAC of the raw body (no bearer token); only enqueues sync."""
    secret = settings.SHOPIFY_WEBHOOK_SECRET or settings.SHOPIFY_CLIENT_SECRET
    if not secret:
        raise HTTPException(status_code=503, detail="Webhook secret is not configured")
    raw = await request.body()
    if len(raw) > 1_000_000:
        raise HTTPException(status_code=413, detail="Webhook payload too large")
    if not sync_svc.verify_shopify_webhook_hmac(raw, x_shopify_hmac_sha256, secret):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    if not x_shopify_shop_domain or not x_shopify_topic:
        raise HTTPException(status_code=400, detail="Missing shop domain or topic headers")
    if not x_shopify_topic.startswith("products/"):
        return {"accepted": False, "reason": "unsupported_topic"}
    return await sync_svc.handle_shopify_webhook(
        db, shop_domain=x_shopify_shop_domain, topic=x_shopify_topic, webhook_id=x_shopify_webhook_id
    )
