# Architecture and Data Model

Branch `feature/shelfwise-commercial-mvp`. Stack: FastAPI, async SQLAlchemy 2.x, Pydantic v2, Alembic (PostgreSQL target; SQLite for tests/demo), Next.js 14 frontend.

## Module map (`backend/app/modules`)

| Module | Responsibility |
|---|---|
| `identity` | Orgs, users, memberships, JWT auth, RBAC permission matrix (owner/admin/catalog_manager/reviewer/publisher/viewer), tenant resolution (`get_current_org_id`) |
| `catalog` | Products, versions (immutable snapshots + checksum), variants, workspace listing/detail, CSV ingestion |
| `acquisition` | Website discovery (domain allowlist, sitemap, collection pages), data sources, sync runs/schedules, Shopify cursor pagination + webhook, SSRF-pinned fetcher |
| `audit` | Rule engine: v1.0.0 (16 rules, frozen) and v2.0.0 (75 rules / 8 areas / category packs), scoring, SEO intelligence |
| `generation` | AI field registry, prompts (v1.2.0), mock adapter, claim-level grounding, multi-stage validation, usage/quota |
| `knowledge` | Product evidence (manual + text-layer PDF), conflict handling, versioned brand policies (system > store > org) |
| `review` | Suggestions -> review decisions -> approved changesets (pinned to source version + policy version) |
| `delivery` | CSV/PDF exports (stale-export gates), Shopify connect/sync/controlled writeback (lease fencing, idempotency, live re-fetch verify) |
| `monitoring` | Monitoring events + notifications, post-publish re-audit, governed rollback, impact analytics |
| `jobs` | Durable job queue with leases/fencing, worker, retries, cancellation, progress |
| `observability` | Readiness, stats, request telemetry |

## Request / data flow

```
Source (CSV / URL / sitemap / collection / Shopify)
  -> acquisition (SSRF-pinned fetch, allowlist) -> catalog (Product + ProductVersion + ProductVariant)
  -> audit (v1 or v2 rule set, pack-aware)  -> AuditRun/AuditResult/Issue (+ coverage)
  -> knowledge (evidence, conflicts, brand policy)  -> generation (grounded AI proposal; mock provider in tests/demo)
  -> review (human decision) -> ApprovedChangeset (pinned: source version hash, policy version)
  -> delivery: CSV export  OR  Shopify controlled writeback (preflight, lease, idempotency, live re-fetch verify)
  -> monitoring: PublishEvent outcome events; post-publish new version + re-audit (PostPublishCheck)
  -> analytics (persisted data only) / rollback (new governed changeset)
```

## Tables (33)

Tenancy/identity: `organizations`, `users`, `memberships`, `stores`.
Catalog: `products`, `product_versions`, `product_variants`, `catalog_imports`, `url_import_items`.
Acquisition: `discovery_sessions`, `discovered_urls`, `data_sources`, `sync_runs`.
Audit: `audit_runs`, `audit_results`, `issues`.
Generation/review: `suggestions`, `review_decisions`, `approved_changesets`, `usage_events`.
Knowledge: `product_evidence`, `brand_policies`, `brand_policy_versions`.
Delivery: `export_jobs`, `publish_jobs`, `publish_events`.
Monitoring: `monitoring_events`, `notifications`, `post_publish_checks`.
Platform: `durable_jobs`, `durable_job_items`, `idempotency_records`.

Migrations: `0001`-`0005` (Phase 1/1.1) then `0006` jobs/workspace/variants, `0007` acquisition, `0008` audit v2 coverage, `0009` knowledge/policy, `0010` monitoring/post-publish. All Commercial MVP migrations are additive and idempotent (`_has_table` / column guards). Alembic head: `0010`.

## Key invariants (preserved from Phase 1.1)

* Every table query is scoped by `org_id`; cross-tenant access returns 404 (asserted in unit tests and the E2E demo).
* Approved changesets are pinned to the source version checksum; publish refuses stale versions (409) and non-writable fields (422) **before** any state change.
* Writeback holds a lease with fencing token; idempotency keys make retries safe; uncertain outcomes are recorded as `PUBLISH_UNCERTAIN`, never as success.
* All outbound fetches go through the SSRF-pinned fetcher (resolved IP pinned, private ranges blocked, redirects re-validated).
* AI output passes claim-level grounding (numbers/units/durations traceable to stored facts or non-conflicted evidence) and brand-policy gates; policy version is pinned on the changeset.
* Post-publish never alters a publish result; rollback is a new governed changeset, not a direct write.
