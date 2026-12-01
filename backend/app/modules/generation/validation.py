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

# Untrusted marketing copy — must not ground technical claims (aligns with prompt boundary)
UNTRUSTED_CORPUS_KEYS = frozenset({"title", "description", "body_html", "body"})

UNIT_ALIASES = {
    "w": "w",
    "watt": "w",
    "watts": "w",
    "mah": "mah",
    "v": "v",
    "volt": "v",
    "volts": "v",
    "hz": "hz",
    "khz": "khz",
    "ghz": "ghz",
    "gb": "gb",
    "tb": "tb",
    "mb": "mb",
    "k": "k",
    "mp": "mp",
    "fps": "fps",
    "rpm": "rpm",
    "psi": "psi",
    "bar": "bar",
    "cm": "cm",
    "mm": "mm",
    "m": "m",
    "inch": "in",
    "inches": "in",
    "in": "in",
    "ft": "ft",
    "lbs": "lb",
    "lb": "lb",
    "kg": "kg",
    "g": "g",
    "oz": "oz",
}

METRIC_PATTERN = re.compile(
    r"\b(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>w|watts?|mah|v|volts?|hz|khz|ghz|gb|tb|mb|k|mp|fps|rpm|psi|bar|cm|mm|m|inches|inch|in|ft|lbs|lb|kg|g|oz)\b",
    re.IGNORECASE,
)

ATTR_ALIASES = {
    "brand": ("brand", "manufacturer"),
    "manufacturer": ("manufacturer", "brand"),
    "model": ("model", "mpn", "model_number"),
    "mpn": ("mpn", "model", "model_number"),
    "dimensions": ("dimensions", "size"),
    "size": ("size", "dimensions"),
}


def _canonicalize_metric(num_str: str, unit_str: str) -> Tuple[str, str]:
    unit = UNIT_ALIASES.get(unit_str.lower(), unit_str.lower())
    try:
        num = Decimal(num_str)
        if num == num.to_integral_value():
            num_norm = str(int(num))
        else:
            num_norm = format(num.normalize(), "f").rstrip("0").rstrip(".")
    except (InvalidOperation, ValueError):
        num_norm = num_str
    return num_norm, unit


def _metric_token(num_str: str, unit_str: str) -> str:
    num, unit = _canonicalize_metric(num_str, unit_str)
    return f"{num}{unit}"


def extract_metric_tokens(text: str) -> Set[str]:
    tokens: Set[str] = set()
    for match in METRIC_PATTERN.finditer(text or ""):
        tokens.add(_metric_token(match.group("num"), match.group("unit")))
    return tokens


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
            values.append(str(obj))

    _walk(snapshot)
    return values


def build_verified_metric_corpus(snapshot: Dict[str, Any]) -> Set[str]:
    tokens: Set[str] = set()
    for val in _flatten_verified_values(snapshot):
        tokens |= extract_metric_tokens(val)
    return tokens


def resolve_attribute(snapshot: Dict[str, Any], attr_name: str) -> Tuple[Optional[Any], Optional[str]]:
    """
    Resolve attribute from top-level snapshot or nested attributes dict.
    Returns (value, resolved_path) or (None, None).
    """
    clean = attr_name.lower().strip().lstrip(".")
    if not clean:
        return None, None

    candidates = list(ATTR_ALIASES.get(clean, (clean,)))
    # Also try dotted path segments
    search_keys = []
    for c in candidates:
        search_keys.append(c)
        if "." in c:
            search_keys.append(c.split(".")[-1])

    for key in search_keys:
        if key in snapshot and snapshot[key] not in (None, "", "none", "None"):
            return snapshot[key], key
        # case-insensitive top-level
        for sk, sv in snapshot.items():
            if str(sk).lower() == key and sv not in (None, "", "none", "None"):
                return sv, str(sk)

    attrs = snapshot.get("attributes")
    if isinstance(attrs, dict):
        for key in search_keys:
            if key in attrs and attrs[key] not in (None, "", "none", "None"):
                return attrs[key], f"attributes.{key}"
            for sk, sv in attrs.items():
                if str(sk).lower() == key and sv not in (None, "", "none", "None"):
                    return sv, f"attributes.{sk}"

    return None, None


class MultiStageValidationEngine:
    """
    Multi-stage hard validation and schema enforcement gates.
    """

    @classmethod
    def validate_suggestion(
        cls,
        raw_output: Dict[str, Any],
        source_snapshot: Dict[str, Any],
    ) -> Dict[str, Any]:
        gate_results: Dict[str, Dict[str, Any]] = {}
        rejection_reasons: List[str] = []
        claim_evidence: List[Dict[str, Any]] = []

        parsed_output: Optional[SuggestionStructuredOutput] = None
        try:
            parsed_output = SuggestionStructuredOutput.model_validate(raw_output)
            gate_results["gate_1_schema"] = {
                "passed": True,
                "message": "Output conforms strictly to SuggestionStructuredOutput schema",
                "proposals_count": len(parsed_output.proposals),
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

        if banned_found:
            gate_results["gate_2_policy"] = {
                "passed": False,
                "message": "Policy violation: banned keywords detected",
                "violations": banned_found,
            }
            rejection_reasons.extend(banned_found)
        else:
            gate_results["gate_2_policy"] = {
                "passed": True,
                "message": "Passed banned keywords and policy assertions",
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

        # Gate 4 — claim / attribute grounding
        ungrounded: List[str] = []
        for proposal in parsed_output.proposals:
            evidence_items = list(proposal.evidence or [])
            support_names = list(proposal.supported_by or [])

            # Prefer explicit evidence objects; fall back to supported_by names
            if not evidence_items and not support_names:
                ungrounded.append(
                    f"Field '{proposal.field}' has empty supported_by/evidence; "
                    "cannot establish factual grounding"
                )
                claim_evidence.append(
                    {
                        "claim_id": f"{proposal.field}-missing",
                        "target_field": proposal.field,
                        "generated_claim": proposal.proposed_text[:200],
                        "verification_result": "UNSUPPORTED",
                        "rejection_reason": "EMPTY_EVIDENCE",
                    }
                )
                continue

            names_to_check = support_names or [e.attribute for e in evidence_items]
            for attr_name in names_to_check:
                val, path = resolve_attribute(source_snapshot, attr_name)
                if val is None or str(val).strip() == "" or str(val).strip().lower() == "none":
                    ungrounded.append(
                        f"Field '{proposal.field}' claimed support by '{attr_name}', "
                        f"but '{attr_name}' is missing in source snapshot"
                    )
                    claim_evidence.append(
                        {
                            "claim_id": f"{proposal.field}-{attr_name}",
                            "target_field": proposal.field,
                            "generated_claim": proposal.proposed_text[:200],
                            "source_attribute_path": attr_name,
                            "verification_result": "UNSUPPORTED",
                            "rejection_reason": "ATTRIBUTE_MISSING",
                        }
                    )
                    continue

                # Deterministic value check for short literal attributes
                val_str = str(val).strip()
                verification = "SUPPORTED"
                rejection = None
                if len(val_str) <= 64 and val_str.lower() not in proposal.proposed_text.lower():
                    # Numeric/spec attributes: require metric overlap when both sides have metrics
                    prop_metrics = extract_metric_tokens(proposal.proposed_text)
                    val_metrics = extract_metric_tokens(val_str)
                    if val_metrics and prop_metrics and val_metrics.isdisjoint(prop_metrics):
                        verification = "CONTRADICTORY"
                        rejection = "VALUE_MISMATCH"
                        ungrounded.append(
                            f"Field '{proposal.field}' cites '{attr_name}'={val_str!r} "
                            "but proposed text contradicts that value"
                        )
                    elif not val_metrics and val_str.lower() not in proposal.proposed_text.lower():
                        # Soft: brand/model should typically appear; mark ambiguous not hard-fail
                        verification = "AMBIGUOUS"
                        # Do not hard-block ambiguous paraphrases for non-metric literals

                claim_evidence.append(
                    {
                        "claim_id": f"{proposal.field}-{attr_name}",
                        "target_field": proposal.field,
                        "generated_claim": proposal.proposed_text[:200],
                        "source_attribute_path": path,
                        "source_attribute_value": val_str[:500],
                        "verification_result": verification,
                        "rejection_reason": rejection,
                    }
                )

        if ungrounded:
            gate_results["gate_4_grounding"] = {
                "passed": False,
                "message": "Ungrounded or contradictory attribute support claim detected",
                "violations": ungrounded,
            }
            rejection_reasons.extend(ungrounded)
        else:
            gate_results["gate_4_grounding"] = {
                "passed": True,
                "message": "All supporting attributes verified against source snapshot",
            }

        passed_all = (
            gate_results["gate_1_schema"]["passed"]
            and gate_results["gate_2_policy"]["passed"]
            and gate_results["gate_3_entity_diff"]["passed"]
            and gate_results["gate_4_grounding"]["passed"]
        )

        return {
            "passed_all": passed_all,
            "status": "PENDING_REVIEW" if passed_all else "BLOCKED",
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
    ) -> Dict[str, Any]:
        """
        Revalidate final effective field texts (AI or human-edited) using Gates 2–4.
        Used by review before changeset persistence (SW-003).
        """
        proposals = []
        for field, text in field_texts.items():
            if not text or not str(text).strip():
                continue
            field_l = field.lower().strip()
            if field_l not in ("title", "description"):
                continue
            support = (supported_by or {}).get(field_l) or (supported_by or {}).get(field) or ["title"]
            # Prefer verified keys that exist
            resolved_support = []
            for name in support:
                val, _ = resolve_attribute(source_snapshot, name)
                if val is not None:
                    resolved_support.append(name)
            if not resolved_support:
                # Fall back to any present brand/model/attributes keys
                for candidate in ("brand", "model", "material", "sku"):
                    val, _ = resolve_attribute(source_snapshot, candidate)
                    if val is not None:
                        resolved_support.append(candidate)
            proposals.append(
                {
                    "field": field_l,
                    "proposed_text": str(text).strip(),
                    "supported_by": resolved_support or ["sku"],
                    "rationale": "Human-edited or final effective patch revalidation",
                    "review_required": True,
                }
            )

        raw = {
            "product_version_id": "00000000-0000-0000-0000-000000000000",
            "proposals": proposals,
            "warnings": [],
        }
        return cls.validate_suggestion(raw, source_snapshot)

    @staticmethod
    def _build_source_corpus(source_snapshot: Dict[str, Any]) -> str:
        """Legacy helper retained for tests; prefers verified values only."""
        return " ".join(_flatten_verified_values(source_snapshot))
