"""Integration inventory API (SW-051)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_db
from app.modules.catalog.models import Store
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.integrations.inventory import build_inventory

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get("/inventory")
async def integration_inventory(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    stores = list(
        (
            await db.execute(
                select(Store).where(Store.org_id == org_id, Store.platform == "shopify")
            )
        ).scalars().all()
    )
    connected = any(bool(s.encrypted_credentials_ref) for s in stores)
    connectivity = {"ok": None, "live_verified": False}
    # Lightweight non-mutating check: presence of decryptable token shape only
    if connected:
        connectivity = {"ok": True, "live_verified": False, "note": "Store record present; live GraphQL not probed here"}
    rows = build_inventory(
        shopify_store_connected=connected,
        shopify_scopes=settings.SHOPIFY_SCOPES,
        shopify_connectivity=connectivity,
    )
    return {
        "items": rows,
        "environment": settings.ENVIRONMENT,
        "shopify_stores": len(stores),
        "note": "Sanitized inventory — no secrets. Live verification is tracked per integration status field.",
    }
