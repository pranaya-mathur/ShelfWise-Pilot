"""Phase 1.1 audit remediation: lease fencing, durable idempotency, publish evidence

Revision ID: 0005_audit_remediation
Revises: 0004_product_identity_and_job_leases
Create Date: 2026-12-01 11:30:00.000000

AUD-002  catalog_imports.lease_token / lease_generation (fencing token for job leases)
AUD-006/009  publish_jobs.actor_id / before_state / mutation_intent (pre-mutation evidence)
AUD-007  idempotency_records (UNIQUE org_id, operation, key; 72h retention via expires_at)

Idempotent and non-destructive: every step is skipped when the column/table already exists
(e.g. created through Base.metadata.create_all in local/dev).
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0005_audit_remediation"
down_revision: Union[str, None] = "0004_product_identity_and_job_leases"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def _has_column(table: str, column: str) -> bool:
    if not _has_table(table):
        return False
    return column in {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # --- AUD-002: fenced job leases ---
    if _has_table("catalog_imports"):
        if not _has_column("catalog_imports", "lease_token"):
            op.add_column("catalog_imports", sa.Column("lease_token", sa.String(64), nullable=True))
        if not _has_column("catalog_imports", "lease_generation"):
            op.add_column(
                "catalog_imports",
                sa.Column("lease_generation", sa.Integer(), nullable=False, server_default="0"),
            )

    # --- AUD-006 / AUD-009: publish evidence persisted before external mutation ---
    if _has_table("publish_jobs"):
        if not _has_column("publish_jobs", "actor_id"):
            op.add_column("publish_jobs", sa.Column("actor_id", sa.String(100), nullable=True))
        if not _has_column("publish_jobs", "before_state"):
            op.add_column("publish_jobs", sa.Column("before_state", JSON_TYPE, nullable=True))
        if not _has_column("publish_jobs", "mutation_intent"):
            op.add_column("publish_jobs", sa.Column("mutation_intent", JSON_TYPE, nullable=True))

    # --- AUD-007: durable idempotency ---
    if not _has_table("idempotency_records"):
        op.create_table(
            "idempotency_records",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("operation", sa.String(100), nullable=False),
            sa.Column("key", sa.String(255), nullable=False),
            sa.Column("request_fingerprint", sa.String(64), nullable=False),
            sa.Column("response_ref", JSON_TYPE, nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="IN_PROGRESS"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("org_id", "operation", "key", name="uq_idempotency_org_op_key"),
        )
        op.create_index("ix_idempotency_records_org_id", "idempotency_records", ["org_id"])
        op.create_index("ix_idempotency_records_expires_at", "idempotency_records", ["expires_at"])


def downgrade() -> None:
    if _has_table("idempotency_records"):
        op.drop_index("ix_idempotency_records_expires_at", table_name="idempotency_records")
        op.drop_index("ix_idempotency_records_org_id", table_name="idempotency_records")
        op.drop_table("idempotency_records")

    for col in ("mutation_intent", "before_state", "actor_id"):
        if _has_column("publish_jobs", col):
            op.drop_column("publish_jobs", col)

    for col in ("lease_generation", "lease_token"):
        if _has_column("catalog_imports", col):
            op.drop_column("catalog_imports", col)
