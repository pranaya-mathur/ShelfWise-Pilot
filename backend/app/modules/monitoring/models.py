"""Monitoring / post-publish models (SW-027 / SW-028)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, JSON, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin

JSON_T = JSON().with_variant(JSONB, "postgresql")

EVENT_STATUSES = ("OPEN", "ACKNOWLEDGED", "RESOLVED")
SEVERITIES = ("INFO", "WARNING", "CRITICAL")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MonitoringEvent(Base, TimestampMixin):
    """A detected condition. Repeats of the same unresolved condition bump ``occurrence_count``
    (dedupe by ``dedupe_key``) instead of creating a new event/notification."""

    __tablename__ = "monitoring_events"
    __table_args__ = (Index("ix_monitoring_events_org_dedupe", "org_id", "dedupe_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True, index=True)
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="WARNING")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN", index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    acknowledged_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


class Notification(Base, TimestampMixin):
    """In-app notification created once per (deduplicated) monitoring event. No external delivery."""

    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("monitoring_events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False, default="in_app")
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="WARNING")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class PostPublishCheck(Base, TimestampMixin):
    """Result of the post-publish pipeline: re-fetch → new ProductVersion → re-audit, linked to the
    PublishEvent / PublishJob that triggered it. Also the system of record for impact analytics."""

    __tablename__ = "post_publish_checks"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    publish_job_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    publish_event_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True, index=True)
    changeset_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    # VERIFIED | VERSION_UNCHANGED | FAILED
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="VERIFIED", index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="PUBLISH")  # PUBLISH | ROLLBACK
    previous_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    new_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    audit_result_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    rule_set_version: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    score_before: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    score_after: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    issues_before: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    issues_after: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    fields: Mapped[List[str]] = mapped_column(JSON_T, nullable=False, default=list)
    details: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    rollback_changeset_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    rolled_back_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
