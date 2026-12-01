"""Competitor sources, products, observations, and matches (SW-031–033)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin

JSON_T = JSON().with_variant(JSONB, "postgresql")

SOURCE_STATUSES = ("ACTIVE", "DISABLED", "ARCHIVED", "ERROR")
MATCH_CLASSES = (
    "EXACT_MATCH",
    "HIGH_CONFIDENCE_MATCH",
    "POSSIBLE_MATCH",
    "COMPARABLE_ALTERNATIVE",
    "NO_MATCH",
    "REVIEW_REQUIRED",
)


class CompetitorSource(Base, TimestampMixin):
    """Merchant-configured competitor website / catalog source (SW-031)."""

    __tablename__ = "competitor_sources"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    website_domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    seed_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    source_config: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    categories: Mapped[List[Any]] = mapped_column(JSON_T, nullable=False, default=list)
    monitoring_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    monitoring_interval_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    crawl_limits: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE", index=True)
    last_success_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)

    products: Mapped[List["CompetitorProduct"]] = relationship(
        "CompetitorProduct", back_populates="source", cascade="all, delete-orphan"
    )


class CompetitorProduct(Base, TimestampMixin):
    """Competitor product identity — never written into merchant products (SW-032)."""

    __tablename__ = "competitor_products"
    __table_args__ = (
        UniqueConstraint("source_id", "external_key", name="uq_competitor_products_source_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("competitor_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_key: Mapped[str] = mapped_column(String(512), nullable=False)
    product_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    title: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    brand: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    model: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sku: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    gtin: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    mpn: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    category: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    current_observation_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")

    source: Mapped["CompetitorSource"] = relationship("CompetitorSource", back_populates="products")
    observations: Mapped[List["CompetitorObservation"]] = relationship(
        "CompetitorObservation",
        back_populates="competitor_product",
        cascade="all, delete-orphan",
        foreign_keys="CompetitorObservation.competitor_product_id",
    )


class CompetitorObservation(Base, TimestampMixin):
    """Point-in-time observation of a competitor product (SW-032)."""

    __tablename__ = "competitor_observations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    competitor_product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("competitor_products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("competitor_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    snapshot: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    price: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    availability: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    extraction_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    content_fingerprint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    provenance: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    incomplete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failed_extraction: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    competitor_product: Mapped["CompetitorProduct"] = relationship(
        "CompetitorProduct",
        back_populates="observations",
        foreign_keys=[competitor_product_id],
    )


class ProductMatch(Base, TimestampMixin):
    """Merchant ↔ competitor product match decision (SW-033)."""

    __tablename__ = "product_matches"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "merchant_product_id",
            "competitor_product_id",
            name="uq_product_matches_pair",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    merchant_product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    competitor_product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("competitor_products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    match_class: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    method: Mapped[str] = mapped_column(String(64), nullable=False, default="hybrid")
    matched_identifiers: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    supporting_attributes: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    contradictory_attributes: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1.0.0")
    human_decision: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    human_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decided_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
