"""Product evidence, brand policies (+versions), changeset policy pin (SW-024/025/026)

Revision ID: 0009_knowledge_policy
Revises: 0008_audit_v2_coverage
Create Date: 2026-12-01 18:00:00.000000

Non-destructive and idempotent.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0009_knowledge_policy"
down_revision: Union[str, None] = "0008_audit_v2_coverage"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _cols(table: str) -> set:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def _org_fk():
    return sa.ForeignKey("organizations.id", ondelete="CASCADE")


def upgrade() -> None:
    if not _has_table("product_evidence"):
        op.create_table(
            "product_evidence",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            sa.Column("attribute", sa.String(128), nullable=False),
            sa.Column("value", sa.Text(), nullable=False),
            sa.Column("value_norm", sa.String(512), nullable=False),
            sa.Column("value_hash", sa.String(64), nullable=False),
            sa.Column("source_type", sa.String(32), nullable=False, server_default="manual"),
            sa.Column("source_ref", sa.String(2048), nullable=False, server_default=""),
            sa.Column("quote", sa.Text(), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
            sa.Column("conflict_group", sa.Uuid(), nullable=True),
            sa.Column("conflicts_with_snapshot", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("resolution_note", sa.String(500), nullable=True),
            sa.Column("resolved_by", sa.String(128), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("meta", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("product_id", "attribute", "source_ref", "value_hash", name="uq_evidence_dedupe"),
        )
        op.create_index("ix_product_evidence_org_id", "product_evidence", ["org_id"])
        op.create_index("ix_product_evidence_product_id", "product_evidence", ["product_id"])
        op.create_index("ix_product_evidence_attribute", "product_evidence", ["attribute"])
        op.create_index("ix_product_evidence_status", "product_evidence", ["status"])
        op.create_index("ix_product_evidence_conflict_group", "product_evidence", ["conflict_group"])

    if not _has_table("brand_policies"):
        op.create_table(
            "brand_policies",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="ACTIVE"),
            sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_brand_policies_org_id", "brand_policies", ["org_id"])
        op.create_index("ix_brand_policies_store_id", "brand_policies", ["store_id"])
        op.create_index("ix_brand_policies_status", "brand_policies", ["status"])

    if not _has_table("brand_policy_versions"):
        op.create_table(
            "brand_policy_versions",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("policy_id", sa.Uuid(), sa.ForeignKey("brand_policies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("rules", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("content_hash", sa.String(64), nullable=False),
            sa.Column("change_note", sa.String(500), nullable=True),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("policy_id", "version", name="uq_policy_version"),
        )
        op.create_index("ix_brand_policy_versions_policy_id", "brand_policy_versions", ["policy_id"])
        op.create_index("ix_brand_policy_versions_org_id", "brand_policy_versions", ["org_id"])

    cols = _cols("approved_changesets")
    if "brand_policy_version_id" not in cols:
        op.add_column("approved_changesets", sa.Column("brand_policy_version_id", sa.Uuid(), nullable=True))
    if "policy_meta" not in cols:
        op.add_column("approved_changesets", sa.Column("policy_meta", JSON_TYPE, nullable=True))


def downgrade() -> None:
    cols = _cols("approved_changesets")
    with op.batch_alter_table("approved_changesets") as batch:
        if "policy_meta" in cols:
            batch.drop_column("policy_meta")
        if "brand_policy_version_id" in cols:
            batch.drop_column("brand_policy_version_id")
    for t in ("brand_policy_versions", "brand_policies", "product_evidence"):
        if _has_table(t):
            op.drop_table(t)
