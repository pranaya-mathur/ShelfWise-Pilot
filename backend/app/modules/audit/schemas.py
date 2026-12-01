import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict


class AuditRunCreate(BaseModel):
    store_id: Optional[uuid.UUID] = None
    product_ids: Optional[List[uuid.UUID]] = None
    rule_set_version: str = "v1.0.0"

    model_config = {
        "json_schema_extra": {
            "example": {
                "rule_set_version": "v1.0.0"
            }
        }
    }


class AuditRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    rule_set_version: str
    status: str
    summary_scores: Dict[str, Any]
    created_at: datetime


class IssueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    audit_result_id: uuid.UUID
    rule_id: str
    field_path: str
    severity: str
    evidence: str
    message: str
    created_at: datetime


class AuditResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    audit_run_id: uuid.UUID
    product_version_id: uuid.UUID
    score: int
    dimension_scores: Dict[str, Any]
    created_at: datetime
    pack: Optional[str] = None
    coverage: Optional[Dict[str, Any]] = None
    issues: Optional[List[IssueResponse]] = None


class RuleDefinitionResponse(BaseModel):
    rule_id: str
    dimension: str
    severity: str
    version: str
    description: str
    weight: float
    category_applicability: Optional[List[str]] = None
    area: Optional[str] = None
    pack: Optional[str] = None

