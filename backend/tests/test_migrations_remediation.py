"""
Migration verification for Phase 1.1 revision ``0005_audit_remediation``.

* Fresh ``alembic upgrade head`` from an empty database (disposable SQLite file - always runs).
* Upgrade of a database that already holds data at ``0004`` (data preserved, new columns defaulted).
* Idempotency of 0005 over a schema created by ``Base.metadata.create_all`` (local/dev path).
* Downgrade/upgrade round trip, single-head check, model <-> migration parity.
* The same on a disposable PostgreSQL database, including the real ``alembic`` CLI and an
  autogenerate drift check restricted to the 0005 objects (``-m postgres``; needs
  ``DATABASE_URL=postgresql://...``, skipped otherwise).

Migrations run through ``alembic/env.py`` using ``Config.attributes["connection"]`` so no
application database is ever touched.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

BACKEND_DIR = Path(__file__).resolve().parents[1]
HEAD = "0005_audit_remediation"
PREV = "0004_product_identity_and_job_leases"


def _latest_head() -> str:
    """Current alembic head (0005 is an ancestor; later commercial-MVP revisions extend the chain)."""
    from alembic.script import ScriptDirectory as _SD

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return _SD.from_config(cfg).get_current_head()


LATEST = _latest_head()

EXPECTED_IDEMPOTENCY_COLUMNS = {
    "id", "org_id", "operation", "key", "request_fingerprint", "response_ref", "status", "created_at", "expires_at",
}


# --------------------------------------------------------------------------- helpers


def _cfg(connection=None) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _run(engine, fn, *args):
    """Run one alembic command in its own transaction on ``engine``."""
    with engine.begin() as conn:
        fn(_cfg(conn), *args)


def _version(engine) -> str | None:
    with engine.connect() as conn:
        rows = conn.execute(text("select version_num from alembic_version")).all()
    return rows[0][0] if rows else None


def _cols(engine, table):
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


def _evidence(name: str, **kv) -> None:
    line = json.dumps({"test": name, **kv}, default=str, sort_keys=True)
    print(f"\n[migration-evidence] {line}")
    path = os.environ.get("MIGRATION_EVIDENCE_FILE")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def _assert_0005_schema(engine) -> dict:
    """Assert every 0005 object exists with the specified shape. Returns an evidence dict."""
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    assert "idempotency_records" in tables

    ci = _cols(engine, "catalog_imports")
    assert "lease_token" in ci and ci["lease_token"]["nullable"] is True
    assert getattr(ci["lease_token"]["type"], "length", None) == 64
    assert "lease_generation" in ci and ci["lease_generation"]["nullable"] is False
    assert str(ci["lease_generation"]["default"]).strip("'\"() ") == "0"

    pj = _cols(engine, "publish_jobs")
    for name in ("actor_id", "before_state", "mutation_intent"):
        assert name in pj and pj[name]["nullable"] is True, name

    idem = _cols(engine, "idempotency_records")
    assert set(idem) == EXPECTED_IDEMPOTENCY_COLUMNS
    for name in ("org_id", "operation", "key", "request_fingerprint", "status", "created_at", "expires_at"):
        assert idem[name]["nullable"] is False, name

    uniques = {u["name"]: u["column_names"] for u in insp.get_unique_constraints("idempotency_records")}
    unique_idx = {i["name"]: i["column_names"] for i in insp.get_indexes("idempotency_records") if i.get("unique")}
    merged = {**uniques, **unique_idx}
    assert merged.get("uq_idempotency_org_op_key") == ["org_id", "operation", "key"], merged

    index_names = {i["name"] for i in insp.get_indexes("idempotency_records")}
    assert {"ix_idempotency_records_org_id", "ix_idempotency_records_expires_at"} <= index_names
    return {
        "catalog_imports_new": ["lease_token", "lease_generation"],
        "publish_jobs_new": ["actor_id", "before_state", "mutation_intent"],
        "idempotency_columns": sorted(idem),
        "unique_constraint": merged.get("uq_idempotency_org_op_key"),
        "indexes": sorted(index_names),
    }


def _assert_unique_enforced(engine) -> None:
    org = uuid.uuid4()
    row = {
        "org": str(org) if engine.dialect.name == "sqlite" else org,
        "now": "2030-01-01 00:00:00",
    }
    with engine.begin() as conn:
        conn.execute(text("insert into organizations (id, name, status, plan, quotas) values (:id, 'o', 'active', 'trial', '{}')"),
                     {"id": str(org).replace("-", "") if engine.dialect.name == "sqlite" else org})

    def insert(rec_id):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into idempotency_records (id, org_id, operation, key, request_fingerprint, status, expires_at) "
                    "values (:id, :org, 'op', 'k', 'fp', 'IN_PROGRESS', :exp)"
                ),
                {
                    "id": rec_id.hex if engine.dialect.name == "sqlite" else rec_id,
                    "org": org.hex if engine.dialect.name == "sqlite" else org,
                    "exp": row["now"],
                },
            )

    insert(uuid.uuid4())
    with pytest.raises(IntegrityError):
        insert(uuid.uuid4())


# --------------------------------------------------------------------------- SQLite (always runs)


@pytest.fixture()
def sqlite_engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'migr.db'}")
    yield engine
    engine.dispose()


def test_single_head_is_0005_and_chain_is_linear():
    script = ScriptDirectory.from_config(_cfg())
    assert script.get_heads() == [LATEST]
    rev = script.get_revision(HEAD)
    assert rev.down_revision == PREV
    chain = [r.revision for r in script.walk_revisions()]
    assert chain[-5:] == [HEAD, PREV, "0003_full_domain_schema", "0002_auth_password_hash", "0001_initial_tenancy"]
    assert len(chain) == len(set(chain))  # linear, no forks


def test_fresh_sqlite_upgrade_head_creates_0005_objects(sqlite_engine):
    _run(sqlite_engine, command.upgrade, "head")
    assert _version(sqlite_engine) == LATEST
    evidence = _assert_0005_schema(sqlite_engine)
    _assert_unique_enforced(sqlite_engine)
    _evidence("sqlite_fresh_upgrade_head", version=_version(sqlite_engine), tables=len(inspect(sqlite_engine).get_table_names()), **evidence)


def test_upgrade_head_twice_is_a_noop(sqlite_engine):
    _run(sqlite_engine, command.upgrade, "head")
    _run(sqlite_engine, command.upgrade, "head")
    assert _version(sqlite_engine) == LATEST
    _assert_0005_schema(sqlite_engine)


def test_upgrade_from_0004_preserves_existing_rows_and_defaults_new_columns(sqlite_engine):
    _run(sqlite_engine, command.upgrade, PREV)
    assert _version(sqlite_engine) == PREV
    assert "lease_token" not in _cols(sqlite_engine, "catalog_imports")
    assert "idempotency_records" not in inspect(sqlite_engine).get_table_names()

    org_id, imp_id = uuid.uuid4().hex, uuid.uuid4().hex
    with sqlite_engine.begin() as conn:
        conn.execute(text("insert into organizations (id, name, status, plan, quotas) values (:id, 'legacy', 'active', 'trial', '{}')"), {"id": org_id})
        conn.execute(
            text(
                "insert into catalog_imports (id, org_id, source, status, import_version, total_rows, processed_rows, failed_rows, created_at, claim_owner, field_mapping, error_summary) "
                "values (:id, :org, 'file_upload', 'PROCESSING', 1, 10, 4, 0, '2026-01-01 00:00:00', 'legacy-worker', '{}', '{}')"
            ),
            {"id": imp_id, "org": org_id},
        )

    _run(sqlite_engine, command.upgrade, "head")
    assert _version(sqlite_engine) == LATEST
    with sqlite_engine.connect() as conn:
        row = conn.execute(
            text("select status, processed_rows, claim_owner, lease_token, lease_generation from catalog_imports where id = :id"),
            {"id": imp_id},
        ).one()
    assert tuple(row) == ("PROCESSING", 4, "legacy-worker", None, 0), row
    evidence = _assert_0005_schema(sqlite_engine)
    _evidence("sqlite_upgrade_from_0004_with_data", legacy_row=list(row), **evidence)


def test_0005_is_idempotent_over_create_all_schema(sqlite_engine):
    """Local/dev path: schema built from the models (already has 0005 objects), then stamped at 0004."""
    from app.core.database import Base
    import app.main  # noqa: F401  (register all models)
    import app.core.idempotency  # noqa: F401

    Base.metadata.create_all(sqlite_engine)
    with sqlite_engine.begin() as conn:
        conn.execute(text("create table alembic_version (version_num varchar(32) not null primary key)"))
        conn.execute(text("insert into alembic_version values (:v)"), {"v": PREV})
    _run(sqlite_engine, command.upgrade, "head")  # every step must detect existing objects and skip
    assert _version(sqlite_engine) == LATEST
    _assert_0005_schema(sqlite_engine)
    _evidence("sqlite_create_all_then_upgrade", result="no error; existing 0005 objects detected and skipped")


def test_downgrade_then_reupgrade_roundtrip(sqlite_engine):
    _run(sqlite_engine, command.upgrade, "head")
    try:
        _run(sqlite_engine, command.downgrade, PREV)
    except Exception as exc:  # SQLite < 3.35 cannot DROP COLUMN; documented, verified on PostgreSQL below
        pytest.skip(f"SQLite cannot drop columns in this environment: {exc}")
    assert _version(sqlite_engine) == PREV
    assert "idempotency_records" not in inspect(sqlite_engine).get_table_names()
    for col in ("lease_token", "lease_generation"):
        assert col not in _cols(sqlite_engine, "catalog_imports")
    for col in ("actor_id", "before_state", "mutation_intent"):
        assert col not in _cols(sqlite_engine, "publish_jobs")
    _run(sqlite_engine, command.upgrade, "head")
    _assert_0005_schema(sqlite_engine)
    _evidence("sqlite_downgrade_reupgrade", result="roundtrip ok")


def test_model_columns_match_migrated_columns_for_0005_tables(sqlite_engine):
    """Guard against model/migration drift on exactly the objects 0005 owns."""
    from app.core.database import Base
    import app.main  # noqa: F401
    import app.core.idempotency  # noqa: F401

    _run(sqlite_engine, command.upgrade, "head")
    for table, cols in {
        "catalog_imports": {"lease_token", "lease_generation", "claim_owner", "lease_expires_at", "claimed_at"},
        "publish_jobs": {"actor_id", "before_state", "mutation_intent"},
        "idempotency_records": EXPECTED_IDEMPOTENCY_COLUMNS,
    }.items():
        model_cols = {c.name: c for c in Base.metadata.tables[table].columns}
        migrated = _cols(sqlite_engine, table)
        assert cols <= set(model_cols), (table, cols - set(model_cols))
        assert cols <= set(migrated), (table, cols - set(migrated))
        for name in cols:
            assert model_cols[name].nullable == migrated[name]["nullable"], (table, name)


# --------------------------------------------------------------------------- PostgreSQL (opt-in)


def _pg_base_url():
    raw = os.environ.get("DATABASE_URL", "")
    if not raw.startswith(("postgresql", "postgres:")):
        return None
    return make_url(raw.replace("postgres://", "postgresql://", 1))


_PG = _pg_base_url()
pg_only = pytest.mark.skipif(_PG is None, reason="DATABASE_URL is not a PostgreSQL URL")


@pytest.fixture()
def pg_database():
    admin_url = _PG.set(drivername="postgresql+psycopg2")
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    name = f"shelfwise_migr_{uuid.uuid4().hex[:10]}"
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = admin_url.set(database=name)
    engine = create_engine(url)
    try:
        yield {"engine": engine, "url": url, "name": name}
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.mark.postgres
@pg_only
def test_pg_fresh_upgrade_head_downgrade_and_reupgrade(pg_database):
    engine = pg_database["engine"]
    _run(engine, command.upgrade, "head")
    assert _version(engine) == LATEST
    up = _assert_0005_schema(engine)
    _assert_unique_enforced(engine)

    # real server types
    ci = _cols(engine, "catalog_imports")
    assert ci["lease_generation"]["type"].__class__.__name__ == "INTEGER"
    assert _cols(engine, "idempotency_records")["response_ref"]["type"].__class__.__name__ == "JSONB"
    assert _cols(engine, "publish_jobs")["before_state"]["type"].__class__.__name__ == "JSONB"

    _run(engine, command.downgrade, PREV)
    assert _version(engine) == PREV
    assert "idempotency_records" not in inspect(engine).get_table_names()
    assert "lease_token" not in _cols(engine, "catalog_imports")
    assert "actor_id" not in _cols(engine, "publish_jobs")
    _run(engine, command.upgrade, "head")
    _assert_0005_schema(engine)
    _evidence("pg_fresh_upgrade_downgrade_reupgrade", **up)


@pytest.mark.postgres
@pg_only
def test_pg_upgrade_from_0004_with_data_preserves_rows(pg_database):
    engine = pg_database["engine"]
    _run(engine, command.upgrade, PREV)
    org_id, imp_id = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into organizations (id, name, status, plan, quotas) values (:id, 'legacy', 'active', 'trial', '{}')"), {"id": org_id})
        conn.execute(
            text(
                "insert into catalog_imports (id, org_id, source, status, import_version, total_rows, processed_rows, failed_rows, created_at, claim_owner, field_mapping, error_summary) "
                "values (:id, :org, 'file_upload', 'PROCESSING', 1, 10, 4, 0, now(), 'legacy-worker', '{}', '{}')"
            ),
            {"id": imp_id, "org": org_id},
        )
    _run(engine, command.upgrade, "head")
    with engine.connect() as conn:
        row = conn.execute(
            text("select status, processed_rows, claim_owner, lease_token, lease_generation from catalog_imports where id = :id"),
            {"id": imp_id},
        ).one()
    assert tuple(row) == ("PROCESSING", 4, "legacy-worker", None, 0)
    _assert_0005_schema(engine)
    _evidence("pg_upgrade_from_0004_with_data", legacy_row=list(row))


@pytest.mark.postgres
@pg_only
def test_pg_real_alembic_cli_upgrade_head(pg_database):
    """Literal ``alembic upgrade head`` exactly as docker-entrypoint.sh / operators run it."""
    url = pg_database["url"]
    env = {
        **os.environ,
        "POSTGRES_SERVER": url.host or "localhost",
        "POSTGRES_PORT": str(url.port or 5432),
        "POSTGRES_USER": url.username or "postgres",
        "POSTGRES_PASSWORD": url.password or "",
        "POSTGRES_DB": url.database,
    }
    env.pop("DATABASE_URL", None)
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = proc.stderr + proc.stdout
    assert f"-> {LATEST}" in log
    engine = pg_database["engine"]
    assert _version(engine) == LATEST
    ev = _assert_0005_schema(engine)

    # second run must be a clean no-op
    again = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=120,
    )
    assert again.returncode == 0, again.stderr
    assert "Running upgrade" not in (again.stderr + again.stdout)
    _evidence("pg_alembic_cli", returncode=proc.returncode, upgrade_log=[l.split("] ")[-1] for l in log.splitlines() if "Running upgrade" in l], **ev)


@pytest.mark.postgres
@pg_only
def test_pg_no_autogenerate_drift_on_0005_objects(pg_database):
    """alembic autogenerate must not want to change anything 0005 owns."""
    import app.main  # noqa: F401
    import app.core.idempotency  # noqa: F401
    from app.core.database import Base

    engine = pg_database["engine"]
    _run(engine, command.upgrade, "head")
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)

    owned_tables = {"idempotency_records"}
    owned_columns = {
        ("catalog_imports", "lease_token"), ("catalog_imports", "lease_generation"),
        ("publish_jobs", "actor_id"), ("publish_jobs", "before_state"), ("publish_jobs", "mutation_intent"),
    }

    def touches_0005(diff) -> bool:
        flat = diff if isinstance(diff, list) else [diff]
        for d in flat:
            kind = d[0]
            if kind in ("add_table", "remove_table"):
                if d[1].name in owned_tables:
                    return True
            elif kind in ("add_column", "remove_column"):
                if (d[2], d[3].name) in owned_columns or d[2] in owned_tables:
                    return True
            elif kind.startswith("modify_"):
                if (d[2], d[3]) in owned_columns or d[2] in owned_tables:
                    return True
            elif kind in ("add_index", "remove_index", "add_constraint", "remove_constraint", "add_fk", "remove_fk"):
                obj = d[1]
                if getattr(getattr(obj, "table", None), "name", None) in owned_tables:
                    return True
        return False

    offending = [d for d in diffs if touches_0005(d)]
    assert offending == [], offending
    _evidence(
        "pg_autogenerate_drift",
        total_diffs_entire_schema=len(diffs),
        diffs_touching_0005=len(offending),
        note="remaining diffs (if any) pre-date 0005 and are outside its scope",
    )
