# Release Readiness Report - ShelfWise Phase 2 Commercial MVP

Branch: `feature/shelfwise-commercial-mvp` (not merged to `main`). Baseline Phase 1.1: `8bd3042`. Batches: A `caf7e2e`, B `b268a7d`, C `cf0af3f`, D `35a15d6`, E `2f4fa31`, F (this commit).

## Verdict: **CONDITIONAL PASS**

The 14-module commercial MVP is implemented end to end and verified by automated tests plus a synthetic E2E against the real API and schema. It is **not** validated against a live Shopify store, real AI providers, PostgreSQL, or real merchant data, so production/commercial launch is not claimed. Gates G10 (live AI/Shopify writeback) and G11 (staging operational soak) from the Phase 1.1 report remain **NOT VALIDATED**.

## Gate summary

| Gate | Status | Evidence |
|---|---|---|
| Backend automated tests | PASS | 325 passed, 13 skipped |
| Frontend lint / typecheck / unit tests / build | PASS | `next lint` clean, `tsc --noEmit` clean, vitest 51 passed (10 files), `next build` OK |
| PostgreSQL-only tests | NOT RUN | 13 skipped (`DATABASE_URL` not PostgreSQL): migration remediation + PG lease concurrency |
| Phase 1.1 controls preserved (RBAC, tenancy, SSRF pin, claim grounding, lease fencing, idempotency) | PASS (automated) | existing suites unmodified and green; new modules reuse the same dependencies/writeback |
| Synthetic E2E (19 steps incl. publish -> post-publish -> rollback, tenancy) | PASS | `E2E_AND_PERFORMANCE_RESULTS.md`, `e2e_results.json`, `test_commercial_e2e_demo.py` |
| Performance at 100 / 1k / 10k | MEASURED (SQLite only) | `perf_results.json` |
| G10 live Shopify writeback / real AI | NOT VALIDATED | mock AI adapter + in-repo Shopify fake only |
| G11 staging soak / Docker Compose smoke | NOT VALIDATED | not executed |

## Feature status (SW-016 - SW-030)

All IMPLEMENTED; see `IMPLEMENTATION_TRACKER.md` for per-item scope and limitations. Batch F added the Overview/Review/Integrations/Settings naming, API-backed Settings and Integrations workspaces, the synthetic fixture, E2E, perf harness and these documents.

## Known limitations (honest list)

1. **Live Shopify not validated (G10/G11).** Writeback, sync pagination, webhook HMAC and post-publish verification were exercised only against the in-repo mock/fake. Real GraphQL behavior, rate limits and scopes are unverified.
2. **AI is mock in tests/demo.** Prompt v1.2.0 and the grounding/validation gates are tested, but output quality with a real provider was not evaluated in this phase.
3. **PostgreSQL not exercised by these runs.** Migrations 0006-0010 are written with idempotent guards and tested on SQLite; PG-only tests skipped. Run the suite and migrations on PG before launch.
4. **Synthetic data only.** Perf/E2E use labelled synthetic products; real catalogs will differ (HTML noise, encoding, variant complexity).
5. **Performance:** single-process, SQLite, no concurrency, single sample per size. Audits run synchronously in-request (10k products: ~7 s v1 / ~11 s v2); use durable jobs for larger catalogs.
6. **Monitoring:** scan is on-demand (not scheduled); notifications are in-app only (no email/Slack); QUALITY_REGRESSION/POST_PUBLISH_FAILED only arise from post-publish runs.
7. **Writeback scope:** only `title` and `description` can be written to Shopify. SEO title, meta description, bullets, tags and alt text are review/export only (UI states this; API refuses with 422).
8. **Analytics:** revenue, traffic and conversion are intentionally `null`; impact is measured quality change only. SEO intelligence has no search-volume/ranking data.
9. **Audit packs:** category detection is keyword-based; v2 rules with missing source data are `NOT_EVALUATED`, which lowers coverage, not score. v1.0.0 retained unchanged for reproducibility.
10. **Evidence:** PDFs are text-layer only (no OCR); extraction recognizes `Key: Value` lines only. Conflicts need a human note to resolve.
11. **Acquisition:** domain allowlist is seed host + `www`; JS-rendered sites are not crawled; sync never auto-deletes products.
12. **Rollback:** restores only title/description, requires the product not to have drifted since publish.
13. **Frontend tests are component-level (vitest/jsdom).** No browser E2E (Playwright) was run; `next build` passing does not prove visual QA.
14. **Local-dev environment note:** with `AWS_ENDPOINT_URL` set to an unreachable LocalStack, CSV export falls back to local storage after S3 retries (slow, not failing).

## Defect found and fixed during release verification

Post-publish pipeline silently skipped its check for products with persisted variants (async lazy-load). Found by the synthetic E2E, fixed in Batch F (`selectinload` + refresh). Publish results were never affected.

## Required before commercial launch

1. Authorized live Shopify dev-store run (connect, sync, publish title/description, post-publish, rollback) - closes G10.
2. Full pytest + migrations + E2E + perf on PostgreSQL; Docker Compose smoke and staging soak - closes G11.
3. Evaluate a real AI provider against the claim-grounding eval set; set cost/quota alerts.
4. Browser E2E/accessibility pass of the 14 modules.
5. Schedule the monitoring scan and add an external notification channel.

## Reproduce

```
cd backend && .venv/bin/python -m pytest -q
cd backend && .venv/bin/python scripts/e2e_demo.py --products 120
cd backend && .venv/bin/python scripts/perf_harness.py --sizes 100 1000 10000
cd frontend && npx tsc --noEmit && npx next lint && npx vitest run && npx next build
```
