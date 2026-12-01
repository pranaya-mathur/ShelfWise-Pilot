"""Secure commercial connector credential handling (CLOSE-004).

Reuses ShelfWise Fernet material from the Shopify crypto module.
Sensitive values are encrypted at rest inside ``CommercialSource.config``
and never returned through API responses.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from app.modules.delivery.shopify.crypto import decrypt_token, encrypt_token

SENSITIVE_KEYS = (
    "access_token",
    "api_key",
    "private_key",
    "client_secret",
    "refresh_token",
    "oauth_token",
    "service_account_json",
    "credentials_json",
)

_SHOP_DOMAIN_RE = re.compile(
    r"^(?:[a-z0-9][a-z0-9\-]*\.)+myshopify\.com$|^[a-z0-9][a-z0-9\-]*\.myshopify\.com$",
    re.IGNORECASE,
)


def canonicalize_shop_domain(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    raw = str(value).strip().lower()
    if raw.startswith("http://") or raw.startswith("https://"):
        host = (urlparse(raw).hostname or "").lower()
    else:
        host = raw.split("/")[0].split("?")[0]
    host = host.strip(".")
    if not host:
        return None
    if not host.endswith(".myshopify.com"):
        # Allow bare shop name → myshopify domain
        if "." not in host and re.fullmatch(r"[a-z0-9][a-z0-9\-]*", host):
            host = f"{host}.myshopify.com"
        else:
            raise ValueError("shop_domain must be a *.myshopify.com host")
    if not _SHOP_DOMAIN_RE.match(host):
        raise ValueError("Invalid Shopify shop domain")
    return host


def seal_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Encrypt sensitive keys in-place for durable storage."""
    out: Dict[str, Any] = dict(config or {})
    if out.get("shop_domain"):
        out["shop_domain"] = canonicalize_shop_domain(str(out["shop_domain"]))
    for key in SENSITIVE_KEYS:
        enc_key = f"{key}_enc"
        if key not in out or out[key] in (None, ""):
            continue
        raw = out.pop(key)
        if isinstance(out.get(enc_key), str) and out.get(enc_key):
            # Prefer newly supplied plaintext rotation over stale ciphertext.
            pass
        if isinstance(raw, (dict, list)):
            raw = json.dumps(raw)
        out[enc_key] = encrypt_token(str(raw))
    out["credentials_encrypted"] = any(f"{k}_enc" in out for k in SENSITIVE_KEYS)
    return out


def unseal_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Return a working config with plaintext secrets for connector use only."""
    out: Dict[str, Any] = dict(config or {})
    for key in SENSITIVE_KEYS:
        enc_key = f"{key}_enc"
        if enc_key in out and out[enc_key]:
            try:
                plain = decrypt_token(str(out[enc_key]))
            except Exception:
                # Legacy plaintext may still live under the original key.
                plain = out.get(key)
            if key.endswith("_json") or key in ("service_account_json", "credentials_json"):
                if isinstance(plain, str) and plain.strip().startswith("{"):
                    try:
                        out[key] = json.loads(plain)
                    except json.JSONDecodeError:
                        out[key] = plain
                else:
                    out[key] = plain
            else:
                out[key] = plain
        elif key in out and isinstance(out[key], str) and not out[key].startswith("gAAAA"):
            # Migrate legacy plaintext on next seal.
            pass
    return out


def sanitize_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Public-safe configuration view — no secrets, no ciphertext."""
    out: Dict[str, Any] = {}
    src = dict(config or {})
    public_keys = (
        "shop_domain",
        "property_id",
        "site_url",
        "created_after",
        "created_before",
        "max_pages",
        "start_date",
        "end_date",
        "currency",
    )
    for key in public_keys:
        if key in src and src[key] not in (None, ""):
            out[key] = src[key]
    out["has_credentials"] = any(
        src.get(k) or src.get(f"{k}_enc") for k in SENSITIVE_KEYS
    )
    out["credentials_encrypted"] = bool(src.get("credentials_encrypted")) or any(
        f"{k}_enc" in src for k in SENSITIVE_KEYS
    )
    return out


def migrate_plaintext_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Seal any lingering plaintext secrets without logging them."""
    src = dict(config or {})
    needs = any(k in src and src[k] not in (None, "") for k in SENSITIVE_KEYS)
    if not needs:
        return src
    return seal_config(src)
