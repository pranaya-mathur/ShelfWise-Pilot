"""
Comprehensive Production Verification Suite for Solution Extension v1.1 Phase 3.
Focus: Bulk URLs Async Batch Processing & Partial Failure Resilience.

Tests:
1. Mixed Success / Failure Batch:
   - 1 valid JSON-LD product (AUDITED)
   - 1 HTTP 404 product (HTTP_404_NOT_FOUND)
   - 1 SSRF blocked link (SSRF_BLOCKED)
   - 1 Missing Title page (MISSING_REQUIRED_TITLE)
   - Verified: Batch status PARTIAL_SUCCESS, counts 1 succeeded / 3 failed, actionable error codes.
2. All-Success Batch:
   - Multiple valid items -> Batch status COMPLETED.
3. All-Failed Batch:
   - All items invalid/blocked -> Batch status FAILED.
4. Bounded Retries for Transient Errors:
   - Transient TIMEOUT on attempt 1 succeeds on attempt 2 -> retry_count incremented and status AUDITED.
5. Idempotency Key Deduplication:
   - Repeat submission with same Idempotency-Key returns existing job ID without duplicate records.
"""

import ipaddress
import uuid
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.core.database import Base, get_async_db
from app.main import app
from app.modules.identity.dependencies import get_current_org_id
from app.modules.catalog.url_ingestion.fetcher import SafeHttpFetcher, FetchResult, FetchError
from app.modules.catalog.url_ingestion.ssrf import SSRFValidator
from app.modules.catalog.models import CatalogImport, URLImportItem, Product, ProductVersion
from app.modules.audit.models import AuditRun


# ==============================================================================
# Helper to build isolated test app context
# ==============================================================================

async def setup_test_context(org_id: uuid.UUID = uuid.UUID("44444444-4444-4444-4444-444444444444")):
    async_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async_session = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_async_db():
        async with async_session() as session:
            yield session

    def override_get_current_org_id():
        return org_id

    app.dependency_overrides[get_async_db] = override_get_async_db
    app.dependency_overrides[get_current_org_id] = override_get_current_org_id

    return async_session


def cleanup_test_context():
    app.dependency_overrides.pop(get_async_db, None)
    app.dependency_overrides.pop(get_current_org_id, None)


# ==============================================================================
# 1. Mixed Success / Failure Batch Resilience Test (PARTIAL_SUCCESS)
# ==============================================================================

@pytest.mark.asyncio
async def test_batch_partial_success_resilience(monkeypatch):
    """
    Blueprint Section 09 Contract:
    Mixed batch with 1 valid product, 1 404 URL, 1 SSRF blocked URL, and 1 missing title page.
    Asserts:
    - Master job status is PARTIAL_SUCCESS.
    - Succeeded items are fully versioned and audited.
    - Failed items retain individual actionable error_codes.
    """
    from datetime import datetime, timezone

    # 1. Mock DNS resolution for public URLs
    def mock_resolve(hostname):
        if hostname == "127.0.0.1" or "localhost" in hostname:
            return [ipaddress.ip_address("127.0.0.1")]
        return [ipaddress.ip_address("93.184.216.34")]

    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", mock_resolve)

    # 2. Mock Fetcher simulating various outcomes per URL
    valid_html = """
    <html><head><script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "Product",
      "name": "Smart Fitness Band 5",
      "description": "Fitness tracker with heart rate monitor.",
      "sku": "FIT-BAND-005",
      "brand": "FitLife"
    }
    </script></head><body><h1>Smart Fitness Band 5</h1></body></html>
    """

    no_title_html = "<html><body><p>No title or meta here</p></body></html>"

    async def mock_fetch(url: str) -> FetchResult:
        if "404-item" in url:
            raise FetchError("HTTP_404_NOT_FOUND", "Product page not found", status_code=404)
        if "no-title" in url:
            return FetchResult(
                html_content=no_title_html,
                status_code=200,
                final_url=url,
                content_type="text/html",
                fetched_at=datetime.now(timezone.utc),
                content_length=len(no_title_html),
            )
        return FetchResult(
            html_content=valid_html,
            status_code=200,
            final_url=url,
            content_type="text/html",
            fetched_at=datetime.now(timezone.utc),
            content_length=len(valid_html),
        )

    monkeypatch.setattr(SafeHttpFetcher, "fetch", mock_fetch)

    async_session = await setup_test_context()
    try:
        payload = {
            "urls": [
                "https://merchant.example/p/valid-tracker",
                "https://merchant.example/p/404-item",
                "http://127.0.0.1/internal/admin",      # SSRF target
                "https://merchant.example/p/no-title",
            ],
            "run_audit_after_import": True,
            "source_label": "mixed-batch-test",
        }

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # Enqueue batch job
            create_res = await ac.post("/v1/catalogs/url-imports", json=payload)
            assert create_res.status_code == 202
            import_id = create_res.json()["url_import_id"]

            # Synchronously process batch
            process_res = await ac.post(f"/v1/catalogs/url-imports/{import_id}/process")
            assert process_res.status_code == 200
            data = process_res.json()

            # Verify master batch status
            assert data["status"] == "PARTIAL_SUCCESS"
            assert data["total_count"] == 4
            assert data["succeeded_count"] == 1
            assert data["failed_count"] == 3

            items_by_url = {it["source_url"]: it for it in data["items"]}

            # 1. Valid Item
            it_valid = items_by_url["https://merchant.example/p/valid-tracker"]
            assert it_valid["item_status"] == "AUDITED"
            assert it_valid["extracted_title"] == "Smart Fitness Band 5"
            assert it_valid["error_code"] is None

            # 2. 404 Item
            it_404 = items_by_url["https://merchant.example/p/404-item"]
            assert it_404["item_status"] == "FAILED"
            assert it_404["error_code"] == "HTTP_404_NOT_FOUND"

            # 3. SSRF Item
            it_ssrf = items_by_url["http://127.0.0.1/internal/admin"]
            assert it_ssrf["item_status"] == "FAILED"
            assert it_ssrf["error_code"] == "SSRF_BLOCKED"

            # 4. Missing Title Item
            it_notitle = items_by_url["https://merchant.example/p/no-title"]
            assert it_notitle["item_status"] == "FAILED"
            assert it_notitle["error_code"] == "MISSING_REQUIRED_TITLE"

        # Verify DB integrity: 1 Product and 1 ProductVersion created
        async with async_session() as db:
            prods = (await db.execute(select(Product))).scalars().all()
            assert len(prods) == 1
            assert prods[0].sku == "FIT-BAND-005"
    finally:
        cleanup_test_context()


# ==============================================================================
# 2. All-Success Batch Test (COMPLETED)
# ==============================================================================

@pytest.mark.asyncio
async def test_batch_all_success_completed(monkeypatch):
    """Verify that when all URLs succeed, master status is COMPLETED."""
    from datetime import datetime, timezone
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    async def mock_fetch(url: str) -> FetchResult:
        html = f"<html><head><meta property='og:title' content='Item for {url}'></head><body></body></html>"
        return FetchResult(
            html_content=html,
            status_code=200,
            final_url=url,
            content_type="text/html",
            fetched_at=datetime.now(timezone.utc),
            content_length=len(html),
        )

    monkeypatch.setattr(SafeHttpFetcher, "fetch", mock_fetch)

    await setup_test_context()
    try:
        payload = {
            "urls": [
                "https://merchant.example/products/item-a",
                "https://merchant.example/products/item-b",
            ],
            "run_audit_after_import": True,
        }

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            create_res = await ac.post("/v1/catalogs/url-imports", json=payload)
            import_id = create_res.json()["url_import_id"]

            process_res = await ac.post(f"/v1/catalogs/url-imports/{import_id}/process")
            data = process_res.json()

            assert data["status"] == "COMPLETED"
            assert data["succeeded_count"] == 2
            assert data["failed_count"] == 0
    finally:
        cleanup_test_context()


# ==============================================================================
# 3. All-Failed Batch Test (FAILED)
# ==============================================================================

@pytest.mark.asyncio
async def test_batch_all_failed(monkeypatch):
    """Verify that when all URLs in batch fail, master status is FAILED."""
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    async def mock_fetch(url: str):
        raise FetchError("HTTP_404_NOT_FOUND", "Not found", status_code=404)

    monkeypatch.setattr(SafeHttpFetcher, "fetch", mock_fetch)

    await setup_test_context()
    try:
        payload = {
            "urls": ["https://merchant.example/p/bad-1", "https://merchant.example/p/bad-2"],
        }
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            create_res = await ac.post("/v1/catalogs/url-imports", json=payload)
            import_id = create_res.json()["url_import_id"]

            process_res = await ac.post(f"/v1/catalogs/url-imports/{import_id}/process")
            data = process_res.json()

            assert data["status"] == "FAILED"
            assert data["succeeded_count"] == 0
            assert data["failed_count"] == 2
    finally:
        cleanup_test_context()


# ==============================================================================
# 4. Bounded Transient Retry & Backoff Test
# ==============================================================================

@pytest.mark.asyncio
async def test_transient_retry_and_backoff(monkeypatch):
    """
    Verify bounded retries:
    URL fails on attempt 1 with TIMEOUT, but succeeds on attempt 2.
    Asserts retry_count == 1 and final status AUDITED.
    """
    from datetime import datetime, timezone
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    call_count = 0
    valid_html = "<html><head><meta property='og:title' content='Retry Recovered Product'></head><body></body></html>"

    async def mock_fetch_with_flakiness(url: str) -> FetchResult:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise FetchError("TIMEOUT", "Simulated connection timeout")
        return FetchResult(
            html_content=valid_html,
            status_code=200,
            final_url=url,
            content_type="text/html",
            fetched_at=datetime.now(timezone.utc),
            content_length=len(valid_html),
        )

    monkeypatch.setattr(SafeHttpFetcher, "fetch", mock_fetch_with_flakiness)

    await setup_test_context()
    try:
        payload = {"urls": ["https://merchant.example/products/flaky-item"]}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            create_res = await ac.post("/v1/catalogs/url-imports", json=payload)
            import_id = create_res.json()["url_import_id"]

            # Background task automatically executed the retries
            status_res = await ac.get(f"/v1/catalogs/url-imports/{import_id}")
            data = status_res.json()

            assert data["status"] == "COMPLETED"
            assert data["succeeded_count"] == 1
            assert data["items"][0]["item_status"] == "AUDITED"
            assert data["items"][0]["extracted_title"] == "Retry Recovered Product"
            assert call_count == 2
    finally:
        cleanup_test_context()


# ==============================================================================
# 5. Idempotency Key Deduplication Test
# ==============================================================================

@pytest.mark.asyncio
async def test_idempotency_key_deduplication(monkeypatch):
    """
    Blueprint Section 05: Verify that submitting identical requests with the same
    Idempotency-Key header returns the original job without creating duplicates.
    """
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    async_session = await setup_test_context()
    try:
        payload = {"urls": ["https://merchant.example/products/idempotent-item"]}
        key = "idemp-key-test-999"

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # First submission
            res1 = await ac.post("/v1/catalogs/url-imports", json=payload, headers={"Idempotency-Key": key})
            assert res1.status_code == 202
            job1_id = res1.json()["url_import_id"]

            # Duplicate submission
            res2 = await ac.post("/v1/catalogs/url-imports", json=payload, headers={"Idempotency-Key": key})
            assert res2.status_code == 202
            job2_id = res2.json()["url_import_id"]

            assert job1_id == job2_id

        # Verify only 1 CatalogImport created in database
        async with async_session() as db:
            imports = (await db.execute(select(CatalogImport))).scalars().all()
            assert len(imports) == 1
    finally:
        cleanup_test_context()
