# Remediation Release Gates (Phase 1.1)

**Branch:** `feature/shelfwise-hardening-audit-remediation`  
**Parent main:** `9a2ab27`  
**Date:** 2026-12-01  
**Verdict:** **CONDITIONAL PASS** — automated critical defects remediated; live G10 external integrations remain NOT VALIDATED.

## G1–G12 matrix

| Gate | Status | Evidence | Notes |
|---|---|---|---|
| G1 Repository integrity | PASS | Feature branch only; no merge to main; no secrets added | Do not auto-merge |
| G2 Build / migration | PASS | `tsc` PASS; `next build` PASS; alembic fresh+upgrade on SQLite + PostgreSQL (`test_migrations_remediation.py`); env.py widens `alembic_version.version_num` for long revision IDs | Migration file existence alone is insufficient — executed |
| G3 AuthZ | PASS | Full route matrix; RBAC on mutation + read routes; tenancy helpers; negative viewer tests | See `ROUTE_AUTHORIZATION_MATRIX.md` |
| G4 Ingestion / SSRF | PASS | URL lease fencing; pinned DNS connection; redirect revalidation; SSRF unit + pinning tests | Connection-level pinning verified in fixtures, not against real metadata |
| G5 AI governance | PASS | 177 adversarial cases; **0 critical false acceptances**; claim-level Gate 4 | Live LLM generation quality NOT VALIDATED |
| G6 Data integrity | PASS | Store-scoped identity; tenant store checks; review version freshness; export invariants | — |
| G7 Controlled execution | PASS (contract) | Shopify writeback: product.store_id bind, UNCERTAIN on mutation timeout, parallel publish lock, before_state persistence | Live Shopify NOT VALIDATED |
| G8 Frontend reliability | PASS | ESLint clean; Vitest 33/33; JWT expiry + logout; silent-error fixes; tsc + build | localStorage JWT remains (documented Phase 2 cookie path) |
| G9 Regression | PASS | Backend **204 passed, 13 skipped** (PG skipped without DATABASE_URL); with PG: **217 passed** | Skips are postgres-marked only |
| G10 External integration | NOT VALIDATED | No paid AI calls; no live Shopify mutations this session | Requires explicit credentials + budget |
| G11 Operational readiness | NOT VALIDATED | LocalStack redrive script exists; PG concurrency verified on Homebrew PG 16 | Docker compose smoke + staging DLQ soak not executed this session |
| G12 MCP readiness | NOT APPLICABLE | Explicitly out of scope for Phase 1.1 | No MCP/Skills built |

## Status vocabulary

- **PASS** — executed with evidence in this remediation
- **FAIL** — executed and failed acceptance
- **NOT VALIDATED** — required evidence unavailable / not authorized
- **NOT APPLICABLE** — explicitly excluded from this phase

## Commands executed (this remediation)

```text
# Backend (no DATABASE_URL)
cd backend && .venv/bin/python -m pytest tests -q
# → 204 passed, 13 skipped in ~27s

# Backend with PostgreSQL (Homebrew disposable cluster; prior session)
DATABASE_URL=postgresql://postgres@127.0.0.1:54329/postgres \
  .venv/bin/python -m pytest tests -q
# → 217 passed

# Claim eval
.venv/bin/python scripts/run_claim_eval.py --check
# → 0 critical false acceptances

# Frontend
cd frontend && npm run lint && npx tsc --noEmit && npm run test:ci && npm run build
# → ESLint clean; 33 tests; build OK
```

## Honest non-claims

- Universal hallucination prevention is **not** claimed (known non-critical gaps: colour, country-of-origin, Dolby).
- Staging operational readiness is **not** PASS based solely on LocalStack scripts.
- Production App Store readiness is **not** declared while G10/G11 remain open.
