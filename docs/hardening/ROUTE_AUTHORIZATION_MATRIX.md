# Route Authorization Matrix (AUD-004)

**Branch:** `feature/shelfwise-hardening-audit-remediation`  
**Baseline main:** `9a2ab27`  
**Enforcement:** `require_permission` + org-scoped queries + `identity/tenancy.py` for store/product IDs  
**Soft-tenancy:** Allowed only when `settings.allow_soft_tenancy` (local). JWT callers always enforce role matrix.

| Endpoint | Method | Permission | Tenant validation | Actor attribution | Positive test | Negative test |
|---|---|---|---|---|---|---|
| `/v1/catalogs/imports` | POST | `catalog.write` | org_id; `require_store_for_org` if store_id | JWT user / soft-local | catalog manager import | viewer 403 (`test_rbac_permissions`) |
| `/v1/catalogs/imports` | GET | `catalog.read` | org_id filter | — | viewer list OK | unauthenticated 401 when soft off |
| `/v1/catalogs/imports/{id}` | GET | `catalog.read` | org_id + import_id | — | owner get | cross-org 404 |
| `/v1/catalogs/imports/upload-direct` | POST | `catalog.write` | org_id; store ownership | — | manager upload | viewer 403; foreign store 404 |
| `/v1/catalogs/url-imports` | POST | `catalog.write` | org_id; store ownership; durable idempotency | — | manager create | viewer 403; foreign store 404 |
| `/v1/catalogs/url-imports/{id}/process` | POST | `catalog.write` | org_id; fenced lease (no steal) | claim_owner worker id | manager process | viewer 403; concurrent loser skips |
| `/v1/catalogs/url-imports/{id}` | GET | `catalog.read` | org_id | — | poll status | cross-org 404 |
| `/v1/products` | GET | `catalog.read` | org_id | — | list products | cross-tenant isolation |
| `/v1/products/{id}` | GET | `catalog.read` | org_id | — | get product | foreign product 404 |
| `/v1/products/{id}/issues` | GET | `catalog.read` | org_id | — | issues | foreign 404 |
| `/v1/products/seed-blueprint-fixtures` | POST | `catalog.seed_demo` | org_id; ENVIRONMENT=local | — | local seed | non-local 403; viewer 403 |
| `/v1/audits` | POST | `audit.run` | org_id; store ownership | — | reviewer run | viewer 403 |
| `/v1/audits` | GET | `catalog.read` | org_id | — | list | — |
| `/v1/audits/latest` | GET | `catalog.read` | org_id | — | latest | — |
| `/v1/audits/rules` | GET | `catalog.read` | n/a (static) | — | rules | viewer OK |
| `/v1/audits/{id}` | GET | `catalog.read` | org_id | — | get | cross-org 404 |
| `/v1/audits/{id}/results` | GET | `catalog.read` | org_id | — | results | cross-org 404 |
| `/v1/audits/products/{id}/issues` | GET | `catalog.read` | org_id | — | issues | — |
| `/v1/suggestions/generate` | POST | `generation.run` | org_id; store/product tenancy; idempotency | — | reviewer generate | viewer 403 |
| `/v1/suggestions` | GET | `catalog.read` | org_id join | — | list | — |
| `/v1/suggestions/{id}` | GET | `catalog.read` | org_id join | — | detail | cross-org 404 |
| `/v1/usage` | GET | `catalog.read` | org_id | — | usage | — |
| `/v1/suggestions/{id}/decision` | POST | `review.decide` | org_id; version freshness | `actor_id` from JWT | approve/reject | viewer 403; stale 409 |
| `/v1/suggestions/bulk-decision` | POST | `review.decide` | org_id | actor_id | bulk | viewer 403 |
| `/v1/changesets` | GET | `catalog.read` | org_id | — | list | — |
| `/v1/changesets/{id}/verify` | GET | `catalog.read` | org_id | — | verify | — |
| `/v1/review/summary` | GET | `catalog.read` | org_id | — | summary | — |
| `/v1/exports` | POST | `export.create` | org_id | — | publisher export | viewer 403 |
| `/v1/exports` | GET | `catalog.read` | org_id | — | list | — |
| `/v1/exports/summary` | GET | `catalog.read` | org_id | — | summary | — |
| `/v1/exports/{id}` | GET | `catalog.read` | org_id | — | status | — |
| `/v1/exports/{id}/download` | GET | `catalog.read` | org_id | — | download | cross-org 404 |
| `/v1/stores/shopify/connect` | POST | `store.connect` | org_id | — | connect | viewer 403 |
| `/v1/stores/shopify/callback` | GET | OAuth state/HMAC | state-bound org_id | OAuth | callback | bad HMAC 401 |
| `/v1/stores/shopify/status` | GET | `catalog.read` | org_id | — | status | — |
| `/v1/stores/shopify/sync` | POST | `store.connect` | org_id; store ownership | — | sync | foreign store 404 |
| `/v1/publish-jobs` / `/stores/shopify/publish` | POST | `publish.shopify` | product.store_id binding | actor_id | publish | viewer 403; store mismatch 400 |
| `/v1/publish-jobs` | GET | `catalog.read` | org_id | — | list | — |
| `/v1/publish-jobs/{id}` | GET | `catalog.read` | org_id | — | get | — |

## Role → permission summary

| Role | Key permissions |
|---|---|
| owner / admin | all |
| catalog_manager | catalog.*, audit.run, generation.run, review.decide, export.create, store.connect |
| reviewer | catalog.read, audit.run, generation.run, review.decide |
| publisher | catalog.read, export.create, publish.shopify, store.connect |
| viewer | catalog.read only |

## Evidence

- `backend/tests/test_rbac_permissions.py` — viewer blocked from catalog write, audit, generation, export, publish
- `backend/tests/test_tenant_store_integrity.py` — cross-tenant store_id rejected
- `backend/tests/test_cross_tenant_security.py` — product/org isolation
