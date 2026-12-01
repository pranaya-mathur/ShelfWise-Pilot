"""SW-005: Canonical hashing consistency across call sites."""
from app.core.canonical import (
    CANONICAL_HASH_VERSION,
    compute_content_fingerprint,
    compute_full_snapshot_hash,
    hash_with_version,
)
from app.modules.review.invariants import ChangeSetInvariantEngine


def test_identical_snapshots_same_hash():
    a = {"title": "Widget", "sku": "W-1", "attributes": {"power": "65W"}}
    b = {"sku": "W-1", "attributes": {"power": "65W"}, "title": "Widget"}
    assert compute_content_fingerprint(a) == compute_content_fingerprint(b)
    assert ChangeSetInvariantEngine.compute_canonical_hash(a) == compute_content_fingerprint(a)


def test_content_change_flips_fingerprint():
    base = {"title": "Widget", "description": "Good"}
    changed = {"title": "Widget", "description": "Better"}
    assert compute_content_fingerprint(base) != compute_content_fingerprint(changed)


def test_provenance_excluded_from_content_fingerprint():
    base = {"title": "Widget", "sku": "A"}
    with_meta = {
        "title": "Widget",
        "sku": "A",
        "metadata": {"fetched_at": "2026-01-01T00:00:00Z", "extractor_version": "x"},
    }
    assert compute_content_fingerprint(base) == compute_content_fingerprint(with_meta)
    # Full hash still sees provenance differences
    assert compute_full_snapshot_hash(base) != compute_full_snapshot_hash(with_meta)


def test_hash_with_version_tuple():
    fp, full, ver = hash_with_version({"title": "X"})
    assert len(fp) == 64
    assert len(full) == 64
    assert ver == CANONICAL_HASH_VERSION
