from app.modules.audit.seo import seo_audit_snapshot


def test_seo_audit_handles_snapshot_without_title():
    result = seo_audit_snapshot({"brand": "Acme", "category": "Shoes"})
    assert "recommendations" in result
