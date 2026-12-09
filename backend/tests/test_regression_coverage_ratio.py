from app.modules.audit.scoring import build_coverage


def test_build_coverage_with_no_evaluations():
    cov = build_coverage([])
    assert cov["total_rules"] == 0
    assert cov["evaluated_ratio"] == 1.0
