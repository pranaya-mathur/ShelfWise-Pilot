"""Visual vs catalog consistency outcomes (SW-041)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


def _norm(v: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (v or "").strip().lower())


def assess_consistency(
    *,
    catalog_snapshot: Dict[str, Any],
    ocr_candidates: List[Dict[str, Any]],
    quality_issues: List[str],
) -> Dict[str, Any]:
    """Return CONSISTENT | POTENTIAL_MISMATCH | INSUFFICIENT_EVIDENCE | REVIEW_REQUIRED."""
    if not ocr_candidates:
        if quality_issues:
            return {
                "outcome": "INSUFFICIENT_EVIDENCE",
                "detail": {"reason": "no_ocr_text", "quality_issues": quality_issues},
            }
        return {
            "outcome": "INSUFFICIENT_EVIDENCE",
            "detail": {"reason": "no_ocr_candidates"},
        }

    matches = []
    mismatches = []
    for cand in ocr_candidates:
        attr = cand.get("attribute")
        val = _norm(str(cand.get("value") or ""))
        if not attr or not val:
            continue
        catalog_val = catalog_snapshot.get(attr)
        if catalog_val is None and attr == "gtin":
            catalog_val = catalog_snapshot.get("barcode") or catalog_snapshot.get("upc")
        if catalog_val is None:
            continue
        cnorm = _norm(str(catalog_val))
        if not cnorm:
            continue
        if val == cnorm or val in cnorm or cnorm in val:
            matches.append({"attribute": attr, "ocr": val, "catalog": cnorm})
        else:
            mismatches.append({"attribute": attr, "ocr": val, "catalog": cnorm})

    if mismatches and matches:
        return {
            "outcome": "REVIEW_REQUIRED",
            "detail": {"matches": matches, "mismatches": mismatches},
        }
    if mismatches and not matches:
        return {
            "outcome": "POTENTIAL_MISMATCH",
            "detail": {"mismatches": mismatches},
        }
    if matches and not mismatches:
        return {
            "outcome": "CONSISTENT",
            "detail": {"matches": matches},
        }
    return {
        "outcome": "INSUFFICIENT_EVIDENCE",
        "detail": {"reason": "ocr_attrs_not_in_catalog", "candidates": ocr_candidates[:10]},
    }


def build_recommendations(
    *,
    consistency_outcome: str,
    quality_issues: List[str],
    ocr_candidates: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Route recommendations to existing audit/knowledge/AI/review paths — no image generation."""
    recs: List[Dict[str, Any]] = []
    if "LOW_RESOLUTION" in quality_issues or "LIKELY_BLURRY" in quality_issues:
        recs.append(
            {
                "action": "replace_image",
                "route": "audit",
                "reason": "Image quality below PDP threshold",
                "issues": quality_issues,
            }
        )
    if consistency_outcome == "POTENTIAL_MISMATCH":
        recs.append(
            {
                "action": "resolve_evidence_conflict",
                "route": "knowledge",
                "reason": "OCR text conflicts with catalog attributes",
            }
        )
    if consistency_outcome == "REVIEW_REQUIRED":
        recs.append(
            {
                "action": "human_review",
                "route": "review",
                "reason": "Mixed OCR vs catalog signals",
            }
        )
    if ocr_candidates and consistency_outcome in ("INSUFFICIENT_EVIDENCE", "CONSISTENT"):
        recs.append(
            {
                "action": "promote_ocr_evidence",
                "route": "knowledge",
                "reason": "OCR candidates available for verified evidence",
                "candidate_count": len(ocr_candidates),
            }
        )
    # Never recommend AI image generation or Shopify image writeback
    return recs
