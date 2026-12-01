# E2E and Performance Results

**All data below is SYNTHETIC ("SYNTHETIC DEMO DATA - not real merchant data"). AI is the deterministic mock adapter; Shopify is the in-repo persistent fake. No paid AI and no live Shopify mutation occurred.**

## E2E demo (`backend/scripts/e2e_demo.py --products 120`)

Runs the real FastAPI app and real schema (in-memory SQLite) through the HTTP API. Raw output: `e2e_results.json`. Also asserted in CI by `tests/test_commercial_e2e_demo.py` (110 products).

Fixture: 2 orgs, 3 data sources, 5 categories, 120 + 12 products, 320 variants, 8 conflicting-evidence rows.

| # | Step | Result |
|---|---|---|
| 1 | Fixture (2 orgs, 3 sources, 5 categories, >=100 products, variants, conflicts) | PASS |
| 2 | Tenancy: org B cannot see org A catalog | PASS |
| 3 | Audit v1.0.0 reproducible (identical score twice, all products evaluated) | PASS |
| 4 | Audit v2.0.0 with coverage + all 5 category packs | PASS |
| 5 | SEO intelligence on-page only (no volume data) | PASS |
| 6 | Open evidence conflicts present | PASS |
| 7 | Conflict resolution requires a note | PASS |
| 8 | Monitoring scan creates events once (dedupe on re-scan) | PASS |
| 9 | Acknowledge + resolve event | PASS |
| 10 | Brand policy created and pinned in audit v2 | PASS |
| 11 | AI generation (mock) produced grounded suggestions | PASS |
| 12 | Review approve -> pinned changeset verifies | PASS |
| 13 | CSV export of approved changes | PASS |
| 14 | Shopify (mock) connect + sync | PASS |
| 15 | Publish through controlled writeback (mock Shopify) | PASS |
| 16 | Post-publish: new version + re-audit linked to PublishEvent | PASS |
| 17 | Governed rollback executed through writeback | PASS |
| 18 | Impact analytics from persisted events only (no revenue) | PASS |
| 19 | Final tenancy isolation (events, analytics, conflicts, policies, publish checks) | PASS |

**Defect found by the E2E and fixed in this batch:** the post-publish pipeline lazily loaded `product.variants` inside an async session for products that have persisted variants. It raised `MissingGreenlet`, was swallowed by `run_post_publish_safe` (publish result unaffected, as designed), and no `PostPublishCheck` was written. Unit tests missed it because their products had no variant rows. Fix: eager `selectinload(Product.variants)` and a variants refresh before the "after" score. The E2E and the pytest wrapper now cover it.

Note: the CSV export step can take ~7-10 s on a dev machine when `AWS_ENDPOINT_URL` points at an unreachable LocalStack (S3 retries before the local-storage fallback). The demo forces local storage, so this is an environment artifact, not an app cost.

## Performance harness (`backend/scripts/perf_harness.py`, raw: `perf_results.json`)

Hardware: Apple M5 (arm64), 10 logical CPUs, 16 GB RAM, macOS 26.4.1, Python 3.11.14, SQLAlchemy 2.0.57, aiosqlite 0.20.0. Database: **SQLite file DB, not PostgreSQL**. In-process ASGI client (no network latency), single request at a time (no concurrency), warm process, single run per size (no confidence intervals).

Audit runs executed synchronously in-request; items evaluated equalled the product count at every size.

| Operation (seconds) | 100 | 1,000 | 10,000 |
|---|---|---|---|
| Fixture build | 0.18 | 1.06 | 10.59 |
| Workspace list (limit 50) | 0.015 | 0.008 | 0.026 |
| Workspace search (`q`) | 0.006 | 0.008 | 0.018 |
| Audit v1.0.0 (all products) | 0.078 | 0.72 | 7.34 |
| Audit v2.0.0 (all products) | 0.111 | 1.16 | 11.30 |
| SEO overview | 0.030 | 0.145 | 0.158 |
| Monitoring scan | 0.016 | 0.015 | 0.018 |
| Monitoring scan (repeat, dedupe) | 0.009 | 0.009 | 0.008 |
| Analytics overview | 0.004 | 0.004 | 0.005 |
| Analytics impact | 0.003 | 0.002 | 0.003 |
| Audit v1 per product (ms) | 0.78 | 0.72 | 0.73 |
| Audit v2 per product (ms) | 1.11 | 1.16 | 1.13 |

Observations: audit cost is linear (~0.7 ms/product v1, ~1.1 ms/product v2). List/analytics endpoints are paginated or aggregate-based and stay in tens of milliseconds. A 10k-product audit running in-request (7-11 s) is acceptable for a pilot but should run as a durable job for larger catalogs (the job infrastructure exists; the UI triggers audits synchronously). Monitoring scan time reflects only the synthetic data (conflict events); it was not stressed with large numbers of failed publishes or stale changesets.

**Not measured:** PostgreSQL, concurrent users, real Shopify/AI latency, memory use, cold start, SEO overview beyond 10k, sitemap discovery of large sites.
