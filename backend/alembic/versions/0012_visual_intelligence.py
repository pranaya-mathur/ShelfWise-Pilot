"""Visual assets, analyses, duplicate groups (SW-037–042)

Revision ID: 0012_visual_intelligence
Revises: 0011_competitor_intelligence
Create Date: 2026-12-01 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0012_visual_intelligence"
down_revision: Union[str, None] = "0011_competitor_intelligence"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _org_fk():
    return sa.ForeignKey("organizations.id", ondelete="CASCADE")


def upgrade() -> None:
    if not _has_table("image_assets"):
        op.create_table(
            "image_assets",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
            sa.Column("source_url", sa.String(2048), nullable=True),
            sa.Column("storage_ref", sa.String(1024), nullable=True),
            sa.Column("content_hash", sa.String(64), nullable=True),
            sa.Column("perceptual_hash", sa.String(64), nullable=True),
            sa.Column("width", sa.Integer(), nullable=True),
            sa.Column("height", sa.Integer(), nullable=True),
            sa.Column("format", sa.String(32), nullable=True),
            sa.Column("byte_size", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="READY"),
            sa.Column("fetch_error", sa.String(500), nullable=True),
            sa.Column("meta", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_image_assets_org_id", "image_assets", ["org_id"])
        op.create_index("ix_image_assets_product_id", "image_assets", ["product_id"])
        op.create_index("ix_image_assets_content_hash", "image_assets", ["content_hash"])
        op.create_index("ix_image_assets_perceptual_hash", "image_assets", ["perceptual_hash"])

    if not _has_table("visual_analyses"):
        op.create_table(
            "visual_analyses",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("image_asset_id", sa.Uuid(), sa.ForeignKey("image_assets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
            sa.Column("quality_score", sa.Float(), nullable=True),
            sa.Column("quality_metrics", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("ocr_text", sa.Text(), nullable=True),
            sa.Column("ocr_candidates", JSON_TYPE, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("consistency_outcome", sa.String(40), nullable=True),
            sa.Column("consistency_detail", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("recommendations", JSON_TYPE, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("algorithm_version", sa.String(32), nullable=False, server_default="v1.0.0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_visual_analyses_org_id", "visual_analyses", ["org_id"])
        op.create_index("ix_visual_analyses_image_asset_id", "visual_analyses", ["image_asset_id"])
        op.create_index("ix_visual_analyses_product_id", "visual_analyses", ["product_id"])

    if not _has_table("duplicate_image_groups"):
        op.create_table(
            "duplicate_image_groups",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("perceptual_hash", sa.String(64), nullable=False),
            sa.Column("member_asset_ids", JSON_TYPE, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("distance_threshold", sa.Integer(), nullable=False, server_default="8"),
            sa.Column("status", sa.String(32), nullable=False, server_default="OPEN"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_duplicate_image_groups_org_id", "duplicate_image_groups", ["org_id"])
        op.create_index("ix_duplicate_image_groups_perceptual_hash", "duplicate_image_groups", ["perceptual_hash"])


def downgrade() -> None:
    for t in ("duplicate_image_groups", "visual_analyses", "image_assets"):
        if _has_table(t):
            op.drop_table(t)
