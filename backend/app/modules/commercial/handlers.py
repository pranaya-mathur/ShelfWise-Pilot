"""COMMERCIAL_SYNC durable handler (SW-043–047 / CLOSE-004)."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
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

    # Fixture / row injection via job payload is isolated to authorized local contract tests.
    rows = payload.get("rows")
    allow_mock = bool(payload.get("allow_contract_mock"))
    if rows is not None:
        if not (allow_mock and settings.ENVIRONMENT == "local" and settings.allow_ai_mock_fallback):
            return JobOutcome(
                "FAILED",
                {},
                "FORBIDDEN_PAYLOAD_ROWS",
                "External job payloads cannot inject commercial metric fixtures",
            )
        result = await service.upsert_metrics_from_rows(
            db,
            org_id=job.org_id,
            source=src,
            rows=rows,
            idempotency_key=payload.get("idempotency_key"),
        )
        result["mode"] = "contract_mock"
        result["live_validated"] = False
        return JobOutcome("COMPLETED", result)

    result = await service.sync_connector(
        db,
        org_id=job.org_id,
        source=src,
        use_mock=False,
        allow_contract_mock=bool(allow_mock and settings.ENVIRONMENT == "local"),
    )
    status = "COMPLETED"
    if result.get("status") in (
        "needs_credentials",
        "insufficient_permission",
        "refused_mock_injection",
        "awaiting_upload",
    ):
        status = "PARTIAL_SUCCESS"
    return JobOutcome(status, result)
