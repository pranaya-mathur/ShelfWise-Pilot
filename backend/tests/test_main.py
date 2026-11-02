import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app
from app.core.config import settings


@pytest.mark.asyncio
async def test_health_check_endpoint():
    """Verify that /health and /v1/health endpoints return 200 and valid schema."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["environment"] == settings.ENVIRONMENT
        assert data["project"] == settings.PROJECT_NAME
        assert data["version"] == "1.0.0"

        v1_response = await client.get(f"{settings.API_V1_STR}/health")
        assert v1_response.status_code == 200
        assert v1_response.json() == data
