"""Standard MCP tool response envelope (SW-057)."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from app.modules.mcp.context import McpAuthContext


def envelope(
    *,
    auth: McpAuthContext,
    status: str,
    data: Any = None,
    warnings: Optional[List[str]] = None,
    job_id: Optional[str] = None,
    provenance: str = "shelfwise_service",
    freshness: Any = None,
    coverage: Any = None,
    confidence: Any = None,
    pagination: Any = None,
    app_links: Optional[Dict[str, str]] = None,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    payload = {
        "status": status,
        "org_id": str(auth.org_id),
        "provenance": provenance,
        "freshness": freshness,
        "coverage": coverage,
        "confidence": confidence,
        "warnings": warnings or [],
        "job_id": job_id,
        "pagination": pagination,
        "app_links": app_links or {"workspace": "/"},
        "correlation_id": auth.correlation_id,
        "data": data,
        "error": error,
    }
    text = json.dumps({k: v for k, v in payload.items() if k != "data" or data is not None}, default=str)[:8000]
    return {
        "content": [{"type": "text", "text": text}],
        # Unavailable is an honest empty/limited result, not a tool execution failure.
        "isError": status in ("error", "forbidden"),
        "structuredContent": payload,
    }
