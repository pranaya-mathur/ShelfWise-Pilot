"""Commercial sources, performance records, import jobs (SW-043–047)."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Dict, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin

JSON_T = JSON().with_variant(JSONB, "postgresql")

CONNECTOR_TYPES = ("csv", "xlsx", "shopify_orders", "ga4", "gsc")


class CommercialSource(Base, TimestampMixin):
    __tablename__ = "commercial_sources"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("stores.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    connector_type: Mapped[str] = mapped_column(String(32), nullable=False, default="csv")
    config: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    capabilities: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)


class CommercialImportJob(Base, TimestampMixin):
    __tablename__ = "commercial_import_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("commercial_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="CREATED")
    rows_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_summary: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class ProductPerformanceRecord(Base, TimestampMixin):
    """Product-level commercial metrics. Zero is distinct from null (unknown)."""

    __tablename__ = "product_performance_records"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "source_id",
            "product_id",
            "metric_date",
            "metric_name",
            name="uq_perf_source_product_date_metric",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("commercial_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_product_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    metric_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    metric_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_zero: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    currency: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    dimensions: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    provenance: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
