"""Commercial acquisition: discovery sessions, discovered URLs, data sources, sync runs (SW-016/017/020)

Revision ID: 0007_commercial_acquisition
Revises: 0006_commercial_mvp_foundations
Create Date: 2026-12-01 14:00:00.000000

Non-destructive and idempotent (every object is created only if missing).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0007_commercial_acquisition"
down_revision: Union[str, None] = "0006_commercial_mvp_foundations"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _org_fk():
    return sa.ForeignKey("organizations.id", ondelete="CASCADE")


def upgrade() -> None:
    if not _has_table("discovery_sessions"):
        op.create_table(
            "discovery_sessions",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL"), nullable=True),
            sa.Column("data_source_id", sa.Uuid(), nullable=True),
            sa.Column("durable_job_id", sa.Uuid(), nullable=True),
            sa.Column("source_kind", sa.String(32), nullable=False, server_default="website"),
            sa.Column("seed_url", sa.String(2048), nullable=False),
            sa.Column("seed_host", sa.String(255), nullable=False),
            sa.Column("allowed_hosts", JSON_TYPE, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("options", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("status", sa.String(32), nullable=False, server_default="QUEUED"),
            sa.Column("stats", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("error_code", sa.String(100), nullable=True),
            sa.Column("error_message", sa.String(2000), nullable=True),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("import_ids", JSON_TYPE, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_discovery_sessions_org_id", "discovery_sessions", ["org_id"])
        op.create_index("ix_discovery_sessions_store_id", "discovery_sessions", ["store_id"])
        op.create_index("ix_discovery_sessions_data_source_id", "discovery_sessions", ["data_source_id"])
        op.create_index("ix_discovery_sessions_status", "discovery_sessions", ["status"])

    if not _has_table("discovered_urls"):
        op.create_table(
            "discovered_urls",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("discovery_id", sa.Uuid(), sa.ForeignKey("discovery_sessions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("data_source_id", sa.Uuid(), nullable=True),
            sa.Column("url", sa.String(2048), nullable=False),
            sa.Column("normalized_url", sa.String(2048), nullable=False),
            sa.Column("classification", sa.String(32), nullable=False, server_default="uncertain"),
            sa.Column("reason", sa.String(255), nullable=True),
            sa.Column("source", sa.String(32), nullable=False, server_default="sitemap"),
            sa.Column("lastmod", sa.String(64), nullable=True),
            sa.Column("fingerprint", sa.String(64), nullable=True),
            sa.Column("selected", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("import_id", sa.Uuid(), nullable=True),
            sa.Column("missing_since", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("discovery_id", "url", name="uq_discovered_urls_session_url"),
        )
        op.create_index("ix_discovered_urls_org_id", "discovered_urls", ["org_id"])
        op.create_index("ix_discovered_urls_discovery_id", "discovered_urls", ["discovery_id"])
        op.create_index("ix_discovered_urls_data_source_id", "discovered_urls", ["data_source_id"])
        op.create_index("ix_discovered_urls_classification", "discovered_urls", ["classification"])

    if not _has_table("data_sources"):
        op.create_table(
            "data_sources",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="SET NULL"), nullable=True),
            sa.Column("source_type", sa.String(32), nullable=False),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("seed_url", sa.String(2048), nullable=True),
            sa.Column("config", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("sync_mode", sa.String(32), nullable=False, server_default="incremental"),
            sa.Column("schedule_minutes", sa.Integer(), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_full_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_status", sa.String(32), nullable=True),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_data_sources_org_id", "data_sources", ["org_id"])
        op.create_index("ix_data_sources_store_id", "data_sources", ["store_id"])
        op.create_index("ix_data_sources_source_type", "data_sources", ["source_type"])
        op.create_index("ix_data_sources_next_run_at", "data_sources", ["next_run_at"])

    if not _has_table("sync_runs"):
        op.create_table(
            "sync_runs",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("data_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("store_id", sa.Uuid(), nullable=True),
            sa.Column("durable_job_id", sa.Uuid(), nullable=True),
            sa.Column("mode", sa.String(32), nullable=False, server_default="incremental"),
            sa.Column("trigger", sa.String(32), nullable=False, server_default="manual"),
            sa.Column("status", sa.String(32), nullable=False, server_default="QUEUED"),
            sa.Column("pages_fetched", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("items_seen", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("items_created", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("items_updated", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("items_unchanged", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("items_failed", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("items_skipped_fingerprint", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("missing_flagged", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("deletions_applied", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("pagination_complete", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("cursor_start", sa.String(255), nullable=True),
            sa.Column("cursor_end", sa.String(255), nullable=True),
            sa.Column("error_code", sa.String(100), nullable=True),
            sa.Column("error_message", sa.String(2000), nullable=True),
            sa.Column("details", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_sync_runs_org_id", "sync_runs", ["org_id"])
        op.create_index("ix_sync_runs_data_source_id", "sync_runs", ["data_source_id"])
        op.create_index("ix_sync_runs_status", "sync_runs", ["status"])


def downgrade() -> None:
    for table in ("sync_runs", "data_sources", "discovered_urls", "discovery_sessions"):
        if _has_table(table):
            op.drop_table(table)
