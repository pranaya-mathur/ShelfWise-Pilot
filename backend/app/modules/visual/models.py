"""Image assets, visual analyses, duplicate groups (SW-037–042)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin

JSON_T = JSON().with_variant(JSONB, "postgresql")

CONSISTENCY_OUTCOMES = (
    "CONSISTENT",
    "POTENTIAL_MISMATCH",
    "INSUFFICIENT_EVIDENCE",
    "REVIEW_REQUIRED",
)


class ImageAsset(Base, TimestampMixin):
    __tablename__ = "image_assets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    storage_ref: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    perceptual_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    format: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    byte_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="READY")
    fetch_error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    meta: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)


class VisualAnalysis(Base, TimestampMixin):
    __tablename__ = "visual_analyses"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    image_asset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("image_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    quality_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    quality_metrics: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    ocr_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ocr_candidates: Mapped[List[Any]] = mapped_column(JSON_T, nullable=False, default=list)
    consistency_outcome: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    consistency_detail: Mapped[Dict[str, Any]] = mapped_column(JSON_T, nullable=False, default=dict)
    recommendations: Mapped[List[Any]] = mapped_column(JSON_T, nullable=False, default=list)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1.0.0")


class DuplicateImageGroup(Base, TimestampMixin):
    __tablename__ = "duplicate_image_groups"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    perceptual_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    member_asset_ids: Mapped[List[Any]] = mapped_column(JSON_T, nullable=False, default=list)
    distance_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
