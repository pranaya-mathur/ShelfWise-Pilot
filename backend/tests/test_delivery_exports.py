import io
import uuid
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.core.database import Base, get_async_db
from app.main import app
from app.modules.identity.models import Organization
from app.modules.catalog.models import Store, Product, ProductVersion
from app.modules.review.models import ApprovedChangeset
from app.modules.delivery.models import ExportJob, PublishEvent
from app.modules.delivery.csv_exporter import CorrectedCSVExporter
from app.modules.delivery.pdf_generator import DiagnosticPDFGenerator


def test_corrected_csv_exporter_field_substitution():
    """Verify that only approved fields are mutated and traceability metadata is injected."""
    prod = Product(
        id=uuid.uuid4(),
        org_id=uuid.uuid4(),
        sku="TEST-SKU-100",
        category="Audio",
    )
    version = ProductVersion(
        product_id=prod.id,
        version_seq=1,
        source_snapshot={
            "title": "original bad title",
            "description": "original description",
            "brand": "Sony",
            "model": "WH-1000",
            "price": "299.99",
            "color": "Black",
        },
        checksum="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        origin="csv_import",
    )
    # Approved changeset mutates ONLY title
    changeset = ApprovedChangeset(
        id=uuid.uuid4(),
        org_id=prod.org_id,
        product_id=prod.id,
        source_version_id=version.id,
        source_version_hash=version.checksum,
        suggestion_id=uuid.uuid4(),
        review_decision_id=uuid.uuid4(),
        applied_patch={"title": "Sony WH-1000 Wireless Noise Cancelling Headphones"},
        status="PENDING_EXPORT",
    )

    products_data = [
        {
            "product": prod,
            "version": version,
            "changeset": changeset,
            "audit_result": None,
        }
    ]

    csv_bytes, record_count, checksum = CorrectedCSVExporter.export_catalog(
        products_data=products_data,
        include_traceability=True,
    )

    assert record_count == 1
    assert len(checksum) == 64

    csv_text = csv_bytes.decode("utf-8")
    assert "Sony WH-1000 Wireless Noise Cancelling Headphones" in csv_text
    # Unapproved fields remain untouched
    assert "original description" in csv_text
    assert "299.99" in csv_text
    assert "Black" in csv_text
    # Traceability headers
    assert "_shelfwise_source_hash" in csv_text
    assert "_shelfwise_patch_status" in csv_text
    assert "APPROVED_PATCH_APPLIED" in csv_text
    assert "title" in csv_text


def test_pdf_report_generation():
    """Verify standards-compliant PDF 1.4 generation with mandatory attribution disclaimer."""
    pdf_bytes, checksum = DiagnosticPDFGenerator.generate_report(
        org_name="Acme Global Commerce",
        audit_run_id=str(uuid.uuid4()),
        rule_set_version="v1.0.0",
        summary_scores={
            "overall_score": 68,
            "items_evaluated": 1250,
            "missing_specifications": 315,
            "descriptions_to_review": 180,
        },
        dimension_scores={
            "completeness": 65,
            "accuracy_and_consistency": 78,
            "content_clarity": 60,
            "discoverability": 70,
            "policy_and_claims": 92,
        },
        top_issues=[
            {"rule_id": "completeness.title_present", "severity": "CRITICAL", "field_path": "title", "message": "Missing title"},
            {"rule_id": "accuracy.malformed_units", "severity": "WARNING", "field_path": "description", "message": "Found 12cm"},
        ],
        approved_changesets_count=14,
    )

    assert len(pdf_bytes) > 500
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_bytes
    assert len(checksum) == 64

    # Verify Blueprint Page 13 mandatory disclaimer is embedded in content stream
    pdf_str = pdf_bytes.decode("latin1")
    assert "MANDATORY ATTRIBUTION DISCLAIMER" in pdf_str
    assert "attribution methodology" in pdf_str


@pytest.mark.asyncio
async def test_export_csv_and_download_e2e():
    """Verify end-to-end CSV export trigger, changeset marking, and streaming download."""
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

    app.dependency_overrides[get_async_db] = override_get_async_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Seed demo products & run audit
            await client.post("/v1/products/seed-blueprint-fixtures")
            await client.post("/v1/audits", json={"rule_set_version": "v1.0.0"})

            # 2. Generate suggestions & approve one to create an approved changeset
            await client.post(
                "/v1/suggestions/generate",
                json={"max_items": 3, "model_id": "mock-grounded-model", "force_regenerate": True},
            )
            sugg_res = await client.get("/v1/suggestions?status=PENDING_REVIEW")
            suggs = sugg_res.json()
            assert len(suggs) >= 1

            dec_res = await client.post(
                f"/v1/suggestions/{suggs[0]['id']}/decision",
                json={"decision": "APPROVE", "approved_fields": ["title", "description"]},
            )
            assert dec_res.status_code == 200

            # 3. Trigger Corrected CSV Export Job
            export_res = await client.post(
                "/v1/exports",
                json={"export_type": "CSV", "include_traceability_columns": True},
                headers={"Idempotency-Key": str(uuid.uuid4())},
            )
            assert export_res.status_code == 201
            export_data = export_res.json()
            assert export_data["status"] == "COMPLETED"
            assert export_data["export_type"] == "CSV"
            assert export_data["record_count"] >= 1
            assert export_data["file_size_bytes"] > 0
            assert export_data["checksum"] is not None
            export_id = export_data["id"]

            # 4. Stream Download CSV
            download_res = await client.get(f"/v1/exports/{export_id}/download")
            assert download_res.status_code == 200
            assert "text/csv" in download_res.headers["content-type"]
            assert "attachment;" in download_res.headers["content-disposition"]
            assert download_res.headers["x-checksum-sha256"] == export_data["checksum"]
            assert len(download_res.text) > 0

            # 5. Verify Historical Exports List
            list_res = await client.get("/v1/exports")
            assert list_res.status_code == 200
            jobs = list_res.json()
            assert len(jobs) >= 1
            assert jobs[0]["id"] == export_id

            # 6. Verify Export Summary
            sum_res = await client.get("/v1/exports/summary")
            assert sum_res.status_code == 200
            summary = sum_res.json()
            assert summary["total_exports"] >= 1
            assert summary["csv_exports"] >= 1
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()


@pytest.mark.asyncio
async def test_export_pdf_and_download_e2e():
    """Verify diagnostic PDF export trigger and streaming download."""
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

    app.dependency_overrides[get_async_db] = override_get_async_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/v1/products/seed-blueprint-fixtures")
            await client.post("/v1/audits", json={"rule_set_version": "v1.0.0"})

            # Trigger PDF Export Job
            export_res = await client.post(
                "/v1/exports",
                json={"export_type": "PDF"},
            )
            assert export_res.status_code == 201
            export_data = export_res.json()
            assert export_data["status"] == "COMPLETED"
            assert export_data["export_type"] == "PDF"
            assert export_data["file_size_bytes"] > 0
            export_id = export_data["id"]

            # Stream Download PDF
            download_res = await client.get(f"/v1/exports/{export_id}/download")
            assert download_res.status_code == 200
            assert "application/pdf" in download_res.headers["content-type"]
            assert download_res.content.startswith(b"%PDF-1.4")
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()

