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
from app.modules.delivery.models import PublishEvent
from app.modules.delivery.shopify.models import PublishJob
from app.modules.delivery.shopify.crypto import encrypt_token, decrypt_token
from app.modules.delivery.shopify.client import ShopifyClient, _parse_graphql_response
from app.core.config import Settings, settings as app_settings


@pytest.fixture(autouse=True)
def _enable_shopify_mock(monkeypatch):
    """Local contract tests require mock Shopify regardless of developer .env."""
    monkeypatch.setattr(app_settings, "SHOPIFY_ALLOW_MOCK", True)
    monkeypatch.setattr(app_settings, "ENVIRONMENT", "local")
    # OAuth credentials in .env would otherwise take the pending_oauth path
    monkeypatch.setattr(app_settings, "SHOPIFY_CLIENT_ID", None)
    monkeypatch.setattr(app_settings, "SHOPIFY_CLIENT_SECRET", None)


def test_token_encryption_and_decryption():
    """Verify that Shopify access tokens are symmetrically encrypted at rest."""
    raw_token = "shpat_abc123xyz789_secret_token"
    encrypted = encrypt_token(raw_token)

    assert encrypted != raw_token
    assert len(encrypted) > len(raw_token)
    assert "shpat_" not in encrypted  # No plaintext leakage

    decrypted = decrypt_token(encrypted)
    assert decrypted == raw_token


def test_parse_graphql_response_fails_on_errors():
    class _Resp:
        status_code = 200
        text = '{"errors":[{"message":"Throttled"}]}'

        def json(self):
            return {"errors": [{"message": "Throttled"}]}

    with pytest.raises(RuntimeError, match="Throttled"):
        _parse_graphql_response(_Resp())


def test_parse_graphql_response_fails_on_http_error():
    class _Resp:
        status_code = 401
        text = "Unauthorized"

        def json(self):
            return {}

    with pytest.raises(RuntimeError, match="HTTP 401"):
        _parse_graphql_response(_Resp())


def test_decrypt_rejects_garbage_outside_local(monkeypatch):
    monkeypatch.setattr(
        "app.modules.delivery.shopify.crypto.settings",
        Settings(ENVIRONMENT="staging", SECRET_KEY="staging-secret-key-not-placeholder"),
    )
    # Re-import path uses module-level cipher from import time; exercise local plaintext path instead
    # by calling decrypt with invalid Fernet blob under staging monkeypatch of settings only.
    from app.modules.delivery.shopify import crypto as crypto_mod

    monkeypatch.setattr(crypto_mod, "settings", Settings(ENVIRONMENT="staging", SECRET_KEY="staging-secret-key-not-placeholder"))
    with pytest.raises(RuntimeError, match="Failed to decrypt"):
        crypto_mod.decrypt_token("not-a-valid-fernet-token")


@pytest.mark.asyncio
async def test_shopify_store_connect_and_status():
    """Verify store connection setup and status inspection."""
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
            # 1. Connect Store
            shop = "pilot-test-store.myshopify.com"
            connect_res = await client.post(
                "/v1/stores/shopify/connect",
                json={"shop_domain": shop},
            )
            assert connect_res.status_code == 200
            data = connect_res.json()
            assert data["shop_domain"] == shop
            assert data["is_connected"] is True
            assert "pilot-test-store" in data["authorization_url"]

            # 2. Check Store Status
            status_res = await client.get("/v1/stores/shopify/status")
            assert status_res.status_code == 200
            s_data = status_res.json()
            assert s_data["is_connected"] is True
            assert s_data["platform"] == "shopify"
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()


@pytest.mark.asyncio
async def test_shopify_catalog_sync_creates_snapshots():
    """Verify GraphQL catalog sync creates immutable snapshots and skips duplicates."""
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
            # Connect store
            await client.post(
                "/v1/stores/shopify/connect",
                json={"shop_domain": "pilot-test-store.myshopify.com"},
            )

            # 1. First Sync
            sync_res1 = await client.post(
                "/v1/stores/shopify/sync",
                json={"max_products": 10},
            )
            assert sync_res1.status_code == 200
            data1 = sync_res1.json()
            assert data1["status"] == "COMPLETED"
            assert data1["products_synced"] >= 3
            assert data1["new_versions_created"] >= 3
            assert data1["unchanged_count"] == 0

            # 2. Second Sync (unchanged products must skip writing)
            sync_res2 = await client.post(
                "/v1/stores/shopify/sync",
                json={"max_products": 10},
            )
            assert sync_res2.status_code == 200
            data2 = sync_res2.json()
            assert data2["products_synced"] >= 3
            assert data2["new_versions_created"] == 0
            assert data2["unchanged_count"] >= 3
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()


@pytest.mark.asyncio
async def test_preflight_check_detects_live_drift_conflict():
    """Verify that if live Shopify product was edited since review, publish aborts with conflict."""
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
            # Connect & Sync
            await client.post("/v1/stores/shopify/connect", json={"shop_domain": "pilot-test-store.myshopify.com"})
            await client.post("/v1/stores/shopify/sync", json={"max_products": 5})

            # Fetch a synced product
            prod_res = await client.get("/v1/products")
            prods = prod_res.json()
            assert len(prods) >= 1
            target_prod = prods[0]

            # Create an approved changeset with expected original hash
            async with async_session() as session:
                # Deliberately use an outdated/mismatched source hash to simulate live product drift
                cs = ApprovedChangeset(
                    id=uuid.uuid4(),
                    org_id=uuid.UUID(target_prod["org_id"]),
                    product_id=uuid.UUID(target_prod["id"]),
                    source_version_id=uuid.UUID(target_prod["current_version_id"]),
                    source_version_hash="outdated_hash_before_merchant_edited_shopify_live_1234567890",
                    suggestion_id=uuid.uuid4(),
                    review_decision_id=uuid.uuid4(),
                    applied_patch={"title": "Proposed Optimized Title"},
                    status="PENDING_EXPORT",
                )
                session.add(cs)
                await session.commit()
                changeset_id = cs.id

            # Trigger controlled publish: Must fail preflight check!
            pub_res = await client.post(
                "/v1/publish-jobs",
                json={"changeset_id": str(changeset_id)},
            )
            assert pub_res.status_code == 201
            pub_data = pub_res.json()
            assert pub_data["status"] == "FAILED"
            assert pub_data["preflight_passed"] is False
            assert "CONCURRENCY_CONFLICT" in pub_data["error_message"]

            # Changeset must transition to STALE_CONFLICT
            cs_list = await client.get("/v1/changesets?status=STALE_CONFLICT")
            assert len(cs_list.json()) >= 1
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()


@pytest.mark.asyncio
async def test_controlled_publish_and_post_write_verification():
    """Verify successful preflight check, controlled mutation, and post-write verification."""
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
            # Connect & Sync
            await client.post("/v1/stores/shopify/connect", json={"shop_domain": "pilot-test-store.myshopify.com"})
            await client.post("/v1/stores/shopify/sync", json={"max_products": 5})

            # Fetch synced product and its exact active checksum
            async with async_session() as session:
                p_res = await session.execute(select(Product))
                product = p_res.scalars().first()
                assert product is not None

                v_res = await session.execute(
                    select(ProductVersion).where(ProductVersion.id == product.current_version_id)
                )
                version = v_res.scalars().first()
                assert version is not None

                # Create Approved Changeset matching exact source_version_hash
                cs = ApprovedChangeset(
                    id=uuid.uuid4(),
                    org_id=product.org_id,
                    product_id=product.id,
                    source_version_id=version.id,
                    source_version_hash=version.checksum,
                    suggestion_id=uuid.uuid4(),
                    review_decision_id=uuid.uuid4(),
                    applied_patch={"title": "SoundMaster AcousticNoise Pro Wireless Headphones"},
                    status="PENDING_EXPORT",
                )
                session.add(cs)
                await session.commit()
                changeset_id = cs.id

            # Trigger controlled publish: Must succeed!
            pub_res = await client.post(
                "/v1/publish-jobs",
                json={"changeset_id": str(changeset_id)},
                headers={"Idempotency-Key": str(uuid.uuid4())},
            )
            assert pub_res.status_code == 201
            pub_data = pub_res.json()
            assert pub_data["status"] == "SUCCEEDED"
            assert pub_data["preflight_passed"] is True
            assert pub_data["verified_live"] is True
            job_id = pub_data["id"]

            # Query single publish job endpoint
            single_res = await client.get(f"/v1/publish-jobs/{job_id}")
            assert single_res.status_code == 200
            assert single_res.json()["status"] == "SUCCEEDED"

            # Query publish jobs list
            list_res = await client.get("/v1/publish-jobs")
            assert list_res.status_code == 200
            assert len(list_res.json()) >= 1
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()

