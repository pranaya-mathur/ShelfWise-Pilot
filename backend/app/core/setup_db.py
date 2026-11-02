import logging
from sqlalchemy.orm import Session
from app.core.database import Base, sync_engine
from app.core.seed import seed_database
import app.modules.identity.models  # noqa: F401
import app.modules.catalog.models   # noqa: F401
import app.modules.audit.models     # noqa: F401
import app.modules.generation.models  # noqa: F401
import app.modules.review.models      # noqa: F401
import app.modules.delivery.models    # noqa: F401
import app.modules.delivery.shopify.models  # noqa: F401

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("setup_db")


def init_db():
    logger.info("Creating all relational database tables for ShelfWise...")
    Base.metadata.create_all(bind=sync_engine)
    logger.info("Tables created successfully: organizations, stores, catalog_imports, products, product_versions, audit_runs, audit_results, issues, suggestions, usage_events, review_decisions, approved_changesets, export_jobs, publish_events, publish_jobs.")

    logger.info("Seeding initial workspace and Blueprint demo catalog fixtures...")
    with Session(sync_engine) as session:
        result = seed_database(session)
    logger.info(f"Database initialization and seeding completed successfully for organization: {result.get('name')}")


if __name__ == "__main__":
    init_db()

