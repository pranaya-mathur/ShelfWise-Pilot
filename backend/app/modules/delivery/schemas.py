import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class ExportJobCreate(BaseModel):
    """
    Payload for initiating a catalog export or diagnostic evidence report.
    """
    export_type: Literal["CSV", "PDF", "BUNDLE"] = Field(
        default="CSV",
        description="Type of export: 'CSV' for corrected feed, 'PDF' for diagnostic audit report",
    )
    audit_run_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Target audit run ID for PDF evidence (defaults to latest audit run if omitted)",
    )
    include_traceability_columns: bool = Field(
        default=True,
        description="Whether to include _shelfwise_source_hash and _shelfwise_audit_score in CSV export",
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "export_type": "CSV",
                "include_traceability_columns": True,
            }
        }
    }


class ExportJobResponse(BaseModel):
    """
    Standard export job response containing progress, artifact metadata, and download links.
    """
    id: uuid.UUID
    org_id: uuid.UUID
    export_type: str
    status: str
    object_key: Optional[str] = None
    checksum: Optional[str] = None
    record_count: int
    file_size_bytes: int
    download_url: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ExportSummaryResponse(BaseModel):
    """
    High-level export history summary per tenant organization.
    """
    total_exports: int
    csv_exports: int
    pdf_exports: int
    latest_export_at: Optional[datetime] = None

