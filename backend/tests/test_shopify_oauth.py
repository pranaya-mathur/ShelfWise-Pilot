"""Phase 3: Shopify OAuth HMAC + signed state verification."""

import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.config import Settings
from app.core.database import Base, get_async_db
from app.modules.delivery.shopify.oauth import (
    build_oauth_state,
    compute_callback_hmac_for_tests,
    validate_shop_domain,
    verify_oauth_state,
    verify_shopify_callback_hmac,
)


def test_validate_shop_domain():
    assert validate_shop_domain("My-Store.myshopify.com") == "my-store.myshopify.com"
    assert validate_shop_domain("https://demo.myshopify.com/admin") == "demo.myshopify.com"
    with pytest.raises(ValueError):
        validate_shop_domain("evil.example.com")


def test_oauth_state_roundtrip():
    org_id = uuid.uuid4()
    shop = "acme-pilot.myshopify.com"
    state = build_oauth_state(org_id=org_id, shop_domain=shop)
    got_org, got_shop = verify_oauth_state(state)
    assert got_org == org_id
    assert got_shop == shop


def test_oauth_state_rejects_tamper():
    org_id = uuid.uuid4()
    state = build_oauth_state(org_id=org_id, shop_domain="acme.myshopify.com")
    # Flip one character in the encoded blob
    tampered = ("A" if state[0] != "A" else "B") + state[1:]
    with pytest.raises(ValueError):
        verify_oauth_state(tampered)


def test_callback_hmac_verification():
    secret = "shpss_test_secret"
    params = {
        "code": "abc123",
        "shop": "acme.myshopify.com",
        "state": "opaque",
        "timestamp": "1710000000",
    }
    params["hmac"] = compute_callback_hmac_for_tests(params, client_secret=secret)
    assert verify_shopify_callback_hmac(params, client_secret=secret) is True

    bad = dict(params)
    bad["hmac"] = "0" * 64
    assert verify_shopify_callback_hmac(bad, client_secret=secret) is False


@pytest.mark.asyncio
async def test_connect_with_oauth_includes_state(monkeypatch):
    from app.modules.delivery.shopify import router as shopify_router

    monkeypatch.setattr(
        shopify_router,
        "settings",
        Settings(
            ENVIRONMENT="local",
            SHOPIFY_ALLOW_MOCK=False,
            SHOPIFY_CLIENT_ID="client_id_test",
            SHOPIFY_CLIENT_SECRET="client_secret_test",
            SHOPIFY_OAUTH_REDIRECT_URI="http://127.0.0.1:8000/v1/stores/shopify/callback",
            AUTH_SOFT_TENANCY=True,
        ),
    )
    # oauth helpers also read settings for secret / client id
    from app.modules.delivery.shopify import oauth as oauth_mod

    monkeypatch.setattr(oauth_mod, "settings", shopify_router.settings)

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
            res = await client.post(
                "/v1/stores/shopify/connect",
                json={"shop_domain": "pilot-oauth.myshopify.com"},
            )
            assert res.status_code == 200, res.text
            data = res.json()
            assert data["mock_mode"] is False
            assert data["is_connected"] is False
            assert "state=" in data["authorization_url"]
            assert "client_id=client_id_test" in data["authorization_url"]
            assert "redirect_uri=" in data["authorization_url"]
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_callback_rejects_bad_hmac(monkeypatch):
    from app.modules.delivery.shopify import router as shopify_router
    from app.modules.delivery.shopify import oauth as oauth_mod

    cfg = Settings(
        ENVIRONMENT="local",
        SHOPIFY_CLIENT_ID="client_id_test",
        SHOPIFY_CLIENT_SECRET="client_secret_test",
        SHOPIFY_ALLOW_MOCK=False,
        AUTH_SOFT_TENANCY=True,
    )
    monkeypatch.setattr(shopify_router, "settings", cfg)
    monkeypatch.setattr(oauth_mod, "settings", cfg)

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
            org_id = uuid.uuid4()
            state = build_oauth_state(org_id=org_id, shop_domain="acme.myshopify.com")
            res = await client.get(
                "/v1/stores/shopify/callback",
                params={
                    "code": "abc",
                    "shop": "acme.myshopify.com",
                    "state": state,
                    "hmac": "deadbeef",
                    "timestamp": "1710000000",
                },
            )
            assert res.status_code == 401
            assert "HMAC" in res.text
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()
