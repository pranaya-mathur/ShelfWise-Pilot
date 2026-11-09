import io
import json
import uuid
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.core.database import Base, get_async_db
from app.main import app
from openpyxl import Workbook

from app.modules.catalog.parser import (
    stream_csv_rows,
    stream_xlsx_rows,
    stream_catalog_rows,
    detect_column_mappings,
)
from app.modules.catalog.service import create_import_job, process_ingestion_stream
from app.modules.catalog.models import Store, CatalogImport, Product, ProductVersion


def test_streaming_csv_parser():
    """Verify streaming CSV parser with automatic dialect sniffing and standard field extraction."""
    csv_data = b"sku,title,description,category,brand\nSKU-001,Wireless Earbuds,Great earbuds,Electronics,Acme\nSKU-002,Running Shoes,Comfortable sneakers,Apparel,Nike\n"
    stream = io.BytesIO(csv_data)

    rows = list(stream_csv_rows(stream))
    assert len(rows) == 2

    r1, err1 = rows[0]
    assert err1 is None
    assert r1.sku == "SKU-001"
    assert r1.title == "Wireless Earbuds"
    assert r1.category == "Electronics"
    assert r1.brand == "Acme"

    r2, err2 = rows[1]
    assert err2 is None
    assert r2.sku == "SKU-002"
    assert r2.title == "Running Shoes"


def test_column_mapping_heuristics():
    """Verify automatic heuristic mapping of common ecommerce column header aliases."""
    headers = ["Item_SKU", "Product_Name", "Product_Details", "Department", "Manufacturer"]
    mapping = detect_column_mappings(headers)

    assert mapping["sku"] == "Item_SKU"
    assert mapping["title"] == "Product_Name"
    assert mapping["description"] == "Product_Details"
    assert mapping["category"] == "Department"
    assert mapping["brand"] == "Manufacturer"


def test_row_error_ledger_fault_tolerance():
    """Verify that malformed rows are logged to error ledger without crashing the parser."""
    # Row 1 is valid, Row 2 lacks SKU (malformed), Row 3 is valid
    csv_data = b"sku,title,category\nSKU-101,Valid Product 1,Electronics\n,Missing SKU Product,Electronics\nSKU-103,Valid Product 3,Apparel\n"
    stream = io.BytesIO(csv_data)

    rows = list(stream_csv_rows(stream))
    assert len(rows) == 3

    # Row 1: valid
    r1, err1 = rows[0]
    assert err1 is None
    assert r1.sku == "SKU-101"

    # Row 2: error captured in ledger
    r2, err2 = rows[1]
    assert r2 is None
    assert err2 is not None
    assert err2.error_code == "MISSING_SKU"
    assert err2.row_index == 2

    # Row 3: valid (import continued uninterrupted)
    r3, err3 = rows[2]
    assert err3 is None
    assert r3.sku == "SKU-103"


def test_streaming_xlsx_parser():
    """Verify Excel (.xlsx) ingestion extracts the same canonical fields as CSV."""
    wb = Workbook()
    ws = wb.active
    ws.append(["sku", "title", "description", "category", "brand"])
    ws.append(["XLSX-001", "Excel Widget", "From spreadsheet", "Electronics", "Acme"])
    ws.append(["XLSX-002", "Excel Gadget", "Second row", "Tools", "ToolCo"])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    rows = list(stream_xlsx_rows(buf))
    assert len(rows) == 2
    r1, err1 = rows[0]
    assert err1 is None
    assert r1.sku == "XLSX-001"
    assert r1.title == "Excel Widget"
    assert r1.brand == "Acme"

    r2, err2 = rows[1]
    assert err2 is None
    assert r2.sku == "XLSX-002"


def test_stream_catalog_rows_dispatches_xlsx_by_extension():
    """Dispatcher should route .xlsx through the Excel parser."""
    wb = Workbook()
    ws = wb.active
    ws.append(["Item_SKU", "Product_Name", "Department"])
    ws.append(["DISP-1", "Dispatched Product", "Home"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    rows = list(stream_catalog_rows(buf, "catalog.xlsx"))
    assert len(rows) == 1
    parsed, err = rows[0]
    assert err is None
    assert parsed.sku == "DISP-1"
    assert parsed.title == "Dispatched Product"
    assert parsed.category == "Home"


@pytest.mark.asyncio
async def test_catalog_import_api_endpoints():
    """Verify /v1/catalogs/imports API endpoints with async in-memory SQLite."""
    async_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
    )
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async_session_factory = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async def override_get_async_db():
        async with async_session_factory() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_get_async_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Initiate Import Job (Step 2.1 Presigned Upload)
            intake_res = await client.post(
                "/v1/catalogs/imports",
                json={
                    "filename": "summer_catalog_2026.csv",
                    "content_type": "text/csv",
                    "file_size_bytes": 10240,
                    "field_mapping": {"sku": "sku", "title": "title"},
                },
                headers={"Idempotency-Key": "test_idemp_key_001"},
            )
            assert intake_res.status_code == 202
            intake_data = intake_res.json()
            assert "import_job_id" in intake_data
            assert intake_data["status"] == "CREATED"
            assert "upload_url" in intake_data
            import_id = intake_data["import_job_id"]

            # 2. Poll Import Job Status
            poll_res = await client.get(f"/v1/catalogs/imports/{import_id}")
            assert poll_res.status_code == 200
            assert poll_res.json()["id"] == import_id
            assert poll_res.json()["status"] == "CREATED"

            # 3. Direct Multipart File Upload (Streaming Ingestion & Immutable Snapshots)
            csv_content = (
                b"sku,title,description,category,brand,material\n"
                b"SKU-DEMO-01,Mechanical Keyboard,Clicky gaming keyboard,Electronics,KeyMaster,ABS\n"
                b"SKU-DEMO-02,Cotton Hoodie,Heavyweight fleece hoodie,Apparel,AcmeApparel,Cotton\n"
            )
            files = {"file": ("catalog_test.csv", io.BytesIO(csv_content), "text/csv")}
            direct_res = await client.post("/v1/catalogs/imports/upload-direct", files=files)
            assert direct_res.status_code == 201
            direct_data = direct_res.json()
            assert direct_data["status"] == "READY"
            assert direct_data["processed_rows"] == 2
            assert direct_data["failed_rows"] == 0

            # 4. Verify products and immutable versions created in database
            prod_res = await client.get("/v1/products")
            assert prod_res.status_code == 200
            products = prod_res.json()
            skus = [p["sku"] for p in products]
            assert "SKU-DEMO-01" in skus
            assert "SKU-DEMO-02" in skus

            # 5. Idempotent Deduplication Check: Upload same file again
            files_repeat = {"file": ("catalog_test.csv", io.BytesIO(csv_content), "text/csv")}
            repeat_res = await client.post("/v1/catalogs/imports/upload-direct", files=files_repeat)
            assert repeat_res.status_code == 201

            # Verify no duplicate products were created
            prod_res_after = await client.get("/v1/products")
            assert len(prod_res_after.json()) == len(products)

    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()

