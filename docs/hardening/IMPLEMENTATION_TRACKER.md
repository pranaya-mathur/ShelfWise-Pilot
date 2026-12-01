# ShelfWise Core Hardening — Implementation Tracker

Updated for Phase 1.1 independent audit remediation.  
**Status legend:** `NOT_STARTED` | `IN_PROGRESS` | `IMPLEMENTED` | `VERIFIED` | `BLOCKED` | `NOT_APPLICABLE`  
**Rule:** `VERIFIED` requires direct execution evidence mapped below — not source review alone.

| ID | Issue | Root cause | Changed files | Tests / evidence type | Status | Evidence |
|---|---|---|---|---|---|---|
| SW-001 | Metric hallucination | Gate 3 first-match only | `validation.py`, `claim_grounding.py` | unit + adversarial dataset | VERIFIED | `test_ai_governance_hardening.py`; Gate 3 corpus |
| SW-002 | Claim-level evidence | Attribute existence only | `claim_grounding.py`, schemas | unit + 177-case eval | VERIFIED | AUD-001 repro fixed; 0 critical false accepts |
| SW-003 | Human-edit revalidation | No gates / weak fallbacks | `validation.py`, `review/service.py` | integration + adversarial HE-* | VERIFIED | empty/fallback removed; review 400 on unsafe |
| SW-004 | Duplicate URL execution | Dual schedule + force_claim | `lease.py`, catalog service/router | unit + **PostgreSQL concurrency** | VERIFIED | `test_pg_concurrency_leases.py` 9/9; force_claim removed |
| SW-005 | Canonical hashing | Divergent serializers | `core/canonical.py` | unit | VERIFIED | `test_canonical_hashing.py` |
| SW-006 | Product identity / SKU | No store-scoped uniqueness | models + `0004`/`0005` | migration executed on disposable PG+SQLite | VERIFIED | `test_migrations_remediation.py` |
| SW-007 | Stale changeset export | CSV skipped invariants | delivery + review freshness | integration | VERIFIED | stale approval 409; export invariants |
| SW-008 | Shopify writeback verify | Title-only / uncertain mishandle | `writeback.py` | contract/mock | IMPLEMENTED | Mocked contract tests PASS; **live NOT VALIDATED** |
| SW-009 | Demo contamination | Auto-seed | audit/UI/seed gates | unit | VERIFIED | `test_demo_isolation.py` |
| SW-010 | RBAC | Routes unguarded | permissions + all routers | positive+negative integration | VERIFIED | `test_rbac_permissions.py` + route matrix |
| SW-011 | SSRF | Error codes + DNS TOCTOU | ssrf, fetcher, scrapy pin | unit + pinning fixtures | VERIFIED | `test_ssrf_pinning.py`; no live metadata probes |
| SW-012 | Retries / idempotency | Weak keys / latest-50 | `idempotency.py`, worker | unit + PG concurrent idempotency | VERIFIED | durable records; DLQ script exists — staging soak NOT VALIDATED |
| SW-013 | Frontend reliability | Silent errors; no lint/tests | frontend api + components | ESLint + Vitest + tsc + build | VERIFIED | 33 behavioral tests; lint clean |
| SW-014 | Placeholders | Fake BUNDLE/PDF | delivery service | unit | VERIFIED | delivery export tests |
| SW-015 | Regression suite | Coverage gaps | hardening + remediation tests | full pytest | VERIFIED | 204 passed / 13 skipped (PG); 217 with PG |

## Phase 1.1 audit IDs

| Audit ID | Status | Maps to |
|---|---|---|
| AUD-001 | VERIFIED | SW-002 + claim eval |
| AUD-002 | VERIFIED | SW-004 + PG suite |
| AUD-003 | VERIFIED | tenancy tests |
| AUD-004 | VERIFIED | SW-010 + matrix |
| AUD-005 | VERIFIED | SW-003 |
| AUD-006 | VERIFIED | SW-008 destination bind (mock) |
| AUD-007 | VERIFIED | SW-012 |
| AUD-008 | VERIFIED | SW-007 review transitions |
| AUD-009 | IMPLEMENTED | SW-008 uncertain path (mock); live NOT VALIDATED |
| AUD-010 | VERIFIED | SW-011 pinning tests |
| AUD-011 | VERIFIED | SW-013 |
| AUD-012 | VERIFIED | this tracker + release gates honesty |
