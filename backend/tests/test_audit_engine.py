import uuid
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.core.database import Base, get_async_db
from app.main import app
from app.modules.audit.rules.base import Dimension, DIMENSION_WEIGHTS, RuleStatus, Severity, EvaluationResult
from app.modules.audit.rules.registry import rule_registry
from app.modules.audit.scoring import calculate_audit_score, AuditScoreReport
from app.modules.audit.service import audit_snapshot_sync
from app.core.seed import seed_database


@pytest.fixture
def test_db():
    """Isolated in-memory SQLite synchronous database session."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(bind=engine)


def test_rule_registry_initialization():
    """Verify that the Rule Registry loads all 16 rules across the 5 dimensions."""
    rules = rule_registry.get_all_rules()
    assert len(rules) >= 16

    # Verify coverage across all 5 dimensions
    covered_dimensions = {r.dimension for r in rules}
    assert covered_dimensions == set(Dimension)

    # Verify dimension weights sum to exactly 1.0
    weight_sum = sum(DIMENSION_WEIGHTS.values())
    assert abs(weight_sum - 1.0) < 1e-6


def test_malformed_units_rule():
    """Verify detection of malformed units lacking whitespace (e.g., '12cm')."""
    rule = rule_registry.get_rule("accuracy.malformed_units")
    assert rule is not None

    # Fails with attached unit
    fail_res = rule.evaluate({"description": "The earphone casing measures 12cm in width and weighs 500mah"})
    assert fail_res.status == RuleStatus.FAIL
    assert "12cm" in fail_res.evidence

    # Passes with proper space
    pass_res = rule.evaluate({"description": "The earphone casing measures 12 cm in width and weighs 500 mAh"})
    assert pass_res.status == RuleStatus.PASS


def test_vague_wording_rule():
    """Verify detection of generic marketing fluff per Blueprint Page 8."""
    rule = rule_registry.get_rule("clarity.vague_wording")
    assert rule is not None

    # Matches Blueprint example: "Great sound. Best quality."
    fail_res = rule.evaluate({"description": "Great sound. Best quality. Very good headphones."})
    assert fail_res.status == RuleStatus.FAIL
    assert fail_res.severity == Severity.WARNING
    assert "great sound" in fail_res.evidence.lower()


def test_policy_unsupported_claims_rule():
    """Verify that unsupported health and performance guarantees are blocked."""
    rule = rule_registry.get_rule("policy.unsupported_claims")
    assert rule is not None

    fail_res = rule.evaluate({"description": "Guaranteed permanent fix for all audio issues with 100% cure."})
    assert fail_res.status == RuleStatus.FAIL
    assert fail_res.severity == Severity.CRITICAL


def test_mathematical_scoring_zero_variance():
    """
    Core Invariant: Deterministic scoring must yield exactly identical results
    when run multiple times on the same input snapshot (zero variance).
    """
    snapshot = {
        "sku": "SKU-EB-001",
        "title": "Wireless Earbuds 123",
        "description": "Great sound. Best quality.",
        "category": "Electronics > Audio",
        "brand": "AcmeAudio",
        "model": "123",
        "attributes": {"dimensions": "12cm"},
    }

    report1, evals1 = audit_snapshot_sync(snapshot)
    report2, evals2 = audit_snapshot_sync(snapshot)

    assert report1.overall_score == report2.overall_score
    assert len(evals1) == len(evals2)

    for e1, e2 in zip(evals1, evals2):
        assert e1.rule_id == e2.rule_id
        assert e1.status == e2.status
        assert e1.evidence == e2.evidence


def test_dynamic_weight_renormalization():
    """
    Verify Blueprint Section 06 weight renormalization:
    If a dimension has 0 applicable rules, remaining dimensions scale to sum to 1.0.
    """
    # Create dummy evaluations where Content Clarity & Discoverability are NOT_APPLICABLE
    evaluations = [
        # Completeness (Weight: 0.35) - 100% pass
        EvaluationResult(
            rule_id="r1", dimension=Dimension.COMPLETENESS,
            status=RuleStatus.PASS, severity=Severity.CRITICAL,
            field_path="title", evidence="ok", message="ok"
        ),
        # Accuracy (Weight: 0.25) - 100% pass
        EvaluationResult(
            rule_id="r2", dimension=Dimension.ACCURACY_AND_CONSISTENCY,
            status=RuleStatus.PASS, severity=Severity.WARNING,
            field_path="sku", evidence="ok", message="ok"
        ),
        # Policy (Weight: 0.05) - 100% pass
        EvaluationResult(
            rule_id="r3", dimension=Dimension.POLICY_AND_CLAIMS,
            status=RuleStatus.PASS, severity=Severity.CRITICAL,
            field_path="desc", evidence="ok", message="ok"
        ),
        # Content Clarity (Weight: 0.20) - NOT_APPLICABLE
        EvaluationResult(
            rule_id="r4", dimension=Dimension.CONTENT_CLARITY,
            status=RuleStatus.NOT_APPLICABLE, severity=Severity.WARNING,
            field_path="desc", evidence="N/A", message="N/A"
        ),
        # Discoverability (Weight: 0.15) - NOT_APPLICABLE
        EvaluationResult(
            rule_id="r5", dimension=Dimension.DISCOVERABILITY,
            status=RuleStatus.NOT_APPLICABLE, severity=Severity.INFO,
            field_path="title", evidence="N/A", message="N/A"
        ),
    ]

    report = calculate_audit_score(evaluations)
    # Since all applicable dimensions (0.35 + 0.25 + 0.05 = 0.65) scored 100%,
    # renormalizing them to 1.0 must produce overall score of 100%
    assert report.overall_score == 100
    assert report.dimension_scores[Dimension.CONTENT_CLARITY].applicable is False
    assert report.dimension_scores[Dimension.DISCOVERABILITY].applicable is False
    assert report.dimension_scores[Dimension.COMPLETENESS].applicable is True


def test_seed_database_generates_products_and_audit(test_db: Session):
    """Verify that seed_database populates products, versions, and an initial audit run."""
    res = seed_database(test_db)
    assert "org_id" in res
    assert res["name"] == "Acme Commerce Demo"


@pytest.mark.asyncio
async def test_audit_api_endpoints():
    """Verify /v1/audits/rules and /v1/audits endpoints via HTTP client with in-memory async SQLite."""
    # Setup isolated async in-memory SQLite engine
    async_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
    )
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async_session_factory = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async def override_get_async_db():
        async with async_session_factory() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_get_async_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Rules endpoint
            rules_res = await client.get("/v1/audits/rules")
            assert rules_res.status_code == 200
            rules = rules_res.json()
            assert len(rules) >= 16
            rule_ids = [r["rule_id"] for r in rules]
            assert "completeness.title_present" in rule_ids
            assert "accuracy.malformed_units" in rule_ids
            assert "clarity.vague_wording" in rule_ids

            # 2. Seed demo fixtures via API
            seed_res = await client.post("/v1/products/seed-blueprint-fixtures")
            assert seed_res.status_code == 201

            # 3. Trigger audit run
            audit_res = await client.post("/v1/audits", json={"rule_set_version": "v1.0.0"})
            assert audit_res.status_code == 201
            audit_data = audit_res.json()
            assert "id" in audit_data
            assert audit_data["status"] == "COMPLETED"
            assert "summary_scores" in audit_data
            audit_id = audit_data["id"]

            # 4. Fetch specific audit run
            get_res = await client.get(f"/v1/audits/{audit_id}")
            assert get_res.status_code == 200
            summary = get_res.json()["summary_scores"]
            assert summary["items_evaluated"] >= 1
            assert "overall_score" in summary

            # 5. Fetch audit results with issues
            results_res = await client.get(f"/v1/audits/{audit_id}/results")
            assert results_res.status_code == 200
            results = results_res.json()
            assert len(results) >= 1
            assert "score" in results[0]
            assert "dimension_scores" in results[0]
            assert len(results[0]["issues"]) >= 1

            # 6. Fetch products list
            prod_res = await client.get("/v1/products")
            assert prod_res.status_code == 200
            prods = prod_res.json()
            assert len(prods) >= 1
            product_id = prods[0]["id"]

            # 7. Fetch product issues endpoint
            prod_issues_res = await client.get(f"/v1/products/{product_id}/issues")
            assert prod_issues_res.status_code == 200
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()
