"""SW-009: Demo fixtures must not contaminate empty audit runs."""

import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_async_db
from app.modules.identity.models import Organization


@pytest.mark.asyncio
async def test_empty_audit_does_not_seed_demo_products():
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

    async with session_factory() as session:
        session.add(
            Organization(
                id=org_id,
                name="Empty Merchant Org",
                status="active",
                plan="trial",
            )
        )
        await session.commit()

    async def override_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = {"X-Org-Id": str(org_id)}
            audit = await client.post(
                "/v1/audits", headers=headers, json={"rule_set_version": "v1.0.0"}
            )
            assert audit.status_code == 201, audit.text
            body = audit.json()
            summary = body.get("summary_scores") or {}
            # Honest empty state — no silent demo seeding
            assert summary.get("items_evaluated", 0) == 0

            products = await client.get("/v1/products", headers=headers)
            assert products.status_code == 200
            assert len(products.json()) == 0
    finally:
        app.dependency_overrides.pop(get_async_db, None)
