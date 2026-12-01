"""Claude-compatible OAuth authorization server (SW-056).

Uses Authlib for S256 PKCE challenge verification — no custom crypto.
"""
from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlencode, urlparse

from authlib.oauth2.rfc7636 import create_s256_code_challenge
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from fastapi import HTTPException

from app.modules.identity.models import Membership, User
from app.modules.identity.security import verify_password
from app.modules.mcp.models import (
    McpOAuthAuthCode,
    McpOAuthClient,
    McpOAuthConsent,
    McpOAuthRefreshToken,
)
from app.modules.mcp.scopes import (
    ALL_SCOPES,
    DEFAULT_CLIENT_SCOPES,
    intersect_scopes_with_rbac,
    parse_scopes,
)
from app.modules.mcp.tokens import (
    create_mcp_access_token,
    hash_token,
    mcp_resource_url,
    new_opaque_token,
    oauth_issuer,
)

logger = logging.getLogger(__name__)

CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def default_redirect_allowlist() -> List[str]:
    raw = settings.MCP_OAUTH_REDIRECT_ALLOWLIST or ""
    items = [x.strip() for x in raw.split(",") if x.strip()]
    if CLAUDE_CALLBACK not in items:
        items.append(CLAUDE_CALLBACK)
    return items


def redirect_uri_allowed(uri: str, client_uris: Sequence[str] | None = None) -> bool:
    if not uri:
        return False
    allow = set(default_redirect_allowlist())
    if client_uris:
        allow.update(client_uris)
    if uri in allow:
        return True
    try:
        parsed = urlparse(uri)
    except Exception:
        return False
    # Loopback redirects (Claude local / Inspector)
    if parsed.scheme in ("http", "https") and parsed.hostname in LOOPBACK_HOSTS:
        return True
    return False


def verify_pkce_s256(*, code_verifier: str, code_challenge: str) -> bool:
    if not code_verifier or not code_challenge:
        return False
    # Authlib S256
    expected = create_s256_code_challenge(code_verifier)
    return secrets.compare_digest(expected, code_challenge)


async def register_client(
    db: AsyncSession,
    *,
    client_name: str = "Claude",
    redirect_uris: List[str],
    token_endpoint_auth_method: str = "none",
    scope: Optional[str] = None,
) -> Dict[str, Any]:
    # DCR: only server allowlist / Claude callback / loopback — never trust client-supplied hosts.
    cleaned = [u for u in redirect_uris if redirect_uri_allowed(u)]
    if not cleaned:
        raise ValueError("No allowed redirect_uris")
    if token_endpoint_auth_method not in ("none", "client_secret_post", "client_secret_basic"):
        raise ValueError("Unsupported token_endpoint_auth_method")
    scopes = parse_scopes(scope or DEFAULT_CLIENT_SCOPES)
    client_id = f"mcp_{secrets.token_urlsafe(18)}"
    secret = None
    secret_hash = None
    if token_endpoint_auth_method != "none":
        secret = new_opaque_token(24)
        secret_hash = hash_token(secret)
    row = McpOAuthClient(
        client_id=client_id,
        client_secret_hash=secret_hash,
        client_name=client_name[:255],
        redirect_uris=cleaned,
        token_endpoint_auth_method=token_endpoint_auth_method,
        scope=" ".join(sorted(scopes)) or DEFAULT_CLIENT_SCOPES,
        registration_type="dcr",
        is_active=True,
    )
    db.add(row)
    await db.flush()
    out: Dict[str, Any] = {
        "client_id": client_id,
        "client_name": row.client_name,
        "redirect_uris": cleaned,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": token_endpoint_auth_method,
        "scope": row.scope,
        "client_id_issued_at": int(datetime.now(timezone.utc).timestamp()),
    }
    if secret:
        out["client_secret"] = secret
    return out


async def get_client(db: AsyncSession, client_id: str) -> Optional[McpOAuthClient]:
    return (
        await db.execute(
            select(McpOAuthClient).where(
                McpOAuthClient.client_id == client_id,
                McpOAuthClient.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()


async def issue_authorization_code(
    db: AsyncSession,
    *,
    client: McpOAuthClient,
    user: User,
    org_id: uuid.UUID,
    role: str,
    redirect_uri: str,
    scope: str,
    code_challenge: str,
    code_challenge_method: str,
    resource: Optional[str] = None,
) -> str:
    if code_challenge_method != "S256":
        raise ValueError("code_challenge_method must be S256")
    registered = list(client.redirect_uris or [])
    if redirect_uri not in registered or not redirect_uri_allowed(redirect_uri, registered):
        raise ValueError("redirect_uri not allowed")
    requested = parse_scopes(scope) or parse_scopes(client.scope)
    granted = intersect_scopes_with_rbac(requested, role)
    if not granted:
        raise ValueError("No scopes granted after RBAC intersection")
    expected_resource = mcp_resource_url()
    if resource and resource.rstrip("/") != expected_resource.rstrip("/"):
        raise ValueError("resource audience mismatch")

    raw_code = new_opaque_token(32)
    row = McpOAuthAuthCode(
        code_hash=hash_token(raw_code),
        client_id=client.client_id,
        user_id=user.id,
        org_id=org_id,
        redirect_uri=redirect_uri,
        scope=" ".join(sorted(granted)),
        code_challenge=code_challenge,
        code_challenge_method="S256",
        resource=resource or expected_resource,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        role=role,
    )
    db.add(row)
    consent = McpOAuthConsent(
        user_id=user.id,
        org_id=org_id,
        client_id=client.client_id,
        scope=row.scope,
    )
    db.add(consent)
    await db.flush()
    return raw_code


async def authenticate_user(db: AsyncSession, email: str, password: str) -> User:
    user = (
        await db.execute(select(User).where(User.email == email.lower().strip()))
    ).scalar_one_or_none()
    if not user or not user.password_hash or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.status != "active":
        raise HTTPException(status_code=403, detail="User account is not active")
    return user


async def resolve_membership(
    db: AsyncSession, user_id: uuid.UUID, org_id: Optional[uuid.UUID]
) -> Membership:
    q = select(Membership).where(
        Membership.user_id == user_id,
        Membership.status == "active",
    )
    if org_id:
        q = q.where(Membership.org_id == org_id)
    rows = list((await db.execute(q)).scalars().all())
    if not rows:
        raise ValueError("No active organization membership")
    if org_id:
        return rows[0]
    # Explicit active org required when multiple — pick first deterministic for local;
    # production clients should pass org_id.
    if len(rows) > 1 and settings.ENVIRONMENT != "local":
        raise ValueError("org_id required when user has multiple memberships")
    return rows[0]


async def exchange_code_for_tokens(
    db: AsyncSession,
    *,
    client_id: str,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    resource: Optional[str] = None,
) -> Dict[str, Any]:
    client = await get_client(db, client_id)
    if not client:
        raise ValueError("invalid_client")
    row = (
        await db.execute(
            select(McpOAuthAuthCode).where(McpOAuthAuthCode.code_hash == hash_token(code))
        )
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if not row or row.consumed_at is not None:
        raise ValueError("invalid_grant")
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if exp < now:
        raise ValueError("invalid_grant")
    if row.client_id != client_id or row.redirect_uri != redirect_uri:
        raise ValueError("invalid_grant")
    if not verify_pkce_s256(code_verifier=code_verifier, code_challenge=row.code_challenge):
        raise ValueError("invalid_grant")
    if resource and row.resource and resource.rstrip("/") != row.resource.rstrip("/"):
        raise ValueError("invalid_target")

    row.consumed_at = now
    access = create_mcp_access_token(
        user_id=row.user_id,
        org_id=row.org_id,
        role=row.role,
        client_id=client_id,
        scopes=row.scope,
    )
    refresh_raw = new_opaque_token(40)
    refresh = McpOAuthRefreshToken(
        token_hash=hash_token(refresh_raw),
        client_id=client_id,
        user_id=row.user_id,
        org_id=row.org_id,
        scope=row.scope,
        role=row.role,
        resource=row.resource,
        expires_at=now + timedelta(days=settings.MCP_REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(refresh)
    await db.flush()
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": settings.MCP_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "refresh_token": refresh_raw,
        "scope": row.scope,
    }


async def refresh_tokens(
    db: AsyncSession,
    *,
    client_id: str,
    refresh_token: str,
) -> Dict[str, Any]:
    client = await get_client(db, client_id)
    if not client:
        raise ValueError("invalid_client")
    row = (
        await db.execute(
            select(McpOAuthRefreshToken).where(
                McpOAuthRefreshToken.token_hash == hash_token(refresh_token)
            )
        )
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if not row or row.revoked_at is not None:
        raise ValueError("invalid_grant")
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if exp < now:
        raise ValueError("invalid_grant")
    if row.client_id != client_id:
        raise ValueError("invalid_grant")
    # Rotate refresh token
    row.revoked_at = now
    access = create_mcp_access_token(
        user_id=row.user_id,
        org_id=row.org_id,
        role=row.role,
        client_id=client_id,
        scopes=row.scope,
    )
    new_raw = new_opaque_token(40)
    db.add(
        McpOAuthRefreshToken(
            token_hash=hash_token(new_raw),
            client_id=client_id,
            user_id=row.user_id,
            org_id=row.org_id,
            scope=row.scope,
            role=row.role,
            resource=row.resource,
            expires_at=now + timedelta(days=settings.MCP_REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    await db.flush()
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": settings.MCP_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "refresh_token": new_raw,
        "scope": row.scope,
    }


async def revoke_token(db: AsyncSession, token: str) -> None:
    """Revoke refresh token if matched; access tokens are short-lived JWTs (session invalidation via refresh)."""
    row = (
        await db.execute(
            select(McpOAuthRefreshToken).where(
                McpOAuthRefreshToken.token_hash == hash_token(token)
            )
        )
    ).scalar_one_or_none()
    if row and row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        await db.flush()


def build_authorize_redirect(redirect_uri: str, *, code: str, state: Optional[str]) -> str:
    q = {"code": code}
    if state:
        q["state"] = state
    sep = "&" if "?" in redirect_uri else "?"
    return f"{redirect_uri}{sep}{urlencode(q)}"


def authorization_server_metadata() -> Dict[str, Any]:
    iss = oauth_issuer()
    return {
        "issuer": iss,
        "authorization_endpoint": f"{iss}/oauth/authorize",
        "token_endpoint": f"{iss}/oauth/token",
        "registration_endpoint": f"{iss}/oauth/register",
        "revocation_endpoint": f"{iss}/oauth/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
        "scopes_supported": sorted(ALL_SCOPES),
        "resource_indicator_supported": True,
    }


def protected_resource_metadata() -> Dict[str, Any]:
    resource = mcp_resource_url()
    iss = oauth_issuer()
    return {
        "resource": resource,
        "authorization_servers": [iss],
        "scopes_supported": sorted(ALL_SCOPES),
        "bearer_methods_supported": ["header"],
    }
