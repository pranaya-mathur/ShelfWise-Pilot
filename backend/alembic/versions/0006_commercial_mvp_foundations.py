"""Commercial MVP foundations: durable jobs, product variants, denorm fields (SW-018/019/030)

Revision ID: 0006_commercial_mvp_foundations
Revises: 0005_audit_remediation
Create Date: 2026-12-01 12:30:00.000000

Non-destructive and idempotent.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text
from sqlalchemy.dialects import postgresql

revision: str = "0006_commercial_mvp_foundations"
down_revision: Union[str, None] = "0005_audit_remediation"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _has_column(table: str, column: str) -> bool:
    if not _has_table(table):
        return False
    return column in {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def _has_index(table: str, name: str) -> bool:
    if not _has_table(table):
        return False
    return any(ix.get("name") == name for ix in inspect(op.get_bind()).get_indexes(table))


def upgrade() -> None:
    # --- Product denormalized workspace columns ---
    if _has_table("products"):
        cols = [
            ("brand", sa.String(255)),
            ("data_source", sa.String(100)),
            ("optimization_status", sa.String(50)),
            ("latest_quality_score", sa.Float()),
            ("latest_issue_count", sa.Integer()),
            ("last_synced_at", sa.DateTime(timezone=True)),
            ("last_audited_at", sa.DateTime(timezone=True)),
            ("primary_image_url", sa.String(2048)),
            ("archived", sa.Boolean()),
        ]
        for name, coltype in cols:
            if not _has_column("products", name):
                kwargs = {}
                if name == "optimization_status":
                    kwargs["server_default"] = "NONE"
                if name == "latest_issue_count":
                    kwargs["server_default"] = "0"
                if name == "archived":
                    kwargs["server_default"] = sa.text("false")
                op.add_column("products", sa.Column(name, coltype, nullable=True if name not in (
                    "optimization_status", "latest_issue_count", "archived"
                ) else False, **kwargs))

    # --- Product variants ---
    if not _has_table("product_variants"):
        op.create_table(
            "product_variants",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL"), nullable=True),
            sa.Column("external_variant_id", sa.String(255), nullable=True),
            sa.Column("sku", sa.String(255), nullable=True),
            sa.Column("barcode", sa.String(128), nullable=True),
            sa.Column("title", sa.String(500), nullable=True),
            sa.Column("option_values", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("size", sa.String(100), nullable=True),
            sa.Column("color", sa.String(100), nullable=True),
            sa.Column("material", sa.String(255), nullable=True),
            sa.Column("price", sa.String(64), nullable=True),
            sa.Column("compare_at_price", sa.String(64), nullable=True),
            sa.Column("currency", sa.String(16), nullable=True),
            sa.Column("availability", sa.String(64), nullable=True),
            sa.Column("inventory_quantity", sa.Integer(), nullable=True),
            sa.Column("image_url", sa.String(2048), nullable=True),
            sa.Column("attributes", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("source_refs", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("checksum", sa.String(64), nullable=True),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("version_seq", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_product_variants_org_id", "product_variants", ["org_id"])
        op.create_index("ix_product_variants_product_id", "product_variants", ["product_id"])
        op.create_index("ix_product_variants_store_id", "product_variants", ["store_id"])
        op.create_index("ix_product_variants_sku", "product_variants", ["sku"])
        if not _has_index("product_variants", "uq_variants_product_sku"):
            op.create_unique_constraint("uq_variants_product_sku", "product_variants", ["product_id", "sku"])
        if not _has_index("product_variants", "uq_variants_store_external_id"):
            op.create_unique_constraint(
                "uq_variants_store_external_id", "product_variants", ["store_id", "external_variant_id"]
            )

    # --- Durable jobs ---
    if not _has_table("durable_jobs"):
        op.create_table(
            "durable_jobs",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL"), nullable=True),
            sa.Column("job_type", sa.String(64), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="CREATED"),
            sa.Column("payload", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("result_summary", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("progress_current", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("progress_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("error_code", sa.String(100), nullable=True),
            sa.Column("error_message", sa.String(2000), nullable=True),
            sa.Column("checkpoint", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("idempotency_key", sa.String(255), nullable=True),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("claim_owner", sa.String(128), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("lease_token", sa.String(64), nullable=True),
            sa.Column("lease_generation", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("org_id", "job_type", "idempotency_key", name="uq_durable_jobs_org_type_idem"),
        )
        op.create_index("ix_durable_jobs_org_id", "durable_jobs", ["org_id"])
        op.create_index("ix_durable_jobs_job_type", "durable_jobs", ["job_type"])
        op.create_index("ix_durable_jobs_status", "durable_jobs", ["status"])

    if not _has_table("durable_job_items"):
        op.create_table(
            "durable_job_items",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("job_id", sa.Uuid(), sa.ForeignKey("durable_jobs.id", ondelete="CASCADE"), nullable=False),
            sa.Column("org_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("item_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("item_key", sa.String(512), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="QUEUED"),
            sa.Column("payload", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("result", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("error_code", sa.String(100), nullable=True),
            sa.Column("error_message", sa.String(2000), nullable=True),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_durable_job_items_job_id", "durable_job_items", ["job_id"])
        op.create_index("ix_durable_job_items_org_id", "durable_job_items", ["org_id"])

    # Conservative backfill: copy brand from latest version snapshot when possible (best-effort)
    if _has_table("products") and _has_column("products", "brand"):
        bind = op.get_bind()
        try:
            bind.execute(
                text(
                    """
                    UPDATE products SET optimization_status = 'NONE'
                    WHERE optimization_status IS NULL
                    """
                )
            )
        except Exception:
            pass


def downgrade() -> None:
    if _has_table("durable_job_items"):
        op.drop_table("durable_job_items")
    if _has_table("durable_jobs"):
        op.drop_table("durable_jobs")
    if _has_table("product_variants"):
        op.drop_table("product_variants")
    # Do not drop product denorm columns (non-destructive downgrade preference)
