"""MCP access-token JWT helpers (audience-bound; no soft tenancy)."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import jwt

from app.core.config import settings

ALGORITHM = "HS256"
TOKEN_TYP = "mcp_access"


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def new_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def mcp_resource_url() -> str:
    base = (settings.MCP_PUBLIC_BASE_URL or "http://127.0.0.1:8000").rstrip("/")
    path = settings.MCP_PATH or "/mcp"
    if not path.startswith("/"):
        path = "/" + path
    return f"{base}{path}"


def oauth_issuer() -> str:
    return (settings.MCP_OAUTH_ISSUER or settings.MCP_PUBLIC_BASE_URL or "http://127.0.0.1:8000").rstrip("/")


def create_mcp_access_token(
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    role: str,
    client_id: str,
    scopes: str,
    expires_minutes: Optional[int] = None,
) -> str:
    now = datetime.now(timezone.utc)
    exp_m = expires_minutes if expires_minutes is not None else settings.MCP_ACCESS_TOKEN_EXPIRE_MINUTES
    payload: Dict[str, Any] = {
        "typ": TOKEN_TYP,
        "sub": str(user_id),
        "org_id": str(org_id),
        "role": role,
        "client_id": client_id,
        "scope": scopes,
        "aud": mcp_resource_url(),
        "iss": oauth_issuer(),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=exp_m)).timestamp()),
        "jti": secrets.token_urlsafe(16),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_mcp_access_token(token: str) -> Dict[str, Any]:
    payload = jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[ALGORITHM],
        audience=mcp_resource_url(),
        issuer=oauth_issuer(),
    )
    if payload.get("typ") != TOKEN_TYP:
        raise jwt.InvalidTokenError("Not an MCP access token")
    return payload
