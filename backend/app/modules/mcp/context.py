"""MCP request context — tenant bound from token, never from tool args.

CLOSE-003: every authenticated tool call re-validates live membership/role/org
status rather than trusting JWT-embedded role alone.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import FrozenSet, Optional

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import Membership, Organization, User
from app.modules.mcp.scopes import intersect_scopes_with_rbac, parse_scopes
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


def www_authenticate_header() -> str:
    from app.modules.mcp.tokens import oauth_issuer

    return (
        f'Bearer FAKESECRET_g3h4i5j6k7l8m9n0o1p2="{oauth_issuer()}/.well-known/oauth-protected-resource"'
    )


def require_mcp_auth(request: Request) -> McpAuthContext:
    """JWT decode only — prefer ``require_mcp_auth_live`` for business tools."""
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
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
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


async def require_mcp_auth_live(request: Request, db: AsyncSession) -> McpAuthContext:
    """Decode token then enforce current user/membership/org authorization."""
    base = require_mcp_auth(request)
    live = await enforce_live_membership(
        db,
        user_id=base.user_id,
        org_id=base.org_id,
        client_id=base.client_id,
        token_scopes=base.scopes,
        correlation_id=base.correlation_id,
    )
    return live


async def enforce_live_membership(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    client_id: str,
    token_scopes: FrozenSet[str] | set[str],
    correlation_id: Optional[str] = None,
) -> McpAuthContext:
    """Reject revoked users/orgs/memberships and shrink scopes to current RBAC."""
    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if not user or user.status != "active":
        raise HTTPException(
            status_code=401,
            detail="User inactive or revoked",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )

    org = (
        await db.execute(select(Organization).where(Organization.id == org_id))
    ).scalar_one_or_none()
    if not org or org.status != "active":
        raise HTTPException(
            status_code=401,
            detail="Organization inactive or revoked",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )

    membership = (
        await db.execute(
            select(Membership).where(
                Membership.user_id == user_id,
                Membership.org_id == org_id,
                Membership.status == "active",
            )
        )
    ).scalar_one_or_none()
    if not membership:
        raise HTTPException(
            status_code=401,
            detail="Membership revoked",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )

    # Current role wins over JWT-embedded role (handles downgrades).
    current_role = membership.role
    live_scopes = frozenset(intersect_scopes_with_rbac(token_scopes, current_role))
    return McpAuthContext(
        user_id=user_id,
        org_id=org_id,
        role=current_role,
        client_id=client_id,
        scopes=live_scopes,
        correlation_id=correlation_id or str(uuid.uuid4()),
    )
