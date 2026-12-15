"""Regression: SEO overview must not crash when a tenant has zero scored products."""


def test_seo_overview_average_score_empty_scores_guard_exists():
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "app" / "modules" / "audit" / "seo.py"
    text = src.read_text(encoding="utf-8")
    # Healthy code guards empty scores; seeded defect removes the guard.
    assert "if scores else None" in text or "if not scores" in text
