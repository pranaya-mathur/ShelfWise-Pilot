import re
from typing import Any, Dict, List, Optional, Set
from pydantic import ValidationError
from app.modules.generation.schemas import SuggestionStructuredOutput, FieldProposal

# Gate 2: Banned Terms Policy List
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


class MultiStageValidationEngine:
    """
    Multi-stage hard validation and schema enforcement gates per Blueprint Section 07.
    Programmatically verifies LLM proposals before persistence and human review.
    """

    @classmethod
    def validate_suggestion(
        cls,
        raw_output: Dict[str, Any],
        source_snapshot: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Executes all 4 validation gates in pipeline sequence.
        Returns serialized validation result dictionary.
        """
        gate_results: Dict[str, Dict[str, Any]] = {}
        rejection_reasons: List[str] = []

        # -------------------------------------------------------------
        # Gate 1: JSON Schema & Pydantic Validation
        # -------------------------------------------------------------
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
            rejection_reasons.append(f"SCHEMA_VALIDATION_FAILED: {error_details[0].get('msg', 'Invalid schema')}")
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
                "parsed_output": None,
            }

        # If proposals are empty (e.g. LLM correctly determined insufficient facts)
        if not parsed_output.proposals:
            gate_results["gate_2_policy"] = {"passed": True, "message": "No proposals to audit"}
            gate_results["gate_3_entity_diff"] = {"passed": True, "message": "No proposals to audit"}
            gate_results["gate_4_grounding"] = {"passed": True, "message": "No proposals to audit"}
            return {
                "passed_all": True,
                "status": "VALIDATED",
                "gates": gate_results,
                "reasons": [],
                "parsed_output": parsed_output.model_dump(),
            }

        # -------------------------------------------------------------
        # Gate 2: Banned Terms & Policy Filter
        # -------------------------------------------------------------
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

        # -------------------------------------------------------------
        # Gate 3: Entity Diff & Hallucination Gate
        # -------------------------------------------------------------
        source_text_corpus = cls._build_source_corpus(source_snapshot).lower()
        fabricated_entities: List[str] = []

        # Regex for technical metrics (e.g. 5000mah, 100w, 4k, 65w, 120hz)
        metric_pattern = re.compile(
            r"\b\d+(\.\d+)?\s*(w|watt|watts|mah|v|volt|volts|hz|khz|ghz|gb|tb|mb|k|mp|fps|rpm|psi|bar|cm|mm|m|inch|inches|ft|lbs|kg|g|oz)\b",
            re.IGNORECASE,
        )

        for proposal in parsed_output.proposals:
            proposed_text = proposal.proposed_text
            metrics_in_proposal = metric_pattern.findall(proposed_text)
            for m in metrics_in_proposal:
                # Reconstruct full match from regex groups
                match_obj = metric_pattern.search(proposed_text)
                if match_obj:
                    metric_str = match_obj.group(0).lower().strip()
                    # Check if normalized metric existed in source text
                    normalized_metric = re.sub(r"\s+", "", metric_str)
                    normalized_corpus = re.sub(r"\s+", "", source_text_corpus)
                    if normalized_metric not in normalized_corpus and metric_str not in source_text_corpus:
                        fabricated_entities.append(
                            f"Field '{proposal.field}' introduced ungrounded metric: '{metric_str}'"
                        )

        if fabricated_entities:
            gate_results["gate_3_entity_diff"] = {
                "passed": False,
                "message": "Hallucination detected: newly invented technical metrics not in source",
                "fabricated_entities": fabricated_entities,
            }
            rejection_reasons.extend(fabricated_entities)
        else:
            gate_results["gate_3_entity_diff"] = {
                "passed": True,
                "message": "No fabricated metrics or ungrounded technical specs detected",
            }

        # -------------------------------------------------------------
        # Gate 4: Source Attribute Grounding Check
        # -------------------------------------------------------------
        ungrounded_claims: List[str] = []
        for proposal in parsed_output.proposals:
            for attr_name in proposal.supported_by:
                attr_clean = attr_name.lower().strip()
                val = source_snapshot.get(attr_clean)
                # Also check aliases like manufacturer -> brand
                if val is None and attr_clean == "brand":
                    val = source_snapshot.get("manufacturer")
                if val is None and attr_clean == "model":
                    val = source_snapshot.get("mpn") or source_snapshot.get("model_number")
                if val is None and attr_clean == "dimensions":
                    val = source_snapshot.get("size")

                if val is None or str(val).strip() == "" or str(val).strip().lower() == "none":
                    ungrounded_claims.append(
                        f"Field '{proposal.field}' claimed support by '{attr_name}', but '{attr_name}' is missing in source snapshot"
                    )

        if ungrounded_claims:
            gate_results["gate_4_grounding"] = {
                "passed": False,
                "message": "Ungrounded attribute support claim detected",
                "violations": ungrounded_claims,
            }
            rejection_reasons.extend(ungrounded_claims)
        else:
            gate_results["gate_4_grounding"] = {
                "passed": True,
                "message": "All supporting attributes verified against source snapshot",
            }

        # -------------------------------------------------------------
        # Aggregate Outcome
        # -------------------------------------------------------------
        passed_all = (
            gate_results["gate_1_schema"]["passed"]
            and gate_results["gate_2_policy"]["passed"]
            and gate_results["gate_3_entity_diff"]["passed"]
            and gate_results["gate_4_grounding"]["passed"]
        )

        status = "PENDING_REVIEW" if passed_all else "BLOCKED"

        return {
            "passed_all": passed_all,
            "status": status,
            "gates": gate_results,
            "reasons": rejection_reasons,
            "parsed_output": parsed_output.model_dump(),
        }

    @staticmethod
    def _build_source_corpus(source_snapshot: Dict[str, Any]) -> str:
        """Flattens all values in the source snapshot to a search corpus string."""
        tokens = []
        for k, v in source_snapshot.items():
            if v is not None:
                if isinstance(v, (dict, list)):
                    tokens.append(str(v))
                else:
                    tokens.append(str(v))
        return " ".join(tokens)

