# AI Governance Evaluation (SW-001 / SW-002 / SW-003)

**Date:** 2026-12-01  
**PROMPT_VERSION:** `v1.1.0`  
**Dataset:** Deterministic unit fixtures in `backend/tests/test_ai_governance_hardening.py`

## Measured results

| Case | N | Pass | Fail | Notes |
|---|---:|---:|---:|---|
| Mixed valid + fabricated metric | 1 | 1 | 0 | First grounded metric no longer masks second hallucination |
| Multiple valid metrics | 1 | 1 | 0 | |
| Unit equivalence (`65 W` vs `65watts`) | 1 | 1 | 0 | |
| Substring false positive (`5W` vs `65W`) | 1 | 1 | 0 | Token-set compare |
| Untrusted title/description metrics | 1 | 1 | 0 | Marketing copy excluded from corpus |
| Nested `attributes.*` grounding | 1 | 1 | 0 | |
| Empty `supported_by` | 1 | 1 | 0 | Blocked as UNSUPPORTED |
| Human edit fabricated metric | 1 | 1 | 0 | |
| Human edit banned term | 1 | 1 | 0 | |
| Clean human paraphrase | 1 | 1 | 0 | |

**Aggregate:** 10 / 10 adversarial/unit cases passed on the evaluated dataset.

## Residual limitations

- Semantic paraphrases without literal attribute tokens may be marked `AMBIGUOUS` rather than hard-blocked.
- Certification / capability claims without numeric form rely on attribute-key + optional evidence objects; not a mathematical zero-hallucination guarantee.
- Live LLM provider evaluation is **NOT VALIDATED** in this phase unless authorized credentials/budget are provided.
