"""Monitoring events + in-app notifications (SW-027).

* ``emit`` dedupes by (org, dedupe_key) while the event is unresolved: repeats bump ``occurrence_count``
  and ``last_seen_at`` and never create a second notification.
* A RESOLVED event with the same key that recurs is re-opened as a NEW event (history is preserved).
* Notifications are in-app records only; no external delivery channel is claimed.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.monitoring.models import SEVERITIES, MonitoringEvent, Notification


def _now() -> datetime:
    return datetime.now(timezone.utc)


def serialize_event(e: MonitoringEvent) -> Dict[str, Any]:
    return {
        "id": e.id,
        "event_type": e.event_type,
        "severity": e.severity,
        "status": e.status,
        "title": e.title,
        "detail": e.detail,
        "store_id": e.store_id,
        "product_id": e.product_id,
        "dedupe_key": e.dedupe_key,
        "occurrence_count": e.occurrence_count,
        "payload": e.payload or {},
        "first_seen_at": e.first_seen_at,
        "last_seen_at": e.last_seen_at,
        "acknowledged_by": e.acknowledged_by,
        "acknowledged_at": e.acknowledged_at,
        "resolved_by": e.resolved_by,
        "resolved_at": e.resolved_at,
        "resolution_note": e.resolution_note,
    }


def serialize_notification(n: Notification) -> Dict[str, Any]:
    return {
        "id": n.id,
        "event_id": n.event_id,
        "channel": n.channel,
        "severity": n.severity,
        "title": n.title,
        "body": n.body,
        "read": n.read_at is not None,
        "read_at": n.read_at,
        "created_at": n.created_at,
    }


async def emit(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    event_type: str,
    title: str,
    dedupe_key: str,
    severity: str = "WARNING",
    detail: Optional[str] = None,
    store_id: Optional[uuid.UUID] = None,
    product_id: Optional[uuid.UUID] = None,
    payload: Optional[Dict[str, Any]] = None,
    commit: bool = True,
) -> Dict[str, Any]:
    if severity not in SEVERITIES:
        raise ValueError(f"severity must be one of {SEVERITIES}")
    existing = (
        await db.execute(
            select(MonitoringEvent)
            .where(
                MonitoringEvent.org_id == org_id,
                MonitoringEvent.dedupe_key == dedupe_key,
                MonitoringEvent.status.in_(("OPEN", "ACKNOWLEDGED")),
            )
            .order_by(MonitoringEvent.created_at.desc())
        )
    ).scalars().first()
    now = _now()
    if existing is not None:
        existing.occurrence_count = (existing.occurrence_count or 1) + 1
        existing.last_seen_at = now
        if payload:
            existing.payload = {**(existing.payload or {}), **payload}
        if detail:
            existing.detail = detail[:2000]
        out = serialize_event(existing)
        out["deduplicated"] = True
        if commit:
            await db.commit()
        return out
    ev = MonitoringEvent(
        id=uuid.uuid4(), org_id=org_id, store_id=store_id, product_id=product_id, event_type=event_type,
        severity=severity, status="OPEN", title=title[:255], detail=(detail or None) and detail[:2000],
        dedupe_key=dedupe_key[:255], occurrence_count=1, payload=payload or {}, first_seen_at=now, last_seen_at=now,
    )
    db.add(ev)
    await db.flush()
    db.add(
        Notification(
            id=uuid.uuid4(), org_id=org_id, event_id=ev.id, channel="in_app", severity=severity,
            title=title[:255], body=(detail or None) and detail[:2000],
        )
    )
    await db.flush()
    out = serialize_event(ev)
    out["deduplicated"] = False
    if commit:
        await db.commit()
    return out


async def _get_event(db: AsyncSession, org_id: uuid.UUID, event_id: uuid.UUID) -> MonitoringEvent:
    ev = (
        await db.execute(select(MonitoringEvent).where(MonitoringEvent.id == event_id, MonitoringEvent.org_id == org_id))
    ).scalar_one_or_none()
    if ev is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Monitoring event not found")
    return ev


async def acknowledge(db: AsyncSession, *, org_id: uuid.UUID, event_id: uuid.UUID, actor: str) -> Dict[str, Any]:
    ev = await _get_event(db, org_id, event_id)
    if ev.status == "RESOLVED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Event is already resolved")
    if ev.status == "OPEN":
        ev.status = "ACKNOWLEDGED"
        ev.acknowledged_by, ev.acknowledged_at = actor, _now()
        await db.execute(
            update(Notification)
            .where(Notification.event_id == ev.id, Notification.org_id == org_id, Notification.read_at.is_(None))
            .values(read_at=_now())
        )
        await db.commit()
    return serialize_event(ev)


async def resolve(
    db: AsyncSession, *, org_id: uuid.UUID, event_id: uuid.UUID, actor: str, note: str
) -> Dict[str, Any]:
    note = (note or "").strip()
    if len(note) < 3:
        raise HTTPException(status_code=422, detail="A resolution note (>= 3 characters) is required")
    ev = await _get_event(db, org_id, event_id)
    if ev.status == "RESOLVED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Event is already resolved")
    ev.status = "RESOLVED"
    ev.resolved_by, ev.resolved_at, ev.resolution_note = actor, _now(), note[:500]
    await db.execute(
        update(Notification)
        .where(Notification.event_id == ev.id, Notification.org_id == org_id, Notification.read_at.is_(None))
        .values(read_at=_now())
    )
    await db.commit()
    return serialize_event(ev)


async def auto_resolve(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    event_types: Optional[List[str]] = None,
    key_like: Optional[str] = None,
    keep_keys: Optional[set] = None,
    note: str = "Condition no longer detected",
    commit: bool = True,
) -> int:
    stmt = select(MonitoringEvent).where(
        MonitoringEvent.org_id == org_id, MonitoringEvent.status.in_(("OPEN", "ACKNOWLEDGED"))
    )
    if event_types:
        stmt = stmt.where(MonitoringEvent.event_type.in_(event_types))
    if key_like:
        stmt = stmt.where(MonitoringEvent.dedupe_key.like(key_like))
    rows = (await db.execute(stmt)).scalars().all()
    n = 0
    for ev in rows:
        if keep_keys is not None and ev.dedupe_key in keep_keys:
            continue
        ev.status, ev.resolved_by, ev.resolved_at, ev.resolution_note = "RESOLVED", "system", _now(), note[:500]
        n += 1
    if n and commit:
        await db.commit()
    return n


async def list_events(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    status_filter: Optional[str] = None,
    severity: Optional[str] = None,
    event_type: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> Dict[str, Any]:
    conds = [MonitoringEvent.org_id == org_id]
    if status_filter:
        conds.append(MonitoringEvent.status == status_filter.upper())
    if severity:
        conds.append(MonitoringEvent.severity == severity.upper())
    if event_type:
        conds.append(MonitoringEvent.event_type == event_type)
    total = (await db.execute(select(func.count()).select_from(MonitoringEvent).where(and_(*conds)))).scalar_one()
    rows = (
        await db.execute(
            select(MonitoringEvent).where(and_(*conds)).order_by(MonitoringEvent.last_seen_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()
    return {"items": [serialize_event(r) for r in rows], "total": total, "limit": limit, "offset": offset}


async def summary(db: AsyncSession, *, org_id: uuid.UUID) -> Dict[str, Any]:
    rows = (
        await db.execute(
            select(MonitoringEvent.status, MonitoringEvent.severity, func.count())
            .where(MonitoringEvent.org_id == org_id)
            .group_by(MonitoringEvent.status, MonitoringEvent.severity)
        )
    ).all()
    by_status: Dict[str, int] = {}
    open_by_sev: Dict[str, int] = {}
    for st, sev, n in rows:
        by_status[st] = by_status.get(st, 0) + n
        if st in ("OPEN", "ACKNOWLEDGED"):
            open_by_sev[sev] = open_by_sev.get(sev, 0) + n
    unread = (
        await db.execute(
            select(func.count()).select_from(Notification).where(Notification.org_id == org_id, Notification.read_at.is_(None))
        )
    ).scalar_one()
    return {"by_status": by_status, "unresolved_by_severity": open_by_sev, "unread_notifications": unread}


async def list_notifications(
    db: AsyncSession, *, org_id: uuid.UUID, unread_only: bool = False, limit: int = 50
) -> List[Dict[str, Any]]:
    stmt = select(Notification).where(Notification.org_id == org_id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = (await db.execute(stmt.order_by(Notification.created_at.desc()).limit(limit))).scalars().all()
    return [serialize_notification(n) for n in rows]


async def mark_notification_read(db: AsyncSession, *, org_id: uuid.UUID, notification_id: uuid.UUID) -> Dict[str, Any]:
    n = (
        await db.execute(select(Notification).where(Notification.id == notification_id, Notification.org_id == org_id))
    ).scalar_one_or_none()
    if n is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    if n.read_at is None:
        n.read_at = _now()
        await db.commit()
    return serialize_notification(n)


# ----------------------------------------------------------------------------- publish outcomes

PUBLISH_FAILURE_EVENTS = ("PUBLISH_FAILED", "STALE_CONFLICT", "PUBLISH_UNCERTAIN")


async def emit_publish_outcome(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    changeset_id: uuid.UUID,
    job_id: uuid.UUID,
    job_status: str,
    error_message: Optional[str],
    product_id: Optional[uuid.UUID],
    store_id: Optional[uuid.UUID],
    changeset_status: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Record a monitoring event for a non-successful publish (best effort, called by writeback)."""
    if job_status == "UNCERTAIN":
        etype, sev, title = "PUBLISH_UNCERTAIN", "CRITICAL", "Publish outcome uncertain - manual reconciliation required"
    elif job_status == "FAILED" and (changeset_status == "STALE_CONFLICT" or "CONCURRENCY_CONFLICT" in (error_message or "")):
        etype, sev, title = "STALE_CONFLICT", "WARNING", "Publish aborted: live product changed since review"
    elif job_status == "FAILED":
        etype, sev, title = "PUBLISH_FAILED", "WARNING", "Publish failed"
    else:
        return None
    return await emit(
        db, org_id=org_id, event_type=etype, severity=sev, title=title, detail=error_message,
        dedupe_key=f"publish:{etype}:{changeset_id}", store_id=store_id, product_id=product_id,
        payload={"changeset_id": str(changeset_id), "job_id": str(job_id), "job_status": job_status},
    )


# ----------------------------------------------------------------------------- scan

async def scan(db: AsyncSession, *, org_id: uuid.UUID, lookback_days: int = 7) -> Dict[str, Any]:
    """On-demand detection from persisted state. Idempotent thanks to dedupe keys; conditions that
    have cleared are auto-resolved (by 'system')."""
    from app.modules.acquisition.models import SyncRun
    from app.modules.catalog.models import Product
    from app.modules.knowledge.evidence import open_conflicts
    from app.modules.review.models import ApprovedChangeset

    since = _now() - timedelta(days=max(1, min(lookback_days, 90)))
    created = 0
    seen = 0

    async def _emit(**kw) -> None:
        nonlocal created, seen
        res = await emit(db, org_id=org_id, **kw)
        seen += 1
        created += 0 if res.get("deduplicated") else 1

    # 1. failed syncs
    failed_runs = (
        await db.execute(
            select(SyncRun).where(SyncRun.org_id == org_id, SyncRun.status == "FAILED", SyncRun.created_at >= since)
        )
    ).scalars().all()
    for r in failed_runs:
        await _emit(
            event_type="SYNC_FAILED", severity="WARNING", title="Catalog sync failed",
            detail=(r.error_message or r.error_code or "Sync failed")[:500],
            dedupe_key=f"sync_failed:{r.data_source_id}", store_id=r.store_id,
            payload={"sync_run_id": str(r.id), "data_source_id": str(r.data_source_id), "error_code": r.error_code},
        )

    # 2. publish states that need a human (re-detected + auto-cleared)
    keep_uncertain, keep_stale = set(), set()
    for cs in (
        await db.execute(
            select(ApprovedChangeset).where(
                ApprovedChangeset.org_id == org_id, ApprovedChangeset.status.in_(("PUBLISH_UNCERTAIN", "STALE_CONFLICT"))
            )
        )
    ).scalars().all():
        if cs.status == "PUBLISH_UNCERTAIN":
            etype, sev, title = "PUBLISH_UNCERTAIN", "CRITICAL", "Publish outcome uncertain - manual reconciliation required"
            keep_uncertain.add(f"publish:{etype}:{cs.id}")
        else:
            etype, sev, title = "STALE_CONFLICT", "WARNING", "Approved change is stale: live product changed since review"
            keep_stale.add(f"publish:{etype}:{cs.id}")
        await _emit(
            event_type=etype, severity=sev, title=title, dedupe_key=f"publish:{etype}:{cs.id}",
            product_id=cs.product_id, payload={"changeset_id": str(cs.id)},
        )
    auto = await auto_resolve(db, org_id=org_id, event_types=["PUBLISH_UNCERTAIN"], keep_keys=keep_uncertain, commit=False)
    auto += await auto_resolve(db, org_id=org_id, event_types=["STALE_CONFLICT"], keep_keys=keep_stale, commit=False)

    # 3. stale pending changesets (product version moved on after approval)
    keep_changeset = set()
    pend = (
        await db.execute(
            select(ApprovedChangeset, Product)
            .join(Product, Product.id == ApprovedChangeset.product_id)
            .where(ApprovedChangeset.org_id == org_id, ApprovedChangeset.status == "PENDING_EXPORT")
        )
    ).all()
    for cs, prod in pend:
        if prod.current_version_id and cs.source_version_id != prod.current_version_id:
            key = f"stale_changeset:{cs.id}"
            keep_changeset.add(key)
            await _emit(
                event_type="STALE_CHANGESET", severity="WARNING", title=f"Approved change for {prod.sku} is based on an older product version",
                detail="The product changed after this change was approved; publishing will be refused until it is re-reviewed.",
                dedupe_key=key, product_id=prod.id, store_id=prod.store_id, payload={"changeset_id": str(cs.id)},
            )
    auto += await auto_resolve(db, org_id=org_id, event_types=["STALE_CHANGESET"], keep_keys=keep_changeset, commit=False)

    # 4. unresolved evidence conflicts
    keep_conf = set()
    for g in await open_conflicts(db, org_id=org_id):
        key = f"evidence_conflict:{g['conflict_group']}"
        keep_conf.add(key)
        await _emit(
            event_type="EVIDENCE_CONFLICT", severity="WARNING",
            title=f"Conflicting evidence for '{g['attribute']}'", dedupe_key=key, product_id=g["product_id"],
            detail="Conflicting facts are excluded from AI grounding until resolved.",
            payload={"conflict_group": str(g["conflict_group"]), "attribute": g["attribute"]},
        )
    auto += await auto_resolve(db, org_id=org_id, event_types=["EVIDENCE_CONFLICT"], keep_keys=keep_conf, commit=False)
    await db.commit()
    return {"lookback_days": lookback_days, "conditions_detected": seen, "new_events": created, "auto_resolved": auto}
