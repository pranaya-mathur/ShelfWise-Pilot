"""Opportunity scoring configs, opportunities, recommendations (SW-048–050)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin

JSON_T = JSON().with_variant(JSONB, "postgresql")

DEFAULT_WEIGHTS = {
    "catalog_quality": 30,
    "commercial_impact": 25,
    "competitor_gap": 15,
    "visual_issues": 10,
    "evidence_conflicts": 10,
    "monitoring_alerts": 10,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class _OpportunityUpdatedAtMixin:
    """Postgres opportunity tables require updated_at; TimestampMixin only maps created_at."""

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
    )


class OpportunityScoringConfig(Base, TimestampMixin, _OpportunityUpdatedAtMixin):
    __tablename__ = "opportunity_scoring_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="default")
    weights: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1.0.0")


class Opportunity(Base, TimestampMixin):
    __tablename__ = "opportunities"
    __table_args__ = (
        Index(
            "uq_opportunities_open_product",
            "org_id",
            "product_id",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
            sqlite_where=text("status = 'OPEN'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    priority: Mapped[str] = mapped_column(String(32), nullable=False, default="MEDIUM", index=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    components: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    policy_bypass: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN", index=True)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1.0.0")
    computed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class OpportunityRecommendation(Base, TimestampMixin, _OpportunityUpdatedAtMixin):
    __tablename__ = "opportunity_recommendations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("opportunities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    route: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    payload: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
