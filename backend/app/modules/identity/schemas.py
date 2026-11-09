import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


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
    user_email: Optional[str] = None
    user_role: Optional[str] = None
    auth_mode: str = "soft"
    sku_quota_used: Optional[int] = None
    sku_quota_limit: Optional[int] = None


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: Optional[str] = Field(default=None, max_length=255)
    org_name: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Creates a new organization for this user (default: derived from email)",
    )


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    org_id: uuid.UUID
    org_name: str
    user_id: uuid.UUID
    email: str
    role: str


class MembershipInfo(BaseModel):
    org_id: uuid.UUID
    org_name: str
    role: str
    status: str


class MeResponse(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: Optional[str] = None
    active_org_id: uuid.UUID
    active_org_name: str
    role: str
    memberships: List[MembershipInfo]
