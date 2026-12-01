import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import String, ForeignKey, JSON, Uuid, DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base, TimestampMixin


class ReviewDecision(Base, TimestampMixin):
    """
    Append-only review decision audit log per Blueprint Section 08.
    Records human reviewer actions (APPROVE, REJECT, EDIT_AND_APPROVE) with field-level granularity.
    """
    __tablename__ = "review_decisions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    suggestion_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("suggestions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="reviewer-default",
    )
    # Decision: APPROVE, REJECT, EDIT_AND_APPROVE
    decision: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )
    # Approved fields: ['title'], ['description'], or ['title', 'description']
    approved_fields: Mapped[List[str]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )
    # Custom edits: {"title": "Human tweaked title text"}
    custom_edits: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    rejection_reason: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )
    decision_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    suggestion: Mapped["Suggestion"] = relationship(  # type: ignore[name-defined]
        "Suggestion",
    )

    def __repr__(self) -> str:
        return f"<ReviewDecision id={self.id} suggestion_id={self.suggestion_id} decision='{self.decision}'>"


class ApprovedChangeset(Base, TimestampMixin):
    """
    Cryptographically pinned approved change-set per Blueprint Section 08, 19, & 20.
    References the exact source snapshot SHA-256 hash, the field-level approved patch,
    and review decision. Dispatched to export or publish jobs in Phase 6.
    """
    __tablename__ = "approved_changesets"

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
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("product_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Cryptographic SHA-256 checksum of product_versions.source_snapshot
    source_version_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )
    suggestion_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("suggestions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    review_decision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("review_decisions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The exact patch applied: {"title": "Final approved title", "description": "..."}
    applied_patch: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    # Status: PENDING_EXPORT, EXPORTED, PUBLISHED, STALE_CONFLICT
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="PENDING_EXPORT",
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    # SW-026: brand policy version the final patch was validated against (None = no policy active)
    brand_policy_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True, index=True)
    policy_meta: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=True
    )

    # Relationships
    product: Mapped["Product"] = relationship("Product")  # type: ignore[name-defined]
    source_version: Mapped["ProductVersion"] = relationship("ProductVersion")  # type: ignore[name-defined]
    suggestion: Mapped["Suggestion"] = relationship("Suggestion")  # type: ignore[name-defined]
    review_decision: Mapped["ReviewDecision"] = relationship("ReviewDecision")

    def __repr__(self) -> str:
        return f"<ApprovedChangeset id={self.id} product_id={self.product_id} status='{self.status}'>"

