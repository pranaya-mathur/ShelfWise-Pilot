# SRE Runbook 03: Shopify Rate Limiting & GraphQL Throttling Mitigation

**System:** Shopify Dual-Mode Connector & GraphQL Client  
**Severity:** P2 / Warning  
**Objective:** Handle Shopify Admin API rate limits (HTTP 429 / GraphQL `THROTTLED`), manage GraphQL cost points, and prevent API credential suspension.

---

## 1. Shopify Rate Limiting Mechanisms

- **GraphQL Cost Model:** Shopify GraphQL Admin API allocates a leaky bucket of **50 leak points per second** up to a maximum bucket capacity of **1,000 points** (for standard stores) or **2,000 points** (for Shopify Plus).
- **HTTP 429 Status:** Returned when the leaky bucket is depleted or concurrency quota is exceeded.

---

## 2. Detection & Metrics Signatures

- **Metric Trigger:** `shelfwise_shopify_throttles > 5` over a 5-minute rolling window.
- **Log Entry:**
  ```json
  {"level": "WARN", "module": "shopify.client", "event": "GRAPHQL_THROTTLED", "currently_available": 12, "restore_rate": 50, "retry_after_s": 2.5}
  ```

---

## 3. Automated & Operational Remediation Steps

```mermaid
flowchart LR
    Throttled["GraphQL 429 / THROTTLED"] --> InspectHeader["Parse Retry-After & cost.throttleStatus"]
    InspectHeader --> Backoff["Exponential Jittered Backoff: min(2^attempt + jitter, 30s)"]
    Backoff --> ReduceBatch["Reduce Page Size: 50 -> 25 -> 10"]
    ReduceBatch --> RetryReq["Retry Query Mutation"]
```

### Action Steps:
1. **Reduce Read-Sync Batch Size:**
   - If large product fetches are consuming excessive cost points, downscale the page size parameter:
     - Set `sync_limit = 20` (instead of 50 or 100).
2. **Review Query Complexity:**
   - Strip unnecessary fields from GraphQL read requests (e.g., omit unneeded historical variant images).
3. **Verify Token Scopes & Credential Health:**
   - If repeated 401/403 occurs during throttling recovery, inspect credential expiration in `stores.encrypted_credentials_ref`.
   - Initiate store re-authorization via `POST /v1/stores/shopify/connect`.

