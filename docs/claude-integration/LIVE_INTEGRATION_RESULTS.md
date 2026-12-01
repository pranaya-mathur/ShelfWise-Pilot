# Live Integration Results (SW-051–054) — Closure update

Status vocabulary: `CONFIGURED` · `CONNECTION_VERIFIED` · `CONTRACT_TESTED` · `LIVE_VERIFIED` · `NOT_CONFIGURED` · `INSUFFICIENT_PERMISSION` · `NOT_VALIDATED`.

Sanitized inventory API: `GET /v1/integrations/inventory` (no secrets).

Branch: `fix/shelfwise-phase4-closure` (from `main` @ `bfe0d72`). See `FINAL_CLOSURE_REPORT.md`.

| Integration | Config | Contract | Live | Blocker / notes |
|---|---|---|---|---|
| shopify_catalog | Depends on OAuth client / store | CONTRACT_TESTED | NOT_VALIDATED without authorized store probe | Do not mutate customer products without permission |
| shopify_orders | Adapter implemented | CONTRACT_TESTED | INSUFFICIENT_PERMISSION until reconnect with `read_orders` | GraphQL Orders; net_sales semantics; no PII |
| ga4 | Adapter implemented | CONTRACT_TESTED | NOT_CONFIGURED | Needs `GA4_PROPERTY_ID` + sealed credentials |
| gsc | Adapter implemented | CONTRACT_TESTED | NOT_CONFIGURED | Needs `GSC_SITE_URL` + sealed OAuth token |
| openai_ai_provider | Local `AI_PROVIDER=openai` / `gpt-4o-mini` / `AI_ALLOW_MOCK_FALLBACK=false` | Harness + MCP worker path | **LIVE_VERIFIED** (bounded Docker MCP generation) | Rotate key if previously exposed |
| postgresql | Compose | — | CONNECTION_VERIFIED | Head `0015_mcp_oauth` |
| s3_compatible / sqs | LocalStack Compose | — | **CONNECTION_VERIFIED** (MCP durable jobs via SQS) | In-memory fallback is for pytest only |

## Contract safeguards

- `sync_connector(..., allow_contract_mock=False)` never injects fixture rows into merchant analytics.
- Commercial credentials sealed; API responses sanitized.
- Single authoritative commercial sync path via durable worker.

## Owner actions for remaining LIVE_VERIFIED

1. Rotate exposed AI keys.
2. Reconnect Shopify with `read_orders`.
3. Provide GA4 / GSC credentials if required.
4. Approve HTTPS MCP domain and private Claude install.
