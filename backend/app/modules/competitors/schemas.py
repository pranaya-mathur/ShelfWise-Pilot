"""Pydantic schemas for competitor intelligence APIs."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class CompetitorSourceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    website_domain: str = Field(..., min_length=1, max_length=255)
    seed_url: Optional[str] = None
    source_config: Dict[str, Any] = Field(default_factory=dict)
    categories: List[str] = Field(default_factory=list)
    monitoring_enabled: bool = True
    monitoring_interval_minutes: Optional[int] = Field(default=1440, ge=15)
    crawl_limits: Dict[str, Any] = Field(default_factory=dict)
    retention_days: int = Field(default=90, ge=1, le=730)

    @field_validator("website_domain")
    @classmethod
    def normalize_domain(cls, v: str) -> str:
        host = (v or "").strip().lower()
        host = host.replace("https://", "").replace("http://", "").split("/")[0]
        if host.startswith("www."):
            host = host[4:]
        if not host or "." not in host:
            raise ValueError("website_domain must be a valid hostname")
        return host


class CompetitorSourceUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    seed_url: Optional[str] = None
    source_config: Optional[Dict[str, Any]] = None
    categories: Optional[List[str]] = None
    monitoring_enabled: Optional[bool] = None
    monitoring_interval_minutes: Optional[int] = Field(default=None, ge=15)
    crawl_limits: Optional[Dict[str, Any]] = None
    retention_days: Optional[int] = Field(default=None, ge=1, le=730)
    status: Optional[str] = None


class CompetitorSourceOut(BaseModel):
    id: UUID
    org_id: UUID
    name: str
    website_domain: str
    seed_url: Optional[str] = None
    source_config: Dict[str, Any] = Field(default_factory=dict)
    categories: List[Any] = Field(default_factory=list)
    monitoring_enabled: bool
    monitoring_interval_minutes: Optional[int] = None
    crawl_limits: Dict[str, Any] = Field(default_factory=dict)
    retention_days: int
    status: str
    last_success_at: Optional[datetime] = None
    last_error_code: Optional[str] = None
    last_error_message: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class CompetitorProductOut(BaseModel):
    id: UUID
    org_id: UUID
    source_id: UUID
    external_key: str
    product_url: Optional[str] = None
    title: Optional[str] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    sku: Optional[str] = None
    gtin: Optional[str] = None
    mpn: Optional[str] = None
    category: Optional[str] = None
    status: str
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class CompetitorObservationOut(BaseModel):
    id: UUID
    competitor_product_id: UUID
    source_id: UUID
    observed_at: datetime
    price: Optional[str] = None
    currency: Optional[str] = None
    availability: Optional[str] = None
    extraction_confidence: Optional[float] = None
    incomplete: bool = False
    failed_extraction: bool = False
    snapshot: Dict[str, Any] = Field(default_factory=dict)

    model_config = {"from_attributes": True}


class ProductMatchOut(BaseModel):
    id: UUID
    merchant_product_id: UUID
    competitor_product_id: UUID
    match_class: str
    score: float
    method: str
    confidence: float
    matched_identifiers: Dict[str, Any] = Field(default_factory=dict)
    supporting_attributes: Dict[str, Any] = Field(default_factory=dict)
    contradictory_attributes: Dict[str, Any] = Field(default_factory=dict)
    algorithm_version: str
    human_decision: Optional[str] = None
    human_note: Optional[str] = None

    model_config = {"from_attributes": True}


class MatchDecisionIn(BaseModel):
    decision: str = Field(..., pattern="^(CONFIRM|REJECT|OVERRIDE)$")
    override_class: Optional[str] = None
    note: Optional[str] = Field(default=None, max_length=2000)


class CsvIngestIn(BaseModel):
    """CSV rows already parsed client-side or via multipart — row dicts."""
    rows: List[Dict[str, Any]] = Field(default_factory=list)


class MatchRunIn(BaseModel):
    merchant_product_ids: Optional[List[UUID]] = None
    competitor_product_ids: Optional[List[UUID]] = None
    source_id: Optional[UUID] = None
    force: bool = False
