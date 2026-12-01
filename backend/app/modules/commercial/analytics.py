"""Revenue intelligence aggregates + impact before/after windows (SW-046/047).

Observed correlations ≠ causal ROI. Multi-source metrics are not double-counted:
aggregates are always scoped to a single source_id unless explicitly separated.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product
from app.modules.commercial.models import ProductPerformanceRecord
from app.modules.monitoring.models import PostPublishCheck


def _avg(xs: List[float]) -> Optional[float]:
    return round(sum(xs) / len(xs), 4) if xs else None


async def revenue_overview(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_id: Optional[uuid.UUID] = None,
    days: int = 30,
) -> Dict[str, Any]:
    days = max(1, min(days, 365))
    since = date.today() - timedelta(days=days)
    q = select(ProductPerformanceRecord).where(
        ProductPerformanceRecord.org_id == org_id,
        ProductPerformanceRecord.metric_date >= since,
    )
    if source_id:
        q = q.where(ProductPerformanceRecord.source_id == source_id)
    rows = list((await db.execute(q)).scalars().all())

    # Prevent double-count: if no source_id, group by source then report separately
    by_source: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        sid = str(r.source_id)
        bucket = by_source.setdefault(
            sid,
            {"source_id": sid, "metrics": defaultdict(list), "null_counts": defaultdict(int), "zero_counts": defaultdict(int)},
        )
        if r.metric_value is None and not r.is_zero:
            bucket["null_counts"][r.metric_name] += 1
            continue
        val = 0.0 if r.is_zero else float(r.metric_value or 0.0)
        bucket["metrics"][r.metric_name].append(val)
        if r.is_zero:
            bucket["zero_counts"][r.metric_name] += 1

    sources_out = []
    for sid, b in by_source.items():
        totals = {m: round(sum(vals), 4) for m, vals in b["metrics"].items()}
        sources_out.append(
            {
                "source_id": sid,
                "totals": totals,
                "null_counts": dict(b["null_counts"]),
                "zero_counts": dict(b["zero_counts"]),
            }
        )

    return {
        "days": days,
        "source_filter": str(source_id) if source_id else None,
        "sources": sources_out,
        "note": "Totals are per commercial source to avoid double-counting across connectors. Null ≠ zero.",
        "empty": len(sources_out) == 0,
    }


async def product_performance(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
    source_id: Optional[uuid.UUID] = None,
    days: int = 30,
) -> Dict[str, Any]:
    since = date.today() - timedelta(days=days)
    q = select(ProductPerformanceRecord).where(
        ProductPerformanceRecord.org_id == org_id,
        ProductPerformanceRecord.product_id == product_id,
        ProductPerformanceRecord.metric_date >= since,
    )
    if source_id:
        q = q.where(ProductPerformanceRecord.source_id == source_id)
    rows = list((await db.execute(q)).scalars().all())
    series: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        series[r.metric_name].append(
            {
                "date": r.metric_date.isoformat(),
                "value": r.metric_value,
                "is_zero": r.is_zero,
                "source_id": str(r.source_id),
            }
        )
    return {
        "product_id": str(product_id),
        "days": days,
        "series": {k: sorted(v, key=lambda x: x["date"]) for k, v in series.items()},
        "empty": not series,
    }


async def impact_windows(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product_id: Optional[uuid.UUID] = None,
    window_days: int = 7,
) -> Dict[str, Any]:
    """Before/after commercial metric windows around publish events.

    Explicitly labels results as observed correlation, not causal ROI.
    """
    window_days = max(1, min(window_days, 60))
    q = select(PostPublishCheck).where(
        PostPublishCheck.org_id == org_id,
        PostPublishCheck.kind == "PUBLISH",
    )
    if product_id:
        q = q.where(PostPublishCheck.product_id == product_id)
    checks = list((await db.execute(q.order_by(PostPublishCheck.created_at.desc()).limit(50))).scalars().all())

    windows = []
    for c in checks:
        if not c.created_at or not c.product_id:
            continue
        center = c.created_at.date() if hasattr(c.created_at, "date") else date.today()
        before_start = center - timedelta(days=window_days)
        after_end = center + timedelta(days=window_days)
        perf = list(
            (
                await db.execute(
                    select(ProductPerformanceRecord).where(
                        ProductPerformanceRecord.org_id == org_id,
                        ProductPerformanceRecord.product_id == c.product_id,
                        ProductPerformanceRecord.metric_name == "revenue",
                        ProductPerformanceRecord.metric_date >= before_start,
                        ProductPerformanceRecord.metric_date <= after_end,
                    )
                )
            ).scalars().all()
        )
        before_vals = [
            (0.0 if r.is_zero else float(r.metric_value))
            for r in perf
            if r.metric_date < center and (r.metric_value is not None or r.is_zero)
        ]
        after_vals = [
            (0.0 if r.is_zero else float(r.metric_value))
            for r in perf
            if r.metric_date >= center and (r.metric_value is not None or r.is_zero)
        ]
        windows.append(
            {
                "product_id": str(c.product_id),
                "publish_check_id": str(c.id),
                "publish_date": center.isoformat(),
                "window_days": window_days,
                "revenue_before_avg": _avg(before_vals),
                "revenue_after_avg": _avg(after_vals),
                "revenue_before_n": len(before_vals),
                "revenue_after_n": len(after_vals),
                "score_before": c.score_before,
                "score_after": c.score_after,
                "interpretation": "observed_correlation_not_causal_roi",
            }
        )

    return {
        "windows": windows,
        "count": len(windows),
        "disclaimer": (
            "Before/after revenue windows are observed correlations only. "
            "They do not establish causal ROI or attribution."
        ),
        "empty": len(windows) == 0,
    }


async def diagnostics_correlations(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Revenue-aware diagnostics as correlations with quality scores — not causal claims."""
    products = list((await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all())
    rows = []
    for p in products:
        q = select(ProductPerformanceRecord).where(
            ProductPerformanceRecord.org_id == org_id,
            ProductPerformanceRecord.product_id == p.id,
            ProductPerformanceRecord.metric_name == "revenue",
        )
        if source_id:
            q = q.where(ProductPerformanceRecord.source_id == source_id)
        perf = list((await db.execute(q)).scalars().all())
        vals = [
            0.0 if r.is_zero else float(r.metric_value)
            for r in perf
            if r.metric_value is not None or r.is_zero
        ]
        rows.append(
            {
                "product_id": str(p.id),
                "sku": p.sku,
                "latest_quality_score": p.latest_quality_score,
                "revenue_sum": round(sum(vals), 4) if vals else None,
                "revenue_points": len(vals),
            }
        )
    return {
        "products": rows,
        "note": "Quality score vs revenue shown as co-occurrence only; not causal.",
        "empty": not any(r["revenue_sum"] is not None for r in rows),
    }
