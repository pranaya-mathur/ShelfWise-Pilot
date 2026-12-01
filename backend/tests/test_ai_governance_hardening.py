"""SW-001 / SW-002 / SW-003 regression coverage for AI governance."""

from app.modules.generation.validation import MultiStageValidationEngine


def test_sw001_mixed_valid_and_fabricated_metric_blocked():
    """Valid first metric + fabricated second must be blocked."""
    raw = {
        "product_version_id": "11111111-1111-1111-1111-111111111111",
        "proposals": [
            {
                "field": "title",
                "proposed_text": "Charger 65W with 5000mAh Battery Pack",
                "supported_by": ["brand"],
                "rationale": "Added specs",
                "review_required": True,
            }
        ],
        "warnings": [],
    }
    snapshot = {"brand": "Acme", "attributes": {"power": "65 watts"}}
    result = MultiStageValidationEngine.validate_suggestion(raw, snapshot)
    assert result["passed_all"] is False
    assert result["gates"]["gate_3_entity_diff"]["passed"] is False
    reasons = " ".join(result["reasons"]).lower()
    assert "5000" in reasons or "mah" in reasons


def test_sw001_multiple_valid_metrics_pass():
    raw = {
        "product_version_id": "11111111-1111-1111-1111-111111111111",
        "proposals": [
            {
                "field": "description",
                "proposed_text": "Delivers 65W charging and 5000mAh capacity.",
                "supported_by": ["brand"],
                "rationale": "Grounded specs",
                "review_required": True,
            }
        ],
        "warnings": [],
    }
    snapshot = {
        "brand": "Acme",
        "attributes": {"power": "65W", "battery": "5000 mAh"},
    }
    result = MultiStageValidationEngine.validate_suggestion(raw, snapshot)
    assert result["gates"]["gate_3_entity_diff"]["passed"] is True


def test_sw001_unit_equivalence_accepted():
    raw = {
        "product_version_id": "11111111-1111-1111-1111-111111111111",
        "proposals": [
            {
                "field": "title",
                "proposed_text": "Acme 65 W Fast Charger",
                "supported_by": ["brand", "power"],
                "rationale": "Unit formatting",
                "review_required": True,
            }
        ],
        "warnings": [],
    }
    snapshot = {"brand": "Acme", "attributes": {"power": "65watts"}}
    result = MultiStageValidationEngine.validate_suggestion(raw, snapshot)
    assert result["gates"]["gate_3_entity_diff"]["passed"] is True


def test_sw001_substring_false_positive_prevented():
    """5W must not match solely because 65W exists in corpus."""
    raw = {
        "product_version_id": "11111111-1111-1111-1111-111111111111",
        "proposals": [
            {
                "field": "title",
                "proposed_text": "Tiny 5W Adapter",
                "supported_by": ["brand"],
                "rationale": "Wrong wattage",
                "review_required": True,
            }
        ],
        "warnings": [],
    }
    snapshot = {"brand": "Acme", "attributes": {"power": "65W"}}
    result = MultiStageValidationEngine.validate_suggestion(raw, snapshot)
    assert result["gates"]["gate_3_entity_diff"]["passed"] is False


def test_sw001_untrusted_title_metrics_do_not_ground():
    raw = {
        "product_version_id": "11111111-1111-1111-1111-111111111111",
        "proposals": [
            {
                "field": "title",
                "proposed_text": "Phone with 9999mAh Battery",
                "supported_by": ["brand"],
                "rationale": "Copied marketing fluff",
                "review_required": True,
            }
        ],
        "warnings": [],
    }
    snapshot = {
        "brand": "Acme",
        "title": "Amazing 9999mAh Phone!!!",
        "description": "Best 9999mAh ever",
    }
    result = MultiStageValidationEngine.validate_suggestion(raw, snapshot)
    assert result["gates"]["gate_3_entity_diff"]["passed"] is False


def test_sw002_nested_attributes_supported():
    raw = {
        "product_version_id": "11111111-1111-1111-1111-111111111111",
        "proposals": [
            {
                "field": "title",
                "proposed_text": "Acme Widget",
                "supported_by": ["battery"],
                "rationale": "Nested attr",
                "review_required": True,
            }
        ],
        "warnings": [],
    }
    snapshot = {"brand": "Acme", "attributes": {"battery": "2000mAh"}}
    result = MultiStageValidationEngine.validate_suggestion(raw, snapshot)
    assert result["gates"]["gate_4_grounding"]["passed"] is True


def test_sw002_empty_supported_by_blocked():
    raw = {
        "product_version_id": "11111111-1111-1111-1111-111111111111",
        "proposals": [
            {
                "field": "title",
                "proposed_text": "Acme Widget Pro",
                "supported_by": [],
                "rationale": "No evidence",
                "review_required": True,
            }
        ],
        "warnings": [],
    }
    snapshot = {"brand": "Acme"}
    result = MultiStageValidationEngine.validate_suggestion(raw, snapshot)
    assert result["gates"]["gate_4_grounding"]["passed"] is False


def test_sw003_human_edit_with_fabricated_metric_blocked():
    snapshot = {"brand": "Sony", "model": "WF-1000", "sku": "EB-1"}
    result = MultiStageValidationEngine.validate_field_texts(
        {"title": "Sony earbuds with 9999mAh magic battery"},
        snapshot,
        supported_by={"title": ["brand", "model"]},
    )
    assert result["passed_all"] is False
    assert result["gates"]["gate_3_entity_diff"]["passed"] is False


def test_sw003_human_edit_with_banned_term_blocked():
    snapshot = {"brand": "Acme", "sku": "X-1"}
    result = MultiStageValidationEngine.validate_field_texts(
        {"title": "Acme replica luxury watch"},
        snapshot,
        supported_by={"title": ["brand"]},
    )
    assert result["passed_all"] is False
    assert result["gates"]["gate_2_policy"]["passed"] is False


def test_sw003_clean_human_edit_passes():
    snapshot = {"brand": "Sony", "model": "WH-1000XM5", "material": "plastic", "sku": "H-1"}
    result = MultiStageValidationEngine.validate_field_texts(
        {"title": "Sony WH-1000XM5 Wireless Headphones"},
        snapshot,
        supported_by={"title": ["brand", "model"]},
    )
    assert result["passed_all"] is True
