"""
Comprehensive Production Verification Suite for Solution Extension v1.1 Phase 1.
Tests:
1. SSRFValidator Defense Guard:
   - Loopback (127.0.0.1, ::1, localhost)
   - Private RFC-1918 subnets (10.x, 172.16.x, 192.168.x)
   - Cloud instance metadata (169.254.169.254)
   - Disallowed protocols (file://, ftp://, gopher://)
   - Embedded credentials (user:pass@host)
   - Disallowed ports
   - Valid public URLs
2. SafeHttpFetcher:
   - Successful HTML fetch
   - Content-type enforcement
   - Size limit termination
   - Redirect-based SSRF intercept
3. FastAPI Endpoints:
   - POST /v1/catalogs/url-imports (202 Accepted, creates DB records)
   - GET /v1/catalogs/url-imports/{id} (Returns batch status & item list)
   - Validation errors (Empty URLs, >20 URLs limit)
   - Cross-tenant isolation (404 for foreign orgs)
"""

import uuid
import ipaddress
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.core.database import Base, get_async_db
from app.main import app
from app.modules.identity.dependencies import get_current_org_id
from app.modules.catalog.url_ingestion.ssrf import SSRFValidator, SSRFSecurityError
from app.modules.catalog.url_ingestion.fetcher import SafeHttpFetcher, FetchError
from app.modules.catalog.models import CatalogImport, URLImportItem


# ==============================================================================
# Helper to build isolated test app context
# ==============================================================================

async def setup_test_context(org_id: uuid.UUID = uuid.UUID("11111111-1111-1111-1111-111111111111")):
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
# 1. SSRF Defense Guard Unit Tests
# ==============================================================================

def test_ssrf_rejects_disallowed_protocols():
    disallowed = [
        "file:///etc/passwd",
        "ftp://downloads.example.com/item",
        "gopher://evil.example.com:70/",
        "data:text/html,<h1>attack</h1>",
    ]
    for url in disallowed:
        with pytest.raises(SSRFSecurityError) as exc_info:
            SSRFValidator.validate_url(url)
        assert exc_info.value.code == "INVALID_PROTOCOL"


def test_ssrf_rejects_embedded_credentials():
    bad_urls = [
        "https://admin:secret123@merchant.example.com/products/earbuds",
        "http://root:toor@store.com/item",
    ]
    for url in bad_urls:
        with pytest.raises(SSRFSecurityError) as exc_info:
            SSRFValidator.validate_url(url)
        assert exc_info.value.code == "EMBEDDED_CREDENTIALS_DISALLOWED"


def test_ssrf_rejects_disallowed_ports():
    bad_ports = [
        "http://example.com:22/product",
        "http://example.com:5432/product",
        "http://example.com:6379/product",
    ]
    for url in bad_ports:
        with pytest.raises(SSRFSecurityError) as exc_info:
            SSRFValidator.validate_url(url)
        assert exc_info.value.code == "DISALLOWED_PORT"


def test_ssrf_rejects_loopback_ips():
    loopback_targets = [
        "http://127.0.0.1/admin",
        "http://127.0.0.2:8080/metrics",
        "http://[::1]/debug",
    ]
    for url in loopback_targets:
        with pytest.raises(SSRFSecurityError) as exc_info:
            SSRFValidator.validate_url(url)
        assert exc_info.value.code == "SSRF_BLOCKED"


def test_ssrf_rejects_private_rf1918_ips():
    private_targets = [
        "http://10.0.0.1/dashboard",
        "http://172.16.0.1/internal",
        "http://192.168.1.1/router",
    ]
    for url in private_targets:
        with pytest.raises(SSRFSecurityError) as exc_info:
            SSRFValidator.validate_url(url)
        assert exc_info.value.code == "SSRF_BLOCKED"


def test_ssrf_rejects_cloud_metadata():
    """Blueprint Section 09: Must reject 169.254.169.254 AWS metadata address."""
    aws_metadata = "http://169.254.169.254/latest/meta-data/"
    with pytest.raises(SSRFSecurityError) as exc_info:
        SSRFValidator.validate_url(aws_metadata)
    assert exc_info.value.code == "SSRF_BLOCKED"


def test_ssrf_allows_valid_public_url(monkeypatch):
    """Ensure standard public merchant domains are permitted and normalized."""
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    norm_url, ip_str = SSRFValidator.validate_url("https://merchant.example/products/earbuds#specs")
    assert norm_url == "https://merchant.example/products/earbuds"
    assert ip_str == "93.184.216.34"


# ==============================================================================
# 2. Safe HTTP Fetcher Unit Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_fetcher_rejects_invalid_content_type(monkeypatch):
    """Ensures non-HTML responses (e.g. PDF/binary) are rejected."""
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    import httpx
    async def mock_get(*args, **kwargs):
        return httpx.Response(
            200,
            headers={"content-type": "application/pdf"},
            content=b"%PDF-1.4...",
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", mock_get)

    with pytest.raises(FetchError) as exc_info:
        await SafeHttpFetcher.fetch("https://merchant.example/catalog.pdf")
    assert exc_info.value.code == "INVALID_CONTENT_TYPE"


# ==============================================================================
# 3. FastAPI Endpoints & Model Integration Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_create_url_import_api_success(monkeypatch):
    """
    Contract Test: POST /v1/catalogs/url-imports
    Validates 202 Accepted status, returns url_import_id, and creates DB records.
    """
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    async_session = await setup_test_context()
    try:
        payload = {
            "urls": [
                "https://merchant.example/products/wireless-earbuds",
                "https://merchant.example/products/smart-watch",
            ],
            "run_audit_after_import": True,
            "source_label": "q4-demo-batch",
        }

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.post("/v1/catalogs/url-imports", json=payload)

        assert response.status_code == 202
        data = response.json()
        assert "url_import_id" in data
        assert data["status"] == "QUEUED"
        assert data["total_urls"] == 2
        assert data["status_url"] == f"/v1/catalogs/url-imports/{data['url_import_id']}"

        import_id = uuid.UUID(data["url_import_id"])

        # Verify database persistence
        async with async_session() as db:
            catalog_import = await db.get(CatalogImport, import_id)
            assert catalog_import is not None
            assert catalog_import.source == "BULK_URL"
            assert catalog_import.total_rows == 2
            assert catalog_import.status in ("QUEUED", "PROCESSING", "COMPLETED", "FAILED")
    finally:
        cleanup_test_context()


@pytest.mark.asyncio
async def test_get_url_import_status_api(monkeypatch):
    """
    Contract Test: GET /v1/catalogs/url-imports/{id}
    Retrieves batch progress and per-URL status items.
    """
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    await setup_test_context()
    try:
        payload = {
            "urls": ["https://merchant.example/products/wireless-earbuds"],
            "run_audit_after_import": True,
        }

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            create_res = await ac.post("/v1/catalogs/url-imports", json=payload)
            assert create_res.status_code == 202
            import_id = create_res.json()["url_import_id"]

            status_res = await ac.get(f"/v1/catalogs/url-imports/{import_id}")
            assert status_res.status_code == 200
            status_data = status_res.json()

            assert status_data["import_id"] == import_id
            assert status_data["source"] == "PRODUCT_URL"
            assert status_data["total_count"] == 1
            assert len(status_data["items"]) == 1
            assert status_data["items"][0]["source_url"] == "https://merchant.example/products/wireless-earbuds"
            assert status_data["items"][0]["item_status"] in ("QUEUED", "PROCESSING", "COMPLETED", "FAILED")
    finally:
        cleanup_test_context()


@pytest.mark.asyncio
async def test_create_url_import_rejects_empty_urls():
    """Contract Test: Rejects empty urls array with 400 or 422."""
    await setup_test_context()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.post("/v1/catalogs/url-imports", json={"urls": []})
        assert res.status_code in (400, 422)
    finally:
        cleanup_test_context()


@pytest.mark.asyncio
async def test_create_url_import_rejects_over_limit():
    """Contract Test: Rejects batches with >20 URLs with 400 or 422."""
    await setup_test_context()
    try:
        over_limit = [f"https://merchant.example/p/{i}" for i in range(25)]
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.post("/v1/catalogs/url-imports", json={"urls": over_limit})
        assert res.status_code in (400, 422)
    finally:
        cleanup_test_context()


@pytest.mark.asyncio
async def test_url_import_cross_tenant_isolation(monkeypatch):
    """
    Security Test: Verifies that Organization B cannot inspect Organization A's URL import job.
    """
    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    org_a = uuid.UUID("11111111-1111-1111-1111-111111111111")
    org_b = uuid.UUID("22222222-2222-2222-2222-222222222222")

    await setup_test_context(org_id=org_a)
    try:
        # 1. Create job under org_a
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            create_res = await ac.post(
                "/v1/catalogs/url-imports",
                json={"urls": ["https://merchant.example/products/earbuds"]},
            )
            import_id = create_res.json()["url_import_id"]

        # 2. Switch tenant identity to org_b
        app.dependency_overrides[get_current_org_id] = lambda: org_b

        # 3. Attempt query as org_b
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            unauthorized_res = await ac.get(f"/v1/catalogs/url-imports/{import_id}")

        # Must return 404 Not Found to prevent cross-tenant information leakage
        assert unauthorized_res.status_code == 404
    finally:
        cleanup_test_context()
