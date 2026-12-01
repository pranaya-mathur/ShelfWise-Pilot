"""Durable job handlers for competitor discovery/sync/matching (SW-031–033)."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.competitors import service
from app.modules.jobs.handlers import JobOutcome, _uuid, register
from app.modules.jobs.models import DurableJob


@register("COMPETITOR_DISCOVERY")
@register("COMPETITOR_SYNC")
async def handle_competitor_sync(db: AsyncSession, job: DurableJob) -> JobOutcome:
    """Sync uses CSV rows or previously staged payload rows — live crawl is optional.

    Payload may include ``rows`` for deterministic ingest (CI-friendly). Without rows,
    the handler marks the source as needing CSV/API ingest rather than fabricating data.
    """
    payload = job.payload or {}
    source_id = _uuid(payload.get("source_id"))
    if not source_id:
        return JobOutcome("FAILED", {}, "INVALID_PAYLOAD", "source_id required")
    src = await service.get_source(db, job.org_id, source_id)
    if not src:
        return JobOutcome("FAILED", {}, "SOURCE_NOT_FOUND", f"source {source_id} not found")

    rows = payload.get("rows") or []
    if rows:
        summary = await service.ingest_rows(db, org_id=job.org_id, source=src, rows=rows)
        return JobOutcome("COMPLETED", {"source_id": str(source_id), **summary})

    # No fabricated scrape: acknowledge queued sync awaiting CSV/connector payload
    return JobOutcome(
        "COMPLETED",
        {
            "source_id": str(source_id),
            "mode": "awaiting_ingest",
            "message": "No rows in payload; use CSV ingest or provide rows in job payload",
        },
    )


@register("PRODUCT_MATCHING")
async def handle_product_matching(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    merchant_ids = [_uuid(x) for x in (payload.get("merchant_product_ids") or [])]
    competitor_ids = [_uuid(x) for x in (payload.get("competitor_product_ids") or [])]
    source_id = _uuid(payload.get("source_id"))
    summary = await service.run_matching(
        db,
        org_id=job.org_id,
        merchant_product_ids=[x for x in merchant_ids if x],
        competitor_product_ids=[x for x in competitor_ids if x],
        source_id=source_id,
    )
    return JobOutcome("COMPLETED", summary)
