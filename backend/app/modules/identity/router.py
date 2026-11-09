from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_db
from app.modules.identity.dependencies import AuthContext, get_auth_context, get_default_org
from app.modules.identity.models import Organization
from app.modules.identity.quotas import get_monthly_sku_quota
from app.modules.identity.schemas import WorkspaceInfoResponse

router = APIRouter(prefix="/workspace", tags=["Workspace"])


@router.get("", response_model=WorkspaceInfoResponse)
async def get_workspace_info(
    org: Organization = Depends(get_default_org),
    auth: Optional[AuthContext] = Depends(get_auth_context),
    db: AsyncSession = Depends(get_async_db),
):
    """
    Returns active tenant workspace configuration, quotas, and SKU usage.
    Uses JWT when present; soft tenancy only in local demo mode.
    """
    used, limit = await get_monthly_sku_quota(db, org.id)
    return WorkspaceInfoResponse(
        org_id=org.id,
        org_name=org.name,
        status=org.status,
        plan=org.plan,
        quotas=org.quotas,
        user_email=auth.user.email if auth else None,
        user_role=auth.role if auth else None,
        auth_mode="jwt" if auth else ("soft" if settings.allow_soft_tenancy else "required"),
        sku_quota_used=used,
        sku_quota_limit=limit,
    )
