"""MCP OAuth clients, auth codes, refresh tokens, consents (SW-055–056)

Revision ID: 0015_mcp_oauth
Revises: 0014_opportunity_intelligence
Create Date: 2026-12-01 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0015_mcp_oauth"
down_revision: Union[str, None] = "0014_opportunity_intelligence"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("mcp_oauth_clients"):
        op.create_table(
            "mcp_oauth_clients",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("client_id", sa.String(128), nullable=False),
            sa.Column("client_secret_hash", sa.String(255), nullable=True),
            sa.Column("client_name", sa.String(255), nullable=False),
            sa.Column("redirect_uris", JSON_TYPE, nullable=False),
            sa.Column("grant_types", JSON_TYPE, nullable=False),
            sa.Column("token_endpoint_auth_method", sa.String(64), nullable=False),
            sa.Column("scope", sa.Text(), nullable=False),
            sa.Column("registration_type", sa.String(32), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_mcp_oauth_clients_client_id", "mcp_oauth_clients", ["client_id"], unique=True)

    if not _has_table("mcp_oauth_auth_codes"):
        op.create_table(
            "mcp_oauth_auth_codes",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("code_hash", sa.String(128), nullable=False),
            sa.Column("client_id", sa.String(128), nullable=False),
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("org_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("redirect_uri", sa.Text(), nullable=False),
            sa.Column("scope", sa.Text(), nullable=False),
            sa.Column("code_challenge", sa.String(255), nullable=False),
            sa.Column("code_challenge_method", sa.String(16), nullable=False),
            sa.Column("resource", sa.Text(), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("role", sa.String(50), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_mcp_oauth_auth_codes_code_hash", "mcp_oauth_auth_codes", ["code_hash"], unique=True)
        op.create_index("ix_mcp_oauth_auth_codes_client_id", "mcp_oauth_auth_codes", ["client_id"])

    if not _has_table("mcp_oauth_refresh_tokens"):
        op.create_table(
            "mcp_oauth_refresh_tokens",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("token_hash", sa.String(128), nullable=False),
            sa.Column("client_id", sa.String(128), nullable=False),
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("org_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("scope", sa.Text(), nullable=False),
            sa.Column("role", sa.String(50), nullable=False),
            sa.Column("resource", sa.Text(), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_mcp_oauth_refresh_tokens_token_hash", "mcp_oauth_refresh_tokens", ["token_hash"], unique=True
        )

    if not _has_table("mcp_oauth_consents"):
        op.create_table(
            "mcp_oauth_consents",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("org_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("client_id", sa.String(128), nullable=False),
            sa.Column("scope", sa.Text(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_mcp_oauth_consents_user_id", "mcp_oauth_consents", ["user_id"])
        op.create_index("ix_mcp_oauth_consents_client_id", "mcp_oauth_consents", ["client_id"])


def downgrade() -> None:
    for table in (
        "mcp_oauth_consents",
        "mcp_oauth_refresh_tokens",
        "mcp_oauth_auth_codes",
        "mcp_oauth_clients",
    ):
        if _has_table(table):
            op.drop_table(table)
