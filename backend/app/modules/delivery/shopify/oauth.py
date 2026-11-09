"""Shopify OAuth helpers: shop validation, signed state, HMAC verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time
import uuid
from typing import Dict, Mapping, Optional, Tuple
from urllib.parse import urlencode

from app.core.config import settings

_SHOP_DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9\-]*\.myshopify\.com$")
_STATE_MAX_AGE_SECONDS = 15 * 60


def normalize_shop_domain(shop: str) -> str:
    clean = (shop or "").strip().lower()
    clean = clean.replace("https://", "").replace("http://", "").split("/")[0]
    if clean.endswith(".myshopify.com") is False and "." not in clean:
        clean = f"{clean}.myshopify.com"
    return clean


def validate_shop_domain(shop: str) -> str:
    clean = normalize_shop_domain(shop)
    if not _SHOP_DOMAIN_RE.match(clean):
        raise ValueError(
            f"Invalid Shopify shop domain '{shop}'. Expected format: your-store.myshopify.com"
        )
    return clean


def _state_secret() -> bytes:
    material = (
        settings.SHOPIFY_CLIENT_SECRET
        or settings.SECRET_KEY
        or "shelfwise-local-oauth-state"
    )
    return material.encode("utf-8")


def build_oauth_state(*, org_id: uuid.UUID, shop_domain: str) -> str:
    """
    Signed opaque state binding the OAuth round-trip to org + shop.
    Format (urlsafe base64): org_id|shop|ts|nonce|sig
    """
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex[:16]
    body = f"{org_id}|{shop_domain}|{ts}|{nonce}"
    sig = hmac.new(_state_secret(), body.encode("utf-8"), hashlib.sha256).hexdigest()
    raw = f"{body}|{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("utf-8")


def verify_oauth_state(state: str) -> Tuple[uuid.UUID, str]:
    if not state:
        raise ValueError("Missing OAuth state parameter")
    try:
        decoded = base64.urlsafe_b64decode(state.encode("utf-8")).decode("utf-8")
        org_s, shop, ts_s, nonce, sig = decoded.split("|", 4)
    except Exception as exc:
        raise ValueError("Malformed OAuth state") from exc

    body = f"{org_s}|{shop}|{ts_s}|{nonce}"
    expected = hmac.new(_state_secret(), body.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise ValueError("OAuth state signature mismatch")

    try:
        ts = int(ts_s)
    except ValueError as exc:
        raise ValueError("Invalid OAuth state timestamp") from exc

    if abs(int(time.time()) - ts) > _STATE_MAX_AGE_SECONDS:
        raise ValueError("OAuth state expired — restart connect from ShelfWise")

    shop_clean = validate_shop_domain(shop)
    return uuid.UUID(org_s), shop_clean


def verify_shopify_callback_hmac(
    query_params: Mapping[str, str],
    *,
    client_secret: Optional[str] = None,
) -> bool:
    """
    Validates Shopify OAuth callback HMAC per Shopify docs.
    Uses all query params except hmac/signature, sorted, joined with '&'.
    """
    secret = client_secret or settings.SHOPIFY_CLIENT_SECRET
    if not secret:
        return False

    received = query_params.get("hmac")
    if not received:
        return False

    pairs = []
    for key in sorted(query_params.keys()):
        if key in {"hmac", "signature"}:
            continue
        pairs.append(f"{key}={query_params[key]}")
    message = "&".join(pairs)
    digest = hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(digest, received)


def build_authorize_url(*, shop_domain: str, state: str) -> str:
    params = {
        "client_id": settings.SHOPIFY_CLIENT_ID or "",
        "scope": settings.SHOPIFY_SCOPES,
        "redirect_uri": settings.SHOPIFY_OAUTH_REDIRECT_URI,
        "state": state,
    }
    return f"https://{shop_domain}/admin/oauth/authorize?{urlencode(params)}"


def is_placeholder_token(token: Optional[str]) -> bool:
    if not token:
        return True
    return token.startswith("mock_") or token.startswith("pending_oauth_")


def compute_callback_hmac_for_tests(
    query_params: Dict[str, str],
    *,
    client_secret: str,
) -> str:
    """Test helper to mint a valid Shopify-style callback HMAC."""
    pairs = []
    for key in sorted(query_params.keys()):
        if key in {"hmac", "signature"}:
            continue
        pairs.append(f"{key}={query_params[key]}")
    message = "&".join(pairs)
    return hmac.new(
        client_secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
