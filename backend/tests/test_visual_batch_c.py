"""Batch C — visual quality, duplicates, OCR, consistency (SW-037–042)."""
from __future__ import annotations

from pathlib import Path

import pytest

from app.main import app
from app.modules.identity.dependencies import get_current_org_id
from app.modules.visual.consistency import assess_consistency
from app.modules.visual.ocr import extract_candidates
from app.modules.visual.quality import analyze_image_bytes, hamming_distance
from tests.support_remediation import db_context, make_org, make_product, make_store

FIXTURES = Path(__file__).parent / "fixtures" / "visual"


def _as(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


def test_quality_and_phash_on_fixtures():
    ok = analyze_image_bytes((FIXTURES / "product_ok.png").read_bytes())
    low = analyze_image_bytes((FIXTURES / "low_res.png").read_bytes())
    assert ok["width"] == 800
    assert ok["quality_score"] is not None
    assert ok["perceptual_hash"]
    assert "LOW_RESOLUTION" in low["issues"]

    dup = analyze_image_bytes((FIXTURES / "product_dup.png").read_bytes())
    dist = hamming_distance(ok["perceptual_hash"], dup["perceptual_hash"])
    assert dist is not None and dist <= 8


def test_ocr_candidates_and_consistency():
    text = (FIXTURES / "ocr_fixture.txt").read_text()
    cands = extract_candidates(text)
    assert any(c["attribute"] == "brand" for c in cands)
    assert any(c["attribute"] == "gtin" for c in cands)

    consistent = assess_consistency(
        catalog_snapshot={"brand": "Acme", "gtin": "0123456789012", "model": "Pro-1"},
        ocr_candidates=cands,
        quality_issues=[],
    )
    assert consistent["outcome"] == "CONSISTENT"

    mismatch = assess_consistency(
        catalog_snapshot={"brand": "OtherCo", "gtin": "9999999999999"},
        ocr_candidates=cands,
        quality_issues=[],
    )
    assert mismatch["outcome"] in ("POTENTIAL_MISMATCH", "REVIEW_REQUIRED")


@pytest.mark.asyncio
async def test_visual_upload_analyze_duplicates_api():
    async with db_context() as (sf, client):
        org = await make_org(sf, "VisOrg")
        store = await make_store(sf, org)
        ids = await make_product(
            sf,
            org,
            store,
            sku="V-1",
            snapshot={"title": "Acme Pro Widget", "brand": "Acme", "gtin": "0123456789012", "model": "Pro-1"},
        )
        _as(org)

        files = {"file": ("product_ok.png", (FIXTURES / "product_ok.png").read_bytes(), "image/png")}
        up = await client.post(f"/v1/visual/assets/upload?product_id={ids['product_id']}", files=files)
        assert up.status_code == 200, up.text
        asset_id = up.json()["id"]
        assert up.json()["perceptual_hash"]

        # second near-duplicate
        files2 = {"file": ("product_dup.png", (FIXTURES / "product_dup.png").read_bytes(), "image/png")}
        up2 = await client.post(f"/v1/visual/assets/upload?product_id={ids['product_id']}", files=files2)
        assert up2.status_code == 200

        import base64

        b64 = base64.b64encode((FIXTURES / "product_ok.png").read_bytes()).decode()
        an = await client.post(
            f"/v1/visual/assets/{asset_id}/analyze",
            json={
                "image_base64": b64,
                "fixture_ocr_text": (FIXTURES / "ocr_fixture.txt").read_text(),
            },
        )
        assert an.status_code == 200, an.text
        analysis = an.json()["analysis"]
        assert analysis["consistency_outcome"] in (
            "CONSISTENT",
            "POTENTIAL_MISMATCH",
            "INSUFFICIENT_EVIDENCE",
            "REVIEW_REQUIRED",
        )
        assert analysis["recommendations"] is not None
        assert all(r.get("route") != "image_generation" for r in analysis["recommendations"])

        dup = await client.post("/v1/visual/duplicates/scan")
        assert dup.status_code == 200
        assert len(dup.json()["groups"]) >= 1
