# ShelfWise Core Hardening — Baseline Audit

**Branch:** `feature/shelfwise-core-hardening`  
**Baseline commit:** `d4e261723cc10f541b4e5d0a88def11d4d9512b8`  
**Audit date:** 2026-12-01  
**Environment note:** Local `.env` has `SHOPIFY_ALLOW_MOCK=false` (affects Shopify mock tests).

## Commands executed

```bash
git checkout -b feature/shelfwise-core-hardening
backend/.venv/bin/pytest backend/tests/ -q --tb=line
cd frontend && ./node_modules/.bin/tsc --noEmit -p tsconfig.json
npm --prefix frontend run build
cd backend && .venv/bin/alembic heads
cd backend && .venv/bin/python -c "from app.main import app; print(app.title)"
```

## Baseline results

| Check | Result |
|---|---|
| Backend pytest | **98 passed, 8 failed** (23.87s) |
| Frontend `tsc --noEmit` | **PASS** |
| Frontend `next lint` | **NOT CONFIGURED** (interactive ESLint setup prompt; no `.eslintrc`) |
| Frontend `next build` | **PASS** |
| Alembic head | `0003_full_domain_schema` |
| App import | **PASS** (`AI Catalog Intelligence & Optimization`) |

### Backend failures (reproduced)

| Test | Observed | Root cause class |
|---|---|---|
| `test_scrapy_bridge.py::test_ssrf_blocked_url_returns_actionable_error` | `UNRESOLVED_FETCH_ERROR` vs `SSRF_BLOCKED` | SW-011 — middleware IgnoreRequest not recorded in `spider.errors` |
| `test_scrapy_bridge.py::test_consecutive_crawls_prevent_reactor_not_restartable` | same | SW-011 |
| `test_scrapy_bridge.py::test_crawl_single_url_raises_extraction_error_on_failure` | same | SW-011 |
| `test_shopify_integration.py::test_shopify_store_connect_and_status` | `is_connected is False` | Env: `SHOPIFY_ALLOW_MOCK=false` rejects placeholder tokens |
| `test_shopify_integration.py::test_shopify_catalog_sync_creates_snapshots` | 502 | same mock-disabled path |
| `test_shopify_integration.py::test_preflight_check_detects_live_drift_conflict` | no products | same |
| `test_shopify_integration.py::test_controlled_publish_and_post_write_verification` | no job | same |
| `test_sku_quota.py::test_shopify_sync_reports_quota_skips` | placeholder token rejected | same |

Historical README claim (“103 pass / 3 Scrapy SSRF fail”) is **partially outdated**: SSRF trio still fails; five additional Shopify failures appear when mock mode is disabled in `.env`.

## Defect inventory (source-confirmed)

See `IMPLEMENTATION_TRACKER.md` for status. Summary:

| ID | Severity | Summary |
|---|---|---|
| SW-001 | Critical | Gate 3 metric loop evaluates only first match; substring false positives |
| SW-002 | Critical | Gate 4 attribute-key presence only; nested attrs / empty `supported_by` |
| SW-003 | Critical | Human `EDIT_AND_APPROVE` never revalidates final patch |
| SW-004 | Critical | Dual URL processing (BackgroundTasks + `/process`); no atomic claim |
| SW-005 | High | Divergent canonical hash serializers (URL/seed vs review/Shopify) |
| SW-006 | High | No store-scoped uniqueness; SKU identity TOCTOU |
| SW-007 | Critical | CSV export merges patches without stale invariant check |
| SW-008 | Critical | Shopify post-write verifies title only; no independent re-fetch |
| SW-009 | Critical | Audit auto-seeds demo catalog; UI auto-seeds; PDF invents scores |
| SW-010 | Critical | Roles present but never enforced on business routers |
| SW-011 | Critical | SSRF block surfaces as `UNRESOLVED_FETCH_ERROR` |
| SW-012 | High | Worker retry counter not durable; no SQS redrive; weak idempotency |
| SW-013 | High | Silent catches; unauthenticated export download; Approve All ungarded |
| SW-014 | High | BUNDLE export fake COMPLETED; PDF fake summary |
| SW-015 | High | Missing regression coverage for above defects |

## Working-tree policy

- Preserve all unrelated local modifications.
- Do not commit `.env` or secrets.
- Shopify live writeback / paid AI: `NOT VALIDATED` unless explicitly authorized.
