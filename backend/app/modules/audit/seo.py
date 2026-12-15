"""SEO intelligence (SW-023): on-page SEO audit + grounded recommendations.

Honesty rules:
  * Findings come only from v2 'seo' (and title/description-related) rule outcomes on stored data.
  * No search volumes, rankings, CTR or traffic estimates are produced -- those would require an
    external keyword data source that is not integrated. Responses state this explicitly.
  * Suggested wording is assembled strictly from fields already present on the product.
"""
from __future__ import annotations

import uuid
from collections import Counter
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_async_db
from app.modules.audit.rules.base import EvaluationResult, RuleStatus
from app.modules.audit.rules.ruleset import evaluate_v2
from app.modules.audit.service import _build_context
from app.modules.catalog.models import Product
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission

DATA_LIMITS = (
    "No keyword search-volume, ranking or traffic data is available: this module audits on-page "
    "fields only. Recommendations are derived from your stored product data."
)

SEO_AREAS = ("seo",)
SEO_EXTRA_RULES = {
    "v2.content.title_length_range",
    "v2.content.title_no_repeated_words",
    "v2.content.title_no_promo_text",
    "v2.content.description_no_placeholder",
    "v2.completeness.description_min_words",
    "v2.images.image_alt_text_present",
    "v2.taxonomy.category_not_generic",
}


def _is_seo(e: EvaluationResult) -> bool:
    return (e.area in SEO_AREAS) or e.rule_id in SEO_EXTRA_RULES


def _recommendation(e: EvaluationResult, snapshot: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Grounded fix guidance. `suggested` is only produced when it can be built from existing fields."""
    title = str(snapshot.get("title") or "").strip()
    brand = str(snapshot.get("brand") or "").strip()
    category = str(snapshot.get("category") or "").strip()
    suggested: Optional[str] = None
    action = e.message
    if e.rule_id.endswith("brand_in_title") and brand and title:
        suggested = f"{brand} {title}"
        action = "Prefix the title with the brand already recorded on the product."
    elif e.rule_id.endswith("seo_title_present") and title:
        suggested = (f"{title} | {brand}" if brand else title)[:60]
        action = "Create an SEO title (<= 60 chars) from the existing title and brand."
    elif e.rule_id.endswith("category_term_in_title") and category:
        action = f"Mention the category term(s) from '{category}' naturally in the title or description (only if accurate)."
    elif e.rule_id.endswith("meta_description_present"):
        action = "Write a 70-160 character meta description that restates verified product facts."
    return {
        "rule_id": e.rule_id,
        "severity": e.severity.value,
        "field": e.field_path,
        "finding": e.message,
        "evidence": e.evidence,
        "action": action,
        "suggested_value": suggested,
        "grounded_in": "stored_product_data",
    }


def seo_audit_snapshot(snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    evals = [e for e in evaluate_v2(snapshot, context) if _is_seo(e)]
    evaluated = [e for e in evals if e.status in (RuleStatus.PASS, RuleStatus.FAIL)]
    passed = sum(1 for e in evaluated if e.status == RuleStatus.PASS)
    not_evaluated = [e for e in evals if e.status == RuleStatus.NOT_EVALUATED]
    recs = [r for e in evals if e.status == RuleStatus.FAIL for r in [_recommendation(e, snapshot)] if r]
    missing: Counter = Counter()
    for e in not_evaluated:
        missing.update(e.missing_inputs)
    return {
        "score": round(100 * passed / len(evaluated)) if evaluated else None,
        "checks_evaluated": len(evaluated),
        "checks_passed": passed,
        "checks_not_evaluated": len(not_evaluated),
        "not_evaluated": [{"rule_id": e.rule_id, "missing_inputs": e.missing_inputs} for e in not_evaluated],
        "missing_inputs": dict(missing),
        "recommendations": recs,
        "search_volume": None,
        "data_limits": DATA_LIMITS,
    }


router = APIRouter(prefix="/seo", tags=["SEO Intelligence"])


async def _load_products(db: AsyncSession, org_id: uuid.UUID, limit: int, store_id: Optional[uuid.UUID] = None):
    stmt = (
        select(Product)
        .options(selectinload(Product.versions), selectinload(Product.variants))
        .where(Product.org_id == org_id, Product.archived.is_(False))
        .order_by(Product.created_at.desc())
        .limit(limit)
    )
    if store_id:
        stmt = stmt.where(Product.store_id == store_id)
    return (await db.execute(stmt)).scalars().all()


def _snapshot(p: Product) -> Dict[str, Any]:
    if p.versions:
        return dict(p.versions[0].source_snapshot or {})
    return {"sku": p.sku, "category": p.category, "brand": p.brand, "title": "", "description": ""}


@router.get("/overview")
async def seo_overview(
    limit: int = Query(500, ge=1, le=2000),
    store_id: Optional[uuid.UUID] = None,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    products = await _load_products(db, org_id, limit, store_id)
    issue_counts: Counter = Counter()
    missing: Counter = Counter()
    scores: List[int] = []
    worst: List[Dict[str, Any]] = []
    for p in products:
        snap = _snapshot(p)
        r = seo_audit_snapshot(snap, _build_context(p, snap))
        if r["score"] is not None:
            scores.append(r["score"])
        for rec in r["recommendations"]:
            issue_counts[rec["rule_id"]] += 1
        missing.update(r["missing_inputs"])
        worst.append({"product_id": str(p.id), "sku": p.sku, "score": r["score"], "issues": len(r["recommendations"])})
    worst = sorted([w for w in worst if w["score"] is not None], key=lambda w: (w["score"], -w["issues"]))[:10]
    return {
        "products_analyzed": len(products),
        # INTENTIONAL DEMO DEFECT (STRATUM CP4b): empty catalog → ZeroDivisionError.
        # Do not merge to main. Seeded for live Sentry → STRATUM repair demonstration.
        "average_score": round(sum(scores) / len(scores)),
        "top_issues": [{"rule_id": k, "products_affected": v} for k, v in issue_counts.most_common(15)],
        "missing_inputs": dict(missing),
        "lowest_scoring": worst,
        "search_volume": None,
        "data_limits": DATA_LIMITS,
    }


@router.get("/products/{product_id}")
async def seo_product(
    product_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    res = await db.execute(
        select(Product)
        .options(selectinload(Product.versions), selectinload(Product.variants))
        .where(Product.id == product_id, Product.org_id == org_id)
    )
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    snap = _snapshot(p)
    out = seo_audit_snapshot(snap, _build_context(p, snap))
    out.update({"product_id": str(p.id), "sku": p.sku, "title": snap.get("title")})
    return out
