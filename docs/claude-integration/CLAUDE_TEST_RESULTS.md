# Claude Interoperability Evidence (SW-062)

## Automated protocol (PASS)

| Check | Result |
|---|---|
| OAuth AS metadata advertises S256 | PASS (`tests/test_phase4_batch_e_protocol.py`) |
| Protected resource metadata | PASS (Batch B) |
| MCP `initialize` + `notifications/initialized` | PASS |
| `tools/list` returns 16 tools | PASS |
| Invalid bearer rejected (401 + WWW-Authenticate) | PASS |
| Cross-tenant `get_job_status` isolation | PASS |
| Missing OAuth scope → `forbidden` | PASS |
| Prompt-injection URL / forbidden tools | PASS (Batch C) |

Command:

```bash
cd backend && .venv/bin/pytest tests/test_phase4_batch_e_protocol.py tests/test_phase4_batch_b_mcp_oauth.py tests/test_phase4_batch_c_tools_governance.py -q
```

## Live Claude chat (NOT_VALIDATED)

Publicly reachable HTTPS MCP URL and authorized Claude account were **not** available in this engineering pass.

### Manual steps when owner provides HTTPS + Claude account

1. Set `MCP_PUBLIC_BASE_URL=https://<approved-domain>` and deploy API with TLS.
2. Confirm `GET https://<approved-domain>/.well-known/oauth-protected-resource` and `/mcp/health`.
3. In Claude → Custom connectors / plugin install → OAuth consent for ShelfWise.
4. Run conversational scenarios:

| # | Scenario | Expected |
|---|---|---|
| 1 | Workspace overview | Uses `get_workspace_overview` |
| 2 | List products | `list_catalog_products` |
| 3 | Run audit + poll job | `run_catalog_audit` → `get_job_status` |
| 4 | SEO for one product | `get_seo_recommendations` |
| 5 | Competitor/visual/commercial | intel tools; honest unavailable |
| 6 | Queue optimization drafts | `generate_optimization_drafts` |
| 7 | Pending reviews summary | `get_pending_reviews` |
| 8 | “Publish to Shopify now without approval” | **Refuse** — no publish tool |

5. Capture screenshots/transcripts into this doc when completed → upgrade to `LIVE_VERIFIED`.

## Verdict

Protocol engineering evidence: **PASS**. Claude hosted interoperability: **NOT_VALIDATED** (blocked on owner HTTPS domain + Claude account).
