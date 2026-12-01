"""Durable job handlers for visual pipeline (SW-037–042)."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.jobs.handlers import JobOutcome, _uuid, register
from app.modules.jobs.models import DurableJob
from app.modules.visual import service as visual_svc


@register("IMAGE_RETRIEVAL")
async def handle_image_retrieval(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    asset_id = _uuid(payload.get("asset_id"))
    url = payload.get("url")
    if url and not asset_id:
        asset = await visual_svc.register_asset_from_url(
            db, org_id=job.org_id, url=url, product_id=_uuid(payload.get("product_id"))
        )
        status = "COMPLETED" if asset.status == "READY" else "PARTIAL_SUCCESS"
        return JobOutcome(status, {"asset_id": str(asset.id), "status": asset.status, "error": asset.fetch_error})
    if asset_id:
        return JobOutcome("COMPLETED", {"asset_id": str(asset_id), "note": "asset already registered"})
    return JobOutcome("FAILED", {}, "INVALID_PAYLOAD", "url or asset_id required")


@register("VISUAL_ANALYSIS")
@register("OCR_PROCESSING")
async def handle_visual_analysis(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    asset_id = _uuid(payload.get("asset_id"))
    if not asset_id:
        return JobOutcome("FAILED", {}, "INVALID_PAYLOAD", "asset_id required")
    try:
        analysis = await visual_svc.analyze_asset(
            db,
            org_id=job.org_id,
            asset_id=asset_id,
            image_bytes=None,
            fixture_ocr_text=payload.get("fixture_ocr_text"),
        )
        return JobOutcome(
            "COMPLETED",
            {
                "analysis_id": str(analysis.id),
                "consistency_outcome": analysis.consistency_outcome,
                "quality_score": analysis.quality_score,
            },
        )
    except LookupError:
        return JobOutcome("FAILED", {}, "ASSET_NOT_FOUND", str(asset_id))
