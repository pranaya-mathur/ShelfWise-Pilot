"""Sentry SDK bootstrap for ShelfWise (STRATUM demonstration).

DSN and auth tokens come only from environment / gitignored local config.
Never log the DSN or auth token.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("shelfwise.sentry")


def init_sentry(settings) -> bool:
    """Initialize Sentry if SENTRY_DSN is set. Returns True when enabled."""
    dsn = (getattr(settings, "SENTRY_DSN", None) or "").strip()
    if not dsn:
        logger.info("Sentry disabled (SENTRY_DSN unset)")
        return False

    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration
    except ImportError:
        logger.warning("sentry-sdk not installed; Sentry disabled")
        return False

    environment = (getattr(settings, "SENTRY_ENVIRONMENT", None) or "staging").strip() or "staging"
    release = (getattr(settings, "SENTRY_RELEASE", None) or "").strip() or None
    traces = float(getattr(settings, "SENTRY_TRACES_SAMPLE_RATE", 0.0) or 0.0)

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release,
        traces_sample_rate=max(0.0, min(traces, 1.0)),
        send_default_pii=False,
        integrations=[
            StarletteIntegration(transaction_style="endpoint"),
            FastApiIntegration(transaction_style="endpoint"),
        ],
    )
    logger.info("Sentry enabled env=%s release=%s", environment, release or "unset")
    return True


def capture_demo_exception(message: Optional[str] = None) -> Optional[str]:
    """Raise+capture a controlled demo exception; return event id if available."""
    import sentry_sdk

    err = RuntimeError(message or "STRATUM_DEMO_CONTROLLED_DEFECT: intentional ShelfWise demo exception")
    event_id = sentry_sdk.capture_exception(err)
    sentry_sdk.flush(timeout=5)
    return event_id
