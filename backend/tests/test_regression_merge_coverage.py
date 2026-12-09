from app.modules.audit.service import _merge_coverage


def test_merge_coverage_without_by_area():
    agg = {}
    _merge_coverage(agg, {"total_rules": 3, "evaluated": 2})
    assert agg["total_rules"] == 3
    assert agg["evaluated"] == 2
