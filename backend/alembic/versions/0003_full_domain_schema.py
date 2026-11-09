"""Full domain schema for catalog, audit, generation, review, delivery

Revision ID: 0003_full_domain_schema
Revises: 0002_auth_password_hash
Create Date: 2026-11-10 00:40:00.000000

Idempotent: skips tables that already exist (e.g. created via Base.metadata.create_all).
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "0003_full_domain_schema"
down_revision: Union[str, None] = "0002_auth_password_hash"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JSON_TYPE = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def _has_table(name: str) -> bool:
    bind = op.get_bind()
    return name in inspect(bind).get_table_names()


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    cols = {c["name"] for c in inspect(bind).get_columns(table)}
    return column in cols


def upgrade() -> None:
    if not _has_table("stores"):
        op.create_table(
            "stores",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("platform", sa.String(50), nullable=False, server_default="csv"),
            sa.Column("external_store_id", sa.String(255), nullable=False),
            sa.Column("encrypted_credentials_ref", sa.String(1024), nullable=True),
            sa.Column("sync_cursor", sa.String(255), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_stores_org_id", "stores", ["org_id"])
    elif _has_table("stores") and _has_column("stores", "encrypted_credentials_ref"):
        # Widen credentials column for Fernet ciphertext when possible
        try:
            op.alter_column(
                "stores",
                "encrypted_credentials_ref",
                existing_type=sa.String(255),
                type_=sa.String(1024),
                existing_nullable=True,
            )
        except Exception:
            pass

    if not _has_table("catalog_imports"):
        op.create_table(
            "catalog_imports",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("store_id", sa.Uuid(), nullable=True),
            sa.Column("source", sa.String(100), nullable=False, server_default="file_upload"),
            sa.Column("object_key", sa.String(500), nullable=True),
            sa.Column("checksum", sa.String(64), nullable=True),
            sa.Column("field_mapping", JSON_TYPE, nullable=False),
            sa.Column("status", sa.String(50), nullable=False, server_default="CREATED"),
            sa.Column("import_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("processed_rows", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_rows", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_summary", JSON_TYPE, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_catalog_imports_org_id", "catalog_imports", ["org_id"])

    if not _has_table("products"):
        op.create_table(
            "products",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("store_id", sa.Uuid(), nullable=True),
            sa.Column("external_product_id", sa.String(255), nullable=True),
            sa.Column("sku", sa.String(255), nullable=False),
            sa.Column("category", sa.String(255), nullable=True),
            sa.Column("current_version_id", sa.Uuid(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_products_org_id", "products", ["org_id"])
        op.create_index("ix_products_sku", "products", ["sku"])

    if not _has_table("product_versions"):
        op.create_table(
            "product_versions",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("product_id", sa.Uuid(), nullable=False),
            sa.Column("version_seq", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("source_snapshot", JSON_TYPE, nullable=False),
            sa.Column("checksum", sa.String(64), nullable=False),
            sa.Column("origin", sa.String(100), nullable=False, server_default="csv_import"),
            sa.Column("source_url", sa.String(2048), nullable=True),
            sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("extractor_version", sa.String(50), nullable=True),
            sa.Column("field_provenance", JSON_TYPE, nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_product_versions_product_id", "product_versions", ["product_id"])

    if not _has_table("audit_runs"):
        op.create_table(
            "audit_runs",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("rule_set_version", sa.String(50), nullable=False),
            sa.Column("status", sa.String(50), nullable=False),
            sa.Column("summary_scores", JSON_TYPE, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("audit_results"):
        op.create_table(
            "audit_results",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("audit_run_id", sa.Uuid(), nullable=False),
            sa.Column("product_version_id", sa.Uuid(), nullable=False),
            sa.Column("score", sa.Integer(), nullable=False),
            sa.Column("dimension_scores", JSON_TYPE, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["audit_run_id"], ["audit_runs.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["product_version_id"], ["product_versions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("issues"):
        op.create_table(
            "issues",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("audit_result_id", sa.Uuid(), nullable=False),
            sa.Column("rule_id", sa.String(100), nullable=False),
            sa.Column("field_path", sa.String(255), nullable=False),
            sa.Column("severity", sa.String(50), nullable=False),
            sa.Column("evidence", sa.String(500), nullable=False),
            sa.Column("message", sa.String(500), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["audit_result_id"], ["audit_results.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("suggestions"):
        op.create_table(
            "suggestions",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("product_version_id", sa.Uuid(), nullable=False),
            sa.Column("prompt_version", sa.String(50), nullable=False),
            sa.Column("model_id", sa.String(100), nullable=False),
            sa.Column("proposed_patch", JSON_TYPE, nullable=False),
            sa.Column("validation_result", JSON_TYPE, nullable=False),
            sa.Column("status", sa.String(50), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["product_version_id"], ["product_versions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("usage_events"):
        op.create_table(
            "usage_events",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("job_id", sa.Uuid(), nullable=True),
            sa.Column("model", sa.String(100), nullable=False),
            sa.Column("tokens", sa.Integer(), nullable=False),
            sa.Column("duration", sa.Float(), nullable=False),
            sa.Column("approximate_cost", sa.Numeric(10, 6), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("url_import_items"):
        op.create_table(
            "url_import_items",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("import_id", sa.Uuid(), nullable=False),
            sa.Column("normalized_url", sa.String(2048), nullable=False),
            sa.Column("item_status", sa.String(50), nullable=False),
            sa.Column("product_id", sa.Uuid(), nullable=True),
            sa.Column("product_version_id", sa.Uuid(), nullable=True),
            sa.Column("audit_id", sa.Uuid(), nullable=True),
            sa.Column("error_code", sa.String(100), nullable=True),
            sa.Column("error_message", sa.String(1000), nullable=True),
            sa.Column("warnings", JSON_TYPE, nullable=False),
            sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["import_id"], ["catalog_imports.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["product_version_id"], ["product_versions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["audit_id"], ["audit_runs.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("review_decisions"):
        op.create_table(
            "review_decisions",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("suggestion_id", sa.Uuid(), nullable=False),
            sa.Column("actor_id", sa.String(100), nullable=False),
            sa.Column("decision", sa.String(50), nullable=False),
            sa.Column("approved_fields", JSON_TYPE, nullable=False),
            sa.Column("custom_edits", JSON_TYPE, nullable=False),
            sa.Column("rejection_reason", sa.String(500), nullable=True),
            sa.Column("decision_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["suggestion_id"], ["suggestions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("approved_changesets"):
        op.create_table(
            "approved_changesets",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("product_id", sa.Uuid(), nullable=False),
            sa.Column("source_version_id", sa.Uuid(), nullable=False),
            sa.Column("source_version_hash", sa.String(64), nullable=False),
            sa.Column("suggestion_id", sa.Uuid(), nullable=False),
            sa.Column("review_decision_id", sa.Uuid(), nullable=False),
            sa.Column("applied_patch", JSON_TYPE, nullable=False),
            sa.Column("status", sa.String(50), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["source_version_id"], ["product_versions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["suggestion_id"], ["suggestions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["review_decision_id"], ["review_decisions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("export_jobs"):
        op.create_table(
            "export_jobs",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("export_type", sa.String(50), nullable=False),
            sa.Column("status", sa.String(50), nullable=False),
            sa.Column("object_key", sa.String(500), nullable=True),
            sa.Column("checksum", sa.String(64), nullable=True),
            sa.Column("record_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("file_size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("idempotency_key", sa.String(255), nullable=True),
            sa.Column("error_message", sa.String(500), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("publish_events"):
        op.create_table(
            "publish_events",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("actor", sa.String(100), nullable=False),
            sa.Column("resource_type", sa.String(50), nullable=False),
            sa.Column("resource_id", sa.Uuid(), nullable=False),
            sa.Column("original_hash", sa.String(64), nullable=True),
            sa.Column("submitted_payload", JSON_TYPE, nullable=False),
            sa.Column("response", JSON_TYPE, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if not _has_table("publish_jobs"):
        op.create_table(
            "publish_jobs",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("org_id", sa.Uuid(), nullable=False),
            sa.Column("store_id", sa.Uuid(), nullable=False),
            sa.Column("approved_changeset_id", sa.Uuid(), nullable=False),
            sa.Column("status", sa.String(50), nullable=False),
            sa.Column("preflight_passed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("idempotency_key", sa.String(255), nullable=True),
            sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.String(500), nullable=True),
            sa.Column("item_errors", JSON_TYPE, nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["approved_changeset_id"], ["approved_changesets.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    for table in [
        "publish_jobs",
        "publish_events",
        "export_jobs",
        "approved_changesets",
        "review_decisions",
        "url_import_items",
        "usage_events",
        "suggestions",
        "issues",
        "audit_results",
        "audit_runs",
        "product_versions",
        "products",
        "catalog_imports",
        "stores",
    ]:
        if _has_table(table):
            op.drop_table(table)
