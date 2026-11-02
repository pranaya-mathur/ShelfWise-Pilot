import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from sqlalchemy import String, Integer, BigInteger, ForeignKey, JSON, Uuid, DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base, TimestampMixin


class ExportJob(Base, TimestampMixin):
    """
    Catalog export and diagnostic evidence bundle job entity per Blueprint Section 08.
    Tracks file generation, storage object key, cryptographic SHA-256 checksum, and record counts.
    """
    __tablename__ = "export_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Export type: CSV, PDF, EVIDENCE_BUNDLE
    export_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="CSV",
        index=True,
    )
    # Status: PENDING, PROCESSING, COMPLETED, FAILED
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="PENDING",
        index=True,
    )
    object_key: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )
    # SHA-256 checksum of generated export artifact
    checksum: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    record_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    file_size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )
    error_message: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    organization: Mapped["Organization"] = relationship("Organization")  # type: ignore[name-defined]

    def __repr__(self) -> str:
        return f"<ExportJob id={self.id} type='{self.export_type}' status='{self.status}' records={self.record_count}>"


class PublishEvent(Base, TimestampMixin):
    """
    Append-only audit log and event ledger per Blueprint Section 08.
    Records delivery actions (exports, store publishes) with original hash and response.
    """
    __tablename__ = "publish_events"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="system",
    )
    # Resource type: EXPORT, PUBLISH
    resource_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="EXPORT",
        index=True,
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    original_hash: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    submitted_payload: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    response: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )

    def __repr__(self) -> str:
        return f"<PublishEvent id={self.id} type='{self.resource_type}' resource_id={self.resource_id}>"

