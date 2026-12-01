# ShelfWise

**Catalog intelligence you can trust — audited, reviewed, and now conversational.**

ShelfWise is a multi-tenant platform for e-commerce catalog quality: ingest products, score them deterministically, generate fact-grounded copy under human review, and publish title/description updates to Shopify. It extends into competitor, visual, and commercial intelligence — and exposes a Claude-compatible remote MCP connector so operators can query the same governed workflows from chat.

> Engineering pilot — not App Store–listed. Live Claude Directory submission and some external LIVE connectors remain owner-gated.

[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-14-black?logo=next.js&logoColor=white)](https://nextjs.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![MCP](https://img.shields.io/badge/MCP-Streamable_HTTP-1a1a1a)](docs/claude-integration/MCP_ARCHITECTURE.md)
[![Alembic](https://img.shields.io/badge/Migrations-0015-informational)](backend/alembic/versions/)

---

## Why ShelfWise

| Principle | What it means in practice |
| :--- | :--- |
| **Evidence over invention** | AI copy must pass format, policy, fact, and grounding gates — no guessed specs. |
| **Human authority** | Publish and rollback stay outside MCP; drafts queue for review. |
| **Honest status** | Live integrations report `CONFIGURED` / `LIVE_VERIFIED` / `NOT_CONFIGURED` / `INSUFFICIENT_PERMISSION` — never silent fixture injection into merchant analytics. |
| **Tenant isolation** | JWT + RBAC everywhere that matters; MCP binds `org_id` from the OAuth token, never from tool arguments. |

---

## What you get

### Core optimization loop
Import (CSV / Excel / URL / Shopify) → canonicalize → **5-dimension audit** → fact-grounded AI drafts → human review with word-level diffs → controlled Shopify writeback (title & description only) or CSV/PDF export.

### Advanced product intelligence
- **Competitors** — isolated competitor catalog, hybrid matching, benchmarks, assortment gaps (observation-only; no price mutation).
- **Visual** — quality, near-duplicates, OCR evidence, consistency checks (no image generation / image writeback).
- **Commercial** — CSV-first metrics; real Shopify Orders, GA4, and GSC adapters with explicit revenue semantics and no double-count across sources.
- **Opportunity control tower** — unified scoring across catalog, commercial, competitor, visual, and monitoring signals.

### Claude integration
- Remote **MCP** over Streamable HTTP (`POST /mcp`)
- Claude-compatible **OAuth** (authorization code + PKCE S256, DCR, protected-resource metadata)
- **Sixteen governed tools** (catalog, audit/SEO, intel, drafts, jobs) — no SQL, shell, secrets, publish, or rollback tools
- Distributable **plugin + three Skills** under `integrations/claude/` (no proprietary backend in the package)

---

## Architecture

```mermaid
flowchart LR
  UI["Next.js dashboard"] --> API["FastAPI :8000"]
  Claude["Claude / MCP clients"] -->|OAuth PKCE| AS["ShelfWise OAuth AS"]
  Claude -->|Streamable HTTP| MCP["/mcp adapter"]
  AS --> ID["JWT · RBAC · org binding"]
  MCP --> ID
  MCP --> Tools["16 MCP tools"]
  Tools --> Svc["Existing services"]
  UI --> API
  API --> Svc
  Svc --> Jobs["Durable jobs"]
  Svc --> PG[("PostgreSQL")]
  Svc --> Shopify["Shopify Admin API"]
  Svc --> Comm["Orders · GA4 · GSC"]
```

Thin MCP adapter on the same FastAPI app — one platform, no duplicate backend. Long work returns a durable `job_id`; `get_job_status` is authoritative.

---

## Quickstart

### Docker Compose (recommended)

```bash
docker compose up --build
```

| Surface | URL |
| :--- | :--- |
| Dashboard | http://localhost:3000 |
| API docs | http://localhost:8000/v1/docs |
| Health | http://localhost:8000/v1/health |
| MCP health | http://localhost:8000/mcp/health |
| OAuth AS metadata | http://localhost:8000/.well-known/oauth-authorization-server |
| Postgres (host) | `localhost:5433` |

```bash
cd backend && alembic upgrade head   # through 0015_mcp_oauth
```

### Local (without full Compose)

```bash
# API
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# UI
cd frontend && npm install && npm run dev
```

Defaults favor **local demo** (mock AI/Shopify, soft tenancy). For a real pilot, see [`docs/runbooks/ENV_MATRIX.md`](docs/runbooks/ENV_MATRIX.md).

### Auth

```http
POST /v1/auth/register
POST /v1/auth/login
GET  /v1/auth/me
Authorization: Bearer <token>
```

---

## Notable surfaces

| Area | Entry points |
| :--- | :--- |
| Catalog & jobs | `/v1/products`, `/v1/jobs`, acquisition / discovery routers |
| Audit & SEO | `/v1/audits`, `/v1/seo` |
| Review & publish | `/v1/suggestions`, `/v1/stores/shopify/*` (title/description writeback) |
| Intelligence | `/v1/competitors`, `/v1/visual`, `/v1/commercial`, `/v1/opportunities` |
| Integration inventory | `GET /v1/integrations/inventory` (sanitized — no secrets) |
| MCP | `POST /mcp` · `GET /mcp/health` |
| OAuth | `/oauth/authorize` · `/oauth/token` · `/oauth/register` · `/.well-known/*` |

**MCP scopes (least privilege):** `shelfwise:catalog.read`, `intelligence.read`, `optimization.draft`, `export`, `monitoring.read` — intersected with RBAC. Publish/rollback are intentionally excluded.

---

## Claude plugin package

Public-facing connector assets (no backend code, no secrets):

```text
integrations/claude/shelfwise/
├── .claude-plugin/plugin.json
├── .mcp.json                 # HTTPS URL placeholder — owner-approved domain only
├── skills/{catalog-health,competitive-intelligence,governed-optimization}/
├── README.md
└── LICENSE
```

```bash
python3 integrations/claude/scripts/validate_plugin.py
```

Deployment and directory checklists: [`docs/claude-integration/`](docs/claude-integration/).

---

## Documentation map

| Topic | Doc |
| :--- | :--- |
| Claude / MCP architecture & gates | [`docs/claude-integration/`](docs/claude-integration/) |
| Advanced intelligence | [`docs/advanced-intelligence/`](docs/advanced-intelligence/) |
| Hardening & auth | [`docs/hardening/`](docs/hardening/) · [`frontend/docs/hardening/AUTH.md`](frontend/docs/hardening/AUTH.md) |
| Env & ops | [`docs/runbooks/`](docs/runbooks/) |

---

## Testing

```bash
# Backend (≈370 tests collected)
backend/.venv/bin/pytest backend/tests/ -q

# Phase 4 MCP / commercial contracts
backend/.venv/bin/pytest backend/tests/test_phase4_*.py -q

# Frontend
npm --prefix frontend run lint
npm --prefix frontend run test:ci
npm --prefix frontend run build
```

Protocol and governance evidence: [`docs/claude-integration/CLAUDE_TEST_RESULTS.md`](docs/claude-integration/CLAUDE_TEST_RESULTS.md).  
Live Claude chat over public HTTPS is **NOT_VALIDATED** until an owner-approved domain and Claude account are available.

---

## Honest boundaries

- Shopify writeback remains **title / description only**.
- Commercial impact windows are **observed correlation**, not causal ROI.
- Search Console impressions are **not** market keyword volume.
- Orders LIVE needs store reconnect with `read_orders`; GA4/GSC LIVE need credentials.
- No auto-publish, MCP SQL/shell, unauthorized scraping expansion, or fabricated directory testimonials.

---

## License & governance

ShelfWise separates detected issues, AI suggestions, and human decisions with provenance. The Claude plugin package ships under Apache-2.0 draft terms in `integrations/claude/shelfwise/LICENSE` — confirm text and support/privacy URLs before any public listing.
