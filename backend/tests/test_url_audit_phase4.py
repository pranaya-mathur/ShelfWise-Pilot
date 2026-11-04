"""
Comprehensive Integration Test Suite for Solution Extension v1.1 Phase 4:
Frontend UI Integration & Review Queue Provenance Flow.
Tests:
1. Full vertical pipeline:
   - Product URL ingestion via POST /v1/catalogs/url-imports
   - Batch processing via POST /v1/catalogs/url-imports/{id}/process
   - Auto 5-dimension deterministic audit execution
   - Grounded AI Suggestion generation via POST /v1/suggestions/generate
   - Review Queue query via GET /v1/suggestions verifies URL provenance badges:
     * source_url
     * extractor_version
     * field_provenance
   - Single suggestion detail query via GET /v1/suggestions/{id}
   - Human review approval via POST /v1/suggestions/{id}/decision
2. Backward Compatibility:
   - Existing non-URL products return null for URL provenance cleanly
   - Zero crashes or regressions across downstream workflows
"""

import ipaddress
import uuid
from datetime import datetime, timezone
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_async_db
from app.main import app
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.models import Organization
from app.modules.catalog.url_ingestion.fetcher import SafeHttpFetcher, FetchResult
from app.modules.catalog.url_ingestion.ssrf import SSRFValidator
from app.modules.catalog.models import Product, ProductVersion
from app.modules.audit.models import AuditRun
from app.modules.generation.models import Suggestion

MOCK_ORG_ID = uuid.UUID("44444444-4444-4444-4444-444444444444")

SAMPLE_HTML_JSONLD = """
<!DOCTYPE html>
<html>
<head>
    <title>AudioPro Elite Active Noise Cancelling Headphones</title>
    <script type="application/ld+json">
    {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "AudioPro Elite ANC Headphones",
        "description": "Premium wireless audio with 40-hour battery life and custom noise cancellation.",
        "sku": "AUDIO-ELITE-01",
        "brand": {
            "@type": "Brand",
            "name": "AudioPro"
        },
        "category": "Electronics > Audio > Headphones"
    }
    </script>
</head>
<body>
    <h1>AudioPro Elite ANC Headphones</h1>
</body>
</html>
"""


async def setup_test_context(org_id: uuid.UUID = MOCK_ORG_ID):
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

    async with async_session() as session:
        org = Organization(
            id=org_id,
            name="Phase 4 Test Org",
            status="active",
            plan="enterprise",
            quotas={"monthly_ai_token_quota": 500_000},
        )
        session.add(org)
        await session.commit()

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


@pytest.mark.asyncio
async def test_url_import_to_review_queue_provenance_flow(monkeypatch):
    """
    Verifies that a product imported via URL retains source_url, extractor_version,
    and field_provenance all the way into the Review Queue API.
    """
    target_url = "https://merchant.example/products/audiopro-elite"

    monkeypatch.setattr(
        SSRFValidator,
        "_resolve_host_ips",
        lambda h: [ipaddress.ip_address("93.184.216.34")],
    )

    async def mock_fetch(url: str) -> FetchResult:
        return FetchResult(
            html_content=SAMPLE_HTML_JSONLD,
            status_code=200,
            final_url=url,
            content_type="text/html; charset=utf-8",
            fetched_at=datetime.now(timezone.utc),
            content_length=len(SAMPLE_HTML_JSONLD.encode("utf-8")),
        )

    monkeypatch.setattr(SafeHttpFetcher, "fetch", mock_fetch)

    async_session = await setup_test_context()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # 1. Enqueue URL Import
            import_res = await ac.post(
                "/v1/catalogs/url-imports",
                json={
                    "urls": [target_url],
                    "run_audit_after_import": True,
                    "source_label": "phase4-provenance-test",
                },
            )
            assert import_res.status_code == 202
            import_id = import_res.json()["url_import_id"]

            # 2. Process batch synchronously
            process_res = await ac.post(f"/v1/catalogs/url-imports/{import_id}/process")
            assert process_res.status_code == 200
            process_data = process_res.json()
            assert process_data["status"] == "COMPLETED"
            assert len(process_data["items"]) == 1
            item = process_data["items"][0]
            assert item["item_status"] == "AUDITED"
            ver_id = item["product_version_id"]

            # 3. Generate AI suggestions
            gen_res = await ac.post(
                "/v1/suggestions/generate",
                json={"max_items": 10, "force_regenerate": True},
            )
            assert gen_res.status_code == 200
            gen_data = gen_res.json()
            assert gen_data["status"] == "COMPLETED"

            # 4. List Review Queue suggestions (used by SuggestionQueue frontend component)
            sugg_list_res = await ac.get("/v1/suggestions")
            assert sugg_list_res.status_code == 200
            suggestions = sugg_list_res.json()
            assert len(suggestions) >= 1

            target_sugg = next(
                (s for s in suggestions if s["product_version_id"] == ver_id),
                None,
            )
            assert target_sugg is not None, "Suggestion for URL-imported version must exist"

            # Check that Phase 4 Review Queue Provenance fields are populated
            assert target_sugg["source_url"] == target_url
            assert target_sugg["extractor_version"] == "url_extractor@1.1.0"
            assert target_sugg["field_provenance"] is not None
            assert "title" in target_sugg["field_provenance"]
            assert target_sugg["field_provenance"]["title"]["extraction_method"] == "SCHEMA_ORG_PRODUCT"

            # 5. Get Suggestion Detail
            detail_res = await ac.get(f"/v1/suggestions/{target_sugg['id']}")
            assert detail_res.status_code == 200
            detail = detail_res.json()
            assert detail["source_url"] == target_url
            assert detail["extractor_version"] == "url_extractor@1.1.0"
            assert detail["field_provenance"]["title"]["extraction_method"] == "SCHEMA_ORG_PRODUCT"

            # 6. Human Review Decision Approval
            approve_res = await ac.post(
                f"/v1/suggestions/{target_sugg['id']}/decision",
                json={
                    "decision": "APPROVE",
                    "approved_fields": ["title", "description"],
                },
            )
            assert approve_res.status_code == 200
            approve_data = approve_res.json()
            assert approve_data["status"] == "APPROVED"
            assert approve_data["decision"] == "APPROVE"
    finally:
        cleanup_test_context()


@pytest.mark.asyncio
async def test_provenance_null_for_seed_products():
    """
    Verifies that standard seed/CSV catalog products return null for source_url
    and extractor_version, ensuring clean backward compatibility for frontend badges.
    """
    async_session = await setup_test_context()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # 1. Seed blueprint fixtures
            seed_res = await ac.post("/v1/products/seed-blueprint-fixtures")
            assert seed_res.status_code == 201

            # 2. Trigger audit
            audit_res = await ac.post("/v1/audits", json={"rule_set_version": "v1.0.0"})
            assert audit_res.status_code == 201

            # 3. Generate suggestions
            gen_res = await ac.post(
                "/v1/suggestions/generate",
                json={"max_items": 5, "force_regenerate": True},
            )
            assert gen_res.status_code == 200

            # 4. Fetch suggestions
            sugg_res = await ac.get("/v1/suggestions")
            assert sugg_res.status_code == 200
            suggestions = sugg_res.json()
            assert len(suggestions) > 0

            # Verify seed products have None for source_url
            for s in suggestions:
                assert s.get("source_url") is None
                assert s.get("extractor_version") is None
    finally:
        cleanup_test_context()
