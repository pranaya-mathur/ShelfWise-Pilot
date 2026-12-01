"""Opportunity scoring configs, opportunities, recommendations (SW-048–050)

Revision ID: 0014_opportunity_intelligence
Revises: 0013_commercial_intelligence
Create Date: 2026-12-01 17:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0014_opportunity_intelligence"
down_revision: Union[str, None] = "0013_commercial_intelligence"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _org_fk():
    return sa.ForeignKey("organizations.id", ondelete="CASCADE")


def upgrade() -> None:
    if not _has_table("opportunity_scoring_configs"):
        op.create_table(
            "opportunity_scoring_configs",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("name", sa.String(255), nullable=False, server_default="default"),
            sa.Column("weights", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("version", sa.String(32), nullable=False, server_default="v1.0.0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_opportunity_scoring_configs_org_id", "opportunity_scoring_configs", ["org_id"])

    if not _has_table("opportunities"):
        op.create_table(
            "opportunities",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            sa.Column("score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("priority", sa.String(32), nullable=False, server_default="MEDIUM"),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
            sa.Column("components", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("explanation", sa.Text(), nullable=False, server_default=""),
            sa.Column("policy_bypass", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("status", sa.String(32), nullable=False, server_default="OPEN"),
            sa.Column("algorithm_version", sa.String(32), nullable=False, server_default="v1.0.0"),
            sa.Column("computed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_opportunities_org_id", "opportunities", ["org_id"])
        op.create_index("ix_opportunities_product_id", "opportunities", ["product_id"])
        op.create_index("ix_opportunities_priority", "opportunities", ["priority"])
        op.create_index("ix_opportunities_status", "opportunities", ["status"])

    if not _has_table("opportunity_recommendations"):
        op.create_table(
            "opportunity_recommendations",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("opportunity_id", sa.Uuid(), sa.ForeignKey("opportunities.id", ondelete="CASCADE"), nullable=False),
            sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            sa.Column("action", sa.String(64), nullable=False),
            sa.Column("route", sa.String(64), nullable=False),
            sa.Column("reason", sa.String(1000), nullable=False, server_default=""),
            sa.Column("payload", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_opportunity_recommendations_org_id", "opportunity_recommendations", ["org_id"])
        op.create_index("ix_opportunity_recommendations_opportunity_id", "opportunity_recommendations", ["opportunity_id"])
        op.create_index("ix_opportunity_recommendations_product_id", "opportunity_recommendations", ["product_id"])


def downgrade() -> None:
    for t in ("opportunity_recommendations", "opportunities", "opportunity_scoring_configs"):
        if _has_table(t):
            op.drop_table(t)
