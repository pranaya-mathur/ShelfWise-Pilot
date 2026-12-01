"""Monitoring events, notifications, post-publish checks (SW-027/028/029)

Revision ID: 0010_monitoring_postpublish
Revises: 0009_knowledge_policy
Create Date: 2026-12-01 20:00:00.000000

Non-destructive and idempotent.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0010_monitoring_postpublish"
down_revision: Union[str, None] = "0009_knowledge_policy"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _org_fk():
    return sa.ForeignKey("organizations.id", ondelete="CASCADE")


def upgrade() -> None:
    if not _has_table("monitoring_events"):
        op.create_table(
            "monitoring_events",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("store_id", sa.Uuid(), nullable=True),
            sa.Column("product_id", sa.Uuid(), nullable=True),
            sa.Column("event_type", sa.String(48), nullable=False),
            sa.Column("severity", sa.String(16), nullable=False, server_default="WARNING"),
            sa.Column("status", sa.String(16), nullable=False, server_default="OPEN"),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("detail", sa.String(2000), nullable=True),
            sa.Column("dedupe_key", sa.String(255), nullable=False),
            sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("payload", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("acknowledged_by", sa.String(128), nullable=True),
            sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_by", sa.String(128), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolution_note", sa.String(500), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_monitoring_events_org_id", "monitoring_events", ["org_id"])
        op.create_index("ix_monitoring_events_store_id", "monitoring_events", ["store_id"])
        op.create_index("ix_monitoring_events_product_id", "monitoring_events", ["product_id"])
        op.create_index("ix_monitoring_events_event_type", "monitoring_events", ["event_type"])
        op.create_index("ix_monitoring_events_status", "monitoring_events", ["status"])
        op.create_index("ix_monitoring_events_org_dedupe", "monitoring_events", ["org_id", "dedupe_key"])

    if not _has_table("notifications"):
        op.create_table(
            "notifications",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("event_id", sa.Uuid(), sa.ForeignKey("monitoring_events.id", ondelete="CASCADE"), nullable=False),
            sa.Column("channel", sa.String(16), nullable=False, server_default="in_app"),
            sa.Column("severity", sa.String(16), nullable=False, server_default="WARNING"),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("body", sa.String(2000), nullable=True),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_notifications_org_id", "notifications", ["org_id"])
        op.create_index("ix_notifications_event_id", "notifications", ["event_id"])

    if not _has_table("post_publish_checks"):
        op.create_table(
            "post_publish_checks",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("org_id", sa.Uuid(), _org_fk(), nullable=False),
            sa.Column("publish_job_id", sa.Uuid(), nullable=False),
            sa.Column("publish_event_id", sa.Uuid(), nullable=True),
            sa.Column("changeset_id", sa.Uuid(), nullable=False),
            sa.Column("product_id", sa.Uuid(), nullable=False),
            sa.Column("status", sa.String(24), nullable=False, server_default="VERIFIED"),
            sa.Column("kind", sa.String(16), nullable=False, server_default="PUBLISH"),
            sa.Column("previous_version_id", sa.Uuid(), nullable=True),
            sa.Column("new_version_id", sa.Uuid(), nullable=True),
            sa.Column("audit_result_id", sa.Uuid(), nullable=True),
            sa.Column("rule_set_version", sa.String(16), nullable=True),
            sa.Column("score_before", sa.Integer(), nullable=True),
            sa.Column("score_after", sa.Integer(), nullable=True),
            sa.Column("issues_before", sa.Integer(), nullable=True),
            sa.Column("issues_after", sa.Integer(), nullable=True),
            sa.Column("fields", JSON_TYPE, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("details", JSON_TYPE, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("rollback_changeset_id", sa.Uuid(), nullable=True),
            sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        for col in ("org_id", "publish_job_id", "publish_event_id", "changeset_id", "product_id", "status"):
            op.create_index(f"ix_post_publish_checks_{col}", "post_publish_checks", [col])


def downgrade() -> None:
    for t in ("post_publish_checks", "notifications", "monitoring_events"):
        if _has_table(t):
            op.drop_table(t)
