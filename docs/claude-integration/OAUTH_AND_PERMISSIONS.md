# OAuth and Permissions (SW-056)

## Endpoints

| Endpoint | Purpose |
|---|---|
| `/.well-known/oauth-authorization-server` | AS metadata (`code_challenge_methods_supported: ["S256"]`) |
| `/.well-known/openid-configuration` | Same AS metadata (OIDC discovery alias) |
| `/.well-known/oauth-protected-resource` | Resource = MCP URL; points at AS |
| `POST /oauth/register` | Dynamic client registration (DCR) |
| `GET/POST /oauth/authorize` | Authorization code + S256 PKCE + consent |
| `POST /oauth/token` | `application/x-www-form-urlencoded` code/refresh exchange |
| `POST /oauth/revoke` | Refresh-token revocation |

Redirect allowlist includes `https://claude.ai/api/mcp/auth_callback` and loopback hosts. DCR rejects arbitrary remote redirects.

## Scopes (least privilege)

| Scope | Meaning | Requires RBAC |
|---|---|---|
| `shelfwise:catalog.read` | Catalog / workspace read | `catalog.read` |
| `shelfwise:intelligence.read` | Competitor/visual/commercial intel | `catalog.read` |
| `shelfwise:optimization.draft` | Draft generation | `generation.run` |
| `shelfwise:export` | Export packages | `export.create` |
| `shelfwise:monitoring.read` | Monitoring read | `catalog.read` |

**Excluded:** publish, rollback, admin, secrets, SQL, filesystem, arbitrary HTTP.

Granted scopes = requested ∩ `ALL_SCOPES` ∩ role permissions. Connector tokens cannot elevate RBAC.

## Tenant binding

MCP access JWT carries `org_id`, `role`, `client_id`, `aud` = MCP resource URL.
Soft tenancy headers are not used on MCP paths. Tool arguments never select the org.
