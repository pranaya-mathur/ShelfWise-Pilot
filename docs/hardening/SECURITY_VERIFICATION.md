# Security Verification

## SSRF (SW-011)

- Middleware writes `spider.errors` before `IgnoreRequest`.
- Bridge pre-validates with `SSRFValidator` before subprocess crawl.
- Spider errback parses `[SSRF_BLOCKED]` fallback messages.
- Evidence: `backend/.venv/bin/pytest backend/tests/test_scrapy_bridge.py` — **PASS** (previously 3 failures).

## RBAC (SW-010)

- Permission matrix enforced on approve, export, publish, seed, store connect.
- Soft tenancy remains local-only; JWT roles enforced when authenticated.
- Evidence: `test_rbac_permissions.py` viewer export → **403**.

## Tenant isolation

- Existing `test_cross_tenant_security.py` retained.
- Store-scoped product identity prevents cross-store SKU collision (SW-006).

## Demo isolation (SW-009)

- Audit no longer auto-seeds.
- Seed endpoint local-only + permission.
- Shopify status GET never creates demo stores.
- Evidence: `test_demo_isolation.py`.
