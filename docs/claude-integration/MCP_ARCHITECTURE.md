# MCP Architecture (SW-055)

Thin Streamable HTTP adapter mounted on the ShelfWise FastAPI app (not a duplicate backend).

| Item | Value |
|---|---|
| Transport | Streamable HTTP (`POST /mcp`) |
| Protocol | JSON-RPC 2.0, `protocolVersion` `2025-06-18` |
| Production URL | `https://<approved-shelfwise-domain>/mcp` (owner-supplied; not invented here) |
| Local URL | `{MCP_PUBLIC_BASE_URL}/mcp` (default `http://127.0.0.1:8000/mcp`) |
| Auth | OAuth 2.1-style AS + bearer MCP access tokens |
| Tenancy | Bound from token `org_id` only — tool-arg `org_id` ignored |

## Package layout

```text
backend/app/modules/mcp/
  router.py          # /mcp Streamable HTTP
  oauth_router.py    # /.well-known/* + /oauth/*
  protocol.py        # initialize / tools/list / tools/call
  tools.py           # 16-name registry (handlers → Batch C)
  oauth_service.py   # DCR, PKCE S256 (Authlib), tokens
  models.py          # clients, codes, refresh, consents
```

## Dependency note

The official `mcp` PyPI SDK currently conflicts with FastAPI 0.115 / Starlette 0.46 pins.
Batch B ships a compatible thin adapter; revisit SDK mount when dependency ranges align.

## Health

`GET /mcp/health` — readiness for transport (not Claude Directory listing).
