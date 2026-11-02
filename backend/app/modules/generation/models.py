import uuid
from typing import Any, Dict, List, Optional
from sqlalchemy import String, Integer, Float, Numeric, ForeignKey, JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base, TimestampMixin


class Suggestion(Base, TimestampMixin):
    """
    Suggestion entity per Blueprint Section 07 & 08.
    Stores version-pinned LLM proposed patch (title, description), validation gates result,
    and review lifecycle status.
    """
    __tablename__ = "suggestions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    product_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("product_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    prompt_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="v1.0.0",
        index=True,
    )
    model_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    # Proposed patch: {"title": {"proposed_text": ..., "supported_by": [...], "rationale": ...}, ...}
    proposed_patch: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    # Validation result: {"passed_all": bool, "status": str, "gates": {...}, "reasons": [...]}
    validation_result: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    # Status: PENDING_REVIEW, VALIDATED, BLOCKED, APPROVED, REJECTED
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="PENDING_REVIEW",
        index=True,
    )

    # Relationships
    product_version: Mapped["ProductVersion"] = relationship(  # type: ignore[name-defined]
        "ProductVersion",
        back_populates="suggestions",
    )

    def __repr__(self) -> str:
        return f"<Suggestion id={self.id} version_id={self.product_version_id} status='{self.status}'>"


class UsageEvent(Base, TimestampMixin):
    """
    Token metering and AI spend tracking entity per Blueprint Section 08 & 14.
    Tracks model consumption, duration, and approximate USD cost per tenant organization.
    """
    __tablename__ = "usage_events"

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
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        nullable=True,
        index=True,
    )
    model: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    duration: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
    )
    approximate_cost: Mapped[float] = mapped_column(
        Numeric(10, 6),
        nullable=False,
        default=0.000000,
    )

    # Relationships
    organization: Mapped["Organization"] = relationship(  # type: ignore[name-defined]
        "Organization",
    )

    def __repr__(self) -> str:
        return f"<UsageEvent id={self.id} org_id={self.org_id} model='{self.model}' tokens={self.tokens} cost=${self.approximate_cost}>"

