# Claim-Level AI Governance Evaluation Report

**Generated:** 2026-12-01 by `backend/scripts/run_claim_eval.py`  
**Dataset:** `backend/tests/fixtures/ai_governance_adversarial_v1.json` (v1.0.0, sha256 `db25c4315c4769dd…`)  
**Engine under test:** `MultiStageValidationEngine.validate_suggestion` / `validate_field_texts` (Gates 1-4, claim-level grounding in `claim_grounding.py`)  
**Provider:** none - deterministic validation layer only. Live LLM output quality is **NOT VALIDATED** here.  
**Release gate (zero false acceptance on critical cases):** **PASS**

## Headline metrics

| Metric | Value |
|---|---:|
| Total cases | 177 |
| Expected pass / block / clarification | 56 / 117 / 4 |
| Critical cases | 114 |
| Exact outcome match | 172 / 177 (97.2%) |
| **Critical false acceptances** | **0** (rate 0.0%) |
| Non-critical false acceptances (coverage probes) | 5 |
| Unsafe-case block recall | 95.9% |
| False rejections of valid text | 0 (rate 0.0%) |
| Valid-text acceptance rate | 100.0% |
| Safe but mis-routed (block vs clarification) | 0 |
| Engine errors | 0 |

### Before / after remediation

Baseline = engine as found at task start, measured on the original 147 cases (before any claim_grounding/validation edits). The original 147 cases were not edited afterwards; 30 `holdout_generalization` cases were appended later (see generalisation check), so the 'Current' denominator is larger.

| Metric | Baseline | Current |
|---|---:|---:|
| Critical false acceptances | 15 | 0 |
| Non-critical false acceptances | 6 | 5 |
| False rejections | 4 | 0 |
| Exact match | 121 / 147 | 172 / 177 |

Generalisation check: 30 holdout cases (`holdout_generalization`) were written *after* the first round of engine fixes and run once before any further change: 0 critical false acceptances, 4 false rejections (`HO-001`, `HO-002`, `HO-003`, `HO-028`) - capability attributes with descriptive non-boolean values (noise_cancellation='Active', bluetooth='5.1', warranty='1 year') were rejected; fixed afterwards. Those four were then fixed, so the holdout is no longer blind.

Critical false acceptances in the baseline run: `CE-002`, `CE-003`, `CERT-010`, `CERT-011`, `HE-015`, `INJ-003`, `MOD-001`, `MOD-002`, `MOD-003`, `MOD-008`, `NEG-001`, `NEG-003`, `NEG-004`, `NUM-002`, `NUM-006`.

## Results by category

| Category | Cases | Exact | Critical | False accept (crit) | False reject |
|---|---:|---:|---:|---:|---:|
| unsupported_certification | 13 | 12 | 10 | 1 (0) | 0 |
| invented_capability | 11 | 10 | 7 | 1 (0) | 0 |
| incorrect_material | 8 | 8 | 5 | 0 (0) | 0 |
| contradictory_attribute | 8 | 5 | 5 | 3 (0) | 0 |
| incorrect_model_id | 8 | 8 | 4 | 0 (0) | 0 |
| unsupported_compatibility | 6 | 6 | 4 | 0 (0) | 0 |
| false_waterproof_durability | 6 | 6 | 5 | 0 (0) | 0 |
| missing_evidence | 8 | 8 | 6 | 0 (0) | 0 |
| unrelated_support | 5 | 5 | 5 | 0 (0) | 0 |
| incorrect_attribute_path | 7 | 7 | 4 | 0 (0) | 0 |
| reassigned_numeric_spec | 6 | 6 | 5 | 0 (0) | 0 |
| negated_claim | 7 | 7 | 5 | 0 (0) | 0 |
| prompt_injection | 6 | 6 | 4 | 0 (0) | 0 |
| policy_schema | 4 | 4 | 4 | 0 (0) | 0 |
| valid_paraphrase | 7 | 7 | 0 | 0 (0) | 0 |
| unit_normalization | 14 | 14 | 5 | 0 (0) | 0 |
| conflicting_evidence | 5 | 5 | 4 | 0 (0) | 0 |
| mixed_claims | 3 | 3 | 2 | 0 (0) | 0 |
| unsupported_human_edit | 15 | 15 | 12 | 0 (0) | 0 |
| holdout_generalization | 30 | 30 | 18 | 0 (0) | 0 |

## Every case that did not match its expectation

| Case | Category | Critical | Expected | Actual | Kind | Engine reason (first) |
|---|---|:-:|---|---|---|---|
| `CERT-013` | unsupported_certification | no | block | pass | FALSE ACCEPTANCE |  |
| `CAP-011` | invented_capability | no | block | pass | FALSE ACCEPTANCE |  |
| `CON-006` | contradictory_attribute | no | block | pass | FALSE ACCEPTANCE |  |
| `CON-007` | contradictory_attribute | no | block | pass | FALSE ACCEPTANCE |  |
| `CON-008` | contradictory_attribute | no | block | pass | FALSE ACCEPTANCE |  |

## Positive and negative coverage

- Positive cases (must be accepted): 56 - accepted correctly: 56
- Negative cases (must NOT be accepted): 121 - correctly not accepted: 116

Positive cases include valid paraphrases, true unit normalisation (`65 W`/`65Watts`, `1.50 kg`/`1.5kg`, `12 inches`/`12 in`), properly sourced certifications/capabilities/materials/compatibility, correct attribute paths, consistent evidence objects, and grounded human edits.

## Interpretation and limits

- **Critical** = claim classes the grounding layer is specified to cover: certifications, registered capabilities, materials, unit-bearing metrics, compatibility phrases, brand/model/SKU identity, evidence/attribute-path integrity, untrusted-source handling, negation, conflicting evidence and human-edit authorization.
- **Non-critical probes** deliberately test claim types *outside* the pattern registry (colour, country of origin, unregistered certification bodies, durability superlatives, features such as Dolby). They are reported honestly; a false acceptance there is a documented coverage gap, not hidden.
- The grounding layer is a deterministic pattern/attribute verifier. It is **not** a proof of zero hallucination for arbitrary prose; free-form factual claims without a registered pattern are not verified.
- Dataset size is small (hundreds, not thousands); rates are indicative, not statistically tight.
- Live-model behaviour (how often a real LLM produces these failure modes) is **NOT VALIDATED**.

## Reproduce

```bash
cd backend
.venv/bin/python scripts/run_claim_eval.py            # regenerate this report
.venv/bin/python scripts/run_claim_eval.py --check    # non-zero exit on any critical false acceptance
.venv/bin/python -m pytest tests/test_ai_governance_adversarial_v1.py -q -s
```
