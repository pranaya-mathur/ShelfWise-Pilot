"""
Regression test for Sentry issue #7890455037:
ZeroDivisionError in seo_overview when all products yield score=None
(i.e., no SEO rules can be evaluated due to missing inputs).
"""
import pytest
from unittest.mock import patch, AsyncMock, MagicMock


def _make_product(product_id="00000000-0000-0000-0000-000000000001", sku="SKU-001"):
    p = MagicMock()
    p.id = product_id
    p.sku = sku
    p.versions = []
    p.variants = []
    p.category = None
    p.brand = None
    return p


@pytest.mark.asyncio
async def test_seo_overview_zero_division_when_all_scores_none():
    """
    When every product's seo_audit_snapshot returns score=None (no evaluated rules),
    `scores` is empty and line 147 previously raised ZeroDivisionError.
    After the fix, average_score must be None instead of raising.
    """
    from app.modules.audit import seo as seo_module

    snapshot_result_no_score = {
        "score": None,
        "checks_evaluated": 0,
        "checks_passed": 0,
        "checks_not_evaluated": 1,
        "not_evaluated": [{"rule_id": "v2.seo.seo_title_present", "missing_inputs": ["title"]}],
        "missing_inputs": {"title": 1},
        "recommendations": [],
        "search_volume": None,
        "data_limits": seo_module.DATA_LIMITS,
    }

    products = [_make_product()]

    with patch.object(seo_module, "_load_products", new=AsyncMock(return_value=products)):
        with patch.object(seo_module, "seo_audit_snapshot", return_value=snapshot_result_no_score):
            with patch.object(seo_module, "_build_context", return_value={}):
                with patch.object(seo_module, "_snapshot", return_value={"title": "", "brand": None, "category": None}):
                    db = AsyncMock()
                    org_id = "00000000-0000-0000-0000-000000000099"
                    result = await seo_module.seo_overview(db=db, org_id=org_id)
                    assert result["average_score"] is None
