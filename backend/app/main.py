from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.core.database import Base, sync_engine
from app.core.telemetry import TelemetryMiddleware

# Import all models to ensure full registration in SQLAlchemy metadata
import app.modules.identity.models  # noqa: F401
import app.modules.catalog.models   # noqa: F401
import app.modules.audit.models     # noqa: F401
import app.modules.generation.models  # noqa: F401
import app.modules.review.models      # noqa: F401
import app.modules.delivery.models    # noqa: F401
import app.modules.delivery.shopify.models  # noqa: F401

from app.modules.identity.router import router as workspace_router
from app.modules.audit.router import router as audit_router
from app.modules.catalog.router import catalog_router, products_router
from app.modules.generation.router import router as generation_router
from app.modules.review.router import router as review_router
from app.modules.delivery.router import router as delivery_router
from app.modules.delivery.shopify.router import router as shopify_router
from app.modules.observability.router import router as observability_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan context manager:
    Idempotently creates all relational database tables across all Blueprint phases.
    """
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

# CORS Middleware for Frontend Dashboard
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.modules.observability.metrics import metrics_registry

# Mount Routers
app.include_router(workspace_router, prefix=settings.API_V1_STR)
app.include_router(audit_router, prefix=settings.API_V1_STR)
app.include_router(catalog_router, prefix=settings.API_V1_STR)
app.include_router(products_router, prefix=settings.API_V1_STR)
app.include_router(generation_router, prefix=settings.API_V1_STR)
app.include_router(review_router, prefix=settings.API_V1_STR)
app.include_router(delivery_router, prefix=settings.API_V1_STR)
app.include_router(shopify_router, prefix=settings.API_V1_STR)
app.include_router(observability_router, prefix=settings.API_V1_STR)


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
    }
