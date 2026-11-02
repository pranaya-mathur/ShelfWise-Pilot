from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.dependencies import get_default_org
from app.modules.identity.models import Organization
from app.modules.identity.schemas import WorkspaceInfoResponse

router = APIRouter(prefix="/workspace", tags=["Workspace"])


@router.get("", response_model=WorkspaceInfoResponse)
async def get_workspace_info(
    org: Organization = Depends(get_default_org),
):
    """
    Returns active tenant workspace configuration and quotas with zero authentication required.
    """
    return WorkspaceInfoResponse(
        org_id=org.id,
        org_name=org.name,
        status=org.status,
        plan=org.plan,
        quotas=org.quotas,
    )
