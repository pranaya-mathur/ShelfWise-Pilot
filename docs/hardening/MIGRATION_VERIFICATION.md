# Migration Verification — `0005_audit_remediation`

**Date:** 2026-12-01  
**Test file:** `backend/tests/test_migrations_remediation.py`  
**Result: PASS — 11 / 11 (7 on disposable SQLite, 4 on disposable PostgreSQL 16.13).**  
**One real defect found and fixed:** `alembic upgrade head` could not complete on a fresh PostgreSQL database (see below).

## Defect found: fresh PostgreSQL `alembic upgrade head` failed (pre-existing, FIXED)

```
sqlalchemy.exc.DataError: (psycopg2.errors.StringDataRightTruncation) value too long for type character varying(32)
[SQL: UPDATE alembic_version SET version_num='0004_product_identity_and_job_leases'
      WHERE alembic_version.version_num = '0003_full_domain_schema']
```

* Cause: Alembic creates `alembic_version.version_num` as `VARCHAR(32)`; revision id `0004_product_identity_and_job_leases` is **36** characters. SQLite does not enforce the length, so SQLite-based tests never noticed. `docker-entrypoint.sh` runs migrations on PostgreSQL, so a clean deployment would have crashed at 0003 → 0004.
* Fix: `backend/alembic/env.py` now pre-creates / widens `alembic_version.version_num` to `VARCHAR(255)` on PostgreSQL (`CREATE TABLE IF NOT EXISTS … ; ALTER COLUMN … TYPE VARCHAR(255)`), idempotent, no-op on SQLite, **no revision ids rewritten** (so databases already stamped with the long id stay valid).
* `env.py` also accepts an already-open connection via `Config.attributes["connection"]` so tests/tools can migrate disposable databases without touching the application database.
* Evidence after the fix: the literal CLI `python -m alembic -c alembic.ini upgrade head` against a fresh PostgreSQL database exits 0 and logs 0001 → … → 0005; a second run is a clean no-op (no "Running upgrade" lines).

## Checks and evidence

| # | Check | Backend | Result |
|---|---|---|---|
| 1 | Single head `0005_audit_remediation`; linear chain 0001→0005 | script directory | PASS |
| 2 | Fresh `upgrade head` from empty DB; `alembic_version == 0005_audit_remediation`; 20 tables | SQLite | PASS |
| 3 | 0005 objects exist with correct shape (below) and unique constraint is enforced (duplicate `(org_id, operation, key)` → `IntegrityError`) | SQLite + PostgreSQL | PASS |
| 4 | `upgrade head` twice → no-op | SQLite | PASS |
| 5 | Upgrade **from 0004 with data**: a `PROCESSING` import row (`claim_owner='legacy-worker'`, `processed_rows=4`) survives; new `lease_token=NULL`, `lease_generation=0` | SQLite + PostgreSQL | PASS (`["PROCESSING", 4, "legacy-worker", null, 0]` on both) |
| 6 | 0005 over a schema built by `Base.metadata.create_all` (stamped 0004): every step detects existing objects and skips | SQLite | PASS |
| 7 | `downgrade 0004` removes `idempotency_records`, `lease_token`, `lease_generation`, `actor_id`, `before_state`, `mutation_intent`; re-`upgrade head` restores them | SQLite + PostgreSQL | PASS |
| 8 | Model ↔ migration parity (names, nullability) for the 0005-owned columns | SQLite | PASS |
| 9 | Real `alembic` CLI `upgrade head` + idempotent second run | PostgreSQL | PASS |
| 10 | Autogenerate drift (`compare_metadata`) restricted to 0005 objects | PostgreSQL | PASS — **0** diffs touch 0005 objects |
| 11 | Real server types: `lease_generation INTEGER`, `idempotency_records.response_ref JSONB`, `publish_jobs.before_state JSONB` | PostgreSQL | PASS |

### 0005 schema verified

| Table | Object | Shape |
|---|---|---|
| `catalog_imports` | `lease_token` | `VARCHAR(64)` NULL |
| `catalog_imports` | `lease_generation` | `INTEGER` NOT NULL, server default `0` |
| `publish_jobs` | `actor_id`, `before_state`, `mutation_intent` | NULL (JSONB on PostgreSQL) |
| `idempotency_records` | columns | `id, org_id, operation, key, request_fingerprint, response_ref, status, created_at, expires_at` (NOT NULL except `response_ref`) |
| `idempotency_records` | `uq_idempotency_org_op_key` | UNIQUE `(org_id, operation, key)` |
| `idempotency_records` | indexes | `ix_idempotency_records_org_id`, `ix_idempotency_records_expires_at` |

## Environment

* SQLite: per-test file under pytest `tmp_path` (always runs).
* PostgreSQL 16.13 (Homebrew), disposable database `shelfwise_migr_<random>` created/dropped per test on the server named by `DATABASE_URL`; skipped when `DATABASE_URL` is not PostgreSQL. Docker was not usable in this sandbox (docker socket permission denied).

```bash
cd backend
.venv/bin/python -m pytest tests/test_migrations_remediation.py -q            # SQLite only (+4 skipped)
DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5433/postgres \
  .venv/bin/python -m pytest tests/test_migrations_remediation.py -q -rs               # all 11
```

## Known, out-of-scope drift (pre-dates 0005, NOT introduced here)

Whole-schema autogenerate on a freshly migrated PostgreSQL database reports 40 differences versus the models: 36 **indexes** present in the models but not created by the migrations (`approved_changesets` 6, `publish_jobs` 5, `export_jobs` 4, `suggestions` 4, `publish_events` 3, `usage_events` 3, `audit_results` 2, `issues` 2, `review_decisions` 2, `url_import_items` 2, `audit_runs` 1, `catalog_imports` 1, `products` 1), 2 unique constraints on `products` declared by the models but absent from the migrations, and 2 `products` indexes that exist in the migrations but not in the models. These are performance/identity-index gaps between `Base.metadata.create_all` and the hand-written migrations; none touch lease fencing, publish evidence or idempotency. Recommend a follow-up migration (`0006`) after review — not attempted here to avoid scope creep on the product-identity indexes owned by 0004.

## Rollback note

`downgrade 0005 → 0004` drops `idempotency_records` and the five added columns (data in those objects is lost by design). The widened `alembic_version.version_num` column is intentionally left in place.
