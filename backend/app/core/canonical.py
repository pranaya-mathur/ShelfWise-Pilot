"""
Centralized, versioned canonical serialization and hashing.

SW-005: Identical business content must produce identical fingerprints across
catalog ingestion, Shopify sync, review, and delivery paths.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any, Dict, Iterable, Mapping, Optional, Set, Tuple

CANONICAL_HASH_VERSION = "v2"

# Volatile / provenance keys excluded from the business-content fingerprint.
PROVENANCE_KEYS: Set[str] = {
    "metadata",
    "field_provenance",
    "extractor_version",
    "fetched_at",
    "fetch_timestamp",
    "scraped_at",
    "source_html_hash",
    "http_status",
    "correlation_id",
    "import_id",
    "checksum_algorithm",
    "canonical_hash_version",
}


def _normalize_value(value: Any) -> Any:
    """Normalize types for deterministic JSON serialization."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        # Normalize numeric representations: 1.0 and 1 hash the same as strings
        # only when they are already numbers — keep numbers as-is but coerce Decimal.
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        return {str(k): _normalize_value(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_normalize_value(v) for v in value]
    if isinstance(value, set):
        # Sets are unordered — normalize via sorted string keys of normalized items
        normalized = [_normalize_value(v) for v in value]
        return sorted(normalized, key=lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"), default=str))
    # Fallback: stable string form
    return str(value)


def canonicalize(snapshot: Mapping[str, Any], *, exclude_keys: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """
    Return a recursively normalized dict with deterministic key ordering semantics.
    """
    excluded = set(exclude_keys or ())
    filtered = {str(k): v for k, v in snapshot.items() if str(k) not in excluded}
    normalized = _normalize_value(filtered)
    assert isinstance(normalized, dict)
    return normalized


def serialize_canonical(snapshot: Mapping[str, Any], *, exclude_keys: Optional[Iterable[str]] = None) -> str:
    """Deterministic compact JSON string."""
    data = canonicalize(snapshot, exclude_keys=exclude_keys)
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def compute_canonical_hash(
    snapshot: Mapping[str, Any],
    *,
    exclude_keys: Optional[Iterable[str]] = None,
) -> str:
    """SHA-256 hex digest of the canonical serialization."""
    payload = serialize_canonical(snapshot, exclude_keys=exclude_keys)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_content_fingerprint(snapshot: Mapping[str, Any]) -> str:
    """
    Business-content fingerprint excluding volatile provenance/metadata keys.
    Use for version-skip decisions and changeset pinning of product content.
    """
    return compute_canonical_hash(snapshot, exclude_keys=PROVENANCE_KEYS)


def compute_full_snapshot_hash(snapshot: Mapping[str, Any]) -> str:
    """
    Full snapshot hash including provenance (legacy-compatible compact form).
    Preferred for audit trails that must include extraction metadata.
    """
    return compute_canonical_hash(snapshot)


def hash_with_version(snapshot: Mapping[str, Any]) -> Tuple[str, str, str]:
    """
    Returns (content_fingerprint, full_hash, algorithm_version).
    """
    return (
        compute_content_fingerprint(snapshot),
        compute_full_snapshot_hash(snapshot),
        CANONICAL_HASH_VERSION,
    )


def attach_hash_metadata(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """
    Return a shallow copy of snapshot with hash algorithm markers under metadata
    without mutating the caller's dict. Does not include the hash of itself.
    """
    out = dict(snapshot)
    meta = dict(out.get("metadata") or {})
    meta["canonical_hash_version"] = CANONICAL_HASH_VERSION
    out["metadata"] = meta
    return out
