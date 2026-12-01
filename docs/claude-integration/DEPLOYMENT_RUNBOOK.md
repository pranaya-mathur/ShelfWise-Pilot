# Deployment Runbook — Claude MCP (SW-064)

Working branch for Phase 4 closure: `fix/shelfwise-phase4-closure` (baseline `bfe0d72`). Consolidated evidence: `FINAL_CLOSURE_REPORT.md`.

Do **not** auto-deploy from this branch. Owner approval required for domain, DNS, and directory listing.

## Prerequisites

| Item | Owner action |
|---|---|
| HTTPS domain | Approve `https://<approved-shelfwise-domain>` — do not invent |
| TLS cert | Terminate TLS at load balancer / reverse proxy |
| Secrets | `SECRET_KEY`, DB, Shopify, optional GA4/GSC/AI keys via secret store |
| Shopify Orders LIVE | Reconnect with `read_orders` in `SHOPIFY_SCOPES` |
| Postgres | Run `alembic upgrade head` through `0015_mcp_oauth` |

## Environment

```bash
MCP_PUBLIC_BASE_URL=https://<approved-shelfwise-domain>
MCP_PATH=/mcp
MCP_OAUTH_ISSUER=https://<approved-shelfwise-domain>   # or same as public base
MCP_OAUTH_REDIRECT_ALLOWLIST=https://claude.ai/api/mcp/auth_callback,...
MCP_ACCESS_TOKEN_EXPIRE_MINUTES=60
MCP_REFRESH_TOKEN_EXPIRE_DAYS=30
```

Update plugin `.mcp.json` URL to match. Never commit live secrets.

## Smoke checklist (post-deploy)

1. `GET /health` and `GET /mcp/health`
2. `GET /.well-known/oauth-authorization-server` (S256 advertised)
3. `GET /.well-known/oauth-protected-resource` (resource == MCP URL)
4. DCR + authorize + token (Inspector or contract harness)
5. `POST /mcp` initialize → tools/list (Bearer)
6. Worker claims durable jobs created by MCP tools

## Rollback

1. Route traffic away from new revision / disable `/mcp` at proxy.
2. `alembic downgrade 0014_opportunity_intelligence` only if MCP OAuth tables must be removed (prefer leave additive tables).
3. Revoke refresh tokens via `/oauth/revoke` or DB `revoked_at`.
4. Rotate `SECRET_KEY` only with coordinated JWT invalidation.

## Quotas / rate limits

- Prefer edge rate limits on `/mcp` and `/oauth/*`.
- Durable jobs absorb long work; Claude timeouts should poll `get_job_status`.
