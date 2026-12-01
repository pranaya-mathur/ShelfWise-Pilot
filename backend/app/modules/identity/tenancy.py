"""
Tenant / store integrity helpers (AUD-003).

Every route or service that accepts a client-supplied ``store_id`` / ``product_id``
must resolve it through these helpers so a caller can never substitute a resource
that belongs to another organization.

Cross-tenant and missing resources are indistinguishable to the caller (404), so the
existence of other tenants' stores/products is not leaked.
"""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, Store

# Swagger UI's default placeholder UUID — historically treated as "not provided".
DUMMY_SWAGGER_UUID = uuid.UUID("3fa85f64-5717-4562-b3fc-2c963f66afa6")


def is_unset_store_id(store_id: Optional[uuid.UUID]) -> bool:
    """True for None or the Swagger placeholder UUID (treated as 'no store filter')."""
    return store_id is None or str(store_id) == str(DUMMY_SWAGGER_UUID)


async def require_store_for_org(
    db: AsyncSession,
    org_id: uuid.UUID,
    store_id: uuid.UUID,
    *,
    platform: Optional[str] = None,
) -> Store:
    """
    Return the Store iff it exists AND belongs to ``org_id``.

    Raises 404 when missing or owned by a different org (no cross-tenant oracle),
    and 400 when ``platform`` is required but the store is a different platform.
    """
    res = await db.execute(
        select(Store).where(Store.id == store_id, Store.org_id == org_id)
    )
    store = res.scalars().first()
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Store '{store_id}' not found for active tenant.",
        )
    if platform is not None and (store.platform or "").lower() != platform.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Store '{store_id}' is not a '{platform}' store.",
        )
    return store


async def require_optional_store_for_org(
    db: AsyncSession,
    org_id: uuid.UUID,
    store_id: Optional[uuid.UUID],
    *,
    platform: Optional[str] = None,
) -> Optional[Store]:
    """Validate ``store_id`` only when provided (None / Swagger placeholder => None)."""
    if is_unset_store_id(store_id):
        return None
    assert store_id is not None
    return await require_store_for_org(db, org_id, store_id, platform=platform)


async def require_product_for_org(
    db: AsyncSession,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
    *,
    store_id: Optional[uuid.UUID] = None,
) -> Product:
    """
    Return the Product iff it exists AND belongs to ``org_id`` (and, when given,
    ``store_id``). Raises 404 otherwise.
    """
    stmt = select(Product).where(Product.id == product_id, Product.org_id == org_id)
    if store_id is not None:
        stmt = stmt.where(Product.store_id == store_id)
    res = await db.execute(stmt)
    product = res.scalars().first()
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product '{product_id}' not found for active tenant.",
        )
    return product
