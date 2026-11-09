"""Add password auth columns to users

Revision ID: 0002_auth_password_hash
Revises: 0001_initial_tenancy
Create Date: 2026-11-10 00:30:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0002_auth_password_hash"
down_revision: Union[str, None] = "0001_initial_tenancy"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("full_name", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("password_hash", sa.String(length=255), nullable=True))
    op.add_column(
        "users",
        sa.Column("status", sa.String(length=50), nullable=False, server_default="active"),
    )


def downgrade() -> None:
    op.drop_column("users", "status")
    op.drop_column("users", "password_hash")
    op.drop_column("users", "full_name")
