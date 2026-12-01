"""Phase 4: monthly_sku_quota enforcement on catalog import."""

import io
import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.config import settings as app_settings
from app.core.database import Base, get_async_db
from app.modules.identity.models import Organization
from app.modules.identity.quotas import remaining_sku_slots


@pytest.mark.asyncio
async def test_csv_import_respects_monthly_sku_quota():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )

    org_id = uuid.uuid4()

    async def override_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db

    try:
        async with session_factory() as db:
            db.add(
                Organization(
                    id=org_id,
                    name="Quota Org",
                    status="active",
                    plan="trial",
                    quotas={"monthly_sku_quota": 1, "monthly_ai_token_quota": 500000},
                )
            )
            await db.commit()

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            csv_bytes = (
                b"sku,title,category\n"
                b"Q-1,First Product,Electronics\n"
                b"Q-2,Second Product,Electronics\n"
            )
            files = {"file": ("quota.csv", io.BytesIO(csv_bytes), "text/csv")}
            res = await client.post(
                "/v1/catalogs/imports/upload-direct",
                files=files,
                headers={"X-Org-Id": str(org_id)},
            )
            assert res.status_code == 201, res.text
            body = res.json()
            assert body["processed_rows"] == 1
            assert body["failed_rows"] >= 1
            assert any(
                e.get("error_type") == "SKU_QUOTA_EXCEEDED"
                for e in (body.get("error_summary") or [])
            )

        async with session_factory() as db:
            slots = await remaining_sku_slots(db, org_id)
            assert slots == 0
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_shopify_sync_reports_quota_skips(monkeypatch):
    """New Shopify SKUs beyond quota are counted as skipped_quota, not unchanged."""
    monkeypatch.setattr(app_settings, "SHOPIFY_ALLOW_MOCK", True)
    monkeypatch.setattr(app_settings, "ENVIRONMENT", "local")
    monkeypatch.setattr(app_settings, "SHOPIFY_CLIENT_ID", None)
    monkeypatch.setattr(app_settings, "SHOPIFY_CLIENT_SECRET", None)
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )

    org_id = uuid.uuid4()

    async def override_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db

    try:
        async with session_factory() as db:
            db.add(
                Organization(
                    id=org_id,
                    name="Shopify Quota Org",
                    status="active",
                    plan="trial",
                    quotas={"monthly_sku_quota": 1, "monthly_ai_token_quota": 500000},
                )
            )
            await db.commit()

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = {"X-Org-Id": str(org_id)}
            connect = await client.post(
                "/v1/stores/shopify/connect",
                json={"shop_domain": "quota-pilot.myshopify.com"},
                headers=headers,
            )
            assert connect.status_code == 200, connect.text

            sync = await client.post(
                "/v1/stores/shopify/sync",
                json={"max_products": 10},
                headers=headers,
            )
            assert sync.status_code == 200, sync.text
            body = sync.json()
            assert body["new_products"] == 1
            assert body["skipped_quota"] >= 2
            assert "quota" in (body.get("message") or "").lower()
            # Must not hide quota skips inside unchanged
            assert body["unchanged_count"] == 0
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()
