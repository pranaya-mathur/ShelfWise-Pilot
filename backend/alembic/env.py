from logging.config import fileConfig
from alembic import context

# Import application settings and database metadata
from app.core.config import settings
from app.core.database import Base, sync_engine

# Import all models to ensure they are registered with Base.metadata
import app.modules.identity.models  # noqa: F401
import app.modules.catalog.models   # noqa: F401
import app.modules.audit.models     # noqa: F401
import app.modules.generation.models  # noqa: F401
import app.modules.review.models      # noqa: F401
import app.modules.delivery.models    # noqa: F401
import app.modules.delivery.shopify.models  # noqa: F401
import app.core.idempotency  # noqa: F401  (idempotency_records, AUD-007)
import app.modules.jobs.models  # noqa: F401  (durable_jobs, SW-030)
import app.modules.acquisition.models  # noqa: F401  (discovery/sync, SW-016/017/020)
import app.modules.knowledge.models  # noqa: F401  (evidence + brand policy, SW-025/026)
import app.modules.monitoring.models  # noqa: F401  (monitoring + post-publish, SW-027/028)

# Alembic Config object
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set target metadata for Alembic autogenerate
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode without an active DBAPI connection."""
    url = settings.SQLALCHEMY_DATABASE_URI
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def _ensure_wide_version_table(connection) -> None:
    """
    Alembic creates ``alembic_version.version_num`` as VARCHAR(32). Revision
    ``0004_product_identity_and_job_leases`` is 36 characters, so on PostgreSQL (which enforces
    the limit) ``alembic upgrade head`` fails on a fresh database with
    ``StringDataRightTruncation``. Pre-create / widen the column to VARCHAR(255) instead of
    rewriting already-published revision ids. No-op on SQLite and idempotent on PostgreSQL.
    """
    if connection.dialect.name != "postgresql":
        return
    from sqlalchemy import text

    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS alembic_version ("
            "version_num VARCHAR(255) NOT NULL, "
            "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
        )
    )
    connection.execute(text("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(255)"))


def run_migrations_online() -> None:
    """Run migrations in 'online' mode using the shared sync_engine."""
    # Tests/tools may hand in an already-open connection (disposable SQLite/PostgreSQL) via
    # ``Config.attributes["connection"]``; the application engine is the default.
    supplied = config.attributes.get("connection")
    if supplied is not None:
        _ensure_wide_version_table(supplied)
        context.configure(connection=supplied, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = sync_engine

    with connectable.begin() as setup_connection:  # committed before migrations start
        _ensure_wide_version_table(setup_connection)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
