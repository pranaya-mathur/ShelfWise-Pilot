# Live Integration Results (SW-051–054)

Status vocabulary: `CONFIGURED` · `CONNECTION_VERIFIED` · `CONTRACT_TESTED` · `LIVE_VERIFIED` · `NOT_CONFIGURED` · `INSUFFICIENT_PERMISSION` · `NOT_VALIDATED`.

Sanitized inventory API: `GET /v1/integrations/inventory` (no secrets).

| Integration | Config | Contract | Live | Blocker / notes |
|---|---|---|---|---|
| shopify_catalog | Depends on OAuth client / store | CONTRACT_TESTED (existing) | NOT_VALIDATED on this branch without authorized store probe | Scopes today default `read_products,write_products` |
| shopify_orders | Adapter implemented | CONTRACT_TESTED | INSUFFICIENT_PERMISSION until reconnect with `read_orders` | GraphQL Orders client; gross/net semantics; no PII |
| ga4 | Adapter implemented | CONTRACT_TESTED | NOT_CONFIGURED without `GA4_PROPERTY_ID` + `GA4_CREDENTIALS` | Item-level Data API; sampling disclosed when present |
| gsc | Adapter implemented | CONTRACT_TESTED | NOT_CONFIGURED without `GSC_SITE_URL` + `GSC_OAUTH_TOKEN` | Impression-weighted CTR/position; not market volume |
| openai_ai_provider | Local env may be configured | Harness retained | NOT_VALIDATED / depends on key | Bounded live gen eval deferred to Batch F/G evidence |
| postgresql | SET in Compose | — | CONNECTION_VERIFIED locally when DB up | — |
| s3_compatible / sqs | LocalStack in Compose | — | NOT_VALIDATED as staging | Do not claim staging SQS from in-memory fallback |

## Contract safeguards

- `sync_connector(..., allow_contract_mock=False)` never injects fixture rows into merchant analytics.
- Contract mocks only via `allow_contract_mock=True` (tests / explicit job payload).
- Revenue for Orders ingest = **net_sales** (explicit); `gross_sales` retained separately.

## Owner actions for LIVE_VERIFIED

1. Reconnect Shopify with `read_orders`.
2. Provide GA4 property + service account.
3. Provide GSC site OAuth.
4. Authorize bounded AI generation eval if live generation evidence is required.
