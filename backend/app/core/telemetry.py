import time
import uuid
from typing import Optional, Tuple
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.logging import (
    logger,
    correlation_id_ctx,
    tenant_id_ctx,
)
from app.modules.observability.metrics import metrics_registry


def parse_or_generate_traceparent(header_val: Optional[str]) -> Tuple[str, str]:
    """
    Parses W3C traceparent header: 'version-trace_id-parent_id-trace_flags'.
    If invalid or absent, generates a valid W3C trace context.
    """
    if header_val and header_val.startswith("00-") and len(header_val.split("-")) == 4:
        parts = header_val.split("-")
        return parts[1], parts[2]
    trace_id = uuid.uuid4().hex
    span_id = uuid.uuid4().hex[:16]
    return trace_id, span_id


class TelemetryMiddleware(BaseHTTPMiddleware):
    """
    Step 8.2: OpenTelemetry Tracing & Correlation Middleware.
    Extracts/injects W3C trace context, correlation ID, measures latency,
    records operational metrics, and emits structured JSON access logs.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # 1. Correlation & Trace Context Resolution
        correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        traceparent_raw = request.headers.get("traceparent")
        trace_id, span_id = parse_or_generate_traceparent(traceparent_raw)

        # Contextvars
        token_cid = correlation_id_ctx.set(correlation_id)

        # Tenant Context (X-Tenant-ID header if provided)
        tenant_header = request.headers.get("X-Tenant-ID")
        token_tid = tenant_id_ctx.set(tenant_header or "")

        start_time = time.perf_counter()

        try:
            response = await call_next(request)
            duration_ms = (time.perf_counter() - start_time) * 1000.0

            # Attach headers to response
            response.headers["X-Correlation-ID"] = correlation_id
            response.headers["traceparent"] = f"00-{trace_id}-{span_id}-01"
            response.headers["Server-Timing"] = f"total;dur={duration_ms:.2f}"

            # Record metrics
            metrics_registry.record_http_request(
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
            )

            # Emit structured JSON log
            logger.info(
                f"{request.method} {request.url.path} -> {response.status_code} ({duration_ms:.2f}ms)",
                extra={
                    "duration_ms": duration_ms,
                    "http_method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                },
            )

            return response
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            metrics_registry.record_http_request(
                method=request.method,
                path=request.url.path,
                status_code=500,
                duration_ms=duration_ms,
            )
            logger.error(
                f"Unhandled exception during {request.method} {request.url.path}: {exc}",
                exc_info=True,
                extra={
                    "duration_ms": duration_ms,
                    "http_method": request.method,
                    "path": request.url.path,
                    "status_code": 500,
                },
            )
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=500,
                content={"detail": f"{type(exc).__name__}: {str(exc)}"},
                headers={
                    "X-Correlation-ID": correlation_id,
                    "traceparent": f"00-{trace_id}-{span_id}-01",
                    "Server-Timing": f"total;dur={duration_ms:.2f}",
                },
            )
        finally:
            correlation_id_ctx.reset(token_cid)
            tenant_id_ctx.reset(token_tid)

