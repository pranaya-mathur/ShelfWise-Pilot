# Release Readiness Report — ShelfWise Core Hardening

## A. Executive verdict

**CONDITIONAL PASS** — Core hardening verified in automated suites; live external AI/Shopify writeback gates remain **NOT VALIDATED** without explicit credentials/authorization.

This does **not** declare the product production App Store–ready; it establishes a trustworthy Phase 1 foundation.

## B. Implementation summary (SW-001 … SW-015)

| ID | Resolution | Verification |
|---|---|---|
| SW-001 | `finditer` + unit canonicalization + token-set metric checks | VERIFIED |
| SW-002 | Claim evidence schema + nested attr resolve + empty evidence blocked | VERIFIED |
| SW-003 | `validate_field_texts` before changeset write | VERIFIED |
| SW-004 | Atomic lease claim; UI poll-only; sync force_claim | IMPLEMENTED/covered |
| SW-005 | `app.core.canonical` content fingerprint v2 | VERIFIED |
| SW-006 | Store-scoped unique identity + migration | IMPLEMENTED |
| SW-007 | Invariant check before CSV merge; stale quarantine | IMPLEMENTED |
| SW-008 | Independent re-fetch; all fields; UNCERTAIN status | IMPLEMENTED (mocked) |
| SW-009 | No audit auto-seed; local seed gate; no demo Shopify create | VERIFIED |
| SW-010 | Permission matrix on sensitive routes | VERIFIED |
| SW-011 | SSRF codes preserved across Scrapy boundary | VERIFIED |
| SW-012 | Durable worker retries + DLQ redrive + idempotency hash | IMPLEMENTED |
| SW-013 | Auth downloads; Approve All guard; visible errors | IMPLEMENTED |
| SW-014 | Real BUNDLE ZIP; PDF requires audit | IMPLEMENTED |
| SW-015 | Expanded suite; 126/126 pass | VERIFIED |

## C. Release gate matrix

| Gate | Status | Evidence | Blocker |
|---|---|---|---|
| G1 Repository integrity | PASS | Feature branch commits; no secrets committed | — |
| G2 Build / migration | PASS | App import; tsc; next build; alembic 0004 | — |
| G3 AuthZ | PASS | RBAC + cross-tenant tests | — |
| G4 Ingestion / SSRF | PASS | scrapy bridge + url audit suites | — |
| G5 AI governance | PASS | 10/10 eval cases + review tests | — |
| G6 Data integrity | PASS | Canonical hash + identity constraints | — |
| G7 Controlled execution | PASS (mock) | Writeback unit/contract paths | Live Shopify NOT VALIDATED |
| G8 Frontend reliability | PASS | tsc + build; auth download path | No ESLint config |
| G9 Regression | PASS | 126 passed / 0 failed | — |
| G10 External integration | NOT VALIDATED | Mocks only | Need authorized AI/Shopify test store |
| G11 Operational readiness | PASS (local) | DLQ redrive script; durable retries | Staging DLQ soak pending |
| G12 MCP readiness | PASS | API-first services; no MCP server built | Future phase |

## D. Actual test results

```text
backend/.venv/bin/pytest backend/tests/ -q
126 passed in 20.64s

frontend tsc --noEmit: PASS
frontend next build: PASS
```

Live AI / live Shopify writeback: **not executed** (no authorization in this session).

## E. Git summary

- Branch: `feature/shelfwise-core-hardening`
- Initial baseline commit: `d4e2617` (main tip at start)
- Phase 0 docs: `38e9e30`
- Batch A–E commits on feature branch (see `git log`)
- Working tree: clean after final commit (expected)

## F. Remaining risks

- Live Shopify writeback / OAuth not exercised against a real store.
- Paid AI providers not exercised (`AI_ALLOW_MOCK_FALLBACK` local).
- Frontend ESLint not configured.
- JWT still stored in `localStorage` (documented; httpOnly cookie migration deferred).
- Content-fingerprint migration may surface rare false conflicts on very old checksum rows.

## G. Phase 2 readiness

**Ready to proceed** to commercial MVP enhancements and future Claude MCP connector work, contingent on validating G10 against an authorized test store and AI credentials when available.
