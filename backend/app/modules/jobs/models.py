"""Durable asynchronous job orchestration models (SW-030)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, Uuid, JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin


JOB_TYPES = (
    "WEBSITE_DISCOVERY",
    "SITEMAP_INGESTION",
    "COLLECTION_INGESTION",
    "CATALOG_IMPORT",
    "SHOPIFY_SYNC",
    "CATALOG_AUDIT",
    "AI_GENERATION",
    "EXPORT",
    "MONITORING",
    "POST_PUBLISH_REAUDIT",
    "CONTROLLED_PUBLICATION",
    "AUTHORIZED_ROLLBACK",
    # Phase 3 advanced intelligence
    "COMPETITOR_DISCOVERY",
    "COMPETITOR_SYNC",
    "PRODUCT_MATCHING",
    "COMPETITOR_BENCHMARK",
    "IMAGE_RETRIEVAL",
    "VISUAL_ANALYSIS",
    "OCR_PROCESSING",
    "COMMERCIAL_SYNC",
    "OPPORTUNITY_RECOMPUTE",
)

JOB_STATUSES = (
    "CREATED",
    "QUEUED",
    "PROCESSING",
    "COMPLETED",
    "PARTIAL_SUCCESS",
    "FAILED",
    "CANCELLED",
)


class DurableJob(Base, TimestampMixin):
    """Tenant-scoped durable job with lease fencing and progress tracking."""

    __tablename__ = "durable_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("stores.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="CREATED", index=True)
    payload: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    result_summary: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    progress_current: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    checkpoint: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    claim_owner: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    lease_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[List["DurableJobItem"]] = relationship(
        "DurableJobItem",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="DurableJobItem.item_index",
    )

    __table_args__ = (
        UniqueConstraint("org_id", "job_type", "idempotency_key", name="uq_durable_jobs_org_type_idem"),
    )


class DurableJobItem(Base, TimestampMixin):
    """Item-level result within a durable job."""

    __tablename__ = "durable_job_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("durable_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    item_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED")
    payload: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    result: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    job: Mapped["DurableJob"] = relationship("DurableJob", back_populates="items")
