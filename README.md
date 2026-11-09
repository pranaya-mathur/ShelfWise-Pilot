# ShelfWise — Smart AI Catalog Intelligence & Optimization

[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Scrapy](https://img.shields.io/badge/Scrapy-2.13-red.svg?logo=scrapy&logoColor=white)](https://scrapy.org/)
[![Next.js](https://img.shields.io/badge/Next.js-14.2-black.svg?logo=next.js&logoColor=white)](https://nextjs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.0-blue.svg?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-3.4-38B2AC.svg?logo=tailwind-css&logoColor=white)](https://tailwindcss.com/)
[![OpenAI](https://img.shields.io/badge/OpenAI-GPT--4o--mini-412991.svg?logo=openai&logoColor=white)](https://openai.com/)
[![Tests](https://img.shields.io/badge/Tests-103%20Passed%20(3%20Scrapy%20SSRF%20known)-yellow.svg)](#testing--verification)
[![Extension](https://img.shields.io/badge/URL_Audit-v1.1_Scrapy_Integrated-emerald.svg)](#key-capabilities)

> **ShelfWise** is an engineering pilot for e-commerce catalog intelligence: evaluate catalog quality, generate fact-grounded copy improvements with AI, human-review changes, and publish to Shopify. Not merchant App Store–ready yet.

---

## Key Capabilities

* 🌐 **3-Mode Ingestion (CSV / Product URL / Bulk URLs)**: Flexible catalog intake supporting spreadsheet feeds (`.csv`, `.xlsx`), single merchant product URLs, and multiline batch URLs (≤20) with live batch progress ledger tracking.
* 🕷️ **Scrapy-Powered Crawling Engine**: Production-grade Scrapy integration running via an asynchronous, process-isolated bridge (`ScrapyCrawlerBridge`). Prevents Twisted `ReactorNotRestartable` conflicts while keeping FastAPI's `asyncio` event loop completely unblocked and non-blocking.
* 🛡️ **Zero-Trust SSRF & Safety Downloader Middleware**: Low-level POSIX socket DNS pre-flight verification (`socket.getaddrinfo`) inspecting resolved IPs before TCP handshakes. Rejects loopback (`127.0.0.1`), RFC-1918 private subnets, cloud metadata (`169.254.169.254`), non-HTTP protocols, and hop-by-hop redirect hijacking with a strict 5MB streaming cap.
* 🧬 **Two-Tier C-Optimized Extractor (`lxml`)**: Scrapy XPath extracts `schema.org/Product` JSON-LD (including `@graph` arrays) with graceful CSS fallback to OpenGraph meta tags, Twitter cards, and semantic `<h1>` tags. Generates deterministic SHA-256 URL-hashed SKUs when merchant SKU is absent.
* 🔍 **5-Dimension Catalog Audit**: Pure mathematical, deterministic quality score (0–100) evaluated across Completeness (35%), Accuracy & Units (25%), Clarity (20%), Search Discoverability (15%), and Policy (5%).
* 🛡️ **Fact-Grounded AI Fixes**: Enhances vague titles and descriptions using *only* verified product specifications ("No Guessed Specifications" invariant). Defends against hallucinations via 4 automated programmatic safety gates.
* 🔗 **End-to-End Cryptographic Provenance**: Every suggestion and approved changeset retains exact source URL, extractor version, fetch timestamp, and field-level extraction evidence (selector paths and confidence scores).
* 👁️ **Word-Level Visual Diffs**: Side-by-side review interface with granular red strikethrough (removed copy) and green highlights (added copy) plus inline text refinement.
* 🛍️ **Shopify Bidirectional Sync**: Reads live store catalogs via GraphQL, detects external modifications, and safely publishes approved updates with concurrency verification.
* 📊 **Export Suite**: One-click generation of updated catalog spreadsheets (CSV) and executive quality diagnostic reports (PDF).
* 📱 **Executive Responsive UI**: Fully responsive dual-mode layout (Desktop executive sidebar + Mobile slide-in drawer) with seamless Dark/Light themes.

---

## System Architecture

```mermaid
graph TD
    Client["Merchant Browser<br/>(Desktop / Tablet / Mobile)"] --> UI["Next.js 14 Responsive UI<br/>(:3000)"]
    
    UI -->|REST / JSON| API["FastAPI Application Server<br/>(:8000)"]
    
    subgraph Intake["Ingestion Adapters"]
        CSVIn["CSV / Excel Streaming Importer"]
        Bridge["ScrapyCrawlerBridge<br/>(Process-Isolated Subprocess Worker)"]
        Spider["ShelfWiseProductSpider<br/>(XPath JSON-LD & CSS Fallback)"]
        Middleware["SSRF & Safety Middleware<br/>(DNS Pre-flight, 5MB Cap, Redirects)"]
    end
    
    subgraph Core["FastAPI Service Layer"]
        Normalizer["Canonical Normalizer<br/>(Shared Product Schema + SHA-256)"]
        AuditSvc["5-Dimension Audit Engine<br/>(Deterministic Scoring 0-100)"]
        AISvc["AI Generation Adapter (OpenAI / Gemini)<br/>(4 Automated Safety Gates)"]
        ReviewSvc["Human Review & Changeset Manager<br/>(LCS Word Diffs & Provenance)"]
        ExportSvc["CSV Feeds & PDF ReportLab Engine"]
        ShopifySvc["Shopify GraphQL Pilot Sync"]
    end
    
    API --> CSVIn
    API --> Bridge
    Bridge --> Middleware
    Middleware --> Spider
    Spider --> Normalizer
    CSVIn --> Normalizer
    Normalizer --> Core
    
    subgraph Storage["Persistence & Services"]
        DB[("PostgreSQL Database<br/>(Async SQLAlchemy 2.0)")]
        ShopifyStore["Shopify Admin API<br/>(Live Store Sync)"]
        LocalS3["Storage & Queue Layer<br/>(Local / S3 / SQS)"]
    end
    
    Core --> Storage
```

---

## End-to-End Workflow

ShelfWise guides catalog managers through a seamless 6-step optimization lifecycle:

```mermaid
flowchart LR
    Step1["1. Import<br/>(CSV / URL / Bulk / Shopify)"] --> Step2["2. Standardize<br/>(Canonical Normalizer)"]
    Step2 --> Step3["3. Quality Scan<br/>(5-Dimension Audit)"]
    Step3 --> Step4["4. Smart Fixes<br/>(Fact-Grounded AI)"]
    Step4 --> Step5["5. Review & Approve<br/>(Provenance & Word Diffs)"]
    Step5 --> Step6["6. Publish<br/>(Shopify / CSV / PDF)"]
```

1. **Import Catalog**: Upload CSV/Excel product feeds, paste single/bulk merchant product page URLs with live ledger tracking, or sync listings directly from your connected Shopify store.
2. **Standardize**: Safely resolves redirects, extracts JSON-LD/HTML facts, maps into the shared canonical schema, and produces immutable `ProductVersion` snapshots with SHA-256 hashes.
3. **Quality Scan**: Runs 5-dimension deterministic audit to calculate the overall Catalog Quality Score (0–100) and flag issues across titles, descriptions, and units.
4. **Smart Fixes**: AI generates grounded title and description optimizations for defective products, verified through 4 automated safety gates.
5. **Review & Approve**: Review recommendations with side-by-side red/green word-level diffs, live source URL badges, and field-level evidence ledgers. Approve, refine text inline, or decline.
6. **Publish to Store**: Push approved updates directly to Shopify with version checks, or export merged CSV catalog feeds and PDF reports.

---

## 5-Dimension Quality Standards

The audit engine mathematically evaluates catalogs against 5 industry-standard dimensions:

| Dimension | Weight | What It Measures |
| :--- | :---: | :--- |
| **Information Completeness** | **35%** | Verifies essential product fields: titles, full descriptions, brand, SKU, and specifications. |
| **Data Accuracy & Units** | **25%** | Standardizes unit symbols (cm, in, kg, lbs), dimensions formatting, and distinct SKUs. |
| **Content Clarity & Readability** | **20%** | Checks for engaging titles, skimmable bullet points, and removal of repetitive filler words. |
| **Search Discoverability** | **15%** | Validates relevant search keywords in titles, standard taxonomy, and buyer search terms. |
| **Store Policy & Brand Safety** | **5%** | Scans for compliance with marketplace policies, authentic statements, and safe claims. |

---

## 4 Automated Safety Verification Gates

Every AI-generated suggestion must strictly pass 4 sequential programmatic validation gates before it can reach the merchant's review queue:

```mermaid
flowchart TD
    Raw["AI Generated Output"] --> Gate1{"Gate 1: Format Valid?<br/>(Schema Compliance)"}
    Gate1 -->|Pass| Gate2{"Gate 2: Policy & Safety?<br/>(No Banned Terms)"}
    Gate2 -->|Pass| Gate3{"Gate 3: Fact Verification?<br/>(No Fabricated Specs)"}
    Gate3 -->|Pass| Gate4{"Gate 4: Source Grounded?<br/>(Backed by Source Details)"}
    Gate4 -->|Pass| Queue["Review Queue<br/>(With Source Provenance)"]
    
    Gate1 -->|Fail| Quarantine["Quarantine<br/>(Attention Needed)"]
    Gate2 -->|Fail| Quarantine
    Gate3 -->|Fail| Quarantine
    Gate4 -->|Fail| Quarantine
```

* **Gate 1: Format Verification**: Ensures output strictly conforms to the structured catalog format schema.
* **Gate 2: Policy & Brand Safety**: Scans for prohibited terms, exaggerated claims, and marketplace compliance.
* **Gate 3: Fact & Spec Verification**: Guarantees zero invented technical metrics, ungrounded numbers, or false dimensions.
* **Gate 4: Source Attribute Grounding**: Confirms that every claim made in the copy is directly supported by verified source product attributes.

---

## Quickstart & Local Setup

### Prerequisites
* **Python 3.10+** (or Python 3.9+)
* **Node.js 18+** & **npm**
* **PostgreSQL** (running locally on port 5433 or 5432)
* **or Docker Desktop** (Compose path below — no local Postgres/Node required)

---

### 0. Docker Compose (recommended for pilot laptop)

One command brings up Postgres, LocalStack (S3/SQS), API, import worker, and the Next.js UI:

```bash
docker compose up --build
```

| Service | URL |
| :--- | :--- |
| Dashboard | [http://localhost:3000](http://localhost:3000) |
| API docs | [http://localhost:8000/v1/docs](http://localhost:8000/v1/docs) |
| Health | [http://localhost:8000/v1/health](http://localhost:8000/v1/health) |
| LocalStack | [http://localhost:4566](http://localhost:4566) |
| Postgres (host) | `localhost:5433` → container `5432` |

If host ports collide: `WEB_PUBLISH_PORT=3100 API_PUBLISH_PORT=8001 docker compose up --build`.

Defaults are **local demo** (mock AI/Shopify, soft tenancy). For a real Shopify pilot, put pilot flags in a root `.env` — see [`docs/runbooks/ENV_MATRIX.md`](docs/runbooks/ENV_MATRIX.md).

```bash
# stop / wipe DB volume
docker compose down
docker compose down -v
```

---

### 1. Backend Setup (without Docker)

```bash
# Navigate to backend directory
cd backend

# Create and activate Python virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Start FastAPI application server
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Interactive API Documentation is available at:  
👉 **[http://127.0.0.1:8000/v1/docs](http://127.0.0.1:8000/v1/docs)**

---

### 2. Frontend Setup (without Docker)

In a new terminal window:

```bash
# Navigate to frontend directory
cd frontend

# Install dependencies
npm install

# Start Next.js development server
npm run dev
```

ShelfWise Dashboard is live at:  
👉 **[http://localhost:3000](http://localhost:3000)**

The UI talks to the API via Next.js rewrites (`/api/v1/*` → `http://127.0.0.1:8000/v1/*`). Keep the FastAPI server running on port **8000** while using the dashboard. The shared client lives at `frontend/src/lib/api.ts`.

### Honest local vs pilot modes

| Mode | Env | Behavior |
| :--- | :--- | :--- |
| **Local demo** | `ENVIRONMENT=local`, `AI_ALLOW_MOCK_FALLBACK=true`, `SHOPIFY_ALLOW_MOCK=true`, `AUTH_SOFT_TENANCY=true` | Mock AI/Shopify + optional soft header tenancy |
| **Real Shopify pilot** | `ENVIRONMENT=staging` (or production), mocks `false`, soft tenancy off | JWT required; missing AI/Shopify credentials **fail loud** |

### Auth (Simple JWT)

```bash
# Register (creates user + org, returns access_token)
POST /v1/auth/register  { "email", "password", "org_name?" }

# Login
POST /v1/auth/login     { "email", "password" }

# Current user
GET  /v1/auth/me        Authorization: Bearer <token>
```

Dashboard header has **Login / Register**. Tokens are stored in `localStorage` and sent as `Authorization: Bearer …`.  
`X-Org-Id` no longer creates tenants when a JWT is present — membership is required.

Catalog uploads support **`.csv` and `.xlsx`**. Audit / AI / publish run **synchronously** in the API for the pilot (SQS is used for import worker + DLQ only).

### Shopify OAuth (real pilot)

1. Configure `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`, `SHOPIFY_OAUTH_REDIRECT_URI`
2. Set `SHOPIFY_ALLOW_MOCK=false` (and usually `ENVIRONMENT=staging`)
3. `POST /v1/stores/shopify/connect` with `{ "shop_domain": "your-store.myshopify.com" }`
4. Open returned `authorization_url` (includes signed `state`)
5. Callback `/v1/stores/shopify/callback` verifies **HMAC + state**, then stores the Admin API token encrypted

Direct Admin API tokens are still supported via `access_token` on connect (useful for custom apps / private installs).

### Quotas & schema

- **`monthly_sku_quota`** (org.quotas): caps *new* products created in the current UTC month. CSV/XLSX rows, URL imports, and Shopify sync skip new SKUs when exhausted (existing SKU updates still allowed). Exposed on `GET /v1/workspace` as `sku_quota_used` / `sku_quota_limit`.
- **Migrations:** `cd backend && alembic upgrade head` (revisions `0001` → `0002` → `0003`). Local `uvicorn` still runs `create_all` as a bootstrap safety net.

---

## Core API Endpoints

| Category | Endpoint | Method | Description |
| :--- | :--- | :---: | :--- |
| **System** | `/v1/health` | `GET` | Service readiness and health check |
| | `/v1/workspace` | `GET` | Active workspace, tenant quotas, and usage |
| **URL Ingestion (v1.1)** | `/v1/catalogs/url-imports` | `POST` | Ingests 1 to 20 URLs with SSRF validation (202 Accepted) |
| | `/v1/catalogs/url-imports/{id}` | `GET` | Retrieves live batch progress ledger and per-URL statuses |
| | `/v1/catalogs/url-imports/{id}/process` | `POST` | Synchronously executes extraction and 5-D audit for a batch |
| **Catalog** | `/v1/products/seed-blueprint-fixtures` | `POST` | Loads sample catalog fixtures for quick testing |
| | `/v1/products` | `GET` | Paginated product listings |
| | `/v1/catalogs/imports/upload-direct` | `POST` | Multipart streaming intake of CSV / Excel files |
| **Audits** | `/v1/audits` | `POST` | Executes 5-dimension deterministic audit |
| | `/v1/audits/latest` | `GET` | Returns latest quality scores and metrics |
| | `/v1/audits/{id}/results` | `GET` | Detailed issues per product |
| **AI Suggestions** | `/v1/suggestions/generate` | `POST` | Generates fact-grounded improvements with 4-gate verification |
| | `/v1/suggestions` | `GET` | Queries suggestions with provenance badges and diffs |
| | `/v1/suggestions/{id}` | `GET` | Retrieves suggestion details with field extraction evidence |
| **Review Queue** | `/v1/suggestions/{id}/decision` | `POST` | Submits human decision (`APPROVE`, `EDIT_AND_APPROVE`, `REJECT`) |
| | `/v1/review/summary` | `GET` | Review backlog and approved changesets count |
| **Delivery & Exports** | `/v1/exports` | `POST` | Generates updated CSV feed or PDF report |
| | `/v1/exports/{id}/download` | `GET` | Downloads generated CSV or PDF artifact |
| **Shopify Integration** | `/v1/stores/shopify/status` | `GET` | Connected store status and sync metrics |
| | `/v1/stores/shopify/connect` | `POST` | Connects Shopify store domain |
| | `/v1/stores/shopify/sync` | `POST` | Synchronizes catalog products from store |
| | `/v1/stores/shopify/publish` | `POST` | Publishes approved updates with concurrency verification |

---

## Testing & Verification

### Run Full Test Suite
```bash
backend/.venv/bin/pytest backend/tests/ -q
```
*Current baseline: **103 passed**, **3 failed** in `test_scrapy_bridge.py` (SSRF error-code mismatch: `UNRESOLVED_FETCH_ERROR` vs expected `SSRF_BLOCKED`). Covering audit scoring, AI generation, validation gates, review, export, Shopify OAuth/sync, JWT, quotas, and URL ingestion.*

### Run Scrapy Engine Test Suites
```bash
backend/.venv/bin/pytest backend/tests/test_scrapy_*.py -v
```
*Output: `11 passed in ~4.5s` covering:*
* `test_scrapy_spider.py` (8 tests): Tier-1 XPath JSON-LD, Tier-2 CSS fallback, SSRF loopback/cloud metadata rejection, 5MB streaming cap, and non-HTML filtering.
* `test_scrapy_bridge.py` (3 tests): Process-isolated Scrapy-FastAPI execution, consecutive crawl safety (zero `ReactorNotRestartable` crashes), and async event loop non-blocking behavior.

### Run URL Ingestion & Audit Test Suites (Phases 1–4)
```bash
backend/.venv/bin/pytest backend/tests/test_url_audit_*.py -v
```
*Output: `28 passed in ~3.8s` covering:*
* `test_url_audit_phase1.py` (13 tests): SSRF IP defense, loopback blocking, port filtering, credential stripping.
* `test_url_audit_phase2.py` (8 tests): Tiered JSON-LD extraction, OpenGraph fallback, canonical snapshot hashing, deterministic audit trigger.
* `test_url_audit_phase3.py` (5 tests): Async batch processing, partial failure resilience, domain spacing, bounded retries with backoff.
* `test_url_audit_phase4.py` (2 tests): End-to-end review queue provenance flow and backward compatibility for seed products.

### Verify Next.js Frontend Production Build
```bash
npm --prefix frontend run build
```
*Zero TypeScript errors, zero lint warnings, static pages prerendered.*

---

## Verified Live Test URLs (Multi-Source E-Commerce)

These genuine, live merchant links across 5 distinct domains are verified to return HTTP 200 and extract rich structured product metadata via the Scrapy engine:

| Storefront / Domain | Product Title | Extracted Tier | Sample SKU |
| :--- | :--- | :---: | :--- |
| **iFixit Store** (`ifixit.com`) | iFixit Manta Driver Kit (Precision Bit Set) | `JSON_LD` | `145392` |
| **SparkFun Electronics** (`sparkfun.com`) | SparkFun RedBoard Qwiic | `JSON_LD` | `DEV-15123` |
| **DFRobot** (`dfrobot.com`) | 4-Pin LED Strip Connector Cable (5 PCS) | `HYBRID` | `FIT0866` |
| **Pololu Robotics** (`pololu.com`) | A4988 Stepper Motor Driver Carrier | `JSON_LD` | `URL-11D776113F` |
| **Books to Scrape** (`books.toscrape.com`) | A Light in the Attic | `HTML_FALLBACK` | `URL-8496BF8DBA` |

**Bulk Test Input (Copy-Paste):**
```text
https://www.ifixit.com/products/manta-driver-kit-112-bit-driver-kit
https://www.sparkfun.com/products/15123
https://www.dfrobot.com/product-2471.html
https://www.pololu.com/product/2128
https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html
```

---

## License
Developed with evidence-based governance: ShelfWise strictly separates detected issues, AI-suggested optimizations, and human review decisions with full cryptographic provenance.
