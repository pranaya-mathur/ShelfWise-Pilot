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
    source: str = "file_upload"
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


# ==============================================================================
# Solution Extension v1.1: URL Import Contracts (Section 05)
# ==============================================================================

class URLImportCreateRequest(BaseModel):
    """
    Request contract for POST /v1/catalogs/url-imports (Blueprint v1.1 Section 05).
    Accepts 1 to 20 product page URLs for single or bulk batch processing.
    """
    urls: List[str] = Field(
        ...,
        min_length=1,
        max_length=20,
        description="List of 1 to 20 valid product page HTTP/HTTPS URLs",
        json_schema_extra={"example": ["https://merchant.example/products/wireless-earbuds"]},
    )
    run_audit_after_import: bool = Field(
        default=True,
        description="Whether to automatically run the 5-dimension deterministic audit upon extraction",
    )
    source_label: Optional[str] = Field(
        default="direct-url-audit",
        max_length=100,
        description="Descriptive tag for batch provenance",
    )
    store_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Optional Store UUID to attach imported products to",
    )


class URLImportJobResponse(BaseModel):
    """
    Immediate HTTP 202 Accepted response acknowledging queued URL import job.
    """
    url_import_id: uuid.UUID
    status: str
    total_urls: int
    status_url: str
    created_at: datetime


class URLImportItemStatusResponse(BaseModel):
    """
    Granular per-URL extraction and audit status for partial batch resilience.
    """
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_url: str
    item_status: str  # QUEUED, FETCHING, PARSING, NORMALIZED, AUDITED, FAILED
    product_id: Optional[uuid.UUID] = None
    product_version_id: Optional[uuid.UUID] = None
    audit_id: Optional[uuid.UUID] = None
    extracted_title: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: Optional[datetime] = None


class URLImportJobStatusResponse(BaseModel):
    """
    Complete batch inspection response for GET /v1/catalogs/url-imports/{id}.
    """
    model_config = ConfigDict(from_attributes=True)

    import_id: uuid.UUID
    status: str  # QUEUED, PROCESSING, COMPLETED, PARTIAL_SUCCESS, FAILED
    source: str  # PRODUCT_URL or BULK_URL
    source_label: Optional[str] = None
    total_count: int
    succeeded_count: int
    failed_count: int
    items: List[URLImportItemStatusResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: Optional[datetime] = None
