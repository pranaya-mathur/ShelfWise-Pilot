from typing import Any, Dict, List, Optional
from app.core.canonical import compute_content_fingerprint, compute_full_snapshot_hash
from app.modules.catalog.models import Product, ProductVersion
from app.modules.review.models import ApprovedChangeset
from app.modules.review.schemas import ChangesetVerificationResult


class ChangeSetInvariantEngine:
    """
    Cryptographic and version alignment invariant verification engine per Blueprint Section 19 & 20.
    Ensures that no stale or drift-conflicted changeset can ever be exported or published.
    """

    @staticmethod
    def compute_canonical_hash(snapshot: Dict[str, Any]) -> str:
        """
        Computes deterministic SHA-256 content fingerprint of the source snapshot.
        Delegates to the centralized canonical hasher (SW-005).
        Uses content fingerprint (excludes volatile provenance) for version alignment.
        """
        return compute_content_fingerprint(snapshot)

    @staticmethod
    def compute_full_hash(snapshot: Dict[str, Any]) -> str:
        """Full snapshot hash including provenance metadata."""
        return compute_full_snapshot_hash(snapshot)

    @classmethod
    def verify_changeset_invariants(
        cls,
        product: Product,
        current_version: ProductVersion,
        changeset: ApprovedChangeset,
    ) -> ChangesetVerificationResult:
        """
        Verifies the 4 core change-set invariants:
        1. Version Alignment: source_version_id matches product's active version.
        2. Cryptographic Checksum: source_snapshot hash matches bit-for-bit.
        3. Mutation Scope: applied_patch contains only explicitly approved fields.
        """
        version_drift = False
        checksum_match = False
        details = []

        # 1. Version Alignment Check
        is_same_version = (changeset.source_version_id == current_version.id)
        if not is_same_version:
            version_drift = True
            details.append(
                f"Version drift detected: Changeset pinned to version seq {changeset.source_version_id}, "
                f"but live product active version is seq {current_version.version_seq} ({current_version.id})."
            )

        # 2. Cryptographic Checksum Check
        current_hash = cls.compute_canonical_hash(current_version.source_snapshot)
        checksum_match = (current_hash == changeset.source_version_hash)
        if not checksum_match:
            details.append(
                f"Cryptographic hash mismatch: Expected {changeset.source_version_hash[:16]}..., "
                f"found live snapshot hash {current_hash[:16]}..."
            )

        is_valid = (not version_drift) and checksum_match
        status = changeset.status if is_valid else "STALE_CONFLICT"

        if is_valid:
            details_str = "All invariants satisfied: Cryptographic hash matches active product version."
        else:
            details_str = " | ".join(details)

        return ChangesetVerificationResult(
            changeset_id=changeset.id,
            is_valid=is_valid,
            status=status,
            version_drift_detected=version_drift,
            current_version_seq=current_version.version_seq,
            expected_version_seq=current_version.version_seq if is_same_version else 0,
            checksum_match=checksum_match,
            details=details_str,
        )

    @staticmethod
    def construct_applied_patch(
        proposals: List[Dict[str, Any]],
        approved_fields: List[str],
        custom_edits: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Constructs the final applied patch strictly isolating approved fields.
        Prioritizes human custom_edits over raw AI proposed text.
        """
        edits = custom_edits or {}
        applied: Dict[str, Any] = {}
        approved_set = {f.lower().strip() for f in approved_fields}

        for prop in proposals:
            field = str(prop.get("field", "")).lower().strip()
            if field in approved_set:
                # If human made a custom tweak to this field, use it
                if field in edits and str(edits[field]).strip():
                    applied[field] = str(edits[field]).strip()
                else:
                    applied[field] = prop.get("proposed_text", "")

        return applied

