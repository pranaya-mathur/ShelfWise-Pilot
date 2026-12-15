from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.core.database import Base, sync_engine
from app.core.sentry_init import capture_demo_exception, init_sentry
from app.core.telemetry import TelemetryMiddleware

# Sentry before routers so request integrations wrap the app
_SENTRY_ENABLED = init_sentry(settings)

# Import all models to ensure full registration in SQLAlchemy metadata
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

from app.modules.identity.router import router as workspace_router
from app.modules.identity.auth_router import router as auth_router
from app.modules.audit.router import router as audit_router
from app.modules.audit.seo import router as seo_router
from app.modules.knowledge.router import evidence_router, policy_router, fields_router
from app.modules.monitoring.router import monitoring_router, post_publish_router, analytics_router
from app.modules.catalog.router import catalog_router, products_router
from app.modules.generation.router import router as generation_router
from app.modules.review.router import router as review_router
from app.modules.delivery.router import router as delivery_router
from app.modules.delivery.shopify.router import router as shopify_router
from app.modules.observability.router import router as observability_router
from app.modules.jobs.router import router as jobs_router
from app.modules.acquisition.router import discovery_router, sync_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan:
    - Local/tests: idempotent create_all for fast bootstrap.
    - Staging/production: prefer `alembic upgrade head` for schema changes;
      create_all remains a safety net for missing tables only (no alters).
    """
    if settings.ENVIRONMENT != "local" and "change-this" in (settings.SECRET_KEY or ""):
        raise RuntimeError(
            "SECRET_KEY is still the placeholder value. "
            "Set a strong random SECRET_KEY before running staging/production."
        )
    Base.metadata.create_all(bind=sync_engine)
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url=f"{settings.API_V1_STR}/docs",
    redoc_url=f"{settings.API_V1_STR}/redoc",
    lifespan=lifespan,
)

# Step 8.2: OpenTelemetry Tracing & Correlation Middleware
app.add_middleware(TelemetryMiddleware)

# CORS Middleware for Frontend Dashboard (override via CORS_ORIGINS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.modules.observability.metrics import metrics_registry

# Mount Routers
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(workspace_router, prefix=settings.API_V1_STR)
app.include_router(audit_router, prefix=settings.API_V1_STR)
app.include_router(seo_router, prefix=settings.API_V1_STR)
app.include_router(evidence_router, prefix=settings.API_V1_STR)
app.include_router(policy_router, prefix=settings.API_V1_STR)
app.include_router(fields_router, prefix=settings.API_V1_STR)
app.include_router(monitoring_router, prefix=settings.API_V1_STR)
app.include_router(post_publish_router, prefix=settings.API_V1_STR)
app.include_router(analytics_router, prefix=settings.API_V1_STR)
app.include_router(catalog_router, prefix=settings.API_V1_STR)
app.include_router(products_router, prefix=settings.API_V1_STR)
app.include_router(generation_router, prefix=settings.API_V1_STR)
app.include_router(review_router, prefix=settings.API_V1_STR)
app.include_router(delivery_router, prefix=settings.API_V1_STR)
app.include_router(shopify_router, prefix=settings.API_V1_STR)
app.include_router(observability_router, prefix=settings.API_V1_STR)
app.include_router(jobs_router, prefix=settings.API_V1_STR)
app.include_router(discovery_router, prefix=settings.API_V1_STR)
app.include_router(sync_router, prefix=settings.API_V1_STR)


@app.get("/metrics", tags=["Observability"])
async def root_metrics():
    """Prometheus exposition root endpoint."""
    from fastapi import Response
    return Response(content=metrics_registry.generate_prometheus(), media_type="text/plain")


@app.get("/health", tags=["Health"])
@app.get(f"{settings.API_V1_STR}/health", tags=["Health"])
async def health_check():
    """
    Standard service healthcheck endpoint.
    """
    return {
        "status": "healthy",
        "environment": settings.ENVIRONMENT,
        "project": settings.PROJECT_NAME,
        "version": "1.0.0",
        "sentry_enabled": bool(_SENTRY_ENABLED),
        "sentry_environment": settings.SENTRY_ENVIRONMENT if _SENTRY_ENABLED else None,
    }


@app.post(f"{settings.API_V1_STR}/observability/sentry-demo-trigger", tags=["Observability"])
async def sentry_demo_trigger():
    """
    Controlled demo exception for STRATUM live Sentry proof.
    Disabled unless SENTRY_DEMO_TRIGGER_ENABLED=true. Does not leak DSN/token.
    """
    if not settings.SENTRY_DEMO_TRIGGER_ENABLED:
        raise HTTPException(status_code=404, detail="Not found")
    if not _SENTRY_ENABLED:
        raise HTTPException(status_code=503, detail="Sentry is not configured")
    event_id = capture_demo_exception()
    # Also raise so FastAPI integration records a request error transaction
    raise RuntimeError(
        f"STRATUM_DEMO_CONTROLLED_DEFECT event_id={event_id or 'pending'}"
    )
