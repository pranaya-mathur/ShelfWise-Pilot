"""Opportunity uniqueness + updated_at server defaults

- Dedupe OPEN opportunities (inline recompute and worker job raced and wrote two rows)
  and add a partial unique index so it cannot recur.
- Give NOT NULL updated_at columns a server default so raw inserts/seeds do not fail.

Revision ID: 0016_demo_findings_fixes
Revises: 0015_mcp_oauth
Create Date: 2026-12-02 12:30:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0016_demo_findings_fixes"
down_revision: Union[str, None] = "0015_mcp_oauth"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

INDEX = "uq_opportunities_open_product"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        # SQLite (tests) builds schema from models; nothing to migrate.
        return

    # Keep the newest OPEN row per (org, product); recommendations of removed rows cascade.
    op.execute(
        """
        DELETE FROM opportunities o
        USING (
            SELECT id, ROW_NUMBER() OVER (
                PARTITION BY org_id, product_id
                ORDER BY computed_at DESC NULLS LAST, created_at DESC, id DESC
            ) AS rn
            FROM opportunities
            WHERE status = 'OPEN'
        ) d
        WHERE o.id = d.id AND d.rn > 1
        """
    )
    op.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS {INDEX} "
        "ON opportunities (org_id, product_id) WHERE status = 'OPEN'"
    )

    op.execute(
        """
        DO $$
        DECLARE r RECORD;
        BEGIN
            FOR r IN
                SELECT table_name FROM information_schema.columns
                WHERE table_schema = 'public' AND column_name = 'updated_at'
                  AND is_nullable = 'NO' AND column_default IS NULL
            LOOP
                EXECUTE format('ALTER TABLE %I ALTER COLUMN updated_at SET DEFAULT now()', r.table_name);
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute(f"DROP INDEX IF EXISTS {INDEX}")
    # updated_at defaults are intentionally left in place (harmless, cannot tell which were added).
