# MCP Tool Registry (SW-057)

Sixteen public tools. Tenant always from OAuth token. No publish/rollback/SQL/shell/secrets tools.

| Tool | Scope | Async | Notes |
|---|---|---|---|
| `get_workspace_overview` | catalog.read | no | Quotas + plan |
| `list_catalog_products` | catalog.read | no | Paginated |
| `get_product_intelligence` | intelligence.read | no | Control-tower aggregate |
| `discover_website_catalog` | catalog.read | yes → `WEBSITE_DISCOVERY` | http(s) only |
| `run_catalog_audit` | catalog.read + RBAC AUDIT_RUN | yes → `CATALOG_AUDIT` | |
| `get_catalog_audit_results` | catalog.read | no | |
| `get_seo_recommendations` | catalog.read | no | Deterministic rules |
| `get_competitor_benchmark` | intelligence.read | no | |
| `get_visual_intelligence` | intelligence.read | no | OCR sanitized |
| `get_commercial_performance` | intelligence.read | no | Never silent fixtures |
| `get_optimization_opportunities` | intelligence.read | no | |
| `generate_optimization_drafts` | optimization.draft | yes → `AI_GENERATION` | Review required |
| `get_pending_reviews` | catalog.read | no | |
| `get_optimization_impact` | intelligence.read | no | Correlation ≠ causality |
| `generate_catalog_report` | export (or summary) | yes → `EXPORT` | |
| `get_job_status` | monitoring.read / catalog.read | no | Authoritative |

Envelope fields: `status`, `org_id`, `provenance`, `freshness`, `coverage`, `confidence`, `warnings`, `job_id`, `pagination`, `app_links`, `correlation_id`, `data`.
