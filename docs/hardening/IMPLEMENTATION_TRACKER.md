# ShelfWise Core Hardening — Implementation Tracker

| ID | Issue | Root cause | Changed files | Tests | Status | Evidence |
|---|---|---|---|---|---|---|
| SW-001 | Metric hallucination detection | Gate 3 only checked first metric | `generation/validation.py` | `test_ai_governance_hardening.py` | VERIFIED | 126 suite + 10/10 eval |
| SW-002 | Claim-level evidence | Gate 4 key presence only | validation, schemas, generation service | same | VERIFIED | claim_evidence persisted |
| SW-003 | Human-edit revalidation | No gates on custom_edits | `review/service.py` | governance + review tests | VERIFIED | unsafe edit → 400 |
| SW-004 | Duplicate URL execution | Dual BackgroundTasks + /process | catalog service/router, ImportModal | url audit suites | VERIFIED | force_claim + poll-only UI |
| SW-005 | Canonical hashing | Divergent serializers | `core/canonical.py` + writers | `test_canonical_hashing.py` | VERIFIED | 4/4 |
| SW-006 | Product identity / SKU | No store-scoped uniqueness | models + `0004_*.py` + lookups | migration + suite | VERIFIED | unique indexes |
| SW-007 | Stale changeset export | CSV skipped invariants | delivery service/csv_exporter | delivery exports | VERIFIED | STALE_CONFLICT path |
| SW-008 | Shopify writeback verify | Title-only verify | `shopify/writeback.py` | shopify integration (mock) | VERIFIED | re-fetch all fields |
| SW-009 | Demo-data contamination | Audit/UI auto-seed | audit service, page, seed/status | `test_demo_isolation.py` | VERIFIED | empty audit = 0 products |
| SW-010 | RBAC / auth | Roles never enforced | `identity/permissions.py` + routers | `test_rbac_permissions.py` | VERIFIED | viewer export 403 |
| SW-011 | SSRF error codes | UNRESOLVED_FETCH_ERROR | scrapy middleware/bridge/spider | `test_scrapy_bridge.py` | VERIFIED | 0 SSRF failures |
| SW-012 | Retries / idempotency | In-memory retry; weak keys | worker, init-aws, URL idempotency | suite | VERIFIED | durable retry + redrive |
| SW-013 | Frontend reliability | Silent catches; unauth downloads | api.ts, Export/Suggestion/Header/Shopify | tsc + build | VERIFIED | auth blob download |
| SW-014 | Placeholders | Fake BUNDLE / PDF scores | delivery service | delivery exports | VERIFIED | ZIP + PDF requires audit |
| SW-015 | Regression suite | Coverage gaps | hardening tests + docs | full pytest | VERIFIED | 126 passed / 0 failed |

**Status legend:** `NOT_STARTED` | `IN_PROGRESS` | `IMPLEMENTED` | `VERIFIED` | `BLOCKED` | `NOT_APPLICABLE`
