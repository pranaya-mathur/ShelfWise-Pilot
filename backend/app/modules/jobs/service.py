"""Durable job service — create, claim, progress, cancel, retry (SW-030)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.idempotency import IdempotencyConflict, IdempotencyInProgress, begin as idem_begin, complete as idem_complete
from app.core.queue import QueueDispatchError, queue_service
from app.modules.jobs.models import JOB_STATUSES, JOB_TYPES, DurableJob, DurableJobItem

LEASE_SECONDS = 300
TERMINAL = frozenset({"COMPLETED", "PARTIAL_SUCCESS", "FAILED", "CANCELLED"})


class LeaseLostError(RuntimeError):
    pass


async def create_job(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    job_type: str,
    payload: Optional[Dict[str, Any]] = None,
    store_id: Optional[uuid.UUID] = None,
    progress_total: int = 0,
    max_attempts: int = 3,
    created_by: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    items: Optional[List[Dict[str, Any]]] = None,
    enqueue: bool = True,
) -> DurableJob:
    if job_type not in JOB_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported job_type '{job_type}'. Allowed: {', '.join(JOB_TYPES)}",
        )

    payload = dict(payload or {})
    fingerprint_payload = {
        "job_type": job_type,
        "store_id": str(store_id) if store_id else None,
        "payload": payload,
        "progress_total": progress_total,
    }

    idem_record = None
    if idempotency_key:
        try:
            outcome = await idem_begin(
                db,
                org_id=org_id,
                operation=f"durable_job:{job_type}",
                key=idempotency_key,
                request_fingerprint=_fingerprint(fingerprint_payload),
            )
        except IdempotencyConflict as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except IdempotencyInProgress as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        if outcome.replay:
            ref = outcome.response_ref or {}
            job_id = ref.get("job_id")
            if job_id:
                existing = await get_job(db, org_id=org_id, job_id=uuid.UUID(str(job_id)))
                if existing:
                    return existing
        idem_record = outcome.record

    job = DurableJob(
        id=uuid.uuid4(),
        org_id=org_id,
        store_id=store_id,
        job_type=job_type,
        status="QUEUED",
        payload=payload,
        progress_total=progress_total or (len(items) if items else 0),
        max_attempts=max_attempts,
        created_by=created_by,
        idempotency_key=idempotency_key,
    )
    db.add(job)
    await db.flush()

    if items:
        for idx, item in enumerate(items):
            db.add(
                DurableJobItem(
                    id=uuid.uuid4(),
                    job_id=job.id,
                    org_id=org_id,
                    item_index=idx,
                    item_key=str(item.get("key") or item.get("item_key") or idx),
                    status="QUEUED",
                    payload=item,
                )
            )
        job.progress_total = len(items)

    await db.commit()
    await db.refresh(job)

    if idem_record is not None:
        await idem_complete(
            db,
            idem_record,
            response_ref={"job_id": str(job.id), "status": job.status},
        )

    if enqueue:
        await _dispatch_job(db, job, idempotency_key=idempotency_key)

    return job


async def _dispatch_job(
    db: AsyncSession,
    job: DurableJob,
    *,
    idempotency_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Submit a persisted job to the configured queue. Persistence already succeeded."""
    envelope = {
        "org_id": str(job.org_id),
        "correlation_id": idempotency_key or job.idempotency_key or str(job.id),
        "retry_count": 0,
        "job_type": job.job_type,
        "durable_job_id": str(job.id),
    }
    try:
        raw_meta = queue_service.enqueue_import_job(envelope)
    except QueueDispatchError as exc:
        job.error_code = "DISPATCH_FAILED"
        job.error_message = str(exc)[:2000]
        checkpoint = dict(job.checkpoint or {})
        checkpoint["dispatch"] = {
            "status": "failed",
            "error": str(exc)[:500],
            "at": datetime.now(timezone.utc).isoformat(),
        }
        job.checkpoint = checkpoint
        # Remain QUEUED so redispatch can recover without re-creating the job.
        if job.status not in TERMINAL:
            job.status = "QUEUED"
        await db.commit()
        await db.refresh(job)
        return {"dispatched": False, "error": str(exc)}

    # Backward compatible with callers/mocks that still return a bare message id string.
    if isinstance(raw_meta, dict):
        meta = raw_meta
    else:
        meta = {"message_id": str(raw_meta), "transport": "legacy", "durable": True}

    checkpoint = dict(job.checkpoint or {})
    checkpoint["dispatch"] = {
        "status": "submitted",
        "transport": meta.get("transport"),
        "durable": bool(meta.get("durable", True)),
        "message_id": meta.get("message_id"),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    job.checkpoint = checkpoint
    if job.error_code == "DISPATCH_FAILED":
        job.error_code = None
        job.error_message = None
    if job.status == "CREATED":
        job.status = "QUEUED"
    await db.commit()
    await db.refresh(job)
    return {"dispatched": True, **meta}


async def redispatch_job(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    job_id: uuid.UUID,
) -> DurableJob:
    """Recover a persisted QUEUED job whose prior queue submission failed."""
    job = await get_job(db, org_id=org_id, job_id=job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if job.status not in ("CREATED", "QUEUED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot redispatch job in status '{job.status}'",
        )
    await _dispatch_job(db, job, idempotency_key=job.idempotency_key)
    return job


async def get_job(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    job_id: uuid.UUID,
    include_items: bool = False,
) -> Optional[DurableJob]:
    stmt = select(DurableJob).where(DurableJob.id == job_id, DurableJob.org_id == org_id)
    if include_items:
        stmt = stmt.options(selectinload(DurableJob.items))
    res = await db.execute(stmt)
    return res.scalar_one_or_none()


async def list_jobs(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    job_type: Optional[str] = None,
    status_filter: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[DurableJob]:
    stmt = select(DurableJob).where(DurableJob.org_id == org_id)
    if job_type:
        stmt = stmt.where(DurableJob.job_type == job_type)
    if status_filter:
        stmt = stmt.where(DurableJob.status == status_filter.upper())
    stmt = stmt.order_by(DurableJob.created_at.desc()).limit(limit).offset(offset)
    res = await db.execute(stmt)
    return list(res.scalars().all())


async def request_cancel(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    job_id: uuid.UUID,
) -> DurableJob:
    job = await get_job(db, org_id=org_id, job_id=job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if job.status in TERMINAL:
        return job
    job.cancel_requested = True
    if job.status in ("CREATED", "QUEUED"):
        job.status = "CANCELLED"
        job.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(job)
    return job


async def retry_job(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    job_id: uuid.UUID,
    created_by: Optional[str] = None,
) -> DurableJob:
    job = await get_job(db, org_id=org_id, job_id=job_id, include_items=True)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if job.status not in ("FAILED", "PARTIAL_SUCCESS", "CANCELLED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot retry job in status '{job.status}'",
        )
    # Do not blindly retry publish-like side effects
    if job.job_type in ("CONTROLLED_PUBLICATION", "AUTHORIZED_ROLLBACK"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Publication/rollback retries must go through the controlled publish path",
        )
    return await create_job(
        db,
        org_id=org_id,
        job_type=job.job_type,
        payload=job.payload,
        store_id=job.store_id,
        progress_total=job.progress_total,
        max_attempts=job.max_attempts,
        created_by=created_by,
        items=[{"key": i.item_key, **(i.payload or {})} for i in (job.items or [])] or None,
        enqueue=True,
    )


async def claim_job(
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    org_id: uuid.UUID,
    owner: Optional[str] = None,
) -> Tuple[Optional[DurableJob], Optional[str], int]:
    """Atomically claim a QUEUED job or an expired PROCESSING lease."""
    owner = owner or f"worker-{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=LEASE_SECONDS)
    token = uuid.uuid4().hex

    stmt = (
        update(DurableJob)
        .where(
            DurableJob.id == job_id,
            DurableJob.org_id == org_id,
            DurableJob.cancel_requested.is_(False),
            or_(
                DurableJob.status == "QUEUED",
                and_(
                    DurableJob.status == "PROCESSING",
                    or_(
                        DurableJob.lease_expires_at.is_(None),
                        DurableJob.lease_expires_at < now,
                    ),
                ),
            ),
        )
        .values(
            status="PROCESSING",
            claimed_at=now,
            claim_owner=owner,
            lease_expires_at=lease_until,
            lease_token=token,
            lease_generation=DurableJob.lease_generation + 1,
            started_at=now,
            heartbeat_at=now,
            attempt_count=DurableJob.attempt_count + 1,
        )
    )
    res = await db.execute(stmt)
    await db.commit()
    if res.rowcount == 0:
        return None, None, 0
    job = await get_job(db, org_id=org_id, job_id=job_id, include_items=True)
    return job, token, (job.lease_generation if job else 0)


async def heartbeat(
    db: AsyncSession,
    *,
    job: DurableJob,
    owner: str,
    token: str,
) -> None:
    now = datetime.now(timezone.utc)
    if job.cancel_requested:
        job.status = "CANCELLED"
        job.completed_at = now
        await db.commit()
        raise LeaseLostError("Job cancelled")
    stmt = (
        update(DurableJob)
        .where(
            DurableJob.id == job.id,
            DurableJob.claim_owner == owner,
            DurableJob.lease_token == token,
            DurableJob.status == "PROCESSING",
        )
        .values(
            heartbeat_at=now,
            lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
        )
    )
    res = await db.execute(stmt)
    await db.commit()
    if res.rowcount == 0:
        raise LeaseLostError("Lease lost during heartbeat")


async def complete_job(
    db: AsyncSession,
    *,
    job: DurableJob,
    owner: str,
    token: str,
    status_value: str,
    result_summary: Optional[Dict[str, Any]] = None,
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
) -> DurableJob:
    if status_value not in JOB_STATUSES:
        raise ValueError(f"Invalid status {status_value}")
    now = datetime.now(timezone.utc)
    stmt = (
        update(DurableJob)
        .where(
            DurableJob.id == job.id,
            DurableJob.claim_owner == owner,
            DurableJob.lease_token == token,
        )
        .values(
            status=status_value,
            result_summary=result_summary or {},
            error_code=error_code,
            error_message=error_message,
            completed_at=now,
            heartbeat_at=now,
            lease_expires_at=None,
        )
    )
    res = await db.execute(stmt)
    await db.commit()
    if res.rowcount == 0:
        raise LeaseLostError("Cannot complete: lease superseded")
    refreshed = await get_job(db, org_id=job.org_id, job_id=job.id, include_items=True)
    assert refreshed is not None
    return refreshed


async def update_progress(
    db: AsyncSession,
    *,
    job: DurableJob,
    owner: str,
    token: str,
    current: int,
    total: Optional[int] = None,
    checkpoint: Optional[Dict[str, Any]] = None,
) -> None:
    values: Dict[str, Any] = {
        "progress_current": current,
        "heartbeat_at": datetime.now(timezone.utc),
        "lease_expires_at": datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS),
    }
    if total is not None:
        values["progress_total"] = total
    if checkpoint is not None:
        values["checkpoint"] = checkpoint
    stmt = (
        update(DurableJob)
        .where(
            DurableJob.id == job.id,
            DurableJob.claim_owner == owner,
            DurableJob.lease_token == token,
            DurableJob.status == "PROCESSING",
        )
        .values(**values)
    )
    res = await db.execute(stmt)
    await db.commit()
    if res.rowcount == 0:
        raise LeaseLostError("Lease lost during progress update")


def _fingerprint(payload: Dict[str, Any]) -> str:
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()
