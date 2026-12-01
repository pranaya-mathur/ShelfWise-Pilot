"""COMMERCIAL_SYNC durable handler (SW-043–047)."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.commercial import service
from app.modules.jobs.handlers import JobOutcome, _uuid, register
from app.modules.jobs.models import DurableJob


@register("COMMERCIAL_SYNC")
async def handle_commercial_sync(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    source_id = _uuid(payload.get("source_id"))
    if not source_id:
        return JobOutcome("FAILED", {}, "INVALID_PAYLOAD", "source_id required")
    src = await service.get_source(db, job.org_id, source_id)
    if not src:
        return JobOutcome("FAILED", {}, "SOURCE_NOT_FOUND", str(source_id))
    rows = payload.get("rows")
    if rows:
        result = await service.upsert_metrics_from_rows(
            db, org_id=job.org_id, source=src, rows=rows, idempotency_key=payload.get("idempotency_key")
        )
        return JobOutcome("COMPLETED", result)
    allow_mock = bool((job.payload or {}).get("allow_contract_mock"))
    result = await service.sync_connector(
        db, org_id=job.org_id, source=src, use_mock=False, allow_contract_mock=allow_mock
    )
    status = "COMPLETED"
    if result.get("status") in ("needs_credentials", "insufficient_permission", "refused_mock_injection"):
        status = "PARTIAL_SUCCESS"
    return JobOutcome(status, result)
