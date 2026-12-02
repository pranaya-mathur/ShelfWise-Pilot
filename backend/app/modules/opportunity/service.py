"""Opportunity recompute + control tower aggregation (SW-048–050)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product
from app.modules.commercial.models import ProductPerformanceRecord
from app.modules.competitors.models import ProductMatch
from app.modules.knowledge.models import ProductEvidence
from app.modules.monitoring.models import MonitoringEvent
from app.modules.opportunity.models import (
    DEFAULT_WEIGHTS,
    Opportunity,
    OpportunityRecommendation,
    OpportunityScoringConfig,
)
from app.modules.opportunity.scorer import SignalBundle, score_opportunity
from app.modules.visual.models import VisualAnalysis


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def get_or_create_config(db: AsyncSession, org_id: uuid.UUID) -> OpportunityScoringConfig:
    cfg = (
        await db.execute(
            select(OpportunityScoringConfig).where(
                OpportunityScoringConfig.org_id == org_id,
                OpportunityScoringConfig.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if cfg:
        return cfg
    cfg = OpportunityScoringConfig(
        org_id=org_id, name="default", weights=dict(DEFAULT_WEIGHTS), is_active=True
    )
    db.add(cfg)
    await db.flush()
    return cfg


async def _signals_for_product(db: AsyncSession, org_id: uuid.UUID, product: Product) -> SignalBundle:
    revenue_rows = list(
        (
            await db.execute(
                select(ProductPerformanceRecord).where(
                    ProductPerformanceRecord.org_id == org_id,
                    ProductPerformanceRecord.product_id == product.id,
                    ProductPerformanceRecord.metric_name == "revenue",
                )
            )
        ).scalars().all()
    )
    revenue_sum = None
    if revenue_rows:
        revenue_sum = sum(
            0.0 if r.is_zero else float(r.metric_value or 0.0)
            for r in revenue_rows
            if r.is_zero or r.metric_value is not None
        )

    matches = list(
        (
            await db.execute(
                select(ProductMatch).where(
                    ProductMatch.org_id == org_id,
                    ProductMatch.merchant_product_id == product.id,
                )
            )
        ).scalars().all()
    )
    strong = [m for m in matches if m.match_class in ("EXACT_MATCH", "HIGH_CONFIDENCE_MATCH")]
    competitor_gap = len(matches) == 0
    # Price disadvantage heuristic from supporting attrs if present
    price_disadv = any(
        (m.supporting_attributes or {}).get("price_position") == "higher" for m in strong
    )

    analyses = list(
        (
            await db.execute(
                select(VisualAnalysis).where(
                    VisualAnalysis.org_id == org_id,
                    VisualAnalysis.product_id == product.id,
                )
            )
        ).scalars().all()
    )
    visual_issues = 0
    visual_mismatch = False
    for a in analyses:
        metrics = a.quality_metrics or {}
        # count known issues from recommendations / low score
        if a.quality_score is not None and a.quality_score < 0.5:
            visual_issues += 1
        if a.consistency_outcome in ("POTENTIAL_MISMATCH", "REVIEW_REQUIRED"):
            visual_mismatch = True
        visual_issues += len(a.recommendations or [])

    conflicts = (
        await db.execute(
            select(ProductEvidence).where(
                ProductEvidence.org_id == org_id,
                ProductEvidence.product_id == product.id,
                ProductEvidence.status == "CONFLICTED",
            )
        )
    ).scalars().all()

    alerts = (
        await db.execute(
            select(MonitoringEvent).where(
                MonitoringEvent.org_id == org_id,
                MonitoringEvent.product_id == product.id,
                MonitoringEvent.status.in_(("OPEN", "ACKNOWLEDGED")),
            )
        )
    ).scalars().all()

    # Critical policy: high issue count with low score treated as policy-critical signal
    critical = bool(
        product.latest_issue_count >= 5
        and (product.latest_quality_score is not None and product.latest_quality_score < 40)
    )

    return SignalBundle(
        quality_score=product.latest_quality_score,
        issue_count=product.latest_issue_count or 0,
        critical_policy=critical,
        revenue_sum=revenue_sum,
        competitor_gap=competitor_gap,
        competitor_price_disadvantage=price_disadv,
        visual_issues=visual_issues,
        visual_mismatch=visual_mismatch,
        evidence_conflicts=len(list(conflicts)),
        open_monitoring_alerts=len(list(alerts)),
    )


async def recompute_product(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
) -> Opportunity:
    # Serialize concurrent recomputes of the same product (inline API call + worker job).
    # Without this both see "no OPEN row" and insert two.
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"opp:{org_id}:{product_id}"},
        )
    product = (
        await db.execute(
            select(Product).where(Product.id == product_id, Product.org_id == org_id)
        )
    ).scalar_one_or_none()
    if not product:
        raise LookupError("product_not_found")
    cfg = await get_or_create_config(db, org_id)
    signals = await _signals_for_product(db, org_id, product)
    result = score_opportunity(signals, weights=cfg.weights or DEFAULT_WEIGHTS)

    existing = (
        await db.execute(
            select(Opportunity).where(
                Opportunity.org_id == org_id,
                Opportunity.product_id == product_id,
                Opportunity.status == "OPEN",
            )
        )
    ).scalar_one_or_none()
    if existing:
        opp = existing
    else:
        opp = Opportunity(org_id=org_id, product_id=product_id)
        db.add(opp)

    opp.score = result.score
    opp.priority = result.priority
    opp.confidence = result.confidence
    opp.components = result.components
    opp.explanation = result.explanation
    opp.policy_bypass = result.policy_bypass
    opp.algorithm_version = result.algorithm_version
    opp.computed_at = _utcnow()
    await db.flush()

    # Replace pending recommendations
    old = list(
        (
            await db.execute(
                select(OpportunityRecommendation).where(
                    OpportunityRecommendation.opportunity_id == opp.id,
                    OpportunityRecommendation.status == "PENDING",
                )
            )
        ).scalars().all()
    )
    for r in old:
        await db.delete(r)
    for rec in result.recommendations:
        db.add(
            OpportunityRecommendation(
                org_id=org_id,
                opportunity_id=opp.id,
                product_id=product_id,
                action=rec["action"],
                route=rec["route"],
                reason=rec.get("reason") or "",
                payload=rec,
            )
        )
    await db.flush()
    return opp


async def recompute_org(db: AsyncSession, *, org_id: uuid.UUID, limit: int = 500) -> Dict[str, Any]:
    products = list(
        (
            await db.execute(select(Product).where(Product.org_id == org_id).limit(limit))
        ).scalars().all()
    )
    written = 0
    critical = 0
    for p in products:
        opp = await recompute_product(db, org_id=org_id, product_id=p.id)
        written += 1
        if opp.policy_bypass or opp.priority == "CRITICAL":
            critical += 1
    return {"products": len(products), "opportunities_written": written, "critical": critical}


async def list_opportunities(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    priority: Optional[str] = None,
    limit: int = 100,
) -> List[Opportunity]:
    q = select(Opportunity).where(Opportunity.org_id == org_id, Opportunity.status == "OPEN")
    if priority:
        q = q.where(Opportunity.priority == priority)
    # Policy bypass / CRITICAL first, then score
    rows = list((await db.execute(q)).scalars().all())
    rows.sort(key=lambda o: (0 if o.policy_bypass or o.priority == "CRITICAL" else 1, -o.score))
    return rows[:limit]


async def product_intelligence(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
) -> Dict[str, Any]:
    """Aggregate cross-module intelligence for a product detail panel."""
    product = (
        await db.execute(select(Product).where(Product.id == product_id, Product.org_id == org_id))
    ).scalar_one_or_none()
    if not product:
        raise LookupError("product_not_found")

    opp = (
        await db.execute(
            select(Opportunity).where(
                Opportunity.org_id == org_id,
                Opportunity.product_id == product_id,
                Opportunity.status == "OPEN",
            )
        )
    ).scalar_one_or_none()
    recs = []
    if opp:
        recs = list(
            (
                await db.execute(
                    select(OpportunityRecommendation).where(
                        OpportunityRecommendation.opportunity_id == opp.id
                    )
                )
            ).scalars().all()
        )

    matches = list(
        (
            await db.execute(
                select(ProductMatch).where(
                    ProductMatch.org_id == org_id,
                    ProductMatch.merchant_product_id == product_id,
                )
            )
        ).scalars().all()
    )
    visuals = list(
        (
            await db.execute(
                select(VisualAnalysis)
                .where(VisualAnalysis.org_id == org_id, VisualAnalysis.product_id == product_id)
                .order_by(VisualAnalysis.created_at.desc())
                .limit(5)
            )
        ).scalars().all()
    )

    return {
        "product_id": str(product_id),
        "sku": product.sku,
        "brand": product.brand,
        "latest_quality_score": product.latest_quality_score,
        "latest_issue_count": product.latest_issue_count,
        "opportunity": {
            "id": str(opp.id),
            "score": opp.score,
            "priority": opp.priority,
            "confidence": opp.confidence,
            "explanation": opp.explanation,
            "components": opp.components,
            "policy_bypass": opp.policy_bypass,
        }
        if opp
        else None,
        "recommendations": [
            {
                "id": str(r.id),
                "action": r.action,
                "route": r.route,
                "reason": r.reason,
                "status": r.status,
            }
            for r in recs
        ],
        "competitor_matches": len(matches),
        "visual_analyses": [
            {
                "id": str(v.id),
                "quality_score": v.quality_score,
                "consistency_outcome": v.consistency_outcome,
            }
            for v in visuals
        ],
        "empty": opp is None and not matches and not visuals,
    }
