"""Commercial sources, import jobs, performance records (SW-043–047)

Revision ID: 0013_commercial_intelligence
Revises: 0012_visual_intelligence
Create Date: 2026-12-01 16:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0013_commercial_intelligence"
down_revision: Union[str, None] = "0012_visual_intelligence"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _org_fk():
    return sa.ForeignKey("organizations.id", ondelete="CASCADE")


def upgrade() -> None:
    if not _has_table("commercial_sources"):
        op.create_table(
            "commercial_sources",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL"), nullable=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("connector_type", sa.String(32), nullable=False, server_default="csv"),
            sa.Column("config", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("capabilities", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
            sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error", sa.String(2000), nullable=True),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_commercial_sources_org_id", "commercial_sources", ["org_id"])
        op.create_index("ix_commercial_sources_store_id", "commercial_sources", ["store_id"])

    if not _has_table("commercial_import_jobs"):
        op.create_table(
            "commercial_import_jobs",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("source_id", sa.Uuid(), sa.ForeignKey("commercial_sources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="CREATED"),
            sa.Column("rows_seen", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("rows_upserted", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("rows_skipped", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_summary", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("idempotency_key", sa.String(255), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_commercial_import_jobs_org_id", "commercial_import_jobs", ["org_id"])
        op.create_index("ix_commercial_import_jobs_source_id", "commercial_import_jobs", ["source_id"])

    if not _has_table("product_performance_records"):
        op.create_table(
            "product_performance_records",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("source_id", sa.Uuid(), sa.ForeignKey("commercial_sources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
            sa.Column("external_product_key", sa.String(255), nullable=True),
            sa.Column("metric_date", sa.Date(), nullable=False),
            sa.Column("metric_name", sa.String(64), nullable=False),
            sa.Column("metric_value", sa.Float(), nullable=True),
            sa.Column("is_zero", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("currency", sa.String(16), nullable=True),
            sa.Column("dimensions", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("provenance", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "org_id",
                "source_id",
                "product_id",
                "metric_date",
                "metric_name",
                name="uq_perf_source_product_date_metric",
            ),
        )
        op.create_index("ix_product_performance_records_org_id", "product_performance_records", ["org_id"])
        op.create_index("ix_product_performance_records_source_id", "product_performance_records", ["source_id"])
        op.create_index("ix_product_performance_records_product_id", "product_performance_records", ["product_id"])
        op.create_index(
            "ix_product_performance_records_external_product_key",
            "product_performance_records",
            ["external_product_key"],
        )
        op.create_index("ix_product_performance_records_metric_date", "product_performance_records", ["metric_date"])
        op.create_index("ix_product_performance_records_metric_name", "product_performance_records", ["metric_name"])


def downgrade() -> None:
    for t in ("product_performance_records", "commercial_import_jobs", "commercial_sources"):
        if _has_table(t):
            op.drop_table(t)
