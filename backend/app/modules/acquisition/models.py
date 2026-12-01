"""Commercial acquisition models: discovery sessions, discovered URLs, data sources, sync runs (SW-016/017/020)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin

JSON_T = JSON().with_variant(JSONB, "postgresql")

URL_CLASSIFICATIONS = ("product", "category", "non_product", "duplicate", "excluded", "uncertain")
SOURCE_KINDS = ("website", "sitemap", "collection")
DISCOVERY_STATUSES = (
    "QUEUED",
    "DISCOVERING",
    "PREVIEW_READY",
    "CONFIRMED",
    "FAILED",
    "CANCELLED",
)
DATA_SOURCE_TYPES = ("shopify", "website", "sitemap", "collection")
SYNC_MODES = ("full", "incremental", "scheduled", "webhook")
SYNC_RUN_STATUSES = ("QUEUED", "RUNNING", "COMPLETED", "PARTIAL", "FAILED", "SKIPPED")


class DiscoverySession(Base, TimestampMixin):
    """One website/sitemap/collection discovery pass (preview-before-import)."""

    __tablename__ = "discovery_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("stores.id", ondelete="SET NULL"), nullable=True, index=True
    )
    data_source_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True, index=True)
    durable_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="website")
    seed_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    seed_host: Mapped[str] = mapped_column(String(255), nullable=False)
    allowed_hosts: Mapped[List[str]] = mapped_column(JSON_T, nullable=False, default=list)
    options: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED", index=True)
    stats: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    import_ids: Mapped[List[str]] = mapped_column(JSON_T, nullable=False, default=list)

    urls: Mapped[List["DiscoveredUrl"]] = relationship(
        "DiscoveredUrl", back_populates="session", cascade="all, delete-orphan"
    )


class DiscoveredUrl(Base, TimestampMixin):
    __tablename__ = "discovered_urls"
    __table_args__ = (
        UniqueConstraint("discovery_id", "url", name="uq_discovered_urls_session_url"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    discovery_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("discovery_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True, index=True)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    normalized_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False, default="uncertain", index=True)
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="sitemap")
    lastmod: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    fingerprint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    selected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    import_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    missing_since: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    session: Mapped["DiscoverySession"] = relationship("DiscoverySession", back_populates="urls")


class DataSource(Base, TimestampMixin):
    """Configured acquisition source with sync mode and optional schedule (SW-020)."""

    __tablename__ = "data_sources"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("stores.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    seed_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    config: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    sync_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="incremental")
    schedule_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_full_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)


class SyncRun(Base, TimestampMixin):
    """One execution of a data-source sync. ``deletions_applied`` is always 0 (never auto-delete)."""

    __tablename__ = "sync_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    durable_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="incremental")
    trigger: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED", index=True)
    pages_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_unchanged: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_skipped_fingerprint: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_flagged: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deletions_applied: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    pagination_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    cursor_start: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    cursor_end: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    details: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
