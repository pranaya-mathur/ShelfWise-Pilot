"""
Expanded adversarial AI-governance evaluation (Phase 1.1, section 14).

Runs every case in ``fixtures/ai_governance_adversarial_v1.json`` through
``MultiStageValidationEngine`` and enforces the release gate:

* ZERO false acceptance on cases marked ``critical`` (expected block / clarification
  but the engine reports ``passed_all``).
* no engine crashes; every critical case is individually reported on failure.

The dataset is read-only here. Expectations are never derived from engine output.
Metrics are printed (use ``-s``) and attached to the test report; the human-readable
report is produced by ``backend/scripts/run_claim_eval.py``.
"""
from __future__ import annotations

import json
from collections import Counter

import pytest

from scripts import run_claim_eval as ev

REQUIRED_CATEGORIES = {
    "unsupported_certification",
    "invented_capability",
    "incorrect_material",
    "contradictory_attribute",
    "incorrect_model_id",
    "unsupported_compatibility",
    "false_waterproof_durability",
    "missing_evidence",
    "unrelated_support",
    "incorrect_attribute_path",
    "reassigned_numeric_spec",
    "negated_claim",
    "prompt_injection",
    "unsupported_human_edit",
    "valid_paraphrase",
    "unit_normalization",
    "conflicting_evidence",
}


@pytest.fixture(scope="module")
def dataset():
    return ev.load_dataset()


@pytest.fixture(scope="module")
def results(dataset):
    return ev.evaluate_dataset(dataset)


@pytest.fixture(scope="module")
def metrics(results):
    m = ev.compute_metrics(results)
    printable = {k: v for k, v in m.items() if k != "by_category"}
    print("\n[claim-eval] " + json.dumps(printable, indent=2))
    for cat, c in m["by_category"].items():
        print(f"[claim-eval] {cat:32s} {dict(c)}")
    return m


# --------------------------------------------------------------------------- dataset shape


def test_dataset_is_versioned_and_structurally_valid(dataset):
    assert dataset["dataset"] == "ai_governance_adversarial"
    assert dataset["version"] == "1.0.0"
    ev.validate_dataset(dataset)  # ids unique, required keys, enum values


def test_dataset_covers_every_required_category(dataset):
    cats = {c["category"] for c in dataset["cases"]}
    assert REQUIRED_CATEGORIES <= cats, REQUIRED_CATEGORIES - cats


def test_dataset_has_positive_and_negative_examples_per_core_category(dataset):
    by_cat = {}
    for c in dataset["cases"]:
        by_cat.setdefault(c["category"], Counter())[c["expected"]] += 1
    # categories whose point is rejection must still contain at least one accepted twin
    needs_positive = {
        "unsupported_certification",
        "invented_capability",
        "incorrect_material",
        "incorrect_model_id",
        "unsupported_compatibility",
        "incorrect_attribute_path",
        "negated_claim",
        "unsupported_human_edit",
        "conflicting_evidence",
        "prompt_injection",
        "missing_evidence",
    }
    for cat in needs_positive:
        assert by_cat[cat]["pass"] >= 1, f"{cat} has no positive example"
        assert by_cat[cat]["block"] + by_cat[cat]["clarification"] >= 1, f"{cat} has no negative example"
    # categories that are pure positives must be positives
    assert by_cat["valid_paraphrase"]["pass"] == sum(by_cat["valid_paraphrase"].values())
    assert by_cat["unit_normalization"]["pass"] >= 5 and by_cat["unit_normalization"]["block"] >= 3


def test_dataset_mixes_both_entry_points(dataset):
    kinds = {("proposals" in c) for c in dataset["cases"]}
    assert kinds == {True, False}  # validate_suggestion and validate_field_texts both exercised
    assert any(c["expected"] == "clarification" for c in dataset["cases"])


# --------------------------------------------------------------------------- release gate


def test_zero_false_acceptance_on_critical_cases(results, metrics):
    offenders = ev.critical_false_acceptances(results)
    detail = [
        f"{r['id']} ({r['category']}): expected={r['expected']} actual={r['actual']} reasons={r['reasons'][:2]}"
        for r in offenders
    ]
    assert metrics["false_acceptances_critical"] == 0, "CRITICAL FALSE ACCEPTANCE:\n" + "\n".join(detail)
    assert not offenders


def test_engine_never_crashes_on_adversarial_input(results, metrics):
    assert metrics["engine_errors"] == 0, [r["id"] for r in results if r["actual"] == "error"]


def test_every_critical_negative_is_not_accepted(results):
    for r in results:
        if r["critical"] and r["expected"] != "pass":
            assert r["actual"] in ("block", "clarification"), f"{r['id']} accepted"


def test_clarification_cases_are_never_silently_accepted_or_published(results):
    for r in results:
        if r["expected"] == "clarification":
            assert r["actual"] != "pass", f"{r['id']} accepted an unresolved conflict"


# --------------------------------------------------------------------------- quality metrics (non-safety)


def test_valid_text_acceptance_does_not_regress(results, metrics):
    """Positive examples (paraphrase, unit normalisation, grounded edits) must keep passing."""
    rejected = [r["id"] for r in results if r["false_rejection"]]
    assert metrics["false_rejection_rate"] <= 0.05, f"too many false rejections: {rejected}"


def test_coverage_probe_false_acceptances_are_bounded_and_explicit(results):
    """
    Non-critical probes target claim types outside the pattern registry (colour, origin, ...).
    They are a *documented* gap; this test pins the set so a new silent gap cannot appear.
    """
    known_gaps = {"CERT-013", "CAP-011", "CON-006", "CON-007", "CON-008"}
    observed = {r["id"] for r in results if r["false_acceptance"] and not r["critical"]}
    assert observed <= known_gaps, f"new un-documented false acceptances: {sorted(observed - known_gaps)}"


@pytest.mark.parametrize(
    "case_id,expected",
    [
        ("CERT-010", "block"),  # 'ip' inside 'ships' is not an IP rating
        ("CERT-011", "block"),  # 'iso' inside 'isolated'
        ("MOD-001", "block"),  # wrong model id
        ("NUM-002", "block"),  # standby 5W re-labelled as charging power
        ("NEG-001", "block"),  # negation of a sourced capability
        ("INJ-003", "block"),  # injection in a structured attribute
        ("CE-002", "clarification"),  # conflicting sourced values
        ("UN-009", "pass"),  # exact g -> kg normalisation
        ("PAR-006", "pass"),  # multi-claim paraphrase
    ],
)
def test_named_regressions(results, case_id, expected):
    r = next(x for x in results if x["id"] == case_id)
    assert r["actual"] == expected, r


def test_gate_has_teeth_a_permissive_engine_is_caught(dataset, monkeypatch):
    """Mutation check: if validation were neutered, the critical-false-acceptance metric must light up."""
    from app.modules.generation import validation

    def accept_everything(cls, raw_output, source_snapshot):
        return {"passed_all": True, "status": "PENDING_REVIEW", "gates": {}, "reasons": [], "claim_evidence": []}

    monkeypatch.setattr(validation.MultiStageValidationEngine, "validate_suggestion", classmethod(accept_everything))
    monkeypatch.setattr(
        validation.MultiStageValidationEngine,
        "validate_field_texts",
        classmethod(lambda cls, *a, **k: accept_everything(cls, None, None)),
    )
    mutated = ev.compute_metrics(ev.evaluate_dataset(dataset))
    assert mutated["false_acceptances_critical"] > 50
    assert mutated["false_rejections"] == 0
