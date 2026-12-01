"""Deterministic opportunity scorer with explainable components (SW-048).

Default weights 30/25/15/10/10/10. Missing components are renormalized.
Confidence is separate from priority. Critical policy issues bypass commercial ranking.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.modules.opportunity.models import DEFAULT_WEIGHTS

ALGORITHM_VERSION = "v1.0.0"


@dataclass
class SignalBundle:
    quality_score: Optional[float] = None  # 0-100
    issue_count: int = 0
    critical_policy: bool = False
    revenue_sum: Optional[float] = None
    competitor_gap: bool = False
    competitor_price_disadvantage: bool = False
    visual_issues: int = 0
    visual_mismatch: bool = False
    evidence_conflicts: int = 0
    open_monitoring_alerts: int = 0


@dataclass
class ScoreResult:
    score: float
    priority: str
    confidence: float
    components: Dict[str, Any] = field(default_factory=dict)
    explanation: str = ""
    policy_bypass: bool = False
    algorithm_version: str = ALGORITHM_VERSION
    recommendations: List[Dict[str, Any]] = field(default_factory=list)


def _component_catalog_quality(signals: SignalBundle) -> Optional[float]:
    if signals.quality_score is None and signals.issue_count == 0:
        return None
    # Higher opportunity when quality is low / issues high
    q = signals.quality_score if signals.quality_score is not None else 50.0
    base = max(0.0, min(100.0, 100.0 - q))
    issue_boost = min(40.0, signals.issue_count * 8.0)
    return min(100.0, base * 0.7 + issue_boost)


def _component_commercial(signals: SignalBundle) -> Optional[float]:
    if signals.revenue_sum is None:
        return None
    # Higher revenue + issues = higher commercial opportunity
    if signals.revenue_sum <= 0:
        return 15.0  # known zero revenue — low but present
    # log-ish scale without numpy
    import math

    return min(100.0, 20.0 + math.log10(signals.revenue_sum + 1) * 25.0)


def _component_competitor(signals: SignalBundle) -> Optional[float]:
    if not signals.competitor_gap and not signals.competitor_price_disadvantage:
        return None
    score = 0.0
    if signals.competitor_gap:
        score += 55.0
    if signals.competitor_price_disadvantage:
        score += 45.0
    return min(100.0, score)


def _component_visual(signals: SignalBundle) -> Optional[float]:
    if signals.visual_issues == 0 and not signals.visual_mismatch:
        return None
    return min(100.0, signals.visual_issues * 25.0 + (40.0 if signals.visual_mismatch else 0.0))


def _component_evidence(signals: SignalBundle) -> Optional[float]:
    if signals.evidence_conflicts <= 0:
        return None
    return min(100.0, signals.evidence_conflicts * 35.0)


def _component_monitoring(signals: SignalBundle) -> Optional[float]:
    if signals.open_monitoring_alerts <= 0:
        return None
    return min(100.0, signals.open_monitoring_alerts * 30.0)


COMPONENT_FNS = {
    "catalog_quality": _component_catalog_quality,
    "commercial_impact": _component_commercial,
    "competitor_gap": _component_competitor,
    "visual_issues": _component_visual,
    "evidence_conflicts": _component_evidence,
    "monitoring_alerts": _component_monitoring,
}


def score_opportunity(
    signals: SignalBundle,
    weights: Optional[Dict[str, float]] = None,
) -> ScoreResult:
    weights = dict(weights or DEFAULT_WEIGHTS)
    raw: Dict[str, Optional[float]] = {k: fn(signals) for k, fn in COMPONENT_FNS.items()}
    present = {k: v for k, v in raw.items() if v is not None}
    if not present:
        return ScoreResult(
            score=0.0,
            priority="LOW",
            confidence=0.2,
            components={"available": {}, "missing": list(raw.keys()), "weights_used": {}},
            explanation="No opportunity signals available for this product.",
            recommendations=[],
        )

    # Renormalize weights over present components
    w_sum = sum(float(weights.get(k, 0)) for k in present)
    if w_sum <= 0:
        w_sum = float(len(present))
        norm_w = {k: 1.0 for k in present}
    else:
        norm_w = {k: float(weights.get(k, 0)) / w_sum for k in present}

    blended = sum(norm_w[k] * present[k] for k in present)
    confidence = round(0.35 + 0.65 * (len(present) / len(COMPONENT_FNS)), 4)

    policy_bypass = bool(signals.critical_policy)
    if policy_bypass:
        # Critical policy issues bypass commercial ranking — force top priority
        priority = "CRITICAL"
        blended = max(blended, 90.0)
        confidence = max(confidence, 0.9)
    elif blended >= 75:
        priority = "HIGH"
    elif blended >= 45:
        priority = "MEDIUM"
    else:
        priority = "LOW"

    parts = [f"{k}={present[k]:.1f}(w={norm_w[k]:.2f})" for k in sorted(present)]
    explanation = (
        f"Opportunity score {blended:.1f} from {', '.join(parts)}. "
        f"Confidence {confidence:.2f} reflects {len(present)}/{len(COMPONENT_FNS)} signal families."
    )
    if policy_bypass:
        explanation += " Critical policy issue bypasses commercial ranking."

    recs = _recommendations(signals, priority)
    return ScoreResult(
        score=round(blended, 4),
        priority=priority,
        confidence=confidence,
        components={
            "scores": present,
            "missing": [k for k, v in raw.items() if v is None],
            "weights_used": norm_w,
            "default_weights": DEFAULT_WEIGHTS,
        },
        explanation=explanation,
        policy_bypass=policy_bypass,
        recommendations=recs,
    )


def _recommendations(signals: SignalBundle, priority: str) -> List[Dict[str, Any]]:
    recs: List[Dict[str, Any]] = []
    if signals.critical_policy or (signals.quality_score is not None and signals.quality_score < 60):
        recs.append({"action": "run_optimize", "route": "optimize", "reason": "Catalog quality opportunity"})
    if signals.evidence_conflicts > 0:
        recs.append({"action": "resolve_evidence", "route": "knowledge", "reason": "Evidence conflicts block grounding"})
    if signals.visual_issues or signals.visual_mismatch:
        recs.append({"action": "review_visual", "route": "visual", "reason": "Visual quality or consistency issues"})
    if signals.competitor_gap or signals.competitor_price_disadvantage:
        recs.append({"action": "review_competitors", "route": "competitors", "reason": "Competitor gap or price disadvantage"})
    if priority in ("HIGH", "CRITICAL"):
        recs.append({"action": "queue_review", "route": "review", "reason": "High-priority opportunity needs decision"})
    return recs
