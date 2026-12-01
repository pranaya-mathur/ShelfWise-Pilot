"""Least-privilege Claude connector scopes — never elevate RBAC; no publish/rollback."""
from __future__ import annotations

from typing import FrozenSet, Iterable, Set

from app.modules.identity.permissions import Permission, permissions_for_role

# Public OAuth scope strings (space-delimited in tokens)
SCOPE_CATALOG_READ = "shelfwise:catalog.read"
SCOPE_INTELLIGENCE_READ = "shelfwise:intelligence.read"
SCOPE_OPTIMIZATION_DRAFT = "shelfwise:optimization.draft"
SCOPE_EXPORT = "shelfwise:export"
SCOPE_MONITORING_READ = "shelfwise:monitoring.read"

ALL_SCOPES: FrozenSet[str] = frozenset(
    {
        SCOPE_CATALOG_READ,
        SCOPE_INTELLIGENCE_READ,
        SCOPE_OPTIMIZATION_DRAFT,
        SCOPE_EXPORT,
        SCOPE_MONITORING_READ,
    }
)

# Explicitly excluded from connector grants
FORBIDDEN_SCOPES: FrozenSet[str] = frozenset(
    {
        "shelfwise:publish",
        "shelfwise:rollback",
        "shelfwise:admin",
        "shelfwise:secrets",
    }
)

SCOPE_TO_PERMISSIONS: dict[str, FrozenSet[Permission]] = {
    SCOPE_CATALOG_READ: frozenset({Permission.CATALOG_READ}),
    SCOPE_INTELLIGENCE_READ: frozenset({Permission.CATALOG_READ}),
    SCOPE_OPTIMIZATION_DRAFT: frozenset({Permission.GENERATION_RUN, Permission.CATALOG_READ}),
    SCOPE_EXPORT: frozenset({Permission.EXPORT_CREATE}),
    SCOPE_MONITORING_READ: frozenset({Permission.CATALOG_READ}),
}

DEFAULT_CLIENT_SCOPES = " ".join(sorted(ALL_SCOPES))


def parse_scopes(raw: str | None) -> Set[str]:
    parts = {p.strip() for p in (raw or "").split() if p.strip()}
    return {p for p in parts if p in ALL_SCOPES and p not in FORBIDDEN_SCOPES}


def intersect_scopes_with_rbac(scopes: Iterable[str], role: str | None) -> Set[str]:
    """OAuth scopes ∩ RBAC — connector cannot elevate role permissions."""
    allowed_perms = permissions_for_role(role)
    out: Set[str] = set()
    for scope in scopes:
        if scope not in ALL_SCOPES or scope in FORBIDDEN_SCOPES:
            continue
        needed = SCOPE_TO_PERMISSIONS.get(scope, frozenset())
        if needed.issubset(allowed_perms):
            out.add(scope)
    return out


def scope_allows(granted: Iterable[str], required: str) -> bool:
    return required in set(granted)
