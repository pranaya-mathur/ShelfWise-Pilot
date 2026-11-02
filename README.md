# ShelfWise — Enterprise AI Catalog Intelligence & Optimization Platform

[![Python](https://img.shields.io/badge/Python-3.9%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-14.2-black.svg?logo=next.js&logoColor=white)](https://nextjs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.0-blue.svg?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-3.4-38B2AC.svg?logo=tailwind-css&logoColor=white)](https://tailwindcss.com/)
[![OpenAI](https://img.shields.io/badge/OpenAI-GPT--4o--mini-412991.svg?logo=openai&logoColor=white)](https://openai.com/)
[![Tests](https://img.shields.io/badge/Tests-45%20Passed%20(100%25)-success.svg)](#testing--verification)

> **ShelfWise** is a production-grade enterprise platform that evaluates, remediates, and synchronizes e-commerce product catalogs. It pairs **pure mathematical, deterministic quality audits** with **fact-grounded AI improvements**, a **human review workflow**, and **safe bidirectional Shopify store publishing**.

---

## Table of Contents
1. [Platform Overview & Key Capabilities](#platform-overview--key-capabilities)
2. [End-to-End Workflow](#end-to-end-workflow)
3. [System Architecture](#system-architecture)
4. [Tech Stack](#tech-stack)
5. [Repository Structure](#repository-structure)
6. [Getting Started & Local Setup](#getting-started--local-setup)
7. [FastAPI Interactive Endpoints](#fastapi-interactive-endpoints)
8. [Testing & Verification](#testing--verification)
9. [Environment Configuration](#environment-configuration)

---

## Platform Overview & Key Capabilities

* **Memory-Bounded Streaming Ingestion**: Chunks large CSV and Excel catalogs in 500-row buffers (<256 MB RAM peak footprint) with automated column alias detection.
* **Cryptographic Immutability**: Every product snapshot is canonicalized into sorted JSON and hashed with SHA-256 to ensure tamper-proof version lineage.
* **5-Dimension Deterministic Scoring Engine**: Zero-variance mathematical quality score (0–100) calculated across:
  * **Information Completeness** (35% weight)
  * **Data Accuracy & Units** (25% weight)
  * **Content Clarity & Readability** (20% weight)
  * **Search Discoverability** (15% weight)
  * **Store Policy & Claims** (5% weight)
* **Fact-Grounded AI Copywriting (OpenAI GPT-4o-mini / Gemini)**: Automatically optimizes defective listing titles and descriptions using *only* verified source attributes. Defends against hallucinations via 4 automated programmatic validation gates:
  1. *Schema Adherence Gate*
  2. *Policy & Banned Terms Gate*
  3. *Entity & Numeric Invariant Gate*
  4. *Attribute Source Grounding Gate*
* **Human-in-the-Loop Review Queue**: Full side-by-side before/after copy comparison, inline text editing, individual or batch approvals, and cryptographic changeset locks (`source_version_hash`).
* **Delivery & Export Engine**: Generates ready-to-import CSV catalog feeds (preserving untouched fields with 100% provenance) and publication-ready executive PDF quality diagnostic reports.
* **Shopify Connected Pilot Integration**: Bidirectional GraphQL sync with preflight version conflict detection (`STALE_CONFLICT`) and audit logging.
* **SRE & Production Observability**: W3C distributed tracing, correlation IDs, Prometheus metrics, and automated tenant boundary isolation checks.
* **Modern Dual-Theme Dashboard**: Clean Light/Dark mode toggle, tab-based uncluttered layout, and intuitive eCommerce terminology.

---

## End-to-End Workflow

```mermaid
flowchart TD
    subgraph Intake["1. Ingestion & Normalization"]
        CSV["Product Feed (CSV / XLSX)"] --> Stream["Streaming Parser (<256MB RAM)"]
        Stream --> Alias["Heuristic Column Mapper"]
        Alias --> Hash["SHA-256 Canonical Snapshot"]
        Hash --> StoreSnap[("Immutable Product Versions")]
    end

    subgraph Audit["2. Deterministic Quality Audit"]
        StoreSnap --> Engine["5-Dimension Rule Engine"]
        Engine --> D1["Completeness (35%)"]
        Engine --> D2["Accuracy & Units (25%)"]
        Engine --> D3["Clarity (20%)"]
        Engine --> D4["Discoverability (15%)"]
        Engine --> D5["Policy & Safety (5%)"]
        D1 & D2 & D3 & D4 & D5 --> Score["Overall Quality Score (0-100)"]
        Score --> Issues[("Detected Issues Ledger")]
    end

    subgraph AI["3. Fact-Grounded AI Optimization"]
        Issues --> Eligible{"Eligibility Filter\n(Defective Copy)"}
        Eligible -->|Yes| Prompt["Fact-Grounded Prompt Builder"]
        Prompt --> LLM["OpenAI GPT-4o-mini / Gemini"]
        LLM --> Gates{"4 Programmatic\nValidation Gates"}
        Gates -->|Pass| Queue["Review Queue (Pending Approval)"]
        Gates -->|Fail| Blocked["Quarantine (Attention Needed)"]
    end

    subgraph Review["4. Human Sign-Off"]
        Queue --> UI["Review & Approve Dashboard"]
        UI --> Action{"Decision"}
        Action -->|Approve / Edit| Lock["Changeset Locked (SHA-256 Provenance)"]
        Action -->|Decline| Reject["Declined & Archived"]
    end

    subgraph Delivery["5. Export & Publishing"]
        Lock --> ExportCSV["Clean CSV Catalog Feed"]
        Lock --> ExportPDF["Shareable Executive PDF Report"]
        Lock --> Shopify["Shopify Preflight Writeback"]
    end
```

---

## System Architecture

```mermaid
graph TD
    User["Merchant / Store Manager"] --> Frontend["Next.js 14 Frontend\n(Tailwind CSS + Dual Theme)"]
    Frontend -->|HTTP / JSON| API["FastAPI Application Server (:8000)"]
    
    subgraph API_Layer["FastAPI Core & Routers"]
        Telemetry["Telemetry Middleware\n(W3C TraceContext + Latency)"]
        Identity["Multi-Tenant Boundary\n(org_id Isolation)"]
        Routers["Modular Routers:\n/catalogs, /products, /audits,\n/suggestions, /reviews, /exports, /stores/shopify"]
        Telemetry --> Identity --> Routers
    end

    API --> API_Layer

    subgraph Engines["Domain Engines"]
        IngestEngine["Streaming CSV Parser & Snapshot Generator"]
        ScoringEngine["Deterministic 5-Dimension Audit Engine"]
        GenerationEngine["LLM Adapter (OpenAI / Gemini) & 4-Gate Validation"]
        ExportEngine["ReportLab PDF & Clean CSV Feed Builder"]
        ShopifyEngine["GraphQL Pilot Client with Preflight Guard"]
    end

    Routers --> Engines

    subgraph Persistence["Storage & Database"]
        PG[("PostgreSQL\n(Organizations, Products, Versions,\nAudits, Suggestions, Changesets)")]
        Storage[("Object Storage (S3 / Local)\n(Catalog Files & PDF Reports)")]
        Queue[("Message Queue (SQS / In-Memory)\n(Async Ingestion & Audit Jobs)")]
    end

    Engines --> Persistence
```

---

## Tech Stack

| Component | Technology | Version | Description |
| :--- | :--- | :--- | :--- |
| **Backend Framework** | FastAPI | 0.115+ | High-performance asynchronous Python API framework |
| **Database ORM** | SQLAlchemy | 2.0+ (Async) | Declarative asynchronous database modeling |
| **Database** | PostgreSQL | 15+ | Relational tenant store (with asyncpg driver) |
| **Frontend Framework** | Next.js | 14.2+ | React 18 server and client components (App Router) |
| **Styling & Icons** | Tailwind CSS & Lucide | 3.4+ | Fully responsive, light/dark mode dual theme |
| **AI Models** | OpenAI / Gemini | gpt-4o-mini | Fact-grounded generation with programmatic guardrails |
| **PDF Generation** | ReportLab | 4.2+ | Standards-compliant PDF 1.4 report renderer |
| **Observability** | OpenTelemetry / Prometheus | Standard | W3C trace propagation, latency tracking, Prometheus metrics |
| **Testing** | Pytest / pytest-asyncio | 8.3+ | 45 automated production test cases |

---

## Repository Structure

```
ShelfWise/
├── backend/
│   ├── app/
│   │   ├── core/                  # Configuration, database, queue, storage, telemetry
│   │   │   ├── config.py          # Settings management with pydantic-settings
│   │   │   ├── database.py        # SQLAlchemy async engine and sessions
│   │   │   ├── queue.py           # SQS / In-memory resilient queue adapter
│   │   │   ├── storage.py         # S3 / Local storage fallback adapter
│   │   │   └── telemetry.py       # OpenTelemetry W3C tracing middleware
│   │   ├── modules/
│   │   │   ├── audit/             # 5-dimension scoring rules and audit engine
│   │   │   ├── catalog/           # Streaming ingestion, snapshots, parser
│   │   │   ├── delivery/          # CSV catalog export, PDF generator, Shopify pilot
│   │   │   ├── generation/        # OpenAI adapter, prompts, 4 validation gates
│   │   │   ├── identity/          # Multi-tenant workspace and organization models
│   │   │   ├── observability/     # Readiness health checks, metrics registry
│   │   │   └── review/            # Human review decisions and locked changesets
│   │   └── main.py                # FastAPI application initialization & routes
│   └── tests/                     # 45 production test cases across all modules
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   │   ├── globals.css        # Tailwind CSS and light/dark theme variables
│   │   │   ├── layout.tsx         # Root layout with theme provider
│   │   │   └── page.tsx           # Main workspace with tab-based routing
│   │   ├── components/            # Header, Sidebar, DiagnosticCards, Queue, Table, Modal
│   │   └── lib/                   # API client bindings and TypeScript interfaces
│   └── tailwind.config.js         # Tailwind configuration with class-based darkMode
├── docs/                          # Architecture blueprints and pilot runbooks
├── pytest.ini                     # Pytest test discovery configuration
├── .env.example                   # Baseline environment variables template
└── README.md                      # Platform documentation and architecture guide
```

---

## Getting Started & Local Setup

### Prerequisites
* **Python 3.9+**
* **Node.js 18+** & **npm**
* **PostgreSQL** (running locally on port 5433 or 5432)

---

### 1. Backend Setup

```bash
# Navigate to backend directory
cd backend

# Create and activate Python virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure environment variables
cp ../.env.example .env
# Edit backend/.env with your database and AI API keys:
# AI_PROVIDER=openai
# AI_API_KEY=sk-proj-...
# AI_MODEL_ID=gpt-4o-mini

# Start FastAPI server
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

The interactive API documentation is now live at:
👉 **[http://127.0.0.1:8000/v1/docs](http://127.0.0.1:8000/v1/docs)**

---

### 2. Frontend Setup

In a new terminal window:

```bash
# Navigate to frontend directory
cd frontend

# Install dependencies
npm install

# Start Next.js development server
npm run dev
```

The ShelfWise Dashboard is now live at:
👉 **[http://localhost:3000](http://localhost:3000)**

---

## FastAPI Interactive Endpoints

| Category | Endpoint | Method | Description |
| :--- | :--- | :---: | :--- |
| **Health & Identity** | `/v1/health` | `GET` | Service status, environment, and version |
| | `/v1/workspace` | `GET` | Multi-tenant organization details and quota limits |
| **Catalog Products** | `/v1/products/seed-blueprint-fixtures` | `POST` | Instant catalog demo loader with representative SKUs |
| | `/v1/products` | `GET` | Paginated catalog products for the tenant |
| | `/v1/catalogs/imports/upload-direct` | `POST` | Multipart streaming intake of CSV / Excel feeds |
| **Audits & Scoring** | `/v1/audits` | `POST` | Execute 5-dimension deterministic quality audit |
| | `/v1/audits/latest` | `GET` | Latest score, metrics, and dimension breakdown |
| | `/v1/audits/{audit_id}/results` | `GET` | Detailed SKU issue evidence and findings |
| **AI Suggestions** | `/v1/suggestions/generate` | `POST` | Generate fact-grounded improvements via OpenAI |
| | `/v1/suggestions` | `GET` | Query suggestions queue with validation gate results |
| **Review & Approve** | `/v1/reviews/{id}/decision` | `POST` | Submit human approval, rejection, or custom edit |
| | `/v1/reviews/summary` | `GET` | Pending reviews and locked changesets summary |
| **Delivery & Exports** | `/v1/exports` | `POST` | Trigger CSV clean feed or PDF report generation |
| | `/v1/exports/{id}/download` | `GET` | Direct browser download of generated artifact |
| **Shopify Pilot** | `/v1/stores/shopify/connect` | `POST` | Connect sandbox or merchant Shopify store |
| | `/v1/stores/shopify/sync` | `POST` | Synchronize store products via GraphQL |
| | `/v1/stores/shopify/publish` | `POST` | Push approved changeset with concurrency guard |
| **Observability** | `/v1/observability/readiness` | `GET` | 25-point operational readiness inspection |
| | `/v1/observability/stats` | `GET` | Request latency, error rate, and token telemetry |

---

## Testing & Verification

### Running Backend Tests
Execute the comprehensive test suite covering all 8 phases:

```bash
backend/.venv/bin/pytest backend/tests -v
```

**Results: 45 / 45 tests passing (100% pass rate):**
* `test_ai_generation.py` (9 tests)
* `test_audit_engine.py` (8 tests)
* `test_catalog_ingestion.py` (4 tests)
* `test_config.py` (2 tests)
* `test_cross_tenant_security.py` (1 test)
* `test_delivery_exports.py` (4 tests)
* `test_identity_models.py` (2 tests)
* `test_main.py` (1 test)
* `test_observability.py` (3 tests)
* `test_review_workflow.py` (6 tests)
* `test_shopify_integration.py` (5 tests)

### Verifying Frontend Build
```bash
npm --prefix frontend run build
```
*Zero TypeScript errors, zero lint warnings, static pages prerendered.*

---

## Environment Configuration

| Environment Variable | Default Value | Description |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `local` | Active runtime environment (`local`, `pilot`, `production`) |
| `PROJECT_NAME` | `"ShelfWise"` | Global project title |
| `POSTGRES_SERVER` | `localhost` | PostgreSQL host |
| `POSTGRES_PORT` | `5433` | PostgreSQL port |
| `POSTGRES_DB` | `catalog_db` | PostgreSQL database name |
| `AI_PROVIDER` | `openai` | AI adapter provider (`openai`, `gemini`, `mock`) |
| `AI_API_KEY` | `sk-...` | OpenAI platform API secret key |
| `AI_MODEL_ID` | `gpt-4o-mini` | Targeted LLM model identifier |
| `AWS_ENDPOINT_URL` | `http://localhost:4566` | S3 / SQS endpoint (falls back to local storage if offline) |
| `NEXT_PUBLIC_API_URL` | `http://127.0.0.1:8000/v1` | Frontend backend API URL |

---

## License & Attribution
ShelfWise is developed with strict adherence to evidence-based governance: it clearly separates detected defects, AI-proposed optimizations, and merchant-approved modifications without unverified claims of search rank or conversion uplift.

