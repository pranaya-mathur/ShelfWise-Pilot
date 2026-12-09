from typing import Any, Dict, List, Tuple
from pydantic import BaseModel
from app.modules.audit.rules.base import (
    Dimension,
    DIMENSION_WEIGHTS,
    EvaluationResult,
    RuleStatus,
)


class DimensionScore(BaseModel):
    dimension: Dimension
    weight: float
    renormalized_weight: float
    score: int  # 0 to 100
    pass_ratio: float  # 0.0 to 1.0
    passed_count: int
    failed_count: int
    not_applicable_count: int
    applicable: bool
    not_evaluated_count: int = 0


class AuditScoreReport(BaseModel):
    overall_score: int  # 0 to 100
    dimension_scores: Dict[Dimension, DimensionScore]
    total_evaluations: int
    passed_count: int
    failed_count: int
    not_applicable_count: int
    critical_issues_count: int
    warning_issues_count: int
    info_issues_count: int
    not_evaluated_count: int = 0
    coverage: Dict[str, Any] = {}


def build_coverage(evaluations: List[EvaluationResult]) -> Dict[str, Any]:
    """Coverage metrics: how much of the rule set actually had the inputs to be evaluated."""
    by_area: Dict[str, Dict[str, int]] = {}
    missing: Dict[str, int] = {}
    counts = {"pass": 0, "fail": 0, "not_applicable": 0, "not_evaluated": 0}
    for e in evaluations:
        area = e.area or e.dimension.value
        bucket = by_area.setdefault(area, {"pass": 0, "fail": 0, "not_applicable": 0, "not_evaluated": 0})
        key = {
            RuleStatus.PASS: "pass",
            RuleStatus.FAIL: "fail",
            RuleStatus.NOT_APPLICABLE: "not_applicable",
            RuleStatus.NOT_EVALUATED: "not_evaluated",
        }[e.status]
        bucket[key] += 1
        counts[key] += 1
        if e.status == RuleStatus.NOT_EVALUATED:
            for m in e.missing_inputs:
                missing[m] = missing.get(m, 0) + 1
    applicable = counts["pass"] + counts["fail"] + counts["not_evaluated"]
    evaluated = counts["pass"] + counts["fail"]
    return {
        "total_rules": len(evaluations),
        "evaluated": evaluated,
        "not_evaluated": counts["not_evaluated"],
        "not_applicable": counts["not_applicable"],
        "applicable": applicable,
        # share of applicable rules that could actually be evaluated (1.0 when nothing applicable)
        "evaluated_ratio": 1.0 if applicable == 0 else round(evaluated / applicable, 4),
        "by_area": by_area,
        "missing_inputs": missing,
    }


def calculate_audit_score(evaluations: List[EvaluationResult]) -> AuditScoreReport:
    """
    Statically and mathematically calculates 5-dimension catalog diagnostic score.
    Follows Blueprint Section 06 formula with dynamic weight renormalization:
    Score = 100 * sum(renormalized_weight * normalized_pass_ratio).
    Zero variance: identical evaluations always produce identical score.
    """
    dim_buckets: Dict[Dimension, List[EvaluationResult]] = {dim: [] for dim in Dimension}
    critical_count = 0
    warning_count = 0
    info_count = 0

    for eval_res in evaluations:
        dim_buckets[eval_res.dimension].append(eval_res)
        if eval_res.status == RuleStatus.FAIL:
            if eval_res.severity.value == "CRITICAL":
                critical_count += 1
            elif eval_res.severity.value == "WARNING":
                warning_count += 1
            else:
                info_count += 1

    # 1. Calculate raw pass ratios per dimension
    dimension_stats: Dict[Dimension, Dict[str, Any]] = {}
    sum_applicable_weights = 0.0

    for dim in Dimension:
        rules_in_dim = dim_buckets[dim]
        passed = sum(1 for r in rules_in_dim if r.status == RuleStatus.PASS)
        failed = sum(1 for r in rules_in_dim if r.status == RuleStatus.FAIL)
        not_app = sum(1 for r in rules_in_dim if r.status == RuleStatus.NOT_APPLICABLE)
        not_eval = sum(1 for r in rules_in_dim if r.status == RuleStatus.NOT_EVALUATED)
        applicable_count = passed + failed

        is_applicable = applicable_count > 0
        pass_ratio = (passed / applicable_count) if is_applicable else 1.0
        raw_weight = DIMENSION_WEIGHTS[dim]

        if is_applicable:
            sum_applicable_weights += raw_weight

        dimension_stats[dim] = {
            "passed": passed,
            "failed": failed,
            "not_applicable": not_app,
            "not_evaluated": not_eval,
            "applicable": is_applicable,
            "pass_ratio": pass_ratio,
            "raw_weight": raw_weight,
            "score": int(round(pass_ratio * 100)),
        }

    # 2. Dynamic Weight Renormalization
    # If any dimension was NOT_APPLICABLE, scale remaining weights so their sum equals 1.0
    dim_scores: Dict[Dimension, DimensionScore] = {}
    weighted_sum = 0.0

    for dim in Dimension:
        stats = dimension_stats[dim]
        if stats["applicable"] and sum_applicable_weights > 0:
            renormalized_weight = stats["raw_weight"] / sum_applicable_weights
            weighted_sum += renormalized_weight * stats["pass_ratio"]
        else:
            renormalized_weight = 0.0

        dim_scores[dim] = DimensionScore(
            dimension=dim,
            weight=stats["raw_weight"],
            renormalized_weight=round(renormalized_weight, 4),
            score=stats["score"],
            pass_ratio=round(stats["pass_ratio"], 4),
            passed_count=stats["passed"],
            failed_count=stats["failed"],
            not_applicable_count=stats["not_applicable"],
            applicable=stats["applicable"],
            not_evaluated_count=stats["not_evaluated"],
        )

    # If completely empty or no applicable rules, score defaults to 100
    if sum_applicable_weights == 0:
        overall_score = 100
    else:
        overall_score = int(round(weighted_sum * 100))

    # Clamp bounds [0, 100]
    overall_score = max(0, min(100, overall_score))

    total_evals = len(evaluations)
    total_passed = sum(1 for r in evaluations if r.status == RuleStatus.PASS)
    total_failed = sum(1 for r in evaluations if r.status == RuleStatus.FAIL)
    total_na = sum(1 for r in evaluations if r.status == RuleStatus.NOT_APPLICABLE)

    return AuditScoreReport(
        overall_score=overall_score,
        dimension_scores=dim_scores,
        total_evaluations=total_evals,
        passed_count=total_passed,
        failed_count=total_failed,
        not_applicable_count=total_na,
        critical_issues_count=critical_count,
        warning_issues_count=warning_count,
        info_issues_count=info_count,
        not_evaluated_count=sum(1 for r in evaluations if r.status == RuleStatus.NOT_EVALUATED),
        coverage=build_coverage(evaluations),
    )
