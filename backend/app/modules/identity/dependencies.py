import uuid
from typing import Optional
from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.models import Organization


async def get_default_org(
    x_org_id: Optional[str] = Header(None, alias="X-Org-Id"),
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-Id"),
    db: AsyncSession = Depends(get_async_db),
) -> Organization:
    """
    Returns the active organization without any authentication or RBAC barriers.
    If X-Org-Id or X-Tenant-Id is supplied, uses it (creating on-demand if new for test fixtures);
    otherwise falls back to the default organization.
    """
    target_header = x_org_id or x_tenant_id
    if target_header:
        try:
            target_uuid = uuid.UUID(str(target_header))
            stmt = select(Organization).where(Organization.id == target_uuid)
            result = await db.execute(stmt)
            org = result.scalar_one_or_none()
            if org:
                return org

            # Create test tenant organization on demand
            new_org = Organization(
                id=target_uuid,
                name=f"Tenant {target_uuid.hex[:8]}",
                status="active",
                plan="enterprise",
            )
            db.add(new_org)
            await db.commit()
            await db.refresh(new_org)
            return new_org
        except ValueError:
            pass

    # Fallback to the first available organization or seed default
    stmt = select(Organization).order_by(Organization.created_at.asc())
    result = await db.execute(stmt)
    org = result.scalar_one_or_none()

    if not org:
        org = Organization(
            id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
            name="Acme Commerce Demo",
            status="active",
            plan="enterprise",
        )
        db.add(org)
        await db.commit()
        await db.refresh(org)

    return org


async def get_current_org_id(
    org: Organization = Depends(get_default_org),
) -> uuid.UUID:
    """
    Convenience dependency returning the active org_id UUID for catalog & audit queries.
    """
    return org.id
