"""API schemas for durable jobs (SW-030)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class DurableJobCreate(BaseModel):
    job_type: str = Field(..., min_length=1, max_length=64)
    payload: Dict[str, Any] = Field(default_factory=dict)
    store_id: Optional[uuid.UUID] = None
    progress_total: int = Field(default=0, ge=0)
    max_attempts: int = Field(default=3, ge=1, le=10)


class DurableJobItemResponse(BaseModel):
    id: uuid.UUID
    item_index: int
    item_key: Optional[str] = None
    status: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    result: Dict[str, Any] = Field(default_factory=dict)
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    attempt_count: int = 0
    created_at: datetime

    model_config = {"from_attributes": True}


class DurableJobResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    store_id: Optional[uuid.UUID] = None
    job_type: str
    status: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    result_summary: Dict[str, Any] = Field(default_factory=dict)
    progress_current: int
    progress_total: int
    attempt_count: int
    max_attempts: int
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    checkpoint: Dict[str, Any] = Field(default_factory=dict)
    cancel_requested: bool = False
    created_by: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    heartbeat_at: Optional[datetime] = None
    created_at: datetime
    items: Optional[List[DurableJobItemResponse]] = None

    model_config = {"from_attributes": True}


class DurableJobProgressResponse(BaseModel):
    id: uuid.UUID
    status: str
    progress_current: int
    progress_total: int
    percent: float
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    cancel_requested: bool = False
    heartbeat_at: Optional[datetime] = None
