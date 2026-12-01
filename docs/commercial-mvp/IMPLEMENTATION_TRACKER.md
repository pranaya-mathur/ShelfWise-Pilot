# Commercial MVP Implementation Tracker

Branch: `feature/shelfwise-commercial-mvp`  
Baseline: `8bd3042`

| ID | Feature | Status | Changed modules | Tests | Evidence / limitations |
|---|---|---|---|---|---|
| SW-030 | Durable jobs | IMPLEMENTED | `jobs/*`, worker, migration 0006, `JobCenter` | `test_commercial_batch_a` | Handlers for discovery/sync added in Batch B; audits are still run synchronously in-request from the UI (durable audit job for >10k catalogs is a follow-up) |
| SW-018 | Product workspace | IMPLEMENTED | `product_workspace.py`, catalog router | same | Catalog UI (`ProductCatalog`) shipped |
| SW-019 | Variants | IMPLEMENTED | `ProductVariant`, Shopify sync | same | CSV variant rows expand Batch B |
| SW-016 | Website discovery | IMPLEMENTED | `modules/acquisition/{domain,discovery,handlers,router}.py`, migration 0007, `WebsiteDiscoveryPanel` | `test_commercial_batch_b`, `WebsiteDiscoveryPanel.test` | Domain allowlist = seed host + www only; confirm re-checks allowlist; JS-rendered sites not crawled; robots.txt used only for sitemap discovery |
| SW-017 | Sitemap/collection | IMPLEMENTED | `acquisition/sitemap.py`, `fetcher.fetch_resource` | same | defusedxml, gzip-bomb cap, depth/file/url limits; collection pagination bounded (default 20/hard 50 pages) |
| SW-020 | Sync schedules | IMPLEMENTED | `acquisition/sync.py`, worker schedule tick, Shopify cursor pagination, webhook | same | Never auto-deletes (`deletions_applied` always 0); missing URLs only flagged when discovery complete; webhook needs `SHOPIFY_WEBHOOK_SECRET`; no live Shopify validation (G10/G11) |
| SW-021 | Extended audit (rule set v2.0.0) | IMPLEMENTED | `audit/rules/v2/{view,rules,packs}.py`, `rules/ruleset.py`, `audit/service.py`, `scoring.py`, migration 0008, `CatalogAuditWorkspace` | `test_commercial_batch_c`, `AuditSeo.test` | 75 rules over 8 areas (73 + 2 brand-policy rules, NOT_EVALUATED when no policy); outcomes PASS/FAIL/NOT_APPLICABLE/NOT_EVALUATED; v1.0.0 unchanged (16 rules, reproducible); audit also now persists `latest_quality_score`/`latest_issue_count` on products |
| SW-022 | Category packs | IMPLEMENTED | `rules/v2/packs.py`, `GET /v1/audits/packs` | same | electronics/apparel/beauty/furniture/general; deterministic keyword resolution; keyword-based (no ML taxonomy); coverage metrics per result + run |
| SW-023 | SEO intelligence | IMPLEMENTED | `audit/seo.py`, `/v1/seo/*`, `SeoIntelligence` | same | On-page only; no search volume/ranking/traffic data (explicitly reported null); suggestions built only from stored fields; SEO title/meta/alt are NOT_EVALUATED unless the source captured them |
| SW-024 | Expanded AI fields | IMPLEMENTED | `generation/field_registry.py`, `schemas/prompts/validation/service`, mock adapter, `review/*`, `delivery/shopify/writeback.py`, `AiOptimization`, `SuggestionQueue` | `test_commercial_batch_d`, `KnowledgePolicy.test` | Fields: title, description, seo_title, meta_description, bullet_points, tags, image_alt_text with registry constraints + claim grounding; only title/description are Shopify-writable (publish of other fields refused with 422 before any state change; they are review/export only). Claim grounding now also recognises duration metrics (hours/years/months/days). Prompt v1.2.0 |
| SW-025 | Product evidence | IMPLEMENTED | `modules/knowledge/{models,evidence,pdf_text,router}.py`, migration 0009, `ProductKnowledge` | same | Tenant-isolated; dedupe by (product,attribute,source,value); conflicting values (or contradicting the stored snapshot) become CONFLICTED, are removed from AI grounding and need a human resolution note; PDF = text-layer only via pypdf (no OCR; image-only → `NO_TEXT_LAYER`; 10 MB / 40 pages); extraction is `Key: Value` lines only |
| SW-026 | Brand policies | IMPLEMENTED | `knowledge/policy.py`, generation prompt/Gate 2, audit v2 policy rules, `ApprovedChangeset.brand_policy_version_id/policy_meta`, `BrandPolicies` | same | Versioned; precedence system > store > org; store `allowed_terms` can relax org bans only; system-banned terms can never be allowed (422 on write, ignored on resolve); policy version pinned to suggestion + changeset; ORG_ADMIN required to write |
| SW-027 | Monitoring | IMPLEMENTED | `modules/monitoring/{models,service,router}.py`, migration 0010, writeback outcome hook, `MonitoringCenter` | `test_commercial_batch_e`, `MonitoringImpact.test` | Event types: PUBLISH_FAILED / STALE_CONFLICT / PUBLISH_UNCERTAIN (inline on publish), SYNC_FAILED / STALE_CHANGESET / EVIDENCE_CONFLICT / PUBLISH_* (on-demand `POST /v1/monitoring/scan`), QUALITY_REGRESSION / POST_PUBLISH_FAILED (post-publish). Dedupe per tenant while unresolved; ack/resolve (note required); conditions that clear are auto-resolved by `system`; notifications are in-app only (no email/Slack delivery); scan is on-demand, not scheduled |
| SW-028 | Post-publish/rollback | IMPLEMENTED | `monitoring/post_publish.py`, `delivery/shopify/writeback.py`, `PublishingCenter` | same | After SUCCEEDED: new `ProductVersion` (origin `post_publish_refetch`) from the already re-fetched live product, re-audit (same rule set/context as the pre-publish score), `PostPublishCheck` linked to `PublishEvent`/`PublishJob`; pipeline failure never changes the publish result. Rollback = NEW suggestion+review decision+changeset pinned to the current version hash (refused if title/description drifted since publish, if job not SUCCEEDED, a rollback is pending, or the job is itself a rollback); `execute=true` goes through `execute_controlled_publish`. Only title/description are restorable (the only Shopify-writable fields). Verified against the in-repo Shopify mock/fake only (G10/G11 not live-validated) |
| SW-029 | Impact analytics | IMPLEMENTED | `monitoring/analytics.py`, `/v1/analytics/{impact,overview}`, `ImpactAnalytics`, `OverviewMetrics` | same | Aggregates persisted post-publish checks/changesets/suggestions only; revenue/traffic/conversion are always `null` with a data-limits statement; empty windows show zeros/nulls not placeholders; Overview tiles are live counts |

## Batch F - UX integration, E2E demo, release evidence

| ID | Item | Status | Evidence |
|---|---|---|---|
| SW-F1 | 14 API-backed navigation modules (Overview, Data Sources, Product Catalog, Catalog Audit, SEO Intelligence, AI Optimization, Review, Publishing, Product Knowledge, Brand Policies, Monitoring, Impact Analytics, Integrations, Settings) | IMPLEMENTED | `Sidebar.tsx`, `SettingsWorkspace.tsx`, `IntegrationsWorkspace.tsx`, `SettingsIntegrations.test.tsx` (asserts all 14 labels) |
| SW-F2 | Synthetic fixture (2 orgs, 3 sources, 5 categories, 120+12 products, 320 variants, conflicts; labelled synthetic) | IMPLEMENTED | `backend/scripts/synthetic_demo.py` |
| SW-F3 | E2E through real HTTP API/DB (19 steps) | IMPLEMENTED, PASS | `scripts/e2e_demo.py`, `tests/test_commercial_e2e_demo.py`, `e2e_results.json` |
| SW-F4 | Perf harness 100 / 1k / 10k with hardware documented | IMPLEMENTED | `scripts/perf_harness.py`, `perf_results.json`, `E2E_AND_PERFORMANCE_RESULTS.md` |
| SW-F5 | Defect fix: post-publish variant lazy-load (found by E2E) | FIXED | `monitoring/post_publish.py` |
| SW-F6 | Release docs | DONE | ARCHITECTURE_AND_DATA_MODEL, FEATURE_AND_API_GUIDE, AUDIT_AND_GOVERNANCE_RULES, E2E_AND_PERFORMANCE_RESULTS, RELEASE_READINESS_REPORT |

### Verification (Batch F)

* Backend: `pytest` -> 325 passed, 13 skipped (all 13 skips are PostgreSQL-only tests: migration remediation + PG lease concurrency; `DATABASE_URL` is not PostgreSQL here).
* Frontend: `tsc --noEmit` clean, `next lint` clean, `vitest run` 51 passed (10 files), `next build` succeeds.

### Follow-ups (not done)

* Durable-job-backed audits for very large catalogs.
* Scheduled monitoring scan and external notification channels (email/Slack).
* PostgreSQL run of the full suite, perf harness and E2E; live Shopify validation (G10/G11).
* OCR for scanned PDFs; richer CSV variant import.
