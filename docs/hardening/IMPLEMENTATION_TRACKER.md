# ShelfWise Core Hardening — Implementation Tracker

| ID | Issue | Root cause | Changed files | Tests | Status | Evidence |
|---|---|---|---|---|---|---|
| SW-001 | Metric hallucination detection | Gate 3 `findall`+`search` only checks first metric; substring matching | `generation/validation.py` | `test_ai_governance_hardening.py` | VERIFIED | 10/10 eval cases |
| SW-002 | Claim-level evidence | Gate 4 key presence only; nested attrs ignored | validation + schemas + service | same | VERIFIED | claim_evidence persisted |
| SW-003 | Human-edit revalidation | Review never re-runs gates on `custom_edits` | `review/service.py` + `validate_field_texts` | same + review tests | VERIFIED | unsafe edits → 400 |
| SW-004 | Duplicate URL execution | BackgroundTasks + `/process` dual path; no claim | `catalog/service.py` claim/lease; ImportModal poll-only | url_audit_phase3 | IMPLEMENTED | Atomic claim + skip completed |
| SW-005 | Canonical hashing | Divergent `json.dumps` options across writers | `core/canonical.py`, catalog/seed/review hash writers | `test_canonical_hashing.py` | VERIFIED | 4/4 hash tests pass |
| SW-006 | Product identity / SKU | No unique `(org, store, sku)`; org+sku lookup only | `catalog/models.py`, `0004_*.py`, store-scoped lookups | migration + model constraints | IMPLEMENTED | Unique indexes + store-scoped upsert |
| SW-007 | Stale changeset export | CSV merges patches without invariant verify | `delivery/service.py`, `csv_exporter.py` | `test_delivery_exports.py` | IMPLEMENTED | Stale → SKIPPED_STALE / STALE_CONFLICT |
| SW-008 | Shopify writeback verify | Title-only check on mutation response | `shopify/writeback.py` | contract path in writeback | IMPLEMENTED | Independent re-fetch all fields + UNCERTAIN |
| SW-009 | Demo-data contamination | Audit/UI auto-seed; Shopify demo store create | `audit/service.py`, `page.tsx`, seed/status gates | `test_demo_isolation.py` | VERIFIED | empty audit → 0 products |
| SW-010 | RBAC / auth | Role never enforced; soft tenancy on business routes | `identity/permissions.py`, review/delivery/shopify routers | `test_rbac_permissions.py` | VERIFIED | viewer export → 403 |
| SW-011 | SSRF error codes | Bridge invents `UNRESOLVED_FETCH_ERROR` | scrapy_middleware/bridge/spider | `test_scrapy_bridge.py` | VERIFIED | 3/3 bridge SSRF tests pass |
| SW-012 | Retries / idempotency | In-memory retry; no redrive; weak keys | `worker.py`, `init-aws.sh`, URL idempotency hash | url import conflict 409 | IMPLEMENTED | Durable retry + DLQ redrive |
| SW-013 | Frontend reliability | Silent catches; unauth downloads; duplicate submits | TBD | TBD | NOT_STARTED | Baseline code review |
| SW-014 | Placeholders | BUNDLE fake COMPLETED; PDF invented scores | `delivery/service.py` | delivery exports | IMPLEMENTED | ZIP bundle; PDF requires audit |
| SW-015 | Regression suite | Gaps across SW-001–014 | TBD | TBD | NOT_STARTED | Baseline inventory |

**Status legend:** `NOT_STARTED` | `IN_PROGRESS` | `IMPLEMENTED` | `VERIFIED` | `BLOCKED` | `NOT_APPLICABLE`

`IMPLEMENTED` ≠ `VERIFIED`. VERIFIED requires executed test evidence.
