"""Streamable HTTP MCP endpoint (SW-055)."""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_db
from app.modules.mcp.context import extract_bearer, require_mcp_auth, www_authenticate_header
from app.modules.mcp.protocol import handle_message
from app.modules.mcp.tokens import mcp_resource_url

logger = logging.getLogger(__name__)

router = APIRouter(tags=["mcp"])


def _origin_allowed(origin: Optional[str]) -> bool:
    if not origin:
        return True  # non-browser clients
    allowed = set(settings.cors_allow_origins)
    # Claude / connector origins may not be in CORS list; allow https://claude.ai
    if origin.rstrip("/") in {o.rstrip("/") for o in allowed}:
        return True
    if origin.startswith("https://claude.ai") or origin.startswith("https://claude.com"):
        return True
    if settings.ENVIRONMENT == "local" and (
        origin.startswith("http://127.0.0.1") or origin.startswith("http://localhost")
    ):
        return True
    return False


@router.get("/mcp/health")
async def mcp_health():
    return {
        "status": "ok",
        "transport": "streamable_http",
        "resource": mcp_resource_url(),
        "tools_registered": 16,
        "note": "Sixteen governed tools registered; async ops return durable job_ids.",
    }


@router.get("/mcp")
async def mcp_get_probe():
    """GET on MCP endpoint — no SSE stream required for Batch B; advertise JSON mode."""
    return JSONResponse(
        {
            "error": "Use POST with JSON-RPC for Streamable HTTP",
            "resource": mcp_resource_url(),
        },
        status_code=405,
        headers={"Allow": "POST"},
    )


@router.post("/mcp")
async def mcp_post(
    request: Request,
    response: Response,
    origin: Optional[str] = Header(default=None, alias="Origin"),
    mcp_session_id: Optional[str] = Header(default=None, alias="Mcp-Session-Id"),
    mcp_protocol_version: Optional[str] = Header(default=None, alias="MCP-Protocol-Version"),
    db: AsyncSession = Depends(get_async_db),
):
    if not _origin_allowed(origin):
        return JSONResponse({"error": "Origin not allowed"}, status_code=403)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
            status_code=400,
        )

    auth = None
    token = extract_bearer(request)
    method = body.get("method") if isinstance(body, dict) else None
    # initialize may proceed without auth (capability probe); tools require auth
    if token or method in ("tools/list", "tools/call"):
        try:
            auth = require_mcp_auth(request)
        except Exception as exc:
            from fastapi import HTTPException

            if isinstance(exc, HTTPException):
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": body.get("id") if isinstance(body, dict) else None,
                        "error": {"code": -32001, "message": "Unauthorized"},
                    },
                    status_code=401,
                    headers={"WWW-Authenticate": www_authenticate_header()},
                )
            raise

    result, session_id, status = await handle_message(
        body if isinstance(body, dict) else {},
        auth=auth,
        session_id=mcp_session_id,
        db=db,
    )

    headers: Dict[str, str] = {}
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    if mcp_protocol_version:
        headers["MCP-Protocol-Version"] = mcp_protocol_version

    if result is None:
        return Response(status_code=202, headers=headers)

    return JSONResponse(result, status_code=status if status != 401 else 401, headers=headers)
