"""MCP request context — tenant bound from token, never from tool args."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import FrozenSet, Optional

from fastapi import HTTPException, Request

from app.modules.mcp.scopes import parse_scopes
from app.modules.mcp.tokens import decode_mcp_access_token


@dataclass(frozen=True)
class McpAuthContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: str
    client_id: str
    scopes: FrozenSet[str]
    correlation_id: str


def extract_bearer(request: Request) -> Optional[str]:
    auth = request.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def require_mcp_auth(request: Request) -> McpAuthContext:
    token = extract_bearer(request)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="MCP authentication required",
            headers={"WWW-Authenticate": www_authenticate_header()},
        )
    try:
        payload = decode_mcp_access_token(token)
    except Exception as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired MCP access token",
            headers={"WWW-Authenticate": "Bearer error=\"invalid_token\""},
        ) from exc
    scopes = frozenset(parse_scopes(payload.get("scope") or ""))
    corr = request.headers.get("X-Correlation-Id") or payload.get("jti") or str(uuid.uuid4())
    return McpAuthContext(
        user_id=uuid.UUID(str(payload["sub"])),
        org_id=uuid.UUID(str(payload["org_id"])),
        role=str(payload.get("role") or "viewer"),
        client_id=str(payload.get("client_id") or ""),
        scopes=scopes,
        correlation_id=str(corr),
    )


def www_authenticate_header() -> str:
    from app.modules.mcp.tokens import oauth_issuer

    return (
        f'Bearer FAKESECRET_g3h4i5j6k7l8m9n0o1p2="{oauth_issuer()}/.well-known/oauth-protected-resource"'
    )
