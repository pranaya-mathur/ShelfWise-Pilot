"""
Durable idempotency (AUD-007).

Replaces ad-hoc "scan the latest N rows" idempotency with a unique-constrained table:
``UNIQUE (org_id, operation, key)``.

Lifecycle
---------
* ``begin``   – reserve ``(org, operation, key)`` with the request fingerprint
                (committed immediately so concurrent callers observe it).
                Returns ``IdempotencyDecision(replay=False)`` for a fresh reservation,
                or ``replay=True`` with the stored record for an identical replay.
                Same key + different fingerprint -> ``IdempotencyConflict`` (HTTP 409).
* ``complete`` – persist ``response_ref`` (JSON pointer / response body) + COMPLETED.
* ``release``  – drop a reservation after a failure so the client can retry the key.
* A reservation stuck IN_PROGRESS longer than ``IN_PROGRESS_STALE_SECONDS`` (crashed
  caller) is reclaimed; a fresh IN_PROGRESS reservation yields ``IdempotencyInProgress``
  (HTTP 409, retry later) instead of running the operation twice.

Retention
---------
Records expire ``IDEMPOTENCY_TTL_HOURS`` (72h) after creation. Expired records are
ignored/reclaimed lazily by ``begin``; ``purge_expired`` can be run from a cron/worker.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy import DateTime, JSON, String, Uuid, UniqueConstraint, delete, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

IDEMPOTENCY_TTL_HOURS = 72
IN_PROGRESS_STALE_SECONDS = 15 * 60

STATUS_IN_PROGRESS = "IN_PROGRESS"
STATUS_COMPLETED = "COMPLETED"

OP_URL_IMPORT_CREATE = "catalog.url_import.create"
OP_CATALOG_IMPORT_CREATE = "catalog.import.create"
OP_GENERATION_GENERATE = "generation.generate"
OP_SHOPIFY_PUBLISH = "shopify.publish"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint("org_id", "operation", "key", name="uq_idempotency_org_op_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    operation: Mapped[str] = mapped_column(String(100), nullable=False)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    response_ref: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=STATUS_IN_PROGRESS)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        default=lambda: _utcnow() + timedelta(hours=IDEMPOTENCY_TTL_HOURS),
    )


class IdempotencyConflict(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency-Key reuse with a conflicting request payload is not allowed.",
        )


class IdempotencyInProgress(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail="A request with this Idempotency-Key is still in progress. Retry shortly.",
        )


@dataclass
class IdempotencyDecision:
    record: IdempotencyRecord
    replay: bool

    @property
    def response_ref(self) -> Optional[Dict[str, Any]]:
        return self.record.response_ref


def fingerprint_request(payload: Any) -> str:
    """Stable SHA-256 over canonical JSON (sorted keys, str() for non-JSON values)."""
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


async def _fetch(
    db: AsyncSession, org_id: uuid.UUID, operation: str, key: str
) -> Optional[IdempotencyRecord]:
    res = await db.execute(
        select(IdempotencyRecord)
        .where(
            IdempotencyRecord.org_id == org_id,
            IdempotencyRecord.operation == operation,
            IdempotencyRecord.key == key,
        )
        .execution_options(populate_existing=True)
    )
    return res.scalars().first()


async def begin(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    operation: str,
    key: str,
    request_fingerprint: str,
) -> IdempotencyDecision:
    now = _utcnow()

    for _attempt in range(3):
        existing = await _fetch(db, org_id, operation, key)

        if existing is not None:
            expired = _aware(existing.expires_at) <= now
            stale = (
                existing.status == STATUS_IN_PROGRESS
                and (now - _aware(existing.created_at)).total_seconds() > IN_PROGRESS_STALE_SECONDS
            )
            if expired or stale:
                await db.execute(
                    delete(IdempotencyRecord).where(IdempotencyRecord.id == existing.id)
                )
                await db.commit()
                continue

            if existing.request_fingerprint != request_fingerprint:
                raise IdempotencyConflict()
            if existing.status != STATUS_COMPLETED:
                raise IdempotencyInProgress()
            return IdempotencyDecision(record=existing, replay=True)

        record = IdempotencyRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            operation=operation,
            key=key,
            request_fingerprint=request_fingerprint,
            status=STATUS_IN_PROGRESS,
            created_at=now,
            expires_at=now + timedelta(hours=IDEMPOTENCY_TTL_HOURS),
        )
        db.add(record)
        try:
            await db.commit()
        except IntegrityError:
            # Lost the insert race to a concurrent identical/conflicting request.
            await db.rollback()
            continue
        return IdempotencyDecision(record=record, replay=False)

    raise IdempotencyInProgress()


async def complete(
    db: AsyncSession,
    record: IdempotencyRecord,
    response_ref: Optional[Dict[str, Any]] = None,
    *,
    commit: bool = True,
) -> None:
    """
    Mark COMPLETED with ``response_ref``. Pass ``commit=False`` to stage the change so it
    commits atomically with the operation's own writes.
    """
    record.response_ref = response_ref or {}
    record.status = STATUS_COMPLETED
    if commit:
        await db.commit()


async def release(db: AsyncSession, record: IdempotencyRecord) -> None:
    """Drop an unfinished reservation so the client may retry with the same key."""
    await db.rollback()
    await db.execute(delete(IdempotencyRecord).where(IdempotencyRecord.id == record.id))
    await db.commit()


async def purge_expired(db: AsyncSession) -> int:
    res = await db.execute(
        delete(IdempotencyRecord).where(IdempotencyRecord.expires_at <= _utcnow())
    )
    await db.commit()
    return res.rowcount or 0
