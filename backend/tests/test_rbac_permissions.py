"""SW-010: RBAC permission matrix and negative authorization paths."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_async_db
from app.modules.identity.models import Membership
from app.modules.identity.permissions import (
    Permission,
    normalize_role,
    role_has_permission,
)


def test_viewer_cannot_publish_or_approve():
    assert role_has_permission("viewer", Permission.CATALOG_READ)
    assert not role_has_permission("viewer", Permission.REVIEW_DECIDE)
    assert not role_has_permission("viewer", Permission.PUBLISH_SHOPIFY)
    assert not role_has_permission("viewer", Permission.EXPORT_CREATE)
    assert not role_has_permission("viewer", Permission.ORG_ADMIN)


def test_reviewer_cannot_admin_or_publish():
    assert role_has_permission("reviewer", Permission.REVIEW_DECIDE)
    assert not role_has_permission("reviewer", Permission.ORG_ADMIN)
    assert not role_has_permission("reviewer", Permission.PUBLISH_SHOPIFY)


def test_publisher_cannot_approve():
    assert role_has_permission("publisher", Permission.PUBLISH_SHOPIFY)
    assert not role_has_permission("publisher", Permission.REVIEW_DECIDE)


def test_role_aliases():
    assert normalize_role("editor") == "catalog_manager"
    assert normalize_role("read_only") == "viewer"


@pytest.mark.asyncio
async def test_viewer_jwt_blocked_from_export():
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

    async def override_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg = await client.post(
                "/v1/auth/register",
                json={
                    "email": "viewer-rbac@acme.example",
                    "password": "securepass1",
                    "full_name": "Viewer User",
                    "org_name": "RBAC Viewer Org",
                },
            )
            assert reg.status_code == 201, reg.text
            org_id = uuid.UUID(str(reg.json()["org_id"]))

            # Downgrade membership to viewer
            async with session_factory() as session:
                m = (
                    await session.execute(
                        select(Membership).where(Membership.org_id == org_id)
                    )
                ).scalar_one()
                m.role = "viewer"
                await session.commit()

            # Re-login so JWT carries viewer role (permission check uses membership.role)
            login = await client.post(
                "/v1/auth/login",
                json={"email": "viewer-rbac@acme.example", "password": "securepass1"},
            )
            assert login.status_code == 200
            viewer_token = login.json()["access_token"]
            assert login.json()["role"] == "viewer"

            res = await client.post(
                "/v1/exports",
                json={"export_type": "CSV"},
                headers={"Authorization": f"Bearer {viewer_token}"},
            )
            assert res.status_code == 403, res.text
            assert "Insufficient permissions" in res.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_async_db, None)
