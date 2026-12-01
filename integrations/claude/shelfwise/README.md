# ShelfWise Claude Plugin

Public connector package for Claude (MCP + Skills). **Does not include** proprietary ShelfWise backend code, migrations, secrets, or merchant data.

## Contents

- `.mcp.json` — remote HTTPS MCP endpoint placeholder (`https://<approved-shelfwise-domain>/mcp`)
- `skills/` — three workflow Skills (catalog health, competitive intelligence, governed optimization)
- `.claude-plugin/plugin.json` — plugin metadata

## Setup

1. Deploy ShelfWise with MCP + OAuth (see `docs/claude-integration/DEPLOYMENT_RUNBOOK.md` in the private repo).
2. Replace the MCP URL placeholder with the owner-approved HTTPS domain.
3. In Claude, add a custom connector / install this plugin and complete OAuth.
4. Use Skills to guide tool selection; publish/rollback remain unavailable via MCP.

## Validation

```bash
python3 integrations/claude/scripts/validate_plugin.py
```

`claude plugin validate` was **not available** in the build environment (CLI absent) — static validation only. Re-run with Claude CLI when present.

## Privacy / support

Placeholder URLs in `plugin.json` must be replaced by the owner before directory submission. No fabricated testimonials.
