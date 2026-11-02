import pytest
import uuid
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_async_db
from app.modules.observability.metrics import metrics_registry


@pytest.fixture(autouse=True)
def reset_metrics():
    """Resets metrics for isolation."""
    metrics_registry.latencies_ms.clear()
    metrics_registry.request_counts.clear()
    metrics_registry.status_counts.clear()


@pytest.mark.asyncio
async def test_telemetry_headers_and_correlation_propagation():
    """Verify X-Correlation-ID, W3C traceparent, and Server-Timing injection."""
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
            # 1. Without correlation ID header (server should generate)
            res1 = await client.get("/v1/health")
            assert res1.status_code == 200
            assert "x-correlation-id" in res1.headers
            assert "traceparent" in res1.headers
            assert "server-timing" in res1.headers
            assert res1.headers["traceparent"].startswith("00-")

            # 2. With client-supplied correlation ID
            custom_cid = f"test-cid-{uuid.uuid4().hex[:8]}"
            res2 = await client.get("/v1/health", headers={"X-Correlation-ID": custom_cid})
            assert res2.status_code == 200
            assert res2.headers["x-correlation-id"] == custom_cid
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_system_readiness_probe():
    """Verify /v1/observability/readiness self-diagnostic checks."""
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
            res = await client.get("/v1/observability/readiness")
            assert res.status_code == 200
            data = res.json()
            assert data["status"] == "READY"
            assert "checks" in data
            checks = data["checks"]
            assert checks["database"]["status"] == "UP"
            assert checks["rules_engine"]["status"] == "UP"
            assert checks["rules_engine"]["rules_loaded"] >= 16
            assert checks["rules_engine"]["dimensions_count"] == 5
            assert checks["encryption"]["status"] == "UP"
            assert checks["storage"]["status"] == "UP"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_metrics_and_stats_endpoints():
    """Verify operational stats and Prometheus format output."""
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
            # Generate a few requests
            await client.get("/v1/health")
            await client.get("/v1/health")

            # Check stats
            stats_res = await client.get("/v1/observability/stats")
            assert stats_res.status_code == 200
            stats = stats_res.json()
            assert stats["http"]["total_requests"] >= 2
            assert "p50" in stats["http"]["latencies_ms"]

            # Check prometheus exposition
            prom_res = await client.get("/metrics")
            assert prom_res.status_code == 200
            assert "shelfwise_http_requests_total" in prom_res.text
            assert "shelfwise_http_latency_ms" in prom_res.text
    finally:
        app.dependency_overrides.clear()
