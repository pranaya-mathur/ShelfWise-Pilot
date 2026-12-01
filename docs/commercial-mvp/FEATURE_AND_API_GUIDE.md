# Feature and API Guide

All routes are under `/v1`. Auth: JWT (`/auth/login`) with RBAC; local soft tenancy (`X-Org-Id`) only when `ENVIRONMENT=local` and enabled. UI: the 14 navigation modules are in the left sidebar (plus Job Center and Export & Reports).

| # | UI module | What it does | Main API |
|---|---|---|---|
| 1 | Overview | Live catalog/quality/publish counts, latest audit | `GET /analytics/overview`, `GET /audits/latest` |
| 2 | Data Sources | CSV/URL import, website discovery (sitemap/collection), sync sources + schedules | `POST /discovery`, `PATCH /discovery/{id}/selection`, `POST /discovery/{id}/confirm`, `/sync/data-sources`, `/sync/runs`, `/catalogs/imports` |
| 3 | Product Catalog | Workspace listing/search, detail with variants, versions, scores | `GET /products?workspace=true`, `GET /products/{id}/detail`, `POST /products/bulk/audit` |
| 4 | Catalog Audit | Run v1.0.0 or v2.0.0, coverage, category packs, issues | `POST /audits`, `GET /audits/{id}/results`, `GET /audits/packs`, `GET /audits/rules` |
| 5 | SEO Intelligence | On-page SEO score/recommendations (no volume data) | `GET /seo/overview`, `GET /seo/products/{id}` |
| 6 | AI Optimization | Grounded proposals for 7 fields (title, description, seo_title, meta_description, bullets, tags, image alt) | `POST /suggestions/generate`, `GET /ai/fields`, `GET /suggestions` |
| 7 | Review | Approve/reject/edit proposals -> pinned changeset | `POST /suggestions/{id}/decision`, `/suggestions/bulk-decision`, `GET /changesets/{id}/verify` |
| 8 | Publishing | Publish history, post-publish check, governed rollback | `GET /publish-jobs`, `GET /post-publish`, `POST /post-publish/{job}/rollback` |
| 9 | Product Knowledge | Add evidence (manual, text PDF), resolve conflicts with note | `/evidence/products/{id}`, `GET /evidence/conflicts`, `POST /evidence/{id}/resolve` |
| 10 | Brand Policies | Versioned org/store rules (ORG_ADMIN to write), effective view | `/brand-policies*` |
| 11 | Monitoring | Events, dedupe, ack/resolve (note required), on-demand scan, in-app notifications | `/monitoring/{events,summary,scan,notifications}` |
| 12 | Impact Analytics | Quality change from verified publishes; revenue/traffic always null | `GET /analytics/impact` |
| 13 | Integrations | Shopify connect, sync, controlled publish, connections + sync runs | `/stores/shopify/*`, `/sync/*` |
| 14 | Settings | Workspace/SKU quota, AI usage, effective policy, field writeback capability, system readiness | `GET /workspace`, `GET /usage`, `GET /brand-policies/effective`, `GET /ai/fields`, `/observability/*` |
| - | Export & Reports | CSV of approved changes, PDF quality report (latest completed audit) | `POST /exports`, `GET /exports/{id}/download` |
| - | Job Center | Durable job progress/cancel/retry | `/jobs*` |

## Field writeback matrix

Shopify-writable: `title`, `description`. Review/export only (writeback returns 422 before any state change): `seo_title`, `meta_description`, `bullet_points`, `tags`, `image_alt_text`.

## Scripts

* `backend/scripts/synthetic_demo.py` - labelled synthetic fixture (2 orgs, 3 sources, 5 categories, >=100 products, multi-variant, conflicts).
* `backend/scripts/e2e_demo.py --products 120` - 19-step E2E through the real HTTP API and schema.
* `backend/scripts/perf_harness.py --sizes 100 1000 10000` - timing harness (SQLite, in-process).
