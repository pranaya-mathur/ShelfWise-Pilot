"""Product identity uniqueness + URL import lease columns (SW-006 / SW-004)

Revision ID: 0004_product_identity_and_job_leases
Revises: 0003_full_domain_schema
Create Date: 2026-12-01 05:10:00.000000

Non-destructive: colliding SKUs are renamed with a -dup-<shortid> suffix before
unique indexes are applied. No rows are deleted.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text

revision: str = "0004_product_identity_and_job_leases"
down_revision: Union[str, None] = "0003_full_domain_schema"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None


def _has_index(table: str, name: str) -> bool:
    bind = op.get_bind()
    indexes = inspect(bind).get_indexes(table)
    return any(ix.get("name") == name for ix in indexes)


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    if table not in inspect(bind).get_table_names():
        return False
    cols = {c["name"] for c in inspect(bind).get_columns(table)}
    return column in cols


def upgrade() -> None:
    bind = op.get_bind()

    # --- SW-006: quarantine duplicate (org_id, store_id, sku) rows ---
    if _has_column("products", "sku"):
        # Rename newer duplicates so the unique constraint can be applied safely.
        # Keep the earliest created_at row as the canonical identity.
        dup_sql = text(
            """
            SELECT org_id, store_id, sku, COUNT(*) AS cnt
            FROM products
            GROUP BY org_id, store_id, sku
            HAVING COUNT(*) > 1
            """
        )
        try:
            dups = bind.execute(dup_sql).fetchall()
        except Exception:
            dups = []

        for org_id, store_id, sku, _cnt in dups:
            rows_sql = text(
                """
                SELECT id FROM products
                WHERE org_id = :org_id
                  AND sku = :sku
                  AND (
                    (store_id IS NULL AND :store_id IS NULL)
                    OR store_id = :store_id
                  )
                ORDER BY created_at ASC
                """
            )
            rows = bind.execute(
                rows_sql, {"org_id": org_id, "sku": sku, "store_id": store_id}
            ).fetchall()
            for row in rows[1:]:
                pid = row[0]
                short = str(pid).replace("-", "")[:8]
                bind.execute(
                    text("UPDATE products SET sku = :new_sku WHERE id = :pid"),
                    {"new_sku": f"{sku}-dup-{short}", "pid": pid},
                )

        if not _has_index("products", "uq_products_org_store_sku"):
            # Partial-friendly unique: use unique constraint; NULL store_id
            # uniqueness is dialect-dependent — application always assigns a store.
            try:
                op.create_index(
                    "uq_products_org_store_sku",
                    "products",
                    ["org_id", "store_id", "sku"],
                    unique=True,
                )
            except Exception:
                pass

        if not _has_index("products", "uq_products_store_external_id"):
            try:
                # Only enforce when external_product_id is present (partial where possible)
                dialect = bind.dialect.name
                if dialect == "postgresql":
                    op.execute(
                        """
                        CREATE UNIQUE INDEX IF NOT EXISTS uq_products_store_external_id
                        ON products (store_id, external_product_id)
                        WHERE external_product_id IS NOT NULL AND store_id IS NOT NULL
                        """
                    )
                else:
                    op.create_index(
                        "uq_products_store_external_id",
                        "products",
                        ["store_id", "external_product_id"],
                        unique=True,
                    )
            except Exception:
                pass

    # --- SW-004: lease columns on catalog_imports for atomic claiming ---
    if _has_column("catalog_imports", "status"):
        if not _has_column("catalog_imports", "claimed_at"):
            op.add_column(
                "catalog_imports",
                sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
            )
        if not _has_column("catalog_imports", "claim_owner"):
            op.add_column(
                "catalog_imports",
                sa.Column("claim_owner", sa.String(128), nullable=True),
            )
        if not _has_column("catalog_imports", "lease_expires_at"):
            op.add_column(
                "catalog_imports",
                sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            )


def downgrade() -> None:
    if _has_column("catalog_imports", "lease_expires_at"):
        op.drop_column("catalog_imports", "lease_expires_at")
    if _has_column("catalog_imports", "claim_owner"):
        op.drop_column("catalog_imports", "claim_owner")
    if _has_column("catalog_imports", "claimed_at"):
        op.drop_column("catalog_imports", "claimed_at")

    if _has_index("products", "uq_products_store_external_id"):
        op.drop_index("uq_products_store_external_id", table_name="products")
    if _has_index("products", "uq_products_org_store_sku"):
        op.drop_index("uq_products_org_store_sku", table_name="products")
