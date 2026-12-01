"""Audit rule-set v2: per-result pack + coverage metrics (SW-021/022)

Revision ID: 0008_audit_v2_coverage
Revises: 0007_commercial_acquisition
Create Date: 2026-12-01 16:00:00.000000

Non-destructive and idempotent. Legacy v1.0.0 results keep NULL pack/coverage.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0008_audit_v2_coverage"
down_revision: Union[str, None] = "0007_commercial_acquisition"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _cols(table: str) -> set:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    cols = _cols("audit_results")
    if "pack" not in cols:
        op.add_column("audit_results", sa.Column("pack", sa.String(32), nullable=True))
    if "coverage" not in cols:
        op.add_column("audit_results", sa.Column("coverage", JSON_TYPE, nullable=True))


def downgrade() -> None:
    cols = _cols("audit_results")
    with op.batch_alter_table("audit_results") as batch:
        if "coverage" in cols:
            batch.drop_column("coverage")
        if "pack" in cols:
            batch.drop_column("pack")
