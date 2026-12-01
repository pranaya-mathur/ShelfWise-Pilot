# Directory Submission Checklists (SW-064)

**No public listing or directory submit from this engineering pass.**

## Package A — MCP Connector

| Item | Status |
|---|---|
| Remote Streamable HTTP `/mcp` | Implemented |
| OAuth AS + PKCE S256 + DCR | Implemented |
| Sixteen tools (no publish/rollback) | Implemented |
| Privacy policy URL | OWNER PLACEHOLDER |
| Support contact | OWNER PLACEHOLDER (`support@example.com` in plugin.json) |
| Icon / brand assets | OWNER PLACEHOLDER |
| Production HTTPS URL | OWNER — `<approved-shelfwise-domain>` |
| Testimonials | **None fabricated** |

## Package B — Plugin

| Item | Status |
|---|---|
| `integrations/claude/shelfwise` package | Implemented |
| Three Skills | Implemented |
| `.mcp.json` without secrets | Implemented |
| LICENSE text | Apache-2.0 draft — **owner confirm** |
| `claude plugin validate` | PENDING (CLI absent; static validate PASS) |
| Public plugin repo | Not created (no auto-publish) |
| Marketplace entry | Local `marketplace/marketplace.json` only |

## Owner before submit

1. Replace example.com / placeholder emails and privacy URL.
2. Confirm LICENSE and support SLA.
3. Point MCP URL at approved domain and verify Claude OAuth scenarios 1–8.
4. Explicitly approve directory submission — engineering will not submit.
