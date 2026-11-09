"""Phase 2: Simple JWT auth — register, login, membership isolation."""

import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.config import Settings
from app.core.database import Base, get_async_db


@pytest.mark.asyncio
async def test_register_login_and_me():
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
                    "email": "pilot@acme.example",
                    "password": "securepass1",
                    "full_name": "Pilot User",
                    "org_name": "Acme Pilot Org",
                },
            )
            assert reg.status_code == 201, reg.text
            data = reg.json()
            assert data["token_type"] == "bearer"
            assert data["email"] == "pilot@acme.example"
            assert data["role"] == "admin"
            token = data["access_token"]

            me = await client.get(
                "/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert me.status_code == 200
            me_data = me.json()
            assert me_data["email"] == "pilot@acme.example"
            assert me_data["active_org_name"] == "Acme Pilot Org"
            assert len(me_data["memberships"]) == 1

            login = await client.post(
                "/v1/auth/login",
                json={"email": "pilot@acme.example", "password": "securepass1"},
            )
            assert login.status_code == 200
            assert login.json()["access_token"]

            workspace = await client.get(
                "/v1/workspace",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert workspace.status_code == 200
            ws = workspace.json()
            assert ws["org_name"] == "Acme Pilot Org"
            assert ws["auth_mode"] == "jwt"
            assert ws["user_email"] == "pilot@acme.example"
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_login_rejects_bad_password():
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
            await client.post(
                "/v1/auth/register",
                json={"email": "a@example.com", "password": "securepass1", "org_name": "A"},
            )
            bad = await client.post(
                "/v1/auth/login",
                json={"email": "a@example.com", "password": "wrong-password"},
            )
            assert bad.status_code == 401
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_jwt_blocks_foreign_org_header():
    """Authenticated user cannot spoof into another org via X-Org-Id."""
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
                    "email": "owner@example.com",
                    "password": "securepass1",
                    "org_name": "Owner Org",
                },
            )
            token = reg.json()["access_token"]
            foreign_org = str(uuid.uuid4())

            res = await client.get(
                "/v1/workspace",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Org-Id": foreign_org,
                },
            )
            assert res.status_code == 403
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_staging_requires_auth_without_token(monkeypatch):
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

    from app.modules.identity import dependencies as deps

    monkeypatch.setattr(
        deps,
        "settings",
        Settings(ENVIRONMENT="staging", AUTH_SOFT_TENANCY=True),
    )

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            res = await client.get("/v1/workspace")
            assert res.status_code == 401
            health = await client.get("/v1/health")
            assert health.status_code == 200
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()
