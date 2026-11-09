"""Tenant quota helpers (SKU + shared org quota reads)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Tuple

from fastapi import HTTPException, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.catalog.models import Product
from app.modules.identity.models import Organization


def _month_start_utc(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return datetime(current.year, current.month, 1, tzinfo=timezone.utc)


async def get_org_or_none(db: AsyncSession, org_id: uuid.UUID) -> Organization | None:
    res = await db.execute(select(Organization).where(Organization.id == org_id))
    return res.scalars().first()


async def count_products_created_this_month(
    db: AsyncSession,
    org_id: uuid.UUID,
) -> int:
    first_of_month = _month_start_utc()
    stmt = select(func.count(Product.id)).where(
        and_(
            Product.org_id == org_id,
            Product.created_at >= first_of_month,
        )
    )
    res = await db.execute(stmt)
    return int(res.scalar() or 0)


async def get_monthly_sku_quota(db: AsyncSession, org_id: uuid.UUID) -> Tuple[int, int]:
    """
    Returns (used_this_month, monthly_quota).
    monthly_sku_quota caps *new* products created in the current UTC calendar month.
    Updates to existing SKUs do not consume quota.

    Safe for background workers: never raises HTTPException.
    """
    org = await get_org_or_none(db, org_id)
    quotas = (org.quotas if org else None) or {}
    monthly_quota = int(
        quotas.get("monthly_sku_quota", settings.DEFAULT_TENANT_MONTHLY_SKU_QUOTA)
    )
    used = await count_products_created_this_month(db, org_id)
    return used, monthly_quota


async def assert_can_create_skus(
    db: AsyncSession,
    org_id: uuid.UUID,
    new_sku_count: int,
) -> Tuple[int, int]:
    """
    Raises HTTP 429 if creating `new_sku_count` additional products would exceed quota.
    Returns (used, quota) when allowed.
    """
    org = await get_org_or_none(db, org_id)
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant organization not found",
        )

    if new_sku_count <= 0:
        used, quota = await get_monthly_sku_quota(db, org_id)
        return used, quota

    used, quota = await get_monthly_sku_quota(db, org_id)
    if used + new_sku_count > quota:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Monthly SKU quota exceeded: {used}/{quota} products created this month. "
                f"Requested {new_sku_count} new SKU(s)."
            ),
        )
    return used, quota


async def remaining_sku_slots(db: AsyncSession, org_id: uuid.UUID) -> int:
    """Background-safe remaining new-SKU capacity for this calendar month."""
    used, quota = await get_monthly_sku_quota(db, org_id)
    return max(0, quota - used)
