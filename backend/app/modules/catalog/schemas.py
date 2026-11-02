import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class CatalogImportCreateRequest(BaseModel):
    filename: str = Field(..., json_schema_extra={"example": "catalog_2026.csv"})
    content_type: str = Field("text/csv", json_schema_extra={"example": "text/csv"})
    file_size_bytes: int = Field(..., gt=0, le=52428800, json_schema_extra={"example": 15000000})
    source: str = Field("file_upload", json_schema_extra={"example": "file_upload"})
    store_id: Optional[uuid.UUID] = None
    field_mapping: Optional[Dict[str, str]] = None


class CatalogImportResponse(BaseModel):
    import_job_id: uuid.UUID
    status: str
    upload_url: str
    expires_in_seconds: int
    poll_url: str
    created_at: datetime


class CatalogImportStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    store_id: Optional[uuid.UUID] = None
    status: str
    total_rows: int
    processed_rows: int
    failed_rows: int
    checksum: Optional[str] = None
    import_version: int
    error_summary: List[Dict[str, Any]]
    created_at: datetime


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    store_id: Optional[uuid.UUID] = None
    sku: str
    category: Optional[str] = None
    current_version_id: Optional[uuid.UUID] = None
    title: Optional[str] = None
    snapshot: Optional[Dict[str, Any]] = None
