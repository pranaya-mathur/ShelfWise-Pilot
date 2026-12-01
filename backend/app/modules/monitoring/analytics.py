"""Impact analytics + overview metrics (SW-029).

Every number is an aggregate over rows persisted by ShelfWise itself (post-publish checks, publish jobs,
suggestions, changesets, audit results, monitoring events). No revenue, traffic, ranking or conversion
figure is produced or estimated: those fields are returned as ``None`` with an explicit data-limits note.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, ProductVersion
from app.modules.generation.models import Suggestion
from app.modules.knowledge.models import ProductEvidence
from app.modules.monitoring.models import MonitoringEvent, PostPublishCheck
from app.modules.review.models import ApprovedChangeset

DATA_LIMITS = (
    "Derived only from ShelfWise's own persisted publish checks and audits. Score deltas compare the approved "
    "version with the live post-publish version using the same rules. No revenue, traffic, ranking or conversion "
    "data is collected, so no business-outcome or attribution claim is made."
)


def _avg(xs: List[float]) -> Optional[float]:
    return round(sum(xs) / len(xs), 2) if xs else None


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


async def impact(db: AsyncSession, *, org_id: uuid.UUID, days: int = 30) -> Dict[str, Any]:
    days = max(1, min(int(days), 365))
    since = datetime.now(timezone.utc) - timedelta(days=days)
    checks = (
        await db.execute(
            select(PostPublishCheck).where(PostPublishCheck.org_id == org_id, PostPublishCheck.created_at >= since).order_by(PostPublishCheck.created_at)
        )
    ).scalars().all()
    publishes = [c for c in checks if c.kind == "PUBLISH"]
    rollbacks = [c for c in checks if c.kind == "ROLLBACK"]
    scored = [c for c in publishes if c.score_before is not None and c.score_after is not None]
    deltas = [c.score_after - c.score_before for c in scored]
    field_counts: Dict[str, int] = defaultdict(int)
    for c in publishes:
        for f in c.fields or []:
            field_counts[f] += 1

    timeline: Dict[str, Dict[str, Any]] = {}
    for c in publishes:
        day = _aware(c.created_at).date().isoformat()
        row = timeline.setdefault(day, {"date": day, "publishes": 0, "_d": []})
        row["publishes"] += 1
        if c.score_before is not None and c.score_after is not None:
            row["_d"].append(c.score_after - c.score_before)
    timeline_out = [{"date": r["date"], "publishes": r["publishes"], "avg_score_delta": _avg(r["_d"])} for r in sorted(timeline.values(), key=lambda r: r["date"])]

    by_product: Dict[uuid.UUID, Dict[str, Any]] = {}
    for c in scored:
        p = by_product.setdefault(c.product_id, {"product_id": c.product_id, "publishes": 0, "score_first_before": c.score_before, "score_latest_after": c.score_after})
        p["publishes"] += 1
        p["score_latest_after"] = c.score_after
    sku_rows = {}
    if by_product:
        for pid, sku, snap in (
            await db.execute(
                select(Product.id, Product.sku, ProductVersion.source_snapshot)
                .outerjoin(ProductVersion, ProductVersion.id == Product.current_version_id)
                .where(Product.org_id == org_id, Product.id.in_(list(by_product)))
            )
        ).all():
            sku_rows[pid] = (sku, (snap or {}).get("title"))
    products = []
    for pid, p in by_product.items():
        p["sku"], p["title"] = sku_rows.get(pid, (None, None))
        p["net_score_delta"] = p["score_latest_after"] - p["score_first_before"]
        products.append(p)
    products.sort(key=lambda p: p["net_score_delta"], reverse=True)

    # suggestions are version-scoped; count via product join
    sug_counts = (
        await db.execute(
            select(Suggestion.status, func.count())
            .join(ProductVersion, ProductVersion.id == Suggestion.product_version_id)
            .join(Product, Product.id == ProductVersion.product_id)
            .where(Product.org_id == org_id, Suggestion.created_at >= since, Suggestion.prompt_version != "rollback")
            .group_by(Suggestion.status)
        )
    ).all()
    suggestions = {st: n for st, n in sug_counts}

    cs_counts = dict(
        (st, n)
        for st, n in (
            await db.execute(
                select(ApprovedChangeset.status, func.count()).where(ApprovedChangeset.org_id == org_id, ApprovedChangeset.created_at >= since).group_by(ApprovedChangeset.status)
            )
        ).all()
    )
    return {
        "window_days": days,
        "since": since,
        "totals": {
            "publishes_verified": len(publishes),
            "rollbacks": len(rollbacks),
            "publishes_rolled_back": sum(1 for c in publishes if c.rolled_back_at is not None),
            "products_changed": len({c.product_id for c in publishes}),
            "fields_published": dict(field_counts),
            "changesets_by_status": cs_counts,
        },
        "review": {
            "suggestions_total": sum(suggestions.values()),
            "by_status": suggestions,
        },
        "quality": {
            "checks_with_scores": len(scored),
            "avg_score_before": _avg([c.score_before for c in scored]),
            "avg_score_after": _avg([c.score_after for c in scored]),
            "avg_score_delta": _avg(deltas),
            "improved": sum(1 for d in deltas if d > 0),
            "regressed": sum(1 for d in deltas if d < 0),
            "unchanged": sum(1 for d in deltas if d == 0),
            "net_issues_resolved": sum((c.issues_before or 0) - (c.issues_after or 0) for c in scored),
        },
        "timeline": timeline_out,
        "products": products[:25],
        "revenue": None,
        "traffic": None,
        "conversion": None,
        "data_limits": DATA_LIMITS,
    }


async def overview(db: AsyncSession, *, org_id: uuid.UUID) -> Dict[str, Any]:
    """Real, persisted headline metrics for the Overview screen."""
    from app.modules.audit.models import AuditRun
    from app.modules.acquisition.models import SyncRun

    total, audited, avg_score = (
        await db.execute(
            select(func.count(Product.id), func.count(Product.last_audited_at), func.avg(Product.latest_quality_score)).where(
                Product.org_id == org_id, Product.archived.is_(False)
            )
        )
    ).one()
    sug = dict(
        (st, n)
        for st, n in (
            await db.execute(
                select(Suggestion.status, func.count())
                .join(ProductVersion, ProductVersion.id == Suggestion.product_version_id)
                .join(Product, Product.id == ProductVersion.product_id)
                .where(Product.org_id == org_id)
                .group_by(Suggestion.status)
            )
        ).all()
    )
    cs = dict(
        (st, n)
        for st, n in (
            await db.execute(select(ApprovedChangeset.status, func.count()).where(ApprovedChangeset.org_id == org_id).group_by(ApprovedChangeset.status))
        ).all()
    )
    ev = dict(
        (st, n)
        for st, n in (
            await db.execute(
                select(MonitoringEvent.severity, func.count()).where(MonitoringEvent.org_id == org_id, MonitoringEvent.status.in_(("OPEN", "ACKNOWLEDGED"))).group_by(MonitoringEvent.severity)
            )
        ).all()
    )
    conflicts = (
        await db.execute(
            select(func.count(func.distinct(ProductEvidence.conflict_group))).where(ProductEvidence.org_id == org_id, ProductEvidence.status == "CONFLICTED")
        )
    ).scalar_one()
    last_run = (
        await db.execute(select(AuditRun).where(AuditRun.org_id == org_id, AuditRun.status == "COMPLETED").order_by(AuditRun.created_at.desc()).limit(1))
    ).scalars().first()
    last_sync = (
        await db.execute(select(SyncRun).where(SyncRun.org_id == org_id).order_by(SyncRun.created_at.desc()).limit(1))
    ).scalars().first()
    return {
        "catalog": {
            "products": total,
            "audited_products": audited,
            "avg_quality_score": round(float(avg_score), 1) if avg_score is not None else None,
        },
        "last_audit": (
            {"id": last_run.id, "rule_set_version": last_run.rule_set_version, "created_at": last_run.created_at, "overall_score": (last_run.summary_scores or {}).get("overall_score")}
            if last_run else None
        ),
        "ai_review": {"suggestions_by_status": sug, "pending_review": sug.get("PENDING_REVIEW", 0), "blocked": sug.get("BLOCKED", 0)},
        "publishing": {
            "changesets_by_status": cs,
            "pending_publish": cs.get("PENDING_EXPORT", 0),
            "published": cs.get("PUBLISHED", 0),
            "needs_attention": cs.get("PUBLISH_UNCERTAIN", 0) + cs.get("STALE_CONFLICT", 0),
        },
        "monitoring": {"unresolved_by_severity": ev, "unresolved_total": sum(ev.values())},
        "knowledge": {"open_evidence_conflicts": conflicts},
        "sync": ({"status": last_sync.status, "created_at": last_sync.created_at} if last_sync else None),
    }
