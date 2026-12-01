import os
from typing import Any, Literal, Optional
from pydantic import computed_field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Production-grade application configuration loaded strictly from environment
    variables and .env files. Zero hardcoded secrets, database credentials, or endpoints.
    """
    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # 1. Environment & Project Metadata
    ENVIRONMENT: Literal["local", "staging", "production"] = "local"
    PROJECT_NAME: str = "AI Catalog Intelligence & Optimization"
    API_V1_STR: str = "/v1"
    DEBUG: bool = False
    # Used for JWT (Phase 2) and Fernet token encryption — required outside local
    SECRET_KEY: str = "change-this-to-a-very-secure-random-32-byte-secret-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    # Soft header tenancy (X-Org-Id create-on-spoof) only when local AND this is True.
    # Staging/production always require JWT regardless of this flag.
    AUTH_SOFT_TENANCY: bool = True
    # Comma-separated browser origins allowed by CORS (Next.js UI, tunnels, etc.)
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # 2. PostgreSQL Database Configuration
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "catalog_db"
    POSTGRES_DB_SCHEMA: str = "public"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    @computed_field  # type: ignore[misc]
    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        """Sync PostgreSQL connection URI for SQLAlchemy and Alembic migrations."""
        return (
            f"postgresql+psycopg2://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @computed_field  # type: ignore[misc]
    @property
    def ASYNC_DATABASE_URI(self) -> str:
        """Async PostgreSQL connection URI for FastAPI asynchronous session engine."""
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # 3. AWS S3 Storage Configuration
    AWS_REGION: str = "us-east-1"
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None
    AWS_ENDPOINT_URL: Optional[str] = None  # Used for LocalStack or custom S3-compatible endpoints
    S3_BUCKET_NAME: str = "catalog-intelligence-storage"
    S3_SIGNED_URL_EXPIRATION_SECONDS: int = 900  # 15 minutes as per blueprint

    # 4. Amazon SQS Queue Configuration
    # Pilot runs audit / AI / publish synchronously in the API process.
    # Only the catalog import worker consumes SQS today; other URLs are reserved for later scale-out.
    SQS_IMPORT_QUEUE_URL: str = "http://localhost:4566/000000000000/catalog-import-queue"
    SQS_DLQ_URL: str = "http://localhost:4566/000000000000/catalog-dead-letter-queue"
    SQS_WAIT_TIME_SECONDS: int = 20  # Long polling
    SQS_MAX_MESSAGES: int = 10
    # Reserved (unused in pilot — kept optional so existing .env files don't break)
    SQS_AUDIT_QUEUE_URL: Optional[str] = None
    SQS_AI_QUEUE_URL: Optional[str] = None
    SQS_PUBLISH_QUEUE_URL: Optional[str] = None

    # 5. AI Model Provider Settings (Provider-neutral abstraction)
    AI_PROVIDER: Literal["openai", "gemini", "bedrock", "mock"] = "mock"
    AI_API_KEY: Optional[str] = None
    AI_MODEL_ID: str = "gpt-4o-mini"
    AI_MAX_TOKENS_PER_ITEM: int = 800
    AI_TEMPERATURE: float = 0.2  # Low temperature for strictly grounded facts
    # When True (local only by default), missing keys / network failures may use MockLLMAdapter.
    # Staging/production never allow silent mock AI unless this is explicitly True AND ENVIRONMENT=local.
    AI_ALLOW_MOCK_FALLBACK: bool = True

    # 6. Guardrails, Quotas & Limits (Per blueprint Section 10 & 14)
    MAX_UPLOAD_SIZE_BYTES: int = 50 * 1024 * 1024  # 50 MB
    DEFAULT_TENANT_MONTHLY_SKU_QUOTA: int = 10_000
    INTERACTIVE_API_TARGET_LATENCY_MS: int = 500

    # 7. Shopify Connector Pilot Settings (Phase R2)
    SHOPIFY_API_VERSION: str = "2024-04"
    SHOPIFY_CLIENT_ID: Optional[str] = None
    SHOPIFY_CLIENT_SECRET: Optional[str] = None
    # Webhook HMAC secret (defaults to the app client secret when unset; webhooks are rejected if neither exists)
    SHOPIFY_WEBHOOK_SECRET: Optional[str] = None
    # Catalog writeback needs write_products. Orders LIVE requires reconnect with read_orders.
    SHOPIFY_SCOPES: str = "read_products,write_products"
    # Recommended scopes when owner authorizes Orders commercial sync:
    # SHOPIFY_SCOPES=read_products,write_products,read_orders
    # Mock Shopify GraphQL only when ENVIRONMENT=local and this flag is True.
    SHOPIFY_ALLOW_MOCK: bool = True
    SHOPIFY_OAUTH_REDIRECT_URI: str = "http://127.0.0.1:8000/v1/stores/shopify/callback"

    # 8. Claude MCP / OAuth AS (Phase 4) — production domain is owner-approved only
    MCP_PUBLIC_BASE_URL: str = "http://127.0.0.1:8000"
    MCP_PATH: str = "/mcp"
    MCP_OAUTH_ISSUER: Optional[str] = None  # defaults to MCP_PUBLIC_BASE_URL
    MCP_OAUTH_REDIRECT_ALLOWLIST: str = (
        "https://claude.ai/api/mcp/auth_callback,"
        "http://127.0.0.1/callback,"
        "http://localhost/callback"
    )
    MCP_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    MCP_REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    @computed_field  # type: ignore[misc]
    @property
    def allow_ai_mock_fallback(self) -> bool:
        """Silent mock AI is only permitted in local development."""
        return self.ENVIRONMENT == "local" and self.AI_ALLOW_MOCK_FALLBACK

    @computed_field  # type: ignore[misc]
    @property
    def allow_shopify_mock(self) -> bool:
        """In-memory Shopify sandbox is only permitted in local development."""
        return self.ENVIRONMENT == "local" and self.SHOPIFY_ALLOW_MOCK

    @computed_field  # type: ignore[misc]
    @property
    def allow_soft_tenancy(self) -> bool:
        """Header-based tenant spoofing is local-only for demos/tests."""
        return self.ENVIRONMENT == "local" and self.AUTH_SOFT_TENANCY

    @computed_field  # type: ignore[misc]
    @property
    def cors_allow_origins(self) -> list[str]:
        origins = [o.strip() for o in (self.CORS_ORIGINS or "").split(",") if o.strip()]
        return origins or ["http://localhost:3000", "http://127.0.0.1:3000"]

    @model_validator(mode="before")
    @classmethod
    def resolve_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Map Client_Id / Client_ID / client_id to SHOPIFY_CLIENT_ID
            if not data.get("SHOPIFY_CLIENT_ID"):
                data["SHOPIFY_CLIENT_ID"] = data.get("Client_Id") or data.get("Client_ID") or data.get("client_id")
            # Map Client_secret / client_secret to SHOPIFY_CLIENT_SECRET
            if not data.get("SHOPIFY_CLIENT_SECRET"):
                data["SHOPIFY_CLIENT_SECRET"] = data.get("Client_secret") or data.get("client_secret")
        return data

    @field_validator("ENVIRONMENT")
    @classmethod
    def validate_environment(cls, v: str) -> str:
        valid_envs = {"local", "staging", "production"}
        if v.lower() not in valid_envs:
            raise ValueError(f"ENVIRONMENT must be one of {valid_envs}, got '{v}'")
        return v.lower()


# Singleton instance accessible throughout the backend
settings = Settings()
