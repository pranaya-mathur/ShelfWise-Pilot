"""Shared helpers for the Phase 1.1 audit-remediation regression tests."""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_async_db
from app.main import app
from app.modules.catalog.models import Product, ProductVersion, Store
from app.modules.identity.models import Organization


@asynccontextmanager
async def db_context():
    """In-memory SQLite + FastAPI dependency override. Yields (session_factory, client)."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield session_factory, client
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


async def make_org(session_factory, name: str = "Org") -> uuid.UUID:
    org_id = uuid.uuid4()
    async with session_factory() as db:
        db.add(Organization(id=org_id, name=name, status="active", plan="enterprise"))
        await db.commit()
    return org_id


async def make_store(
    session_factory, org_id: uuid.UUID, platform: str = "shopify", shop: Optional[str] = None
) -> uuid.UUID:
    store_id = uuid.uuid4()
    async with session_factory() as db:
        db.add(
            Store(
                id=store_id,
                org_id=org_id,
                platform=platform,
                external_store_id=shop or f"{store_id.hex[:8]}.myshopify.com",
                encrypted_credentials_ref="mock_token",
            )
        )
        await db.commit()
    return store_id


async def make_product(
    session_factory,
    org_id: uuid.UUID,
    store_id: Optional[uuid.UUID],
    sku: str = "SKU-1",
    snapshot: Optional[Dict[str, Any]] = None,
    external_product_id: Optional[str] = None,
) -> Dict[str, uuid.UUID]:
    snapshot = snapshot or {
        "sku": sku,
        "title": "Acme Widget",
        "description": "A widget.",
        "brand": "Acme",
    }
    async with session_factory() as db:
        prod = Product(
            id=uuid.uuid4(),
            org_id=org_id,
            store_id=store_id,
            sku=sku,
            category="Electronics",
            external_product_id=external_product_id,
        )
        db.add(prod)
        await db.flush()
        ver = ProductVersion(
            id=uuid.uuid4(),
            product_id=prod.id,
            version_seq=1,
            source_snapshot=snapshot,
            checksum="x" * 64,
            created_at=datetime.now(timezone.utc),
        )
        db.add(ver)
        await db.flush()
        prod.current_version_id = ver.id
        await db.commit()
        return {"product_id": prod.id, "version_id": ver.id}


def org_headers(org_id: uuid.UUID) -> Dict[str, str]:
    """Soft-tenancy (local, no JWT) org selection."""
    return {"X-Tenant-Id": str(org_id)}
