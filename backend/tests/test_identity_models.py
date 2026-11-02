import uuid
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.modules.identity.models import Organization
from app.core.seed import seed_database


@pytest.fixture
def test_db():
    """Isolated in-memory database session fixture."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(bind=engine)


def test_create_organization(test_db: Session):
    """Verify Organization creation with UUID and default quotas without auth/RBAC."""
    org = Organization(
        name="Test Brand",
        status="active",
        plan="trial",
        quotas={"monthly_sku_quota": 5000},
    )
    test_db.add(org)
    test_db.commit()
    test_db.refresh(org)

    assert isinstance(org.id, uuid.UUID)
    assert org.name == "Test Brand"
    assert org.quotas["monthly_sku_quota"] == 5000
    assert org.status == "active"


def test_seed_database_idempotency(test_db: Session):
    """Verify that seed_database initializes workspace successfully and is idempotent."""
    res1 = seed_database(test_db)
    assert "org_id" in res1
    assert res1["name"] == "Acme Commerce Demo"

    # Second call should find existing org and return the same org_id
    res2 = seed_database(test_db)
    assert res2["org_id"] == res1["org_id"]
    assert res2["name"] == "Acme Commerce Demo"
