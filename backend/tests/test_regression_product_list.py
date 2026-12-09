from types import SimpleNamespace

from app.modules.catalog.product_workspace import product_list_item


def test_product_list_item_handles_product_without_versions():
    p = SimpleNamespace(
        id="p1", org_id="o1", store_id="s1", store=None, sku="SKU-1", brand="Acme",
        category="Shoes", primary_image_url=None, data_source=None, versions=[],
        variants=[], latest_quality_score=None, latest_issue_count=None,
        optimization_status=None, last_synced_at=None, last_audited_at=None,
        current_version_id=None, created_at="2026-01-01", updated_at=None,
    )
    item = product_list_item(p)
    assert item["sku"] == "SKU-1"
    assert item["title"] == "SKU-1"
