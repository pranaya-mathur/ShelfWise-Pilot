import uuid
from dataclasses import dataclass
from typing import Optional
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import get_async_db
from app.modules.identity.models import Membership, Organization, User
from app.modules.identity.security import decode_access_token

_bearer = HTTPBearer(auto_error=False)


@dataclass
class AuthContext:
    user: User
    org: Organization
    membership: Membership
    role: str


async def _load_membership(
    db: AsyncSession,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
) -> Optional[Membership]:
    stmt = (
        select(Membership)
        .where(
            Membership.user_id == user_id,
            Membership.org_id == org_id,
            Membership.status == "active",
        )
        .options(
            selectinload(Membership.organization),
            selectinload(Membership.user),
        )
    )
    res = await db.execute(stmt)
    return res.scalar_one_or_none()


async def get_auth_context(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    x_org_id: Optional[str] = Header(None, alias="X-Org-Id"),
    db: AsyncSession = Depends(get_async_db),
) -> Optional[AuthContext]:
    """
    Resolves JWT bearer auth when present.
    Returns None if no Authorization header (caller may fall back to soft tenancy).
    """
    if not credentials or not credentials.credentials:
        return None

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(str(payload["sub"]))
        token_org_id = uuid.UUID(str(payload["org_id"]))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    # Optional org switch — only among memberships, never create-on-spoof
    requested_org_id = token_org_id
    if x_org_id:
        try:
            requested_org_id = uuid.UUID(str(x_org_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="X-Org-Id must be a valid UUID",
            ) from exc

    membership = await _load_membership(db, user_id, requested_org_id)
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not a member of the requested organization",
        )

    user = membership.user
    org = membership.organization
    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is not active",
        )
    if org.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization is not active",
        )

    return AuthContext(user=user, org=org, membership=membership, role=membership.role)


async def require_auth(
    auth: Optional[AuthContext] = Depends(get_auth_context),
) -> AuthContext:
    if not auth:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide Bearer JWT from POST /v1/auth/login",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return auth


async def get_default_org(
    auth: Optional[AuthContext] = Depends(get_auth_context),
    x_org_id: Optional[str] = Header(None, alias="X-Org-Id"),
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-Id"),
    db: AsyncSession = Depends(get_async_db),
) -> Organization:
    """
    Active organization for catalog/audit/etc.

    Priority:
    1. JWT membership (preferred; X-Org-Id may switch among memberships only)
    2. Soft tenancy (local + AUTH_SOFT_TENANCY) via X-Org-Id / X-Tenant-Id
    3. 401 when soft tenancy disabled
    """
    if auth:
        return auth.org

    if not settings.allow_soft_tenancy:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Soft tenancy is disabled outside local demo mode.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    target_header = x_org_id or x_tenant_id
    if target_header:
        try:
            target_uuid = uuid.UUID(str(target_header))
            stmt = select(Organization).where(Organization.id == target_uuid)
            result = await db.execute(stmt)
            org = result.scalar_one_or_none()
            if org:
                return org

            # Local soft-tenancy only: create test tenant on demand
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

    # Soft-tenancy fallback for local demos: pick the oldest org when many exist.
    # scalar_one_or_none() 500s once more than one organization is present.
    stmt = select(Organization).order_by(Organization.created_at.asc()).limit(1)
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
    """Convenience dependency returning the active org_id UUID."""
    return org.id
