# Independent Audit Remediation — Phase 1.1

**Repository:** https://github.com/pranaya-mathur/ShelfWise-Pilot  
**Baseline main:** `9a2ab27`  
**Remediation branch:** `feature/shelfwise-hardening-audit-remediation`  
**Date:** 2026-12-01  

## 1. Executive verdict

**CONDITIONAL PASS.**

All twelve audit findings (AUD-001 … AUD-012) were **reproduced and confirmed** against `9a2ab27`. Corrective implementations are on the remediation branch with automated verification. Critical correctness, authorization, concurrency, and AI-governance defects addressed in code are backed by tests. Live external AI/Shopify (G10) and full Docker Compose / staging soak (G11) remain **NOT VALIDATED**. This branch was **not** merged to `main`.

## 2. Reproduction evidence (AUD-001 … AUD-012)

| ID | Severity | Result | Reproduction evidence |
|---|---|---|---|
| AUD-001 | Critical | **CONFIRMED → FIXED** | Gate 4 accepted `"Acme military-grade waterproof…FDA certification"` with only `brand=Acme` (`passed_all=True`) on baseline. Post-fix: `passed_all=False`, status `BLOCKED`, unsupported certification/capability claims listed. |
| AUD-002 | Critical | **CONFIRMED → FIXED** | `POST …/process` called `force_claim=True`, overwriting active leases. Removed; fenced lease + generation token; PG concurrency suite 9/9. |
| AUD-003 | Critical | **CONFIRMED → FIXED** | Import/url-import accepted foreign `store_id`. Now `require_store_for_org`; negative multi-org tests. |
| AUD-004 | High | **CONFIRMED → FIXED** | Audit/generate/catalog mutations lacked `require_permission`. Full matrix applied; viewer negative tests. |
| AUD-005 | High | **CONFIRMED → FIXED** | `validate_field_texts` invented title/brand/sku fallbacks. Fallbacks removed; empty/unauthorized patches rejected; adversarial human-edit cases in eval + review tests. |
| AUD-006 | High | **CONFIRMED → FIXED** | Publish selected latest Shopify store. Now binds `product.store_id`; mismatch → 400; multi-store tests. |
| AUD-007 | High | **CONFIRMED → FIXED** | Generation ignored Idempotency-Key; URL import scanned latest 50. Durable `idempotency_records` + uniqueness; conflicting payload → 409. |
| AUD-008 | High | **CONFIRMED → FIXED** | Terminal suggestions re-approvable; no version freshness. Immutable terminals; stale version → 409; empty approved_fields rejected. |
| AUD-009 | High | **CONFIRMED → FIXED** | Mutation `RuntimeError` recorded FAILED. Now UNCERTAIN when success unknown; before_state/intent persisted; parallel publish blocked. |
| AUD-010 | High | **CONFIRMED → FIXED** | DNS validated then Scrapy/fetcher re-resolved hostname. Pinned IP connect + Host/SNI; redirect revalidation; rebinding fixture tests. |
| AUD-011 | Medium | **CONFIRMED → FIXED** | No ESLint; localStorage JWT without expiry; silent errors; no behavioral tests. ESLint + Vitest 33; expiry/logout; error surfacing. |
| AUD-012 | Medium | **CONFIRMED → FIXED** | Tracker VERIFIED vs readiness IMPLEMENTED inconsistency. Docs corrected; evidence mapped; migrations executed not assumed. |

**Disproved findings:** none.

## 3. Implemented fixes (summary)

- **Claim grounding:** `claim_grounding.py` extracts certifications, capabilities, materials, compatibility, metrics; independently binds evidence; AMBIGUOUS → `CLARIFICATION_REQUIRED` (not publishable).
- **Leases:** `catalog/lease.py` — claim/renew/commit fencing; no production lease steal.
- **Tenancy:** `identity/tenancy.py` — store/product org checks.
- **RBAC:** Sensitive + read routes use `require_permission`.
- **Idempotency:** `core/idempotency.py` + migration `0005_audit_remediation.py` (72h retention).
- **Review:** Terminal immutability, version pin, revalidation with approved fields only.
- **Shopify:** Destination bind, uncertain outcomes, actor recording, parallel lock.
- **SSRF:** Connection pin to validated address.
- **Frontend:** ESLint, session expiry, behavioral tests.
- **Migrations:** Fresh/upgrade tests; `alembic_version.version_num` widened for long revision IDs.

## 4. Changed files / migrations

Key additions:

- `backend/app/modules/generation/claim_grounding.py`
- `backend/app/modules/catalog/lease.py`
- `backend/app/modules/identity/tenancy.py`
- `backend/app/core/idempotency.py`
- `backend/alembic/versions/0005_audit_remediation.py`
- `backend/tests/fixtures/ai_governance_adversarial_v1.json`
- `backend/tests/test_*` (leases, tenancy, idempotency, SSRF pin, claim grounding, adversarial eval, PG concurrency, migrations)
- `frontend/.eslintrc.json`, Vitest suite, `frontend/docs/hardening/AUTH.md`
- Docs under `docs/hardening/*` (this file + matrices + reports)

## 5. Test commands and results

| Suite | Result |
|---|---|
| Backend pytest (no PG URL) | **204 passed, 13 skipped** |
| Backend pytest (with disposable PG 16) | **217 passed** (prior evidence run) |
| Claim adversarial eval | **0 critical false acceptances** / 177 cases |
| Frontend lint | **clean** |
| Frontend Vitest | **33 passed** |
| Frontend `tsc` + `next build` | **PASS** |
| Docker Compose smoke | **NOT VALIDATED** (compose idle; sock constraints earlier) |
| Live AI / live Shopify | **NOT VALIDATED** (not authorized) |

## 6. AI evaluation metrics

See `CLAIM_LEVEL_EVALUATION_REPORT.md`.

| Metric | Value |
|---|---:|
| Total cases | 177 |
| Critical false acceptances | **0** |
| False rejections (valid text) | **0** |
| Exact outcome match | 172/177 (97.2%) |
| Unsupported-claim detection recall (unsafe) | 95.9% |
| Valid-content acceptance | 100% |

## 7. Security & concurrency evidence

- Tenancy: `test_tenant_store_integrity.py`, `test_cross_tenant_security.py`
- RBAC: `test_rbac_permissions.py` + `ROUTE_AUTHORIZATION_MATRIX.md`
- Concurrency: `CONCURRENCY_VERIFICATION.md` — 9/9 PG tests, mutation sabotage caught
- SSRF: `test_ssrf_pinning.py` — rebinding between validate and connect

## 8. Remaining blockers

1. **G10** live AI + Shopify writeback against authorized resources.
2. **G11** Docker Compose end-to-end smoke + staging DLQ soak with recorded job recovery.
3. Non-critical claim extractors (colour / origin / Dolby) — documented gaps, not critical false accepts.
4. Pre-existing model↔migration index drift (40 older diffs) — documented in `MIGRATION_VERIFICATION.md`; outside 0005 scope.
5. JWT in `localStorage` — mitigated with expiry/clear; HttpOnly cookies deferred.

## 9. Git

- Branch: `feature/shelfwise-hardening-audit-remediation`
- Parent: `9a2ab27` on `main`
- **Not merged. Not pushed to both remotes by this assignment’s default.** Push of the feature branch may be requested separately.

## 10. Phase 2 readiness

**Not ready for Phase 2 commercial expansion** until G10 is executed with authorization and remaining operational evidence for G11 is captured. Corrective hardening acceptance for *automated* critical gates is satisfied on this branch; production readiness is **not** claimed.
