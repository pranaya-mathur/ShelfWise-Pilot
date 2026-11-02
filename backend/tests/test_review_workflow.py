import uuid
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.core.database import Base, get_async_db
from app.main import app
from app.modules.identity.models import Organization
from app.modules.catalog.models import Store, Product, ProductVersion
from app.modules.generation.models import Suggestion
from app.modules.review.models import ReviewDecision, ApprovedChangeset
from app.modules.review.invariants import ChangeSetInvariantEngine


def test_canonical_hash_computation():
    """Verify deterministic SHA-256 canonical hashing regardless of key order."""
    dict1 = {"brand": "Sony", "model": "WH-1000XM5", "specs": {"color": "black", "weight": "250g"}}
    dict2 = {"model": "WH-1000XM5", "specs": {"weight": "250g", "color": "black"}, "brand": "Sony"}

    hash1 = ChangeSetInvariantEngine.compute_canonical_hash(dict1)
    hash2 = ChangeSetInvariantEngine.compute_canonical_hash(dict2)

    assert hash1 == hash2
    assert len(hash1) == 64


def test_construct_applied_patch():
    """Verify applied patch isolates approved fields and applies human edits."""
    proposals = [
        {"field": "title", "proposed_text": "AI Proposed Title"},
        {"field": "description", "proposed_text": "AI Proposed Description"},
    ]

    # Partial approval: title only
    patch_partial = ChangeSetInvariantEngine.construct_applied_patch(
        proposals=proposals,
        approved_fields=["title"],
    )
    assert "title" in patch_partial
    assert "description" not in patch_partial
    assert patch_partial["title"] == "AI Proposed Title"

    # Edit and approve: human tweak applied
    patch_edited = ChangeSetInvariantEngine.construct_applied_patch(
        proposals=proposals,
        approved_fields=["title", "description"],
        custom_edits={"title": "Human Tweaked Title"},
    )
    assert patch_edited["title"] == "Human Tweaked Title"
    assert patch_edited["description"] == "AI Proposed Description"


@pytest.mark.asyncio
async def test_review_decision_approve_all_and_changeset_creation():
    """Verify full approval transitions suggestion to APPROVED and creates ApprovedChangeset."""
    async_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async_session = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_async_db():
        async with async_session() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_get_async_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Seed fixtures & run audit
            await client.post("/v1/products/seed-blueprint-fixtures")
            await client.post("/v1/audits", json={"rule_set_version": "v1.0.0"})

            # 2. Generate suggestions
            gen_res = await client.post(
                "/v1/suggestions/generate",
                json={"max_items": 5, "model_id": "mock-grounded-model", "force_regenerate": True},
            )
            assert gen_res.status_code == 200

            # 3. Get pending suggestion
            sugg_res = await client.get("/v1/suggestions?status=PENDING_REVIEW")
            assert sugg_res.status_code == 200
            suggs = sugg_res.json()
            assert len(suggs) >= 1
            sugg = suggs[0]

            # 4. Approve all fields
            dec_res = await client.post(
                f"/v1/suggestions/{sugg['id']}/decision",
                json={
                    "decision": "APPROVE",
                    "approved_fields": ["title", "description"],
                },
            )
            assert dec_res.status_code == 200
            dec_data = dec_res.json()
            assert dec_data["status"] == "APPROVED"
            assert dec_data["changeset_id"] is not None

            # 5. Query changesets endpoint
            cs_res = await client.get("/v1/changesets?status=PENDING_EXPORT")
            assert cs_res.status_code == 200
            changesets = cs_res.json()
            assert len(changesets) >= 1
            cs = changesets[0]
            assert cs["id"] == dec_data["changeset_id"]
            assert "title" in cs["applied_patch"]
            assert cs["status"] == "PENDING_EXPORT"

            # 6. Verify preflight invariant endpoint
            verify_res = await client.get(f"/v1/changesets/{cs['id']}/verify")
            assert verify_res.status_code == 200
            v_data = verify_res.json()
            assert v_data["is_valid"] is True
            assert v_data["version_drift_detected"] is False
            assert v_data["checksum_match"] is True

            # 7. Query review summary
            sum_res = await client.get("/v1/review/summary")
            assert sum_res.status_code == 200
            summary = sum_res.json()
            assert summary["approved"] >= 1
            assert summary["changesets_pending_export"] >= 1
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()


@pytest.mark.asyncio
async def test_review_decision_partial_approve_and_reject():
    """Verify partial approval and rejection behaviors."""
    async_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async_session = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_async_db():
        async with async_session() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_get_async_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/v1/products/seed-blueprint-fixtures")
            await client.post("/v1/audits", json={"rule_set_version": "v1.0.0"})
            await client.post(
                "/v1/suggestions/generate",
                json={"max_items": 5, "model_id": "mock-grounded-model", "force_regenerate": True},
            )

            sugg_res = await client.get("/v1/suggestions?status=PENDING_REVIEW")
            suggs = sugg_res.json()
            assert len(suggs) >= 2

            sugg1 = suggs[0]
            sugg2 = suggs[1]

            # 1. Partial Approval (Title only)
            partial_res = await client.post(
                f"/v1/suggestions/{sugg1['id']}/decision",
                json={
                    "decision": "APPROVE",
                    "approved_fields": ["title"],
                },
            )
            assert partial_res.status_code == 200
            assert partial_res.json()["status"] == "PARTIALLY_APPROVED"

            # 2. Rejection
            reject_res = await client.post(
                f"/v1/suggestions/{sugg2['id']}/decision",
                json={
                    "decision": "REJECT",
                    "rejection_reason": "Not brand aligned with Spring 2026 guidelines",
                },
            )
            assert reject_res.status_code == 200
            assert reject_res.json()["status"] == "REJECTED"

            # Check review summary
            sum_res = await client.get("/v1/review/summary")
            summary = sum_res.json()
            assert summary["partially_approved"] >= 1
            assert summary["rejected"] >= 1
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()


@pytest.mark.asyncio
async def test_changeset_invariant_detects_version_drift():
    """Verify that when a product snapshot updates, the invariant engine detects drift."""
    async_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async_session = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_async_db():
        async with async_session() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_get_async_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/v1/products/seed-blueprint-fixtures")
            await client.post("/v1/audits", json={"rule_set_version": "v1.0.0"})
            await client.post(
                "/v1/suggestions/generate",
                json={"max_items": 1, "model_id": "mock-grounded-model", "force_regenerate": True},
            )

            sugg_res = await client.get("/v1/suggestions?status=PENDING_REVIEW")
            sugg = sugg_res.json()[0]

            dec_res = await client.post(
                f"/v1/suggestions/{sugg['id']}/decision",
                json={"decision": "APPROVE", "approved_fields": ["title", "description"]},
            )
            changeset_id = dec_res.json()["changeset_id"]

            # Verify initially clean
            v1_res = await client.get(f"/v1/changesets/{changeset_id}/verify")
            assert v1_res.json()["is_valid"] is True

            # Simulate version drift: Add a new version seq=2 with mutated snapshot
            async with async_session() as session:
                prod_stmt = select(Product).where(Product.id == uuid.UUID(sugg["product_id"]))
                p_res = await session.execute(prod_stmt)
                product = p_res.scalar_one()

                v2 = ProductVersion(
                    product_id=product.id,
                    version_seq=2,
                    source_snapshot={"title": "Updated by merchant import", "brand": "Sony", "model": "V2"},
                    checksum="mutated_hash_22222222222222222222222222222222222222222222222222222222",
                    origin="csv_import",
                )
                session.add(v2)
                await session.flush()
                product.current_version_id = v2.id
                await session.commit()

            # Re-verify changeset: must catch version drift and flag STALE_CONFLICT
            v2_res = await client.get(f"/v1/changesets/{changeset_id}/verify")
            assert v2_res.status_code == 200
            v2_data = v2_res.json()
            assert v2_data["is_valid"] is False
            assert v2_data["version_drift_detected"] is True
            assert v2_data["status"] == "STALE_CONFLICT"
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()


@pytest.mark.asyncio
async def test_bulk_decision_api():
    """Verify batch approval API."""
    async_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async_session = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_async_db():
        async with async_session() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_get_async_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/v1/products/seed-blueprint-fixtures")
            await client.post("/v1/audits", json={"rule_set_version": "v1.0.0"})
            await client.post(
                "/v1/suggestions/generate",
                json={"max_items": 5, "model_id": "mock-grounded-model", "force_regenerate": True},
            )

            sugg_res = await client.get("/v1/suggestions?status=PENDING_REVIEW")
            suggs = sugg_res.json()
            assert len(suggs) >= 2
            ids = [s["id"] for s in suggs[:2]]

            bulk_res = await client.post(
                "/v1/suggestions/bulk-decision",
                json={
                    "suggestion_ids": ids,
                    "decision": "APPROVE",
                    "approved_fields": ["title", "description"],
                },
            )
            assert bulk_res.status_code == 200
            bulk_data = bulk_res.json()
            assert bulk_data["status"] == "COMPLETED"
            assert bulk_data["processed_count"] == 2
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await async_engine.dispose()
