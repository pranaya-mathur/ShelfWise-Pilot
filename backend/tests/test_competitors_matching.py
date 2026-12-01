"""SW-033 hybrid matching + labelled fixture evaluation."""
from __future__ import annotations

import json
from pathlib import Path

from app.modules.competitors.matching import (
    ProductSignals,
    evaluate_labelled_pairs,
    match_products,
    normalize_gtin,
)

FIXTURES = Path(__file__).parent / "fixtures" / "matching" / "labelled_pairs.jsonl"


def test_normalize_gtin():
    assert normalize_gtin("0123456789012") == "00123456789012"
    assert normalize_gtin("bad") is None


def test_gtin_exact_match():
    a = ProductSignals(title="Widget", brand="Acme", gtin="0123456789012")
    b = ProductSignals(title="Other", brand="OtherCo", gtin="123456789012")
    r = match_products(a, b)
    assert r.match_class == "EXACT_MATCH"
    assert r.tier == 1
    assert r.method == "identifier.gtin"


def test_nomatch_unrelated():
    a = ProductSignals(title="Industrial Drill Bit Set", brand="Acme", sku="DRILL-1")
    b = ProductSignals(title="Organic Green Tea Bags", brand="PureLeaf", sku="TEA-1")
    r = match_products(a, b)
    assert r.match_class == "NO_MATCH"


def test_labelled_fixture_eval_meets_bar():
    assert FIXTURES.exists()
    pairs = [json.loads(l) for l in FIXTURES.read_text().splitlines() if l.strip()]
    assert len(pairs) >= 150
    report = evaluate_labelled_pairs(pairs)
    assert report["accuracy"] >= 0.85
    assert report["by_label"]["EXACT_MATCH"]["accuracy"] >= 0.95
    assert report["by_label"]["NO_MATCH"]["accuracy"] >= 0.9
