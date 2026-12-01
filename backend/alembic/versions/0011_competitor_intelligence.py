"""Competitor sources, products, observations, matches (SW-031–033)

Revision ID: 0011_competitor_intelligence
Revises: 0010_monitoring_postpublish
Create Date: 2026-12-01 14:00:00.000000

Non-destructive and idempotent.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0011_competitor_intelligence"
down_revision: Union[str, None] = "0010_monitoring_postpublish"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _org_fk():
    return sa.ForeignKey("organizations.id", ondelete="CASCADE")


def upgrade() -> None:
    if not _has_table("competitor_sources"):
        op.create_table(
            "competitor_sources",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("website_domain", sa.String(255), nullable=False),
            sa.Column("seed_url", sa.String(2048), nullable=True),
            sa.Column("source_config", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("categories", JSON_TYPE, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("monitoring_enabled", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("monitoring_interval_minutes", sa.Integer(), nullable=True),
            sa.Column("crawl_limits", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("retention_days", sa.Integer(), nullable=False, server_default="90"),
            sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
            sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error_code", sa.String(100), nullable=True),
            sa.Column("last_error_message", sa.String(2000), nullable=True),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_competitor_sources_org_id", "competitor_sources", ["org_id"])
        op.create_index("ix_competitor_sources_website_domain", "competitor_sources", ["website_domain"])
        op.create_index("ix_competitor_sources_status", "competitor_sources", ["status"])

    if not _has_table("competitor_products"):
        op.create_table(
            "competitor_products",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("source_id", sa.Uuid(), sa.ForeignKey("competitor_sources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("external_key", sa.String(512), nullable=False),
            sa.Column("product_url", sa.String(2048), nullable=True),
            sa.Column("title", sa.String(1000), nullable=True),
            sa.Column("brand", sa.String(255), nullable=True),
            sa.Column("model", sa.String(255), nullable=True),
            sa.Column("sku", sa.String(255), nullable=True),
            sa.Column("gtin", sa.String(64), nullable=True),
            sa.Column("mpn", sa.String(128), nullable=True),
            sa.Column("category", sa.String(255), nullable=True),
            sa.Column("current_observation_id", sa.Uuid(), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("source_id", "external_key", name="uq_competitor_products_source_key"),
        )
        op.create_index("ix_competitor_products_org_id", "competitor_products", ["org_id"])
        op.create_index("ix_competitor_products_source_id", "competitor_products", ["source_id"])
        op.create_index("ix_competitor_products_brand", "competitor_products", ["brand"])
        op.create_index("ix_competitor_products_gtin", "competitor_products", ["gtin"])
        op.create_index("ix_competitor_products_mpn", "competitor_products", ["mpn"])

    if not _has_table("competitor_observations"):
        op.create_table(
            "competitor_observations",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column(
                "competitor_product_id",
                sa.Uuid(),
                sa.ForeignKey("competitor_products.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("source_id", sa.Uuid(), sa.ForeignKey("competitor_sources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("snapshot", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("price", sa.String(64), nullable=True),
            sa.Column("currency", sa.String(16), nullable=True),
            sa.Column("availability", sa.String(64), nullable=True),
            sa.Column("extraction_confidence", sa.Float(), nullable=True),
            sa.Column("content_fingerprint", sa.String(64), nullable=True),
            sa.Column("provenance", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("is_current", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("incomplete", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("failed_extraction", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("error_code", sa.String(100), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_competitor_observations_org_id", "competitor_observations", ["org_id"])
        op.create_index(
            "ix_competitor_observations_competitor_product_id",
            "competitor_observations",
            ["competitor_product_id"],
        )
        op.create_index("ix_competitor_observations_source_id", "competitor_observations", ["source_id"])
        op.create_index(
            "ix_competitor_observations_content_fingerprint",
            "competitor_observations",
            ["content_fingerprint"],
        )

    if not _has_table("product_matches"):
        op.create_table(
            "product_matches",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("merchant_product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            sa.Column(
                "competitor_product_id",
                sa.Uuid(),
                sa.ForeignKey("competitor_products.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("match_class", sa.String(40), nullable=False),
            sa.Column("score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("method", sa.String(64), nullable=False, server_default="hybrid"),
            sa.Column("matched_identifiers", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("supporting_attributes", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("contradictory_attributes", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
            sa.Column("algorithm_version", sa.String(32), nullable=False, server_default="v1.0.0"),
            sa.Column("human_decision", sa.String(40), nullable=True),
            sa.Column("human_note", sa.Text(), nullable=True),
            sa.Column("decided_by", sa.String(128), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "org_id",
                "merchant_product_id",
                "competitor_product_id",
                name="uq_product_matches_pair",
            ),
        )
        op.create_index("ix_product_matches_org_id", "product_matches", ["org_id"])
        op.create_index("ix_product_matches_merchant_product_id", "product_matches", ["merchant_product_id"])
        op.create_index("ix_product_matches_competitor_product_id", "product_matches", ["competitor_product_id"])
        op.create_index("ix_product_matches_match_class", "product_matches", ["match_class"])


def downgrade() -> None:
    for table in ("product_matches", "competitor_observations", "competitor_products", "competitor_sources"):
        if _has_table(table):
            op.drop_table(table)
