"""JSON-RPC MCP protocol handlers for Streamable HTTP (SW-055)."""
from __future__ import annotations

import secrets
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.mcp.context import McpAuthContext
from app.modules.mcp import tools as tool_reg

PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2025-06-18", "2025-03-26", "2024-11-05"})
SERVER_INFO = {"name": "shelfwise-mcp", "title": "ShelfWise MCP", "version": "0.4.0"}


def _ok(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _err(req_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


async def handle_message(
    message: Dict[str, Any],
    *,
    auth: Optional[McpAuthContext],
    session_id: Optional[str],
    db: Optional[AsyncSession] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """
    Process one JSON-RPC message.
    Returns (response_body_or_None, session_id, http_status).
    Notifications → (None, session, 202).
    """
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _err(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request"), session_id, 400

    method = message.get("method")
    req_id = message.get("id")
    params = message.get("params") or {}
    is_notification = "id" not in message

    if method == "initialize":
        new_session = session_id or secrets.token_urlsafe(24)
        client_version = (params or {}).get("protocolVersion") or PROTOCOL_VERSION
        # Echo a mutually supported version; otherwise advertise the server's current version.
        version = client_version if client_version in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": (
                "ShelfWise remote MCP. Tenant is bound from the OAuth access token. "
                "Publish/rollback tools are intentionally unavailable."
            ),
        }
        return _ok(req_id, result), new_session, 200

    if method == "notifications/initialized" or method == "initialized":
        return None, session_id, 202

    if method == "ping":
        if is_notification:
            return None, session_id, 202
        return _ok(req_id, {}), session_id, 200

    if method == "tools/list":
        if auth is None:
            return _err(req_id, -32001, "Unauthorized"), session_id, 401
        return _ok(req_id, {"tools": tool_reg.list_tools()}), session_id, 200

    if method == "tools/call":
        if auth is None:
            return _err(req_id, -32001, "Unauthorized"), session_id, 401
        if db is None:
            return _err(req_id, -32002, "Database session unavailable"), session_id, 500
        name = (params or {}).get("name")
        arguments = (params or {}).get("arguments") or {}
        if not name:
            return _err(req_id, -32602, "Missing tool name"), session_id, 400
        result = await tool_reg.call_tool(str(name), arguments, auth, db)
        return _ok(req_id, result), session_id, 200

    if is_notification:
        return None, session_id, 202

    return _err(req_id, -32601, f"Method not found: {method}"), session_id, 404
