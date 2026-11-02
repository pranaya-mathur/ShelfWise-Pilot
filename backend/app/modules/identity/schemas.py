import uuid
from datetime import datetime
from typing import Any, Dict
from pydantic import BaseModel, ConfigDict


class OrganizationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    status: str
    plan: str
    quotas: Dict[str, Any]
    created_at: datetime


class WorkspaceInfoResponse(BaseModel):
    org_id: uuid.UUID
    org_name: str
    status: str
    plan: str
    quotas: Dict[str, Any]
