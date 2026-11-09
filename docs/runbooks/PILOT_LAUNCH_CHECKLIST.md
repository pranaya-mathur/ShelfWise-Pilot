# Pilot Launch Readiness Checklist (25-Point Operational Matrix)

**Target Milestone:** Real Shopify Connected Pilot  
**Status:** Engineering pilot — items below reflect current code, not marketing claims.

---

## Ops bootstrap (Docker)

- [x] `docker-compose.yml` ships Postgres + LocalStack + API + import worker + web
- [x] Env matrix documented in `docs/runbooks/ENV_MATRIX.md`
- [ ] `docker compose up --build` healthy on the pilot laptop
- [ ] Root `.env` filled for staging pilot (not local demo defaults)

## Shopify OAuth pilot (required for live store)

- [ ] Create a Shopify custom app (Admin API) with `read_products,write_products`
- [ ] Set `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`
- [ ] Set `SHOPIFY_OAUTH_REDIRECT_URI` to a publicly reachable callback (or localhost for partners tunnel)
- [ ] Set `ENVIRONMENT=staging`, `SHOPIFY_ALLOW_MOCK=false`, `AUTH_SOFT_TENANCY=false`
- [ ] Set strong `SECRET_KEY` (JWT + Fernet)
- [ ] Register/login in ShelfWise UI → Connect shop domain → complete OAuth consent
- [ ] Confirm callback verifies **HMAC + state**, then Sync → Review → Publish

## 1. Multi-Tenant Data Isolation & Security (Points 1–5)
- [x] **01.** Tenant Context Enforced: API queries filter by active workspace `org_id` (JWT membership or local soft tenancy).
- [x] **02.** Cross-tenant resource lookups return `404` (soft mode) / membership spoof returns `403` (JWT).
- [x] **03.** Token Encryption: Store credentials encrypted via Fernet when secrets configured.
- [x] **04.** Immutable Snapshot Integrity: Product versions pinned with canonical SHA-256 fingerprints.
- [x] **05.** Cross-tenant suite covered; JWT org isolation covered in `test_jwt_auth.py`.

## 2. Ingestion & Deterministic Diagnostic Engine (Points 6–10)
- [x] **06.** Streaming File Parsing: Bounded memory allocation handling large CSV/XLSX files.
- [x] **07.** Five Diagnostic Dimensions: Completeness, Accuracy, Clarity, Discoverability, Policy evaluated statically.
- [x] **08.** Zero Scoring Variance: 100% reproducible scoring without stochastic drift.
- [x] **09.** Row Error Ledger: Malformed CSV rows quarantined into database ledger without job crash.
- [x] **10.** Rule Registry Integrity: All rules verified loaded with correct weights via `/v1/observability/readiness`.

## 3. Grounded AI Generation & Validation Gates (Points 11–15)
- [x] **11.** Provider-Neutral LLM Adapter: Seamless switching between Gemini, Anthropic, and OpenAI.
- [x] **12.** Fact-Anchored Prompts: Suggestions strictly bounded by verified source attributes.
- [x] **13.** Hard Validation Gates: Negative constraints (banned keywords, spec hallucination) enforced pre-storage.
- [x] **14.** Rejection Rate Metering: Gate rejection tracked and reported in real-time operational stats.
- [x] **15.** Token Quota Tracking: Input/output tokens and cost tracked per suggestion in `usage_metrics`.

## 4. Human Review & Controlled Writeback (Points 16–20)
- [x] **16.** Granular Review Decision State Machine: Full support for Approve, Reject, Edit-and-Approve.
- [x] **17.** Field-Level Isolation: Mutations patch only human-approved fields (`title`, `description`).
- [x] **18.** Preflight Concurrency Protection: Live Shopify hash verified against approved version before mutation.
- [x] **19.** Automatic Conflict Quarantining: Live drift flagged as `STALE_CONFLICT` with actionable error.
- [x] **20.** Immutable Publish Events Audit Trail: Full writeback lifecycle permanently recorded.

## 5. Observability, SRE & Operations (Points 21–25)
- [x] **21.** W3C Distributed Tracing: Injected `traceparent` and `X-Correlation-ID` across all HTTP responses.
- [x] **22.** Structured JSON Logging: Contextual metadata (`duration_ms`, `org_id`, `correlation_id`) emitted.
- [x] **23.** Latency Percentiles Monitoring: Real-time calculation of p50, p90, p95, and p99.
- [x] **24.** Prometheus Exposition: Standard `/metrics` and `/v1/metrics` scrape endpoints available.
- [x] **25.** SRE Runbooks Documented: DLQ recovery, concurrency drift, Shopify rate limits, and disaster recovery.

