"""Data sources, sync runs, schedules and webhook-triggered sync (SW-020).

Safety invariants (test-covered):
* ``deletions_applied`` is ALWAYS 0: a crawl/sync failure, partial result or vanished URL never deletes,
  archives or mutates an existing product. Vanished sitemap URLs are only *flagged* (``missing_since``),
  and only when the discovery pass was complete (no errors, not truncated).
* Shopify pagination is checkpointed per page (store cursor) and only cleared when ``hasNextPage=false``.
* Fingerprint skip: unchanged sitemap entries (same URL + lastmod) are not re-fetched in incremental mode.
* Overlapping runs for one data source are refused (manual: 409, scheduled: skipped).
"""
from __future__ import annotations

import hashlib
import hmac
import base64
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.acquisition import discovery as discovery_svc
from app.modules.acquisition.domain import url_in_allowlist
from app.modules.acquisition.models import (
    DATA_SOURCE_TYPES,
    DataSource,
    DiscoveredUrl,
    DiscoverySession,
    SyncRun,
)
from app.modules.catalog.models import Store
from app.modules.identity.tenancy import is_unset_store_id, require_optional_store_for_org
from app.modules.jobs import service as job_service

logger = logging.getLogger("acquisition.sync")

MIN_SCHEDULE_MINUTES = 15
MAX_SCHEDULE_MINUTES = 60 * 24 * 30
SHOPIFY_PAGE_SIZE = 50
SHOPIFY_MAX_PAGES = 20
STALE_RUN_MINUTES = 30

_JOB_TYPE_BY_SOURCE = {
    "shopify": "SHOPIFY_SYNC",
    "website": "SITEMAP_INGESTION",
    "sitemap": "SITEMAP_INGESTION",
    "collection": "COLLECTION_INGESTION",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Data sources
# ---------------------------------------------------------------------------

async def create_data_source(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_type: str,
    name: str,
    seed_url: Optional[str] = None,
    store_id: Optional[uuid.UUID] = None,
    sync_mode: str = "incremental",
    schedule_minutes: Optional[int] = None,
    config: Optional[Dict[str, Any]] = None,
    created_by: Optional[str] = None,
) -> DataSource:
    if source_type not in DATA_SOURCE_TYPES:
        raise HTTPException(status_code=400, detail=f"source_type must be one of {list(DATA_SOURCE_TYPES)}")
    if sync_mode not in ("full", "incremental"):
        raise HTTPException(status_code=400, detail="sync_mode must be 'full' or 'incremental'")
    _validate_schedule(schedule_minutes)
    await require_optional_store_for_org(db, org_id, store_id)
    if is_unset_store_id(store_id):
        store_id = None
    if source_type == "shopify":
        if not store_id:
            raise HTTPException(status_code=400, detail="shopify data sources require store_id")
        st = (await db.execute(select(Store).where(Store.id == store_id, Store.org_id == org_id))).scalar_one_or_none()
        if not st or st.platform != "shopify":
            raise HTTPException(status_code=400, detail="store_id must reference a Shopify store in this organization")
    else:
        if not seed_url:
            raise HTTPException(status_code=400, detail=f"{source_type} data sources require seed_url")
        from app.modules.acquisition.domain import DomainPolicyError, build_allowlist
        from app.modules.catalog.url_ingestion.ssrf import SSRFSecurityError, SSRFValidator

        try:
            build_allowlist(seed_url)
            SSRFValidator.validate_url(seed_url)
        except DomainPolicyError as exc:
            raise HTTPException(status_code=400, detail={"error_code": exc.code, "message": exc.message}) from exc
        except SSRFSecurityError as exc:
            raise HTTPException(status_code=400, detail={"error_code": exc.code, "message": exc.message}) from exc

    ds = DataSource(
        id=uuid.uuid4(),
        org_id=org_id,
        store_id=store_id,
        source_type=source_type,
        name=name[:255],
        seed_url=seed_url,
        config=dict(config or {}),
        sync_mode=sync_mode,
        schedule_minutes=schedule_minutes,
        enabled=True,
        created_by=created_by,
        next_run_at=(_utcnow() + timedelta(minutes=schedule_minutes)) if schedule_minutes else None,
    )
    db.add(ds)
    await db.commit()
    await db.refresh(ds)
    return ds


def _validate_schedule(minutes: Optional[int]) -> None:
    if minutes is None:
        return
    if minutes < MIN_SCHEDULE_MINUTES or minutes > MAX_SCHEDULE_MINUTES:
        raise HTTPException(
            status_code=400,
            detail=f"schedule_minutes must be between {MIN_SCHEDULE_MINUTES} and {MAX_SCHEDULE_MINUTES}",
        )


async def get_data_source(db: AsyncSession, *, org_id: uuid.UUID, data_source_id: uuid.UUID) -> DataSource:
    res = await db.execute(select(DataSource).where(DataSource.id == data_source_id, DataSource.org_id == org_id))
    ds = res.scalar_one_or_none()
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    return ds


async def update_data_source(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    data_source_id: uuid.UUID,
    patch: Dict[str, Any],
) -> DataSource:
    ds = await get_data_source(db, org_id=org_id, data_source_id=data_source_id)
    if "sync_mode" in patch and patch["sync_mode"] is not None:
        if patch["sync_mode"] not in ("full", "incremental"):
            raise HTTPException(status_code=400, detail="sync_mode must be 'full' or 'incremental'")
        ds.sync_mode = patch["sync_mode"]
    if "name" in patch and patch["name"]:
        ds.name = str(patch["name"])[:255]
    if "enabled" in patch and patch["enabled"] is not None:
        ds.enabled = bool(patch["enabled"])
    if "schedule_minutes" in patch:
        minutes = patch["schedule_minutes"]
        _validate_schedule(minutes)
        ds.schedule_minutes = minutes
        ds.next_run_at = (_utcnow() + timedelta(minutes=minutes)) if minutes else None
    await db.commit()
    await db.refresh(ds)
    return ds


async def list_data_sources(db: AsyncSession, *, org_id: uuid.UUID) -> List[DataSource]:
    res = await db.execute(select(DataSource).where(DataSource.org_id == org_id).order_by(DataSource.created_at.desc()))
    return list(res.scalars().all())


# ---------------------------------------------------------------------------
# Triggering
# ---------------------------------------------------------------------------

async def _active_run(db: AsyncSession, ds: DataSource) -> Optional[SyncRun]:
    cutoff = _utcnow() - timedelta(minutes=STALE_RUN_MINUTES)
    res = await db.execute(
        select(SyncRun)
        .where(
            SyncRun.data_source_id == ds.id,
            SyncRun.org_id == ds.org_id,
            or_(
                SyncRun.status == "QUEUED",
                and_(SyncRun.status == "RUNNING", SyncRun.started_at >= cutoff),
            ),
        )
        .order_by(SyncRun.created_at.desc())
    )
    for run in res.scalars().all():
        if run.status == "QUEUED" and _aware(run.created_at) and _aware(run.created_at) < cutoff:
            continue  # abandoned queue entry
        return run
    return None


async def trigger_sync(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    data_source_id: uuid.UUID,
    mode: Optional[str] = None,
    trigger: str = "manual",
    created_by: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    enqueue: bool = True,
    details: Optional[Dict[str, Any]] = None,
) -> SyncRun:
    ds = await get_data_source(db, org_id=org_id, data_source_id=data_source_id)
    mode = mode or ds.sync_mode or "incremental"
    if mode not in ("full", "incremental"):
        raise HTTPException(status_code=400, detail="mode must be 'full' or 'incremental'")
    if not ds.enabled and trigger != "manual":
        raise HTTPException(status_code=409, detail="Data source is disabled")

    active = await _active_run(db, ds)
    if active is not None:
        if trigger == "manual":
            raise HTTPException(status_code=409, detail=f"A sync run is already {active.status} for this data source")
        return active

    run = SyncRun(
        id=uuid.uuid4(),
        org_id=org_id,
        data_source_id=ds.id,
        store_id=ds.store_id,
        mode="full" if mode == "full" else "incremental",
        trigger=trigger,
        status="QUEUED",
        created_by=created_by,
        details=dict(details or {}),
    )
    if trigger == "scheduled":
        run.mode = "incremental" if ds.sync_mode != "full" else "full"
    db.add(run)
    await db.commit()
    await db.refresh(run)

    if enqueue:
        job = await job_service.create_job(
            db,
            org_id=org_id,
            job_type=_JOB_TYPE_BY_SOURCE[ds.source_type],
            payload={"sync_run_id": str(run.id), "data_source_id": str(ds.id), "mode": run.mode, "trigger": trigger},
            store_id=ds.store_id,
            progress_total=1,
            created_by=created_by,
            idempotency_key=idempotency_key,
            enqueue=True,
        )
        run.durable_job_id = job.id
        await db.commit()
        await db.refresh(run)
    return run


async def get_sync_run(db: AsyncSession, *, org_id: uuid.UUID, run_id: uuid.UUID) -> SyncRun:
    res = await db.execute(select(SyncRun).where(SyncRun.id == run_id, SyncRun.org_id == org_id))
    run = res.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Sync run not found")
    return run


async def list_sync_runs(
    db: AsyncSession, *, org_id: uuid.UUID, data_source_id: Optional[uuid.UUID] = None, limit: int = 50
) -> List[SyncRun]:
    stmt = select(SyncRun).where(SyncRun.org_id == org_id)
    if data_source_id:
        stmt = stmt.where(SyncRun.data_source_id == data_source_id)
    res = await db.execute(stmt.order_by(SyncRun.created_at.desc()).limit(limit))
    return list(res.scalars().all())


async def run_due_schedules(db: AsyncSession, *, now: Optional[datetime] = None, org_id: Optional[uuid.UUID] = None) -> List[SyncRun]:
    """Trigger due scheduled sources. Idempotent per (source, scheduled slot) via the durable-job key."""
    now = now or _utcnow()
    stmt = select(DataSource).where(
        DataSource.enabled.is_(True), DataSource.schedule_minutes.is_not(None), DataSource.next_run_at.is_not(None)
    )
    if org_id:
        stmt = stmt.where(DataSource.org_id == org_id)
    res = await db.execute(stmt)
    runs: List[SyncRun] = []
    for ds in res.scalars().all():
        due = _aware(ds.next_run_at)
        if due is None or due > now:
            continue
        slot = due.strftime("%Y%m%dT%H%M%S")
        # claim the slot atomically: advance next_run_at only if it still equals the due value
        claimed = await db.execute(
            update(DataSource)
            .where(DataSource.id == ds.id, DataSource.next_run_at == ds.next_run_at)
            .values(next_run_at=now + timedelta(minutes=int(ds.schedule_minutes or MIN_SCHEDULE_MINUTES)))
        )
        await db.commit()
        if claimed.rowcount == 0:
            continue
        try:
            run = await trigger_sync(
                db,
                org_id=ds.org_id,
                data_source_id=ds.id,
                trigger="scheduled",
                created_by="scheduler",
                idempotency_key=f"sched:{ds.id}:{slot}",
            )
            runs.append(run)
        except HTTPException as exc:
            logger.warning("Scheduled sync for %s skipped: %s", ds.id, exc.detail)
    return runs


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

async def _claim_run(db: AsyncSession, run_id: uuid.UUID, org_id: uuid.UUID) -> Optional[SyncRun]:
    cutoff = _utcnow() - timedelta(minutes=STALE_RUN_MINUTES)
    res = await db.execute(
        update(SyncRun)
        .where(
            SyncRun.id == run_id,
            SyncRun.org_id == org_id,
            or_(SyncRun.status == "QUEUED", and_(SyncRun.status == "RUNNING", SyncRun.started_at < cutoff)),
        )
        .values(status="RUNNING", started_at=_utcnow(), error_code=None, error_message=None)
    )
    await db.commit()
    if res.rowcount == 0:
        return None
    return await get_sync_run(db, org_id=org_id, run_id=run_id)


async def execute_sync_run(db: AsyncSession, *, org_id: uuid.UUID, run_id: uuid.UUID) -> SyncRun:
    claimed = await _claim_run(db, run_id, org_id)
    if claimed is None:
        return await get_sync_run(db, org_id=org_id, run_id=run_id)
    run = claimed
    ds = await get_data_source(db, org_id=org_id, data_source_id=run.data_source_id)
    try:
        if ds.source_type == "shopify":
            await _execute_shopify(db, ds, run)
        else:
            await _execute_website(db, ds, run)
    except Exception as exc:  # never leave a run RUNNING; never touch catalog data on failure
        logger.exception("Sync run %s failed", run_id)
        await db.rollback()
        run = await get_sync_run(db, org_id=org_id, run_id=run_id)
        run.status = "PARTIAL" if (run.pages_fetched or run.items_seen) else "FAILED"
        run.error_code = str(getattr(exc, "code", "SYNC_FAILED"))[:100]
        run.error_message = str(exc)[:1900]
        run.deletions_applied = 0
        run.completed_at = _utcnow()
        ds = await get_data_source(db, org_id=org_id, data_source_id=run.data_source_id)
        ds.last_run_at = run.completed_at
        ds.last_status = run.status
        await db.commit()
        await db.refresh(run)
    return run


async def _finish(db: AsyncSession, ds: DataSource, run: SyncRun, status_value: str) -> None:
    run.status = status_value
    run.deletions_applied = 0
    run.completed_at = _utcnow()
    ds.last_run_at = run.completed_at
    ds.last_status = status_value
    if status_value == "COMPLETED":
        ds.last_success_at = run.completed_at
        if run.mode == "full" and run.pagination_complete:
            ds.last_full_sync_at = run.completed_at
    await db.commit()
    await db.refresh(run)


async def _execute_shopify(db: AsyncSession, ds: DataSource, run: SyncRun) -> None:
    from app.modules.delivery.shopify.sync import ShopifySyncEngine

    store = (await db.execute(select(Store).where(Store.id == ds.store_id, Store.org_id == ds.org_id))).scalar_one_or_none()
    if not store:
        run.error_code = "STORE_NOT_FOUND"
        run.error_message = "Shopify store no longer exists for this data source"
        await _finish(db, ds, run, "FAILED")
        return

    page_size = int((ds.config or {}).get("page_size") or SHOPIFY_PAGE_SIZE)
    max_pages = int((ds.config or {}).get("max_pages") or SHOPIFY_MAX_PAGES)
    updated_since: Optional[str] = None
    cursor: Optional[str] = None
    resumed = False
    if run.mode == "incremental" and ds.last_success_at:
        updated_since = _aware(ds.last_success_at).strftime("%Y-%m-%dT%H:%M:%SZ")
    if run.mode == "full" and store.sync_cursor:
        # an earlier full run was interrupted: resume from its checkpoint instead of restarting
        cursor = store.sync_cursor
        resumed = True
    run.cursor_start = cursor
    run.details = {**(run.details or {}), "updated_since": updated_since, "resumed_from_checkpoint": resumed}

    complete = False
    while run.pages_fetched < max_pages:
        resp = await ShopifySyncEngine.sync_store_catalog(
            db,
            store,
            max_products=page_size,
            after_cursor=cursor,
            updated_since=updated_since,
            manage_cursor=False,
        )
        run.pages_fetched += 1
        run.items_seen += resp.products_synced + (resp.skipped_quota or 0)
        run.items_created += resp.new_products or 0
        run.items_updated += resp.updated_products or 0
        run.items_unchanged += resp.unchanged_count or 0
        run.items_skipped_fingerprint += resp.unchanged_count or 0
        run.cursor_end = resp.end_cursor
        if resp.has_next_page and resp.end_cursor:
            cursor = resp.end_cursor
            store.sync_cursor = cursor  # checkpoint: a crash/failure resumes here
            await db.commit()
            continue
        complete = True
        break

    if complete:
        store.sync_cursor = None
        run.pagination_complete = True
        await db.commit()
        await _finish(db, ds, run, "COMPLETED")
    else:
        run.pagination_complete = False
        run.error_code = "PAGE_LIMIT_REACHED"
        run.error_message = f"Stopped after {max_pages} pages; checkpoint saved, run again to continue."
        await db.commit()
        await _finish(db, ds, run, "PARTIAL")


async def _execute_website(db: AsyncSession, ds: DataSource, run: SyncRun) -> None:
    from app.modules.catalog.models import CatalogImport, ProductVersion, URLImportItem
    from app.modules.catalog.service import process_url_import_batch

    kind = ds.source_type if ds.source_type in ("sitemap", "collection") else "website"
    session = await discovery_svc.create_discovery(
        db,
        org_id=ds.org_id,
        seed_url=ds.seed_url or "",
        source_kind=kind,
        store_id=ds.store_id,
        options=dict(ds.config or {}),
        created_by=run.created_by,
        data_source_id=ds.id,
        enqueue=False,
    )
    session = await discovery_svc.run_discovery(db, org_id=ds.org_id, discovery_id=session.id)
    await db.refresh(run)  # discovery may have rolled back/expired instances on its failure path
    await db.refresh(ds)
    run.details = {**(run.details or {}), "discovery_id": str(session.id)}

    if session.status != "PREVIEW_READY":
        # CRAWL FAILURE: never delete / flag / mutate existing catalog data.
        run.error_code = session.error_code or "DISCOVERY_FAILED"
        run.error_message = session.error_message
        run.details = {**run.details, "crawl_failed": True, "discovery_stats": session.stats}
        await db.commit()
        await _finish(db, ds, run, "FAILED")
        return

    stats = session.stats or {}
    discovery_complete = not stats.get("errors") and not stats.get("truncated")
    new_rows = list(
        (
            await db.execute(
                select(DiscoveredUrl).where(DiscoveredUrl.discovery_id == session.id, DiscoveredUrl.org_id == ds.org_id)
            )
        )
        .scalars()
        .all()
    )
    prev = {}
    prev_res = await db.execute(
        select(DiscoveredUrl)
        .where(
            DiscoveredUrl.org_id == ds.org_id,
            DiscoveredUrl.data_source_id == ds.id,
            DiscoveredUrl.discovery_id != session.id,
        )
        .order_by(DiscoveredUrl.created_at.asc())
    )
    for r in prev_res.scalars().all():
        prev[r.normalized_url] = r  # newest wins (ordered asc)

    to_import: List[DiscoveredUrl] = []
    current_norm = set()
    for r in new_rows:
        if r.classification != "product":
            continue
        current_norm.add(r.normalized_url)
        run.items_seen += 1
        p = prev.get(r.normalized_url)
        if (
            run.mode == "incremental"
            and p is not None
            and p.import_id is not None
            and r.lastmod is not None
            and p.fingerprint == r.fingerprint
        ):
            r.import_id = p.import_id  # carry provenance forward; unchanged => no refetch
            r.selected = False
            run.items_skipped_fingerprint += 1
            continue
        r.selected = True
        to_import.append(r)

    # Flag (never delete) product URLs that disappeared, but only when the discovery was complete.
    if discovery_complete:
        now = _utcnow()
        for norm, p in prev.items():
            if p.classification == "product" and norm not in current_norm and p.missing_since is None:
                p.missing_since = now
                run.missing_flagged += 1
    else:
        run.details = {**run.details, "missing_detection_skipped": "discovery incomplete (errors or truncation)"}

    await db.commit()

    started = run.started_at or _utcnow()
    import_ids: List[str] = []
    if to_import:
        confirm = await discovery_svc.confirm_discovery(db, org_id=ds.org_id, discovery_id=session.id, created_by=run.created_by)
        import_ids = confirm["import_ids"]
        for imp_id in import_ids:
            await process_url_import_batch(db=db, org_id=ds.org_id, import_id=uuid.UUID(imp_id), claim_owner=f"sync-{run.id.hex[:8]}")
        items = (
            await db.execute(
                select(URLImportItem).where(
                    URLImportItem.org_id == ds.org_id,
                    URLImportItem.import_id.in_([uuid.UUID(i) for i in import_ids]),
                )
            )
        ).scalars().all()
        for it in items:
            if it.item_status in ("FAILED",):
                run.items_failed += 1
                continue
            ver = await db.get(ProductVersion, it.product_version_id) if it.product_version_id else None
            if ver is None:
                run.items_failed += 1
            elif _aware(ver.created_at) and _aware(ver.created_at) < _aware(started):
                run.items_unchanged += 1
            elif ver.version_seq == 1:
                run.items_created += 1
            else:
                run.items_updated += 1
    run.details = {**run.details, "import_ids": import_ids, "discovery_stats": stats}
    run.pagination_complete = discovery_complete
    await db.commit()
    await _finish(db, ds, run, "COMPLETED" if run.items_failed == 0 else "PARTIAL")


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------

def verify_shopify_webhook_hmac(raw_body: bytes, header_hmac: Optional[str], secret: Optional[str]) -> bool:
    """Shopify signs the raw body with HMAC-SHA256 (base64) in ``X-Shopify-Hmac-Sha256``."""
    if not secret or not header_hmac:
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected, header_hmac.strip())


async def handle_shopify_webhook(
    db: AsyncSession,
    *,
    shop_domain: str,
    topic: str,
    webhook_id: Optional[str],
) -> Dict[str, Any]:
    """Resolve the shop to its connected stores and enqueue (never apply inline) an incremental sync."""
    shop = (shop_domain or "").strip().lower()
    stores = list(
        (await db.execute(select(Store).where(Store.platform == "shopify", Store.external_store_id == shop))).scalars().all()
    )
    if not stores:
        return {"accepted": False, "reason": "unknown_shop"}
    queued: List[str] = []
    for store in stores:
        ds = (
            await db.execute(
                select(DataSource).where(
                    DataSource.org_id == store.org_id, DataSource.store_id == store.id, DataSource.source_type == "shopify"
                )
            )
        ).scalars().first()
        if ds is None:
            ds = DataSource(
                id=uuid.uuid4(),
                org_id=store.org_id,
                store_id=store.id,
                source_type="shopify",
                name=f"Shopify {shop}",
                sync_mode="incremental",
                config={"auto_created_by": "webhook"},
                created_by="webhook",
            )
            db.add(ds)
            await db.commit()
        if topic.endswith("/delete"):
            run = SyncRun(
                id=uuid.uuid4(),
                org_id=store.org_id,
                data_source_id=ds.id,
                store_id=store.id,
                mode="incremental",
                trigger="webhook",
                status="SKIPPED",
                details={"topic": topic, "note": "Remote delete notification recorded; no local product was deleted."},
                completed_at=_utcnow(),
            )
            db.add(run)
            await db.commit()
            queued.append(str(run.id))
            continue
        try:
            run = await trigger_sync(
                db,
                org_id=store.org_id,
                data_source_id=ds.id,
                mode="incremental",
                trigger="webhook",
                created_by="shopify-webhook",
                idempotency_key=f"webhook:{webhook_id}" if webhook_id else None,
                details={"topic": topic},
            )
            queued.append(str(run.id))
        except HTTPException as exc:
            logger.info("Webhook sync not queued for store %s: %s", store.id, exc.detail)
    return {"accepted": True, "runs": queued}
