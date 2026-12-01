"""Side-by-side competitor benchmarking with coverage disclosure (SW-034).

Uses the same audit rule_set_version for merchant and competitor snapshots.
Competitor scores are observation-only and never written to merchant audit tables.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.rules.base import RuleStatus
from app.modules.audit.rules.ruleset import RULE_SET_VERSION_V1, normalize_version
from app.modules.audit.service import _compact_coverage, audit_snapshot_sync
from app.modules.catalog.models import Product, ProductVersion
from app.modules.competitors.models import CompetitorObservation, CompetitorProduct, ProductMatch


def _snap_from_version(version: Optional[ProductVersion], product: Product) -> Dict[str, Any]:
    if version and isinstance(version.source_snapshot, dict):
        snap = dict(version.source_snapshot)
    else:
        snap = {}
    snap.setdefault("title", snap.get("name") or product.sku)
    snap.setdefault("brand", product.brand)
    snap.setdefault("sku", product.sku)
    snap.setdefault("category", product.category)
    return snap


def _snap_from_competitor(cp: CompetitorProduct, obs: Optional[CompetitorObservation]) -> Dict[str, Any]:
    snap = dict(obs.snapshot) if obs and isinstance(obs.snapshot, dict) else {}
    snap.setdefault("title", cp.title)
    snap.setdefault("brand", cp.brand)
    snap.setdefault("sku", cp.sku)
    snap.setdefault("gtin", cp.gtin)
    snap.setdefault("mpn", cp.mpn)
    snap.setdefault("model", cp.model)
    snap.setdefault("category", cp.category)
    if obs:
        if obs.price is not None:
            snap["price"] = obs.price
        if obs.currency:
            snap["currency"] = obs.currency
        if obs.availability:
            snap["availability"] = obs.availability
    return snap


def _audit_side(snapshot: Dict[str, Any], rule_set_version: str) -> Dict[str, Any]:
    report, evaluations = audit_snapshot_sync(snapshot, rule_set_version, context=None)
    failing = [
        {
            "rule_id": getattr(e, "rule_id", None) or getattr(e, "code", None),
            "dimension": str(getattr(e, "dimension", "")),
            "message": getattr(e, "message", None) or getattr(e, "detail", None),
        }
        for e in evaluations
        if getattr(e, "status", None) == RuleStatus.FAIL
    ]
    coverage = None
    try:
        coverage = _compact_coverage(report, evaluations) if rule_set_version != RULE_SET_VERSION_V1 else None
    except Exception:
        coverage = None
    return {
        "overall_score": report.overall_score,
        "dimension_scores": {
            str(k): {"score": v.score, "passed": v.passed_count, "failed": v.failed_count}
            for k, v in report.dimension_scores.items()
        },
        "failing_rules": failing[:50],
        "coverage": coverage,
        "field_presence": {
            "title": bool(snapshot.get("title")),
            "description": bool(snapshot.get("description")),
            "brand": bool(snapshot.get("brand")),
            "image": bool(snapshot.get("image") or snapshot.get("image_url") or snapshot.get("image_urls")),
            "price": snapshot.get("price") is not None,
        },
    }


async def benchmark_match(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    match_id: uuid.UUID,
    rule_set_version: str = "v2.0.0",
) -> Dict[str, Any]:
    version = normalize_version(rule_set_version)
    match = (
        await db.execute(
            select(ProductMatch).where(ProductMatch.id == match_id, ProductMatch.org_id == org_id)
        )
    ).scalar_one_or_none()
    if not match:
        raise LookupError("match_not_found")

    merchant = (
        await db.execute(
            select(Product).where(Product.id == match.merchant_product_id, Product.org_id == org_id)
        )
    ).scalar_one_or_none()
    competitor = (
        await db.execute(
            select(CompetitorProduct).where(
                CompetitorProduct.id == match.competitor_product_id, CompetitorProduct.org_id == org_id
            )
        )
    ).scalar_one_or_none()
    if not merchant or not competitor:
        raise LookupError("product_not_found")

    mver = None
    if merchant.current_version_id:
        mver = (
            await db.execute(
                select(ProductVersion).where(ProductVersion.id == merchant.current_version_id)
            )
        ).scalar_one_or_none()
    obs = None
    if competitor.current_observation_id:
        obs = (
            await db.execute(
                select(CompetitorObservation).where(
                    CompetitorObservation.id == competitor.current_observation_id
                )
            )
        ).scalar_one_or_none()

    merchant_snap = _snap_from_version(mver, merchant)
    competitor_snap = _snap_from_competitor(competitor, obs)
    merchant_side = _audit_side(merchant_snap, version)
    competitor_side = _audit_side(competitor_snap, version)

    # Coverage disclosure: fields present on one side only
    m_fields = set(k for k, v in merchant_side["field_presence"].items() if v)
    c_fields = set(k for k, v in competitor_side["field_presence"].items() if v)
    disclosure = {
        "rule_set_version": version,
        "merchant_only_fields": sorted(m_fields - c_fields),
        "competitor_only_fields": sorted(c_fields - m_fields),
        "shared_fields": sorted(m_fields & c_fields),
        "incomplete_competitor_observation": bool(obs.incomplete) if obs else True,
        "note": "Scores are comparable only within disclosed shared field coverage; missing ≠ zero.",
    }

    delta = None
    if merchant_side["overall_score"] is not None and competitor_side["overall_score"] is not None:
        delta = round(merchant_side["overall_score"] - competitor_side["overall_score"], 2)

    return {
        "match_id": str(match.id),
        "match_class": match.match_class,
        "merchant_product_id": str(merchant.id),
        "competitor_product_id": str(competitor.id),
        "rule_set_version": version,
        "merchant": merchant_side,
        "competitor": competitor_side,
        "score_delta_merchant_minus_competitor": delta,
        "coverage_disclosure": disclosure,
    }


async def benchmark_for_merchant_product(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    merchant_product_id: uuid.UUID,
    rule_set_version: str = "v2.0.0",
    limit: int = 10,
) -> Dict[str, Any]:
    matches = list(
        (
            await db.execute(
                select(ProductMatch)
                .where(
                    ProductMatch.org_id == org_id,
                    ProductMatch.merchant_product_id == merchant_product_id,
                    ProductMatch.match_class.in_(
                        ("EXACT_MATCH", "HIGH_CONFIDENCE_MATCH", "POSSIBLE_MATCH", "COMPARABLE_ALTERNATIVE")
                    ),
                )
                .order_by(ProductMatch.score.desc())
                .limit(limit)
            )
        ).scalars().all()
    )
    rows: List[Dict[str, Any]] = []
    for m in matches:
        try:
            rows.append(await benchmark_match(db, org_id=org_id, match_id=m.id, rule_set_version=rule_set_version))
        except LookupError:
            continue
    return {
        "merchant_product_id": str(merchant_product_id),
        "rule_set_version": normalize_version(rule_set_version),
        "benchmarks": rows,
        "count": len(rows),
    }
