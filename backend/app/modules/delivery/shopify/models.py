import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import String, Integer, Boolean, ForeignKey, JSON, Uuid, DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base, TimestampMixin


class PublishJob(Base, TimestampMixin):
    """
    Shopify controlled publish job per Blueprint Section 05 & 08.
    Tracks publishing lifecycle (QUEUED -> VERSION_CHECK -> APPLYING -> VERIFYING -> SUCCEEDED / FAILED)
    with preflight concurrency evidence and retry counts.
    """
    __tablename__ = "publish_jobs"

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
    store_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    approved_changeset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("approved_changesets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Lifecycle status: QUEUED, VERSION_CHECK, APPLYING, VERIFYING, SUCCEEDED, PARTIAL, FAILED
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="QUEUED",
        index=True,
    )
    preflight_passed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )
    retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    error_message: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )
    item_errors: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    store: Mapped["Store"] = relationship("Store")  # type: ignore[name-defined]
    approved_changeset: Mapped["ApprovedChangeset"] = relationship("ApprovedChangeset")  # type: ignore[name-defined]

    def __repr__(self) -> str:
        return f"<PublishJob id={self.id} status='{self.status}' preflight={self.preflight_passed}>"

