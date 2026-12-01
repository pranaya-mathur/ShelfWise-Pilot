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


# ==============================================================================
# AUD-004: RBAC on audit / generation / catalog write routes
# ==============================================================================

async def _role_token(client, session_factory, email: str, role: str):
    reg = await client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "securepass1",
            "full_name": "RBAC User",
            "org_name": f"RBAC Org {email}",
        },
    )
    assert reg.status_code == 201, reg.text
    org_id = uuid.UUID(str(reg.json()["org_id"]))
    async with session_factory() as session:
        m = (
            await session.execute(select(Membership).where(Membership.org_id == org_id))
        ).scalar_one()
        m.role = role
        await session.commit()
    login = await client.post("/v1/auth/login", json={"email": email, "password": "securepass1"})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _rbac_ctx():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db
    return engine, session_factory


@pytest.mark.asyncio
async def test_viewer_blocked_from_audit_generation_and_catalog_writes():
    engine, sf = await _rbac_ctx()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            viewer = await _role_token(client, sf, "viewer-aud004@acme.example", "viewer")
            some_id = uuid.uuid4()

            blocked = [
                ("POST", "/v1/audits", {"json": {}}),
                ("POST", "/v1/suggestions/generate", {"json": {"max_items": 1}}),
                (
                    "POST",
                    "/v1/catalogs/imports",
                    {"json": {"filename": "c.csv", "content_type": "text/csv", "file_size_bytes": 10}},
                ),
                ("POST", "/v1/catalogs/url-imports", {"json": {"urls": ["https://merchant.example/p"]}}),
                ("POST", f"/v1/catalogs/url-imports/{some_id}/process", {}),
                (
                    "POST",
                    "/v1/catalogs/imports/upload-direct",
                    {"files": {"file": ("c.csv", b"sku,title\nA,B\n", "text/csv")}},
                ),
            ]
            for method, path, kwargs in blocked:
                res = await client.request(method, path, headers=viewer, **kwargs)
                assert res.status_code == 403, (path, res.status_code, res.text)
                assert "Insufficient permissions" in res.json()["detail"]

            # Read access (CATALOG_READ) remains available to viewers
            for path in (
                "/v1/audits",
                "/v1/audits/latest",
                "/v1/audits/rules",
                "/v1/suggestions",
                "/v1/usage",
                "/v1/catalogs/imports",
                "/v1/products",
            ):
                res = await client.get(path, headers=viewer)
                assert res.status_code == 200, (path, res.status_code, res.text)
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_reviewer_can_run_audit_and_generation_but_not_write_catalog():
    engine, sf = await _rbac_ctx()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            reviewer = await _role_token(client, sf, "reviewer-aud004@acme.example", "reviewer")

            assert (await client.post("/v1/audits", json={}, headers=reviewer)).status_code == 201
            gen = await client.post("/v1/suggestions/generate", json={"max_items": 1}, headers=reviewer)
            assert gen.status_code == 200, gen.text

            res = await client.post(
                "/v1/catalogs/url-imports",
                json={"urls": ["https://merchant.example/p"]},
                headers=reviewer,
            )
            assert res.status_code == 403

            manager = await _role_token(client, sf, "mgr-aud004@acme.example", "catalog_manager")
            res = await client.post(
                "/v1/catalogs/imports",
                json={"filename": "c.csv", "content_type": "text/csv", "file_size_bytes": 10},
                headers=manager,
            )
            assert res.status_code == 202, res.text
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()
