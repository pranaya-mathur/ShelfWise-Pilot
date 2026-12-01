# Phase 3 Advanced Intelligence — Release Readiness (ADV-G1–G10)

**Branch:** `feature/shelfwise-advanced-intelligence`  
**Baseline:** `main` @ `eb4c006`  
**Verdict:** **CONDITIONAL PASS**

## Gate summary

| Gate | Description | Result |
|---|---|---|
| ADV-G1 | Competitor isolation (no merchant catalog contamination) | PASS — separate `competitor_*` tables; observation-only text |
| ADV-G2 | Hybrid matching + ≥150 labelled pairs + metrics | PASS — 175 pairs; see `matching_eval_report.json` |
| ADV-G3 | Benchmarks with rule_set + coverage disclosure | PASS — `/competitors/matches/{id}/benchmark` |
| ADV-G4 | Price/assortment guards; no price mutations | PASS — currency/pack/variant guards |
| ADV-G5 | Competitor change monitoring; crawl fail ≠ product change | PASS — distinct event types |
| ADV-G6 | Visual quality/dupes/OCR/consistency; no image gen/writeback | PASS — fixtures + OCR→evidence |
| ADV-G7 | Commercial CSV-first; null≠zero; no double-count | PASS |
| ADV-G8 | Opportunity scorer 30/25/15/10/10/10 + policy bypass | PASS |
| ADV-G9 | Four frontend workspaces + honest empty states | PASS — modules 15–18 |
| ADV-G10 | Synthetic E2E + docs; live connectors/embeddings tracked | **CONDITIONAL** — fixtures/contract tests PASS; live Shopify Orders / GA4 / GSC / semantic embeddings remain **NOT VALIDATED** |

## Evidence

- Matching eval: `docs/advanced-intelligence/matching_eval_report.json`
- Visual/opportunity sample: `docs/advanced-intelligence/visual_opportunity_eval_report.json`
- E2E: `backend/scripts/e2e_advanced_intelligence.py` (23 steps)
- Migrations: `0011`–`0014`

## Explicit non-claims

- Live unauthorized scraping not enabled.
- AI image generation not implemented.
- Shopify writeback still title/description only.
- Impact windows are observed correlation, not causal ROI.
- Phase 1/2 remediation not reopened.
- No automatic merge to `main`.

## Phase 4 readiness

MCP connector planning only (out of scope for this branch).
