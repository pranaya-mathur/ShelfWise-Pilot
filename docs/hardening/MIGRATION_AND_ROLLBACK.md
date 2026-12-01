# Migration and Rollback

## New revision

- `backend/alembic/versions/0004_product_identity_and_job_leases.py`
- Revises: `0003_full_domain_schema`

## Upgrade

```bash
cd backend && alembic upgrade head
```

Effects:

1. Non-destructively renames duplicate `(org_id, store_id, sku)` rows with `-dup-<id>` suffix.
2. Creates unique indexes for product identity.
3. Adds `claimed_at`, `claim_owner`, `lease_expires_at` on `catalog_imports`.

## Fresh install

`Base.metadata.create_all` (local/tests) includes model-level unique constraints and lease columns.

## Rollback guidance

```bash
cd backend && alembic downgrade 0003_full_domain_schema
```

Drops lease columns and unique indexes. Renamed `-dup-` SKUs are **not** automatically restored (safe; preserves data).

## Compatibility notes

- Existing checksum strings remain readable; new writes use content fingerprints via `app.core.canonical` (`v2`).
- Approved changesets pinned with prior hash algorithms continue to verify against recomputed content fingerprints of current snapshots; if a false conflict appears on old rows, re-approve after content-equivalent re-import.

## Revision `0005_audit_remediation` (Phase 1.1)

Adds `catalog_imports.lease_token/lease_generation`, `publish_jobs.actor_id/before_state/mutation_intent`, and `idempotency_records`. Idempotent (skips existing objects). Verification evidence, the PostgreSQL `alembic_version` VARCHAR(32) fix in `alembic/env.py`, and the downgrade round trip are documented in [`MIGRATION_VERIFICATION.md`](MIGRATION_VERIFICATION.md).
