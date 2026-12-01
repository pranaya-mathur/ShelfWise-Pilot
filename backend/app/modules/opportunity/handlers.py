"""OPPORTUNITY_RECOMPUTE durable handler (SW-048–050)."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.jobs.handlers import JobOutcome, _uuid, register
from app.modules.jobs.models import DurableJob
from app.modules.opportunity import service


@register("OPPORTUNITY_RECOMPUTE")
async def handle_opportunity_recompute(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    product_id = _uuid(payload.get("product_id"))
    if product_id:
        try:
            opp = await service.recompute_product(db, org_id=job.org_id, product_id=product_id)
            return JobOutcome(
                "COMPLETED",
                {
                    "opportunity_id": str(opp.id),
                    "score": opp.score,
                    "priority": opp.priority,
                    "policy_bypass": opp.policy_bypass,
                },
            )
        except LookupError:
            return JobOutcome("FAILED", {}, "PRODUCT_NOT_FOUND", str(product_id))
    summary = await service.recompute_org(db, org_id=job.org_id)
    return JobOutcome("COMPLETED", summary)
