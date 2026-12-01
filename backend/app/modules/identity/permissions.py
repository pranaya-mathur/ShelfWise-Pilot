"""
Granular RBAC permission matrix (SW-010).

Roles:
  owner, admin, catalog_manager, reviewer, publisher, viewer

Backend is the authoritative enforcement layer.
Local soft-tenancy (no JWT) remains allowed only when settings.allow_soft_tenancy
is true; JWT-authenticated requests always enforce the role matrix.
"""
from __future__ import annotations

from enum import Enum
from typing import Dict, FrozenSet, Iterable, Optional, Set

from fastapi import Depends, HTTPException, status

from app.core.config import settings
from app.modules.identity.dependencies import AuthContext, get_auth_context


class Permission(str, Enum):
    ORG_ADMIN = "org.admin"
    CATALOG_READ = "catalog.read"
    CATALOG_WRITE = "catalog.write"
    CATALOG_SEED_DEMO = "catalog.seed_demo"
    AUDIT_RUN = "audit.run"
    GENERATION_RUN = "generation.run"
    REVIEW_DECIDE = "review.decide"
    EXPORT_CREATE = "export.create"
    PUBLISH_SHOPIFY = "publish.shopify"
    STORE_CONNECT = "store.connect"


ROLE_PERMISSIONS: Dict[str, FrozenSet[Permission]] = {
    "owner": frozenset(Permission),
    "admin": frozenset(Permission),
    "catalog_manager": frozenset(
        {
            Permission.CATALOG_READ,
            Permission.CATALOG_WRITE,
            Permission.CATALOG_SEED_DEMO,
            Permission.AUDIT_RUN,
            Permission.GENERATION_RUN,
            Permission.REVIEW_DECIDE,
            Permission.EXPORT_CREATE,
            Permission.STORE_CONNECT,
        }
    ),
    "reviewer": frozenset(
        {
            Permission.CATALOG_READ,
            Permission.AUDIT_RUN,
            Permission.GENERATION_RUN,
            Permission.REVIEW_DECIDE,
        }
    ),
    "publisher": frozenset(
        {
            Permission.CATALOG_READ,
            Permission.EXPORT_CREATE,
            Permission.PUBLISH_SHOPIFY,
            Permission.STORE_CONNECT,
        }
    ),
    "viewer": frozenset({Permission.CATALOG_READ}),
}

ROLE_ALIASES: Dict[str, str] = {
    "editor": "catalog_manager",
    "member": "viewer",
    "read_only": "viewer",
}


def normalize_role(role: str | None) -> str:
    raw = (role or "viewer").strip().lower()
    return ROLE_ALIASES.get(raw, raw)


def permissions_for_role(role: str | None) -> Set[Permission]:
    normalized = normalize_role(role)
    return set(ROLE_PERMISSIONS.get(normalized, ROLE_PERMISSIONS["viewer"]))


def role_has_permission(role: str | None, permission: Permission) -> bool:
    return permission in permissions_for_role(role)


def require_permission(*required: Permission):
    """
    FastAPI dependency: JWT callers must hold all permissions.
    Soft-tenancy (local, no JWT) is allowed only when AUTH_SOFT_TENANCY permits it.
    """
    needed: Iterable[Permission] = required

    async def _dependency(
        auth: Optional[AuthContext] = Depends(get_auth_context),
    ) -> Optional[AuthContext]:
        if auth is None:
            if settings.allow_soft_tenancy:
                return None
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        missing = [p.value for p in needed if not role_has_permission(auth.role, p)]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Insufficient permissions for role '{normalize_role(auth.role)}'. "
                    f"Missing: {', '.join(missing)}"
                ),
            )
        return auth

    return _dependency
