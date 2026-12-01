"""
Fenced job leases for CatalogImport (AUD-002).

Every claim mints a fresh ``lease_token`` and bumps ``lease_generation``.  Any
write that persists job or item results must go through ``commit_fenced`` which,
inside the *same* database transaction as the write:

  1. renews the lease with ``UPDATE ... WHERE claim_owner=:me AND lease_token=:tok
     AND lease_expires_at > now`` and checks rowcount,
  2. only then commits the pending ORM changes.

On PostgreSQL the renewing UPDATE row-locks the job, so a competing claimer's
UPDATE blocks until we commit and then sees our extended lease.  If we were
superseded (or the lease expired) the UPDATE matches zero rows, the transaction
is rolled back (nothing is persisted) and ``LeaseLostError`` is raised.

There is intentionally NO force-claim path: a lease can only be taken when the job
is in a claimable state and has no unexpired lease.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Collection, Optional

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import CatalogImport

logger = logging.getLogger("catalog_lease")

TERMINAL_IMPORT_STATUSES = frozenset({"COMPLETED", "PARTIAL_SUCCESS", "FAILED", "READY"})


class LeaseLostError(RuntimeError):
    """Raised when the caller no longer owns the job lease (superseded or expired)."""


@dataclass(frozen=True)
class JobLease:
    import_id: uuid.UUID
    org_id: uuid.UUID
    owner: str
    token: str
    duration_seconds: int
    generation: int = 0


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def claim_import_lease(
    db: AsyncSession,
    *,
    import_id: uuid.UUID,
    org_id: uuid.UUID,
    owner: str,
    claimable_statuses: Collection[str],
    duration_seconds: int,
    set_status: Optional[str] = None,
) -> Optional[JobLease]:
    """
    Atomically claim a job: status must be claimable AND there must be no unexpired lease.
    Returns the fencing lease on success, ``None`` if another holder owns it / not claimable.
    """
    now = _now()
    token = uuid.uuid4().hex
    values = {
        "claimed_at": now,
        "claim_owner": owner,
        "lease_token": token,
        "lease_expires_at": now + timedelta(seconds=duration_seconds),
        "lease_generation": CatalogImport.lease_generation + 1,
    }
    if set_status:
        values["status"] = set_status

    stmt = (
        update(CatalogImport)
        .where(
            CatalogImport.id == import_id,
            CatalogImport.org_id == org_id,
            CatalogImport.status.in_(list(claimable_statuses)),
            or_(
                CatalogImport.lease_expires_at.is_(None),
                CatalogImport.lease_expires_at < now,
            ),
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    res = await db.execute(stmt)
    await db.commit()
    if res.rowcount != 1:
        return None

    gen_res = await db.execute(
        select(CatalogImport.lease_generation)
        .where(CatalogImport.id == import_id)
        .execution_options(populate_existing=True)
    )
    generation = int(gen_res.scalar_one_or_none() or 0)
    return JobLease(
        import_id=import_id,
        org_id=org_id,
        owner=owner,
        token=token,
        duration_seconds=duration_seconds,
        generation=generation,
    )


async def renew_lease(db: AsyncSession, lease: JobLease) -> bool:
    """
    Fence + extend: succeeds only if we still own an unexpired lease (token is cleared on
    release, so a finished job can never be written to again).
    Runs in the caller's open transaction (taking the row lock on PostgreSQL).
    """
    now = _now()
    stmt = (
        update(CatalogImport)
        .where(
            CatalogImport.id == lease.import_id,
            CatalogImport.org_id == lease.org_id,
            CatalogImport.claim_owner == lease.owner,
            CatalogImport.lease_token == lease.token,
            CatalogImport.lease_expires_at.is_not(None),
            CatalogImport.lease_expires_at > now,
        )
        .values(lease_expires_at=now + timedelta(seconds=lease.duration_seconds))
        .execution_options(synchronize_session=False)
    )
    res = await db.execute(stmt)
    return res.rowcount == 1


async def assert_lease(db: AsyncSession, lease: Optional[JobLease]) -> None:
    """Fence inside the open transaction; roll back and raise if the lease is lost."""
    if lease is None:
        return
    if not await renew_lease(db, lease):
        await db.rollback()
        logger.warning(
            "Lease lost for import %s (owner=%s gen=%s); aborting without committing",
            lease.import_id,
            lease.owner,
            lease.generation,
        )
        raise LeaseLostError(
            f"Lease for import {lease.import_id} is no longer held by {lease.owner}"
        )


async def commit_fenced(
    db: AsyncSession,
    lease: Optional[JobLease],
    *,
    release: bool = False,
) -> None:
    """
    Commit pending changes only while the lease is held.
    ``release=True`` additionally clears owner/token/expiry in the same transaction
    (used when the job reaches a terminal state or is handed back for retry).
    """
    if lease is None:
        await db.commit()
        return
    # Flush pending ORM changes first so the lease check and the writes share one txn.
    await db.flush()
    await assert_lease(db, lease)
    if release:
        await db.execute(
            update(CatalogImport)
            .where(
                CatalogImport.id == lease.import_id,
                CatalogImport.lease_token == lease.token,
            )
            .values(claim_owner=None, lease_token=None, lease_expires_at=None)
            .execution_options(synchronize_session=False)
        )
    await db.commit()


async def release_lease_if_owner(db: AsyncSession, lease: JobLease) -> bool:
    """Best-effort release (e.g. before a retry). Never steals; no-op if superseded."""
    res = await db.execute(
        update(CatalogImport)
        .where(
            CatalogImport.id == lease.import_id,
            CatalogImport.claim_owner == lease.owner,
            CatalogImport.lease_token == lease.token,
        )
        .values(claim_owner=None, lease_token=None, lease_expires_at=None)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return res.rowcount == 1
