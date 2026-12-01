"""Durable job type -> handler registry (SW-030 + later batches).

A handler receives an open ``AsyncSession`` and the claimed ``DurableJob`` and returns a ``JobOutcome``.
Handlers must be idempotent: the queue is at-least-once and leases can be re-claimed.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.jobs.models import DurableJob


@dataclass
class JobOutcome:
    status: str = "COMPLETED"  # COMPLETED | PARTIAL_SUCCESS | FAILED
    summary: Dict[str, Any] = field(default_factory=dict)
    error_code: Optional[str] = None
    error_message: Optional[str] = None


Handler = Callable[[AsyncSession, DurableJob], Awaitable[JobOutcome]]
_REGISTRY: Dict[str, Handler] = {}


def register(job_type: str):
    def deco(fn: Handler) -> Handler:
        _REGISTRY[job_type] = fn
        return fn

    return deco


def get_handler(job_type: str) -> Optional[Handler]:
    _load_builtin_handlers()
    return _REGISTRY.get(job_type)


_loaded = False


def _load_builtin_handlers() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    # Imported lazily to avoid circular imports at app start-up.
    import app.modules.acquisition.handlers  # noqa: F401
    import app.modules.competitors.handlers  # noqa: F401
    import app.modules.visual.handlers  # noqa: F401
    import app.modules.commercial.handlers  # noqa: F401
    import app.modules.opportunity.handlers  # noqa: F401
    import app.modules.jobs.builtin_handlers  # noqa: F401


def _uuid(value: Any) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None
