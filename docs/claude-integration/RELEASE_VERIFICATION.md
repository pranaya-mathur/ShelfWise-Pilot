# Release Verification Evidence (SW-063)

Branch: `feature/shelfwise-claude-integration`

| Check | Result | Notes |
|---|---|---|
| Alembic head | PASS | `0015_mcp_oauth` |
| Upgrade from Phase 3 head | PASS | `0014` → `0015` on Compose Postgres (`5433`) |
| Phase 4 pytest (A/B/C/E) | PASS | 14 tests |
| Plugin static validate | PASS | `integrations/claude/scripts/validate_plugin.py` |
| Frontend lint | PASS | `next lint` clean |
| Frontend tsc / build | PASS | `next build` succeeded |
| Frontend Vitest (connector panel) | PASS | `ClaudeConnectorStatus.test.tsx` |
| Docker Compose postgres/localstack | PASS | Started for migration check |
| Docker Compose full soak (api/worker/web) | NOT_VALIDATED | Postgres/LocalStack healthy; API image rebuild not completed in this pass — re-run `docker compose up --build` before claiming soak |
| Bounded live catalog sample | NOT_VALIDATED | Needs authorized store |

## UI

Minimal Claude MCP status panel added under Integrations tab (`ClaudeConnectorStatus`) — inventory + OAuth/MCP deep links. No redesign of existing workspaces.

## Soak note

Full multi-service soak (queue restart recovery) should be re-run by owner after image build completes in target env. In-memory/job queue fallback must not be reported as staging SQS.
