"""Versioned rule-set resolution and evaluation (v1.0.0 legacy + v2.0.0)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.modules.audit.rules.base import BaseRule, EvaluationResult, RuleStatus
from app.modules.audit.rules.v2 import RULE_SET_VERSION_V2
from app.modules.audit.rules.v2.packs import pack_rule_specs, resolve_pack
from app.modules.audit.rules.v2.rules import RuleSpec, common_rule_specs
from app.modules.audit.rules.v2.view import ProductView

RULE_SET_VERSION_V1 = "v1.0.0"
SUPPORTED_VERSIONS = (RULE_SET_VERSION_V1, RULE_SET_VERSION_V2)


class UnknownRuleSetVersion(ValueError):
    pass


def normalize_version(version: Optional[str]) -> str:
    v = (version or RULE_SET_VERSION_V1).strip()
    if v not in SUPPORTED_VERSIONS:
        raise UnknownRuleSetVersion(f"Unknown rule_set_version '{v}'. Supported: {', '.join(SUPPORTED_VERSIONS)}")
    return v


_V2_SPECS: Optional[List[RuleSpec]] = None


def v2_specs() -> List[RuleSpec]:
    global _V2_SPECS
    if _V2_SPECS is None:
        specs = common_rule_specs() + pack_rule_specs()
        ids = [s.rule_id for s in specs]
        assert len(ids) == len(set(ids)), "duplicate v2 rule ids"
        _V2_SPECS = specs
    return _V2_SPECS


def register_v2_extra(spec: RuleSpec) -> None:
    """Hook used by later batches (e.g. brand-policy rules) to extend v2."""
    specs = v2_specs()
    if spec.rule_id not in {s.rule_id for s in specs}:
        specs.append(spec)


def evaluate_v2(snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> List[EvaluationResult]:
    view = ProductView(snapshot, context)
    pack = resolve_pack(view)
    results: List[EvaluationResult] = []
    for spec in v2_specs():
        if spec.pack and spec.pack != pack:
            results.append(
                EvaluationResult(
                    rule_id=spec.rule_id,
                    dimension=spec.dimension,
                    status=RuleStatus.NOT_APPLICABLE,
                    severity=spec.severity,
                    field_path="category",
                    evidence=f"Pack '{spec.pack}' does not apply (resolved pack: {pack}).",
                    message="Rule belongs to a different category pack.",
                    rule_version=RULE_SET_VERSION_V2,
                    area=spec.area,
                    pack=spec.pack,
                )
            )
            continue
        try:
            out = spec.fn(view)
        except Exception as exc:  # a broken rule must never silently pass
            results.append(
                EvaluationResult(
                    rule_id=spec.rule_id,
                    dimension=spec.dimension,
                    status=RuleStatus.NOT_EVALUATED,
                    severity=spec.severity,
                    field_path="rule",
                    evidence=f"rule_error:{type(exc).__name__}",
                    message="Rule raised an error and was not evaluated.",
                    rule_version=RULE_SET_VERSION_V2,
                    area=spec.area,
                    pack=spec.pack,
                    missing_inputs=["rule_error"],
                )
            )
            continue
        results.append(
            EvaluationResult(
                rule_id=spec.rule_id,
                dimension=spec.dimension,
                status=out.status,
                severity=spec.severity,
                field_path=out.field_path,
                evidence=out.evidence or "",
                message=out.message,
                rule_version=RULE_SET_VERSION_V2,
                area=spec.area,
                pack=spec.pack,
                missing_inputs=out.missing,
            )
        )
    return results


def resolved_pack(snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> str:
    return resolve_pack(ProductView(snapshot, context))
