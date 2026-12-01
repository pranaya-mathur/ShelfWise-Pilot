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
| SW-021 | Extended audit | NOT_STARTED | | | |
| SW-022 | Category packs | NOT_STARTED | | | |
| SW-023 | SEO intelligence | NOT_STARTED | | | |
| SW-024 | Expanded AI fields | NOT_STARTED | | | |
| SW-025 | Product evidence | NOT_STARTED | | | |
| SW-026 | Brand policies | NOT_STARTED | | | |
| SW-027 | Monitoring | NOT_STARTED | | | |
| SW-028 | Post-publish/rollback | NOT_STARTED | | | |
| SW-029 | Impact analytics | NOT_STARTED | | | |
