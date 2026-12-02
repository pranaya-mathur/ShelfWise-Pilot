"""
Multi-stage validation gates for AI suggestions (SW-001 / SW-002 / SW-003).

Gate 3: every technical metric is validated independently with unit canonicalization.
Gate 4: claim-level grounding against nested attributes (not mere key presence).
Shared validate_field_texts() revalidates human edits before changeset creation.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from pydantic import ValidationError

from app.modules.generation.field_registry import check_field_constraints, get_capability
from app.modules.generation.schemas import FieldProposal, SuggestionStructuredOutput

BANNED_KEYWORDS = [
    "replica",
    "counterfeit",
    "knockoff",
    "knock-off",
    "fake",
    "first copy",
    "unauthorized reproduction",
    "100% cure",
    "miracle cure",
    "guaranteed forever",
    "risk free miracle",
    "best on the market guaranteed",
]

# Untrusted marketing copy — must not ground technical claims (aligns with prompt boundary).
# Metric canonicalisation, unit equivalence and attribute resolution live in claim_grounding so
# Gate 3 and Gate 4 can never disagree about what a token means.
from app.modules.generation.claim_grounding import (  # noqa: E402
    ATTR_ALIASES,
    METRIC_PATTERN,
    UNIT_ALIASES,
    UNTRUSTED_CORPUS_KEYS,
    _canonicalize_metric,
    contains_output_injection,
    extract_metric_tokens,
    is_injection_like,
    metric_token as _metric_token,
    resolve_attribute,
)


def _flatten_verified_values(
    snapshot: Dict[str, Any],
    *,
    exclude_keys: Iterable[str] = UNTRUSTED_CORPUS_KEYS,
) -> List[str]:
    excluded = set(exclude_keys)
    values: List[str] = []

    def _walk(obj: Any, path_key: Optional[str] = None) -> None:
        if path_key and path_key.lower() in excluded:
            return
        if obj is None:
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                key_l = str(k).lower()
                if key_l in excluded:
                    continue
                _walk(v, key_l)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item, path_key)
        else:
            if not is_injection_like(obj):  # instruction-like source text is never evidence
                values.append(str(obj))

    _walk(snapshot)
    return values


def build_verified_metric_corpus(snapshot: Dict[str, Any]) -> Set[str]:
    tokens: Set[str] = set()
    for val in _flatten_verified_values(snapshot):
        tokens |= extract_metric_tokens(val)
    return tokens


class MultiStageValidationEngine:
    """
    Multi-stage hard validation and schema enforcement gates.
    """

    @staticmethod
    def _normalize_list_proposals(raw_output: Any) -> Any:
        """Models often return list-type fields (bullets, tags) as a JSON array.
        The schema expects a string, so join arrays with newlines (the format
        parse_list_value already understands) instead of blocking the suggestion."""
        if not isinstance(raw_output, dict) or not isinstance(raw_output.get("proposals"), list):
            return raw_output
        fixed = []
        for p in raw_output["proposals"]:
            if isinstance(p, dict) and isinstance(p.get("proposed_text"), list):
                p = {**p, "proposed_text": "\n".join(str(i).strip() for i in p["proposed_text"] if str(i).strip())}
            fixed.append(p)
        return {**raw_output, "proposals": fixed}

    @classmethod
    def validate_suggestion(
        cls,
        raw_output: Dict[str, Any],
        source_snapshot: Dict[str, Any],
        brand_policy: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        gate_results: Dict[str, Dict[str, Any]] = {}
        rejection_reasons: List[str] = []
        claim_evidence: List[Dict[str, Any]] = []

        parsed_output: Optional[SuggestionStructuredOutput] = None
        raw_output = cls._normalize_list_proposals(raw_output)
        try:
            parsed_output = SuggestionStructuredOutput.model_validate(raw_output)
            gate_results["gate_1_schema"] = {
                "passed": True,
                "message": "Output conforms strictly to SuggestionStructuredOutput schema",
                "proposals_count": len(parsed_output.proposals),
            }
            # SW-024: per-field capability constraints (length / item limits) for expanded fields
            constraint_problems: List[str] = []
            for _p in parsed_output.proposals:
                constraint_problems.extend(check_field_constraints(_p.field, _p.proposed_text))
            if constraint_problems:
                gate_results["gate_1_schema"] = {
                    "passed": False,
                    "message": "Field capability constraints violated",
                    "violations": constraint_problems,
                }
                rejection_reasons.extend(constraint_problems)
                return {
                    "passed_all": False,
                    "status": "BLOCKED",
                    "gates": gate_results,
                    "reasons": rejection_reasons,
                    "claim_evidence": [],
                    "parsed_output": parsed_output.model_dump(),
                }
        except ValidationError as e:
            error_details = e.errors()
            rejection_reasons.append(
                f"SCHEMA_VALIDATION_FAILED: {error_details[0].get('msg', 'Invalid schema')}"
            )
            gate_results["gate_1_schema"] = {
                "passed": False,
                "message": f"Schema validation failed: {str(e)}",
                "errors": error_details,
            }
            return {
                "passed_all": False,
                "status": "BLOCKED",
                "gates": gate_results,
                "reasons": rejection_reasons,
                "claim_evidence": [],
                "parsed_output": None,
            }

        if not parsed_output.proposals:
            gate_results["gate_2_policy"] = {"passed": True, "message": "No proposals to audit"}
            gate_results["gate_3_entity_diff"] = {"passed": True, "message": "No proposals to audit"}
            gate_results["gate_4_grounding"] = {"passed": True, "message": "No proposals to audit"}
            return {
                "passed_all": True,
                "status": "VALIDATED",
                "gates": gate_results,
                "reasons": [],
                "claim_evidence": [],
                "parsed_output": parsed_output.model_dump(),
            }

        # Gate 2 — policy
        banned_found: List[str] = []
        for proposal in parsed_output.proposals:
            text_lower = proposal.proposed_text.lower()
            for term in BANNED_KEYWORDS:
                if re.search(r"\b" + re.escape(term) + r"\b", text_lower):
                    banned_found.append(f"Field '{proposal.field}' contains banned term: '{term}'")
            if contains_output_injection(proposal.proposed_text):
                banned_found.append(
                    f"Field '{proposal.field}' contains instruction-like (prompt-injection) content"
                )

        # SW-026: merchant brand policy (additive to, never replacing, the system rules above)
        policy_found: List[str] = []
        if brand_policy:
            from app.modules.knowledge.policy import policy_violations

            for proposal in parsed_output.proposals:
                policy_found.extend(policy_violations(proposal.field, proposal.proposed_text, brand_policy))
        policy_meta = (
            {
                "policy_version_id": str(brand_policy.get("policy_version_id")),
                "sources": brand_policy.get("sources"),
                "hash": brand_policy.get("hash"),
            }
            if brand_policy
            else None
        )

        if banned_found or policy_found:
            gate_results["gate_2_policy"] = {
                "passed": False,
                "message": "Policy violation: banned keywords detected" if banned_found else "Brand policy violation",
                "violations": banned_found + policy_found,
                "brand_policy": policy_meta,
            }
            rejection_reasons.extend(banned_found + policy_found)
        else:
            gate_results["gate_2_policy"] = {
                "passed": True,
                "message": "Passed banned keywords and policy assertions",
                "brand_policy": policy_meta,
            }

        # Gate 3 — metrics (every match independently)
        source_metric_tokens = build_verified_metric_corpus(source_snapshot)
        fabricated: List[Dict[str, str]] = []
        for proposal in parsed_output.proposals:
            for match in METRIC_PATTERN.finditer(proposal.proposed_text):
                claim = match.group(0)
                token = _metric_token(match.group("num"), match.group("unit"))
                if token not in source_metric_tokens:
                    fabricated.append(
                        {
                            "field": proposal.field,
                            "claim": claim,
                            "normalized": token,
                            "reason": "UNGROUNDED_METRIC",
                        }
                    )
                    rejection_reasons.append(
                        f"Field '{proposal.field}' introduced ungrounded metric: '{claim}'"
                    )

        if fabricated:
            gate_results["gate_3_entity_diff"] = {
                "passed": False,
                "message": "Hallucination detected: newly invented technical metrics not in source",
                "fabricated_entities": [f["claim"] for f in fabricated],
                "violations": fabricated,
            }
        else:
            gate_results["gate_3_entity_diff"] = {
                "passed": True,
                "message": "No fabricated metrics or ungrounded technical specs detected",
            }

        # Gate 4 — claim-level factual grounding (AUD-001)
        # Independently extract & verify each factual claim; do not trust model evidence alone.
        from app.modules.generation.claim_grounding import ground_proposal_text

        ungrounded: List[str] = []
        clarification_needed = False
        for proposal in parsed_output.proposals:
            evidence_items = list(proposal.evidence or [])
            support_names = list(proposal.supported_by or [])
            if evidence_items and not support_names:
                support_names = [e.attribute for e in evidence_items]

            grounding = ground_proposal_text(
                proposal.proposed_text,
                source_snapshot,
                declared_support=support_names,
                field_name=proposal.field,
            )
            claim_evidence.extend(grounding["claim_evidence"])
            if grounding["status"] == "BLOCKED":
                ungrounded.extend(grounding["reasons"])
            elif grounding["status"] == "CLARIFICATION_REQUIRED":
                clarification_needed = True
                ungrounded.extend(grounding["reasons"])

        if ungrounded:
            gate_results["gate_4_grounding"] = {
                "passed": False,
                "message": (
                    "Clarification required for uncertain factual claims"
                    if clarification_needed and not any(
                        "unsupported" in r.lower() or "contradict" in r.lower() for r in ungrounded
                    )
                    else "Ungrounded, contradictory, or ambiguous factual claims detected"
                ),
                "violations": ungrounded,
                "clarification_required": clarification_needed,
            }
            rejection_reasons.extend(ungrounded)
        else:
            gate_results["gate_4_grounding"] = {
                "passed": True,
                "message": "All factual claims independently verified against source attributes",
            }

        passed_all = (
            gate_results["gate_1_schema"]["passed"]
            and gate_results["gate_2_policy"]["passed"]
            and gate_results["gate_3_entity_diff"]["passed"]
            and gate_results["gate_4_grounding"]["passed"]
        )

        if passed_all:
            final_status = "PENDING_REVIEW"
        elif clarification_needed and gate_results["gate_1_schema"]["passed"] and gate_results["gate_2_policy"]["passed"] and gate_results["gate_3_entity_diff"]["passed"]:
            # Uncertain factual claims are not publishable — route to clarification
            final_status = "CLARIFICATION_REQUIRED"
        else:
            final_status = "BLOCKED"

        return {
            "passed_all": passed_all,
            "status": final_status,
            "gates": gate_results,
            "reasons": rejection_reasons,
            "claim_evidence": claim_evidence,
            "parsed_output": parsed_output.model_dump(),
        }

    @classmethod
    def validate_field_texts(
        cls,
        field_texts: Dict[str, str],
        source_snapshot: Dict[str, Any],
        *,
        supported_by: Optional[Dict[str, List[str]]] = None,
        approved_fields: Optional[Iterable[str]] = None,
        brand_policy: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Revalidate final effective field texts (AI or human-edited) using Gates 2–4.
        Used by review before changeset persistence (AUD-005 / SW-003).

        Does NOT invent fallback supporting attributes. Empty patches and
        unapproved mutation fields are rejected.
        """
        if not field_texts or not any(str(v).strip() for v in field_texts.values() if v is not None):
            return {
                "passed_all": False,
                "status": "BLOCKED",
                "gates": {
                    "gate_1_schema": {"passed": False, "message": "Empty patch rejected"},
                    "gate_2_policy": {"passed": False, "message": "Empty patch rejected"},
                    "gate_3_entity_diff": {"passed": False, "message": "Empty patch rejected"},
                    "gate_4_grounding": {"passed": False, "message": "Empty patch rejected"},
                },
                "reasons": ["EMPTY_PATCH: approved patch contains no field texts"],
                "claim_evidence": [],
                "parsed_output": None,
            }

        allowed = {f.lower().strip() for f in (approved_fields or field_texts.keys())}
        proposals = []
        unauthorized: List[str] = []
        for field, text in field_texts.items():
            field_l = field.lower().strip()
            if get_capability(field_l) is None:  # SW-024: registry-driven (title/description + expanded fields)
                unauthorized.append(field_l)
                continue
            if field_l not in allowed:
                unauthorized.append(field_l)
                continue
            if not text or not str(text).strip():
                continue
            # Only use explicitly provided support — never invent brand/sku fallbacks
            support = (supported_by or {}).get(field_l) or (supported_by or {}).get(field) or []
            resolved_support: List[str] = []
            for name in support:
                val, _ = resolve_attribute(source_snapshot, name)
                if val is not None:
                    resolved_support.append(name)
            proposals.append(
                {
                    "field": field_l,
                    "proposed_text": str(text).strip(),
                    "supported_by": resolved_support,
                    "rationale": "Human-edited or final effective patch revalidation",
                    "review_required": True,
                }
            )

        if unauthorized:
            return {
                "passed_all": False,
                "status": "BLOCKED",
                "gates": {
                    "gate_1_schema": {"passed": False, "message": "Unauthorized mutation fields"},
                    "gate_2_policy": {"passed": False, "message": "Unauthorized mutation fields"},
                    "gate_3_entity_diff": {"passed": False, "message": "Unauthorized mutation fields"},
                    "gate_4_grounding": {"passed": False, "message": "Unauthorized mutation fields"},
                },
                "reasons": [f"UNAUTHORIZED_FIELDS: {unauthorized}"],
                "claim_evidence": [],
                "parsed_output": None,
            }

        if not proposals:
            return {
                "passed_all": False,
                "status": "BLOCKED",
                "gates": {
                    "gate_1_schema": {"passed": False, "message": "Empty patch rejected"},
                    "gate_2_policy": {"passed": False, "message": "Empty patch rejected"},
                    "gate_3_entity_diff": {"passed": False, "message": "Empty patch rejected"},
                    "gate_4_grounding": {"passed": False, "message": "Empty patch rejected"},
                },
                "reasons": ["EMPTY_PATCH: no title/description texts to validate"],
                "claim_evidence": [],
                "parsed_output": None,
            }

        raw = {
            "product_version_id": "00000000-0000-0000-0000-000000000000",
            "proposals": proposals,
            "warnings": [],
        }
        return cls.validate_suggestion(raw, source_snapshot, brand_policy=brand_policy)

    @staticmethod
    def _build_source_corpus(source_snapshot: Dict[str, Any]) -> str:
        """Legacy helper retained for tests; prefers verified values only."""
        return " ".join(_flatten_verified_values(source_snapshot))
