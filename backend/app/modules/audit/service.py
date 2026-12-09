import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.audit.models import AuditRun, AuditResult, Issue
from app.modules.audit.rules.base import Dimension, EvaluationResult, RuleStatus
from app.modules.audit.rules.registry import rule_registry
from app.modules.audit.rules.ruleset import (
    RULE_SET_VERSION_V1,
    RULE_SET_VERSION_V2,
    UnknownRuleSetVersion,
    evaluate_v2,
    normalize_version,
    resolved_pack,
)
from app.modules.audit.scoring import AuditScoreReport, calculate_audit_score
from app.modules.catalog.models import Product, ProductVersion
from app.modules.identity.tenancy import require_optional_store_for_org


def audit_snapshot_sync(
    snapshot: Dict[str, Any],
    rule_set_version: str = RULE_SET_VERSION_V1,
    context: Optional[Dict[str, Any]] = None,
) -> Tuple[AuditScoreReport, List[EvaluationResult]]:
    """
    Synchronously evaluate snapshot against a pinned rule set (v1.0.0 legacy, v2.0.0 packs).
    Pure mathematical deterministic audit with zero external dependencies.
    """
    version = normalize_version(rule_set_version)
    if version == RULE_SET_VERSION_V2:
        evaluations_v2 = evaluate_v2(snapshot, context)
        return calculate_audit_score(evaluations_v2), evaluations_v2

    category = snapshot.get("category")
    evaluations: List[EvaluationResult] = []

    for rule in rule_registry.get_all_rules():
        if not rule.is_applicable(category):
            evaluations.append(
                EvaluationResult(
                    rule_id=rule.rule_id,
                    dimension=rule.dimension,
                    status=RuleStatus.NOT_APPLICABLE,
                    severity=rule.severity,
                    field_path="attributes",
                    evidence="Not applicable to category",
                    message="Rule does not apply to this category.",
                    rule_version=rule.version,
                )
            )
            continue

        result = rule.evaluate(snapshot)
        evaluations.append(result)

    report = calculate_audit_score(evaluations)
    return report, evaluations


def _variant_dicts(product: Product) -> Optional[List[Dict[str, Any]]]:
    """Persisted variant rows as rule-engine dicts (None when the product has no variant rows)."""
    rows = list(getattr(product, "variants", None) or [])
    if not rows:
        return None
    out: List[Dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "sku": r.sku,
                "barcode": getattr(r, "barcode", None),
                "title": getattr(r, "title", None),
                "price": str(r.price) if getattr(r, "price", None) is not None else None,
                "compare_at_price": str(r.compare_at_price) if getattr(r, "compare_at_price", None) is not None else None,
                "option_values": getattr(r, "option_values", None) or {},
                "availability": getattr(r, "availability", None),
            }
        )
    return out


def _build_context(
    product: Product, snapshot: Dict[str, Any], brand_policy: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    ctx: Dict[str, Any] = {}
    if brand_policy:
        ctx["brand_policy"] = brand_policy
    variants = _variant_dicts(product)
    if variants is not None:
        ctx["variants"] = variants
    if product.category and not snapshot.get("category"):
        ctx["category"] = product.category
    return ctx


def _compact_coverage(report: AuditScoreReport, evaluations: List[EvaluationResult]) -> Dict[str, Any]:
    cov = dict(report.coverage)
    cov["not_evaluated_rules"] = [
        {"rule_id": e.rule_id, "missing_inputs": e.missing_inputs}
        for e in evaluations
        if e.status == RuleStatus.NOT_EVALUATED
    ]
    return cov


def _merge_coverage(agg: Dict[str, Any], cov: Dict[str, Any]) -> None:
    for k in ("total_rules", "evaluated", "not_evaluated", "not_applicable", "applicable"):
        agg[k] = agg.get(k, 0) + int(cov.get(k, 0))
    by_area = agg.setdefault("by_area", {})
    for area, b in (cov.get("by_area") or {}).items():
        t = by_area.setdefault(area, {"pass": 0, "fail": 0, "not_applicable": 0, "not_evaluated": 0})
        for kk in t:
            t[kk] += int(b.get(kk, 0))
    mi = agg.setdefault("missing_inputs", {})
    for name, n in (cov.get("missing_inputs") or {}).items():
        mi[name] = mi.get(name, 0) + int(n)


async def execute_audit_run(
    db: AsyncSession,
    org_id: uuid.UUID,
    store_id: Optional[uuid.UUID] = None,
    product_ids: Optional[List[uuid.UUID]] = None,
    rule_set_version: Optional[str] = RULE_SET_VERSION_V1,
) -> AuditRun:
    """
    Executes a deterministic audit across product versions in the organization.
    Saves AuditRun, AuditResult, and Issue records to PostgreSQL.
    """
    try:
        rule_set_version = normalize_version(rule_set_version)
    except UnknownRuleSetVersion as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail=str(exc))

    # AUD-003: a supplied store_id must belong to this organization (404 otherwise).
    await require_optional_store_for_org(db, org_id, store_id)

    # 1. Fetch products and their latest version
    DUMMY_SWAGGER_UUID = uuid.UUID("3fa85f64-5717-4562-b3fc-2c963f66afa6")
    stmt = (
        select(Product)
        .options(selectinload(Product.versions), selectinload(Product.variants))
        .where(Product.org_id == org_id, Product.archived.is_(False))
    )
    if store_id and store_id != DUMMY_SWAGGER_UUID:
        stmt = stmt.where(Product.store_id == store_id)
    if product_ids:
        filtered_ids = [pid for pid in product_ids if pid != DUMMY_SWAGGER_UUID]
        if filtered_ids:
            stmt = stmt.where(Product.id.in_(filtered_ids))

    res = await db.execute(stmt)
    products = res.scalars().all()

    # SW-009: Empty catalogs must produce honest empty audit results.
    # Demo fixtures are only created via the explicit seed endpoint.

    # 2. Initialize AuditRun record
    audit_run = AuditRun(
        id=uuid.uuid4(),
        org_id=org_id,
        rule_set_version=rule_set_version,
        status="RUNNING",
        summary_scores={},
    )
    db.add(audit_run)
    await db.flush()

    total_products = len(products)
    if total_products == 0:
        audit_run.status = "COMPLETED"
        audit_run.summary_scores = {
            "overall_score": 0,
            "items_evaluated": 0,
            "descriptions_to_review": 0,
            "missing_specifications": 0,
            "score_distribution": {"poor_0_40": 0, "fair_41_70": 0, "good_71_100": 0},
            "dimension_scores": {dim.value: 0 for dim in Dimension},
            "issues_summary": {"critical": 0, "warning": 0, "info": 0},
        }
        await db.commit()
        await db.refresh(audit_run)
        return audit_run

    total_score_sum = 0
    dim_sums: Dict[str, float] = {dim.value: 0.0 for dim in Dimension}
    dist_poor = 0
    dist_fair = 0
    dist_good = 0
    total_critical = 0
    total_warning = 0
    total_info = 0
    descriptions_to_review = 0
    missing_specifications = 0
    coverage_agg: Dict[str, Any] = {}
    pack_counts: Dict[str, int] = {}
    policy_by_store: Dict[Optional[uuid.UUID], Optional[Dict[str, Any]]] = {}
    now_ts = datetime.now(timezone.utc)

    for product in products:
        # Get latest version or construct minimal snapshot
        version = product.versions[0] if product.versions else None
        if version:
            snapshot = version.source_snapshot
            version_id = version.id
        else:
            snapshot = {
                "sku": product.sku,
                "category": product.category,
                "title": "",
                "description": "",
            }
            # Fallback: create initial version if none exists
            version = ProductVersion(
                product_id=product.id,
                version_seq=1,
                source_snapshot=snapshot,
                checksum="0" * 64,
                origin="audit_auto_init",
            )
            db.add(version)
            await db.flush()
            version_id = version.id

        # Run deterministic evaluation
        context = None
        if rule_set_version == RULE_SET_VERSION_V2:
            if product.store_id not in policy_by_store:
                from app.modules.knowledge.policy import resolve_effective_policy

                policy_by_store[product.store_id] = await resolve_effective_policy(
                    db, org_id=org_id, store_id=product.store_id
                )
            context = _build_context(product, snapshot, policy_by_store[product.store_id])
        score_report, evaluations = audit_snapshot_sync(snapshot, rule_set_version, context)

        # Dimension score dictionary for DB JSONB
        dim_scores_dict = {
            dim.value: {
                "score": score_report.dimension_scores[dim].score,
                "passed": score_report.dimension_scores[dim].passed_count,
                "failed": score_report.dimension_scores[dim].failed_count,
            }
            for dim in Dimension
        }

        # Create AuditResult record
        audit_result = AuditResult(
            id=uuid.uuid4(),
            audit_run_id=audit_run.id,
            product_version_id=version_id,
            score=score_report.overall_score,
            dimension_scores=dim_scores_dict,
            pack=resolved_pack(snapshot, context) if rule_set_version == RULE_SET_VERSION_V2 else None,
            coverage=_compact_coverage(score_report, evaluations) if rule_set_version == RULE_SET_VERSION_V2 else None,
        )
        db.add(audit_result)
        await db.flush()

        # Create Issue records for failing evaluations
        has_desc_issue = False
        has_spec_issue = False

        for eval_res in evaluations:
            if eval_res.status == RuleStatus.FAIL:
                issue = Issue(
                    id=uuid.uuid4(),
                    audit_result_id=audit_result.id,
                    rule_id=eval_res.rule_id,
                    field_path=eval_res.field_path,
                    severity=eval_res.severity.value,
                    evidence=eval_res.evidence,
                    message=eval_res.message,
                )
                db.add(issue)

                if "description" in eval_res.field_path or "title" in eval_res.field_path:
                    has_desc_issue = True
                if "attributes" in eval_res.field_path or "category" in eval_res.field_path:
                    has_spec_issue = True

        if has_desc_issue:
            descriptions_to_review += 1
        if has_spec_issue:
            missing_specifications += 1

        # Tally metrics
        score = score_report.overall_score
        total_score_sum += score
        if score <= 40:
            dist_poor += 1
        elif score <= 70:
            dist_fair += 1
        else:
            dist_good += 1

        _merge_coverage(coverage_agg, score_report.coverage)
        if audit_result.pack:
            pack_counts[audit_result.pack] = pack_counts.get(audit_result.pack, 0) + 1
        product.latest_quality_score = float(score)
        product.latest_issue_count = int(
            score_report.critical_issues_count + score_report.warning_issues_count + score_report.info_issues_count
        )
        product.last_audited_at = now_ts

        total_critical += score_report.critical_issues_count
        total_warning += score_report.warning_issues_count
        total_info += score_report.info_issues_count

        for dim in Dimension:
            dim_sums[dim.value] += score_report.dimension_scores[dim].score

    # 3. Finalize AuditRun Summary
    avg_score = int(round(total_score_sum / total_products))
    avg_dim_scores = {
        dim_val: int(round(dim_sums[dim_val] / total_products))
        for dim_val in dim_sums
    }

    applicable = coverage_agg.get("applicable", 0)
    coverage_agg["evaluated_ratio"] = (
        round(coverage_agg.get("evaluated", 0) / applicable, 4) if applicable else 1.0
    )
    audit_run.status = "COMPLETED"
    audit_run.summary_scores = {
        "rule_set_version": rule_set_version,
        "coverage": coverage_agg,
        "pack_distribution": pack_counts,
        "overall_score": avg_score,
        "items_evaluated": total_products,
        "descriptions_to_review": descriptions_to_review,
        "missing_specifications": missing_specifications,
        "score_distribution": {
            "poor_0_40": dist_poor,
            "fair_41_70": dist_fair,
            "good_71_100": dist_good,
        },
        "dimension_scores": avg_dim_scores,
        "issues_summary": {
            "critical": total_critical,
            "warning": total_warning,
            "info": total_info,
        },
    }

    await db.commit()
    await db.refresh(audit_run)
    return audit_run

