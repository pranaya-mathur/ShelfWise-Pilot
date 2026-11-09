import os
import pytest
from app.core.config import Settings


def test_default_settings():
    """Verify that default settings instantiate with expected properties."""
    cfg = Settings(
        POSTGRES_SERVER="db.example.com",
        POSTGRES_PORT=5432,
        POSTGRES_USER="testuser",
        POSTGRES_PASSWORD="testpassword",
        POSTGRES_DB="testdb",
        ENVIRONMENT="local",
    )
    assert cfg.PROJECT_NAME == "AI Catalog Intelligence & Optimization"
    assert cfg.API_V1_STR == "/v1"
    assert cfg.ENVIRONMENT == "local"
    assert cfg.SQLALCHEMY_DATABASE_URI == "postgresql+psycopg2://testuser:testpassword@db.example.com:5432/testdb"
    assert cfg.ASYNC_DATABASE_URI == "postgresql+asyncpg://testuser:testpassword@db.example.com:5432/testdb"
    assert cfg.MAX_UPLOAD_SIZE_BYTES == 50 * 1024 * 1024  # 50MB
    assert cfg.S3_SIGNED_URL_EXPIRATION_SECONDS == 900  # 15 minutes


from pydantic import ValidationError

def test_invalid_environment():
    """Ensure that invalid environment names are rejected by Literal validation."""
    with pytest.raises(ValidationError):
        Settings(ENVIRONMENT="invalid_env")


def test_mock_fallback_only_in_local():
    """Silent AI/Shopify mocks are gated to ENVIRONMENT=local."""
    local = Settings(
        ENVIRONMENT="local",
        AI_ALLOW_MOCK_FALLBACK=True,
        SHOPIFY_ALLOW_MOCK=True,
    )
    assert local.allow_ai_mock_fallback is True
    assert local.allow_shopify_mock is True

    staging = Settings(
        ENVIRONMENT="staging",
        AI_ALLOW_MOCK_FALLBACK=True,
        SHOPIFY_ALLOW_MOCK=True,
    )
    assert staging.allow_ai_mock_fallback is False
    assert staging.allow_shopify_mock is False

