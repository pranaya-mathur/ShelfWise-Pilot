"""Basic claim-level grounding coverage (AUD-001 / AUD-005 complement).

Exercises the public grounding APIs only; the implementation lives in
``claim_grounding.py`` / ``validation.py`` (owned by a separate workstream).
"""
from app.modules.generation.claim_grounding import (
    extract_factual_claims,
    ground_proposal_text,
)
from app.modules.generation.validation import MultiStageValidationEngine

SNAPSHOT = {
    "brand": "Acme",
    "model": "AX-100",
    "sku": "AX-100-BLK",
    "attributes": {"power": "65W", "battery": "5000 mAh", "material": "aluminum"},
}


def test_extracts_metric_claims():
    claims = extract_factual_claims("Delivers 65W charging and 5000mAh capacity")
    metrics = [c for c in claims if c.category == "metric"]
    assert len(metrics) == 2


def test_fully_supported_claims_validate():
    result = ground_proposal_text(
        "Acme AX-100 with 65W output",
        SNAPSHOT,
        declared_support=["brand", "model"],
        field_name="title",
    )
    assert result["passed"] is True
    assert result["status"] == "VALIDATED"


def test_fabricated_metric_is_blocked_at_claim_level():
    result = ground_proposal_text(
        "Acme AX-100 with 65W output and 9999mAh battery",
        SNAPSHOT,
        declared_support=["brand", "model"],
        field_name="title",
    )
    assert result["passed"] is False
    assert result["status"] == "BLOCKED"
    unsupported = [
        e for e in result["claim_evidence"] if e["verification_result"] == "UNSUPPORTED"
    ]
    assert any("9999" in e["generated_claim"] for e in unsupported)
    # the genuine claim is still individually marked SUPPORTED
    assert any(
        e["verification_result"] == "SUPPORTED" and "65" in e.get("generated_claim", "")
        for e in result["claim_evidence"]
    )


def test_unsupported_certification_claim_is_blocked():
    result = ground_proposal_text(
        "Acme AX-100 is waterproof and IP68 rated",
        SNAPSHOT,
        declared_support=["brand"],
        field_name="description",
    )
    assert result["passed"] is False
    assert result["status"] == "BLOCKED"


def test_empty_evidence_is_never_grounded():
    result = ground_proposal_text("A great product", SNAPSHOT, declared_support=[], field_name="description")
    assert result["passed"] is False


def test_negating_sourced_identity_is_contradictory():
    result = ground_proposal_text(
        "Not Acme quality at all",
        SNAPSHOT,
        declared_support=["brand"],
        field_name="title",
    )
    assert result["passed"] is False
    assert any(e.get("rejection_reason") == "NEGATED_FACT" for e in result["claim_evidence"])


def test_human_edit_revalidation_blocks_fabricated_claim():
    result = MultiStageValidationEngine.validate_field_texts(
        {"title": "Acme AX-100 with 9999mAh battery"},
        SNAPSHOT,
        supported_by={"title": ["brand", "model"]},
        approved_fields=["title"],
    )
    assert result["passed_all"] is False


def test_human_edit_revalidation_rejects_unapproved_field():
    result = MultiStageValidationEngine.validate_field_texts(
        {"title": "Acme AX-100", "description": "Acme AX-100 65W"},
        SNAPSHOT,
        supported_by={"title": ["brand", "model"], "description": ["brand"]},
        approved_fields=["title"],  # description is not approved -> unauthorized
    )
    assert result["passed_all"] is False
    assert any("UNAUTHORIZED_FIELDS" in r for r in result["reasons"])


def test_human_edit_revalidation_passes_when_grounded_and_approved():
    result = MultiStageValidationEngine.validate_field_texts(
        {"title": "Acme AX-100 65W Charger"},
        SNAPSHOT,
        supported_by={"title": ["brand", "model"]},
        approved_fields=["title"],
    )
    assert result["passed_all"] is True
