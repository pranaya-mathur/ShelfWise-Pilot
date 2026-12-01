# Phase 3 Advanced Product Intelligence — Architecture

## Packages

| Package | SW | Role |
|---|---|---|
| `backend/app/modules/competitors/` | 031–036 | Sources, observations, hybrid matching, benchmarks, pricing, change monitoring |
| `backend/app/modules/visual/` | 037–042 | Image assets, quality, duplicates, OCR → evidence, consistency |
| `backend/app/modules/commercial/` | 043–047 | CSV-first metrics, connector capability detection, impact windows |
| `backend/app/modules/opportunity/` | 048–050 | Deterministic scoring + control tower aggregation |

Competitor products live only in `competitor_*` tables and never write merchant `products`, brand policy, or approved changesets. Competitor text is observation-only (not AI grounding) unless a merchant verifies facts into ProductEvidence.

## Algorithms (CPU-first)

- Matching: Tier1 identifiers → Tier2 RapidFuzz → Tier3 optional local embeddings (`MATCHING_SEMANTIC_ENABLED`, off by default) → Tier4 REVIEW_REQUIRED.
- Visual: Pillow + optional OpenCV; `imagehash` duplicates; Tesseract via pytesseract with fixture OCR for CI; optional CLIP behind `VISUAL_EMBEDDING_ENABLED` (off).
- Opportunity weights: 30/25/15/10/10/10 (catalog / commercial / competitor / visual / evidence / monitoring); renormalize when components missing; confidence separate from priority; critical policy bypasses commercial ranking.

## Durable jobs

`COMPETITOR_DISCOVERY`, `COMPETITOR_SYNC`, `PRODUCT_MATCHING`, `COMPETITOR_BENCHMARK`, `IMAGE_RETRIEVAL`, `VISUAL_ANALYSIS`, `OCR_PROCESSING`, `COMMERCIAL_SYNC`, `OPPORTUNITY_RECOMPUTE` — registered in `JOB_TYPES` and handlers.

## Migrations

`0011_competitor_intelligence` → `0012_visual_intelligence` → `0013_commercial_intelligence` → `0014_opportunity_intelligence` (additive, idempotent).

## Frontend modules 15–18

Competitor Intelligence · Visual Intelligence · Revenue Intelligence · Opportunity Intelligence (Sidebar + page tabs). Honest empty states; no fabricated metrics.
