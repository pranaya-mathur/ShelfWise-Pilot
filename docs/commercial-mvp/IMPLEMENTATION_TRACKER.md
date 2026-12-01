# Commercial MVP Implementation Tracker

Branch: `feature/shelfwise-commercial-mvp`  
Baseline: `8bd3042`

| ID | Feature | Status | Changed modules | Tests | Evidence / limitations |
|---|---|---|---|---|---|
| SW-030 | Durable jobs | IMPLEMENTED | `jobs/*`, worker, migration 0006 | `test_commercial_batch_a` | Handlers for all types expand in later batches |
| SW-018 | Product workspace | IMPLEMENTED | `product_workspace.py`, catalog router | same | Frontend catalog UI in Batch A/F |
| SW-019 | Variants | IMPLEMENTED | `ProductVariant`, Shopify sync | same | CSV variant rows expand Batch B |
| SW-016 | Website discovery | IMPLEMENTED | `modules/acquisition/{domain,discovery,handlers,router}.py`, migration 0007, `WebsiteDiscoveryPanel` | `test_commercial_batch_b`, `WebsiteDiscoveryPanel.test` | Domain allowlist = seed host + www only; confirm re-checks allowlist; JS-rendered sites not crawled; robots.txt used only for sitemap discovery |
| SW-017 | Sitemap/collection | IMPLEMENTED | `acquisition/sitemap.py`, `fetcher.fetch_resource` | same | defusedxml, gzip-bomb cap, depth/file/url limits; collection pagination bounded (default 20/hard 50 pages) |
| SW-020 | Sync schedules | IMPLEMENTED | `acquisition/sync.py`, worker schedule tick, Shopify cursor pagination, webhook | same | Never auto-deletes (`deletions_applied` always 0); missing URLs only flagged when discovery complete; webhook needs `SHOPIFY_WEBHOOK_SECRET`; no live Shopify validation (G10/G11) |
| SW-021 | Extended audit (rule set v2.0.0) | IMPLEMENTED | `audit/rules/v2/{view,rules,packs}.py`, `rules/ruleset.py`, `audit/service.py`, `scoring.py`, migration 0008, `CatalogAuditWorkspace` | `test_commercial_batch_c`, `AuditSeo.test` | 73 rules over 8 areas; outcomes PASS/FAIL/NOT_APPLICABLE/NOT_EVALUATED; v1.0.0 unchanged (16 rules, reproducible); audit also now persists `latest_quality_score`/`latest_issue_count` on products |
| SW-022 | Category packs | IMPLEMENTED | `rules/v2/packs.py`, `GET /v1/audits/packs` | same | electronics/apparel/beauty/furniture/general; deterministic keyword resolution; keyword-based (no ML taxonomy); coverage metrics per result + run |
| SW-023 | SEO intelligence | IMPLEMENTED | `audit/seo.py`, `/v1/seo/*`, `SeoIntelligence` | same | On-page only; no search volume/ranking/traffic data (explicitly reported null); suggestions built only from stored fields; SEO title/meta/alt are NOT_EVALUATED unless the source captured them |
| SW-024 | Expanded AI fields | NOT_STARTED | | | |
| SW-025 | Product evidence | NOT_STARTED | | | |
| SW-026 | Brand policies | NOT_STARTED | | | |
| SW-027 | Monitoring | NOT_STARTED | | | |
| SW-028 | Post-publish/rollback | NOT_STARTED | | | |
| SW-029 | Impact analytics | NOT_STARTED | | | |
