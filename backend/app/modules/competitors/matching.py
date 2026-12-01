"""Hybrid product matching engine (SW-033).

Tier 1: strong identifiers (GTIN / MPN / SKU+brand)
Tier 2: RapidFuzz title/brand/model + normalized tokens/specs
Tier 3: optional local sentence-transformers (MATCHING_SEMANTIC_ENABLED)
Tier 4: REVIEW_REQUIRED when ambiguous

Competitor text is NEVER used as AI grounding — observation-only.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

ALGORITHM_VERSION = "v1.0.0"

MATCH_THRESHOLDS = {
    "EXACT_MATCH": 0.98,
    "HIGH_CONFIDENCE_MATCH": 0.85,
    "POSSIBLE_MATCH": 0.60,
    "COMPARABLE_ALTERNATIVE": 0.35,
}


def semantic_enabled() -> bool:
    return os.getenv("MATCHING_SEMANTIC_ENABLED", "").lower() in ("1", "true", "yes")


def _norm(value: Optional[str]) -> str:
    if not value:
        return ""
    text = value.lower().strip()
    text = re.sub(r"[^\w\s./+-]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _digits(value: Optional[str]) -> str:
    return re.sub(r"\D", "", value or "")


def normalize_gtin(value: Optional[str]) -> Optional[str]:
    digits = _digits(value)
    if len(digits) in (8, 12, 13, 14):
        return digits.zfill(14) if len(digits) >= 12 else digits
    return None


def token_set(value: Optional[str]) -> set:
    return {t for t in _norm(value).split() if len(t) > 1}


@dataclass
class ProductSignals:
    title: Optional[str] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    sku: Optional[str] = None
    gtin: Optional[str] = None
    mpn: Optional[str] = None
    category: Optional[str] = None
    attributes: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProductSignals":
        attrs = data.get("attributes") or data.get("specs") or {}
        return cls(
            title=data.get("title") or data.get("name"),
            brand=data.get("brand"),
            model=data.get("model"),
            sku=data.get("sku"),
            gtin=data.get("gtin") or data.get("barcode") or data.get("upc") or data.get("ean"),
            mpn=data.get("mpn"),
            category=data.get("category"),
            attributes=dict(attrs) if isinstance(attrs, dict) else {},
        )


@dataclass
class MatchResult:
    match_class: str
    score: float
    confidence: float
    method: str
    matched_identifiers: Dict[str, Any] = field(default_factory=dict)
    supporting_attributes: Dict[str, Any] = field(default_factory=dict)
    contradictory_attributes: Dict[str, Any] = field(default_factory=dict)
    algorithm_version: str = ALGORITHM_VERSION
    tier: int = 2


def _fuzzy_ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    try:
        from rapidfuzz import fuzz
        return float(fuzz.token_set_ratio(a, b)) / 100.0
    except ImportError:
        # Fallback: Jaccard on tokens
        ta, tb = token_set(a), token_set(b)
        if not ta or not tb:
            return 1.0 if a == b else 0.0
        return len(ta & tb) / len(ta | tb)


def _tier1_identifier_match(a: ProductSignals, b: ProductSignals) -> Optional[MatchResult]:
    matched: Dict[str, Any] = {}
    gtin_a, gtin_b = normalize_gtin(a.gtin), normalize_gtin(b.gtin)
    if gtin_a and gtin_b and gtin_a == gtin_b:
        matched["gtin"] = gtin_a
        return MatchResult(
            match_class="EXACT_MATCH",
            score=1.0,
            confidence=0.99,
            method="identifier.gtin",
            matched_identifiers=matched,
            tier=1,
        )
    mpn_a, mpn_b = _norm(a.mpn), _norm(b.mpn)
    if mpn_a and mpn_b and mpn_a == mpn_b:
        matched["mpn"] = mpn_a
        brand_ok = not a.brand or not b.brand or _norm(a.brand) == _norm(b.brand)
        if brand_ok:
            return MatchResult(
                match_class="EXACT_MATCH",
                score=0.99,
                confidence=0.97,
                method="identifier.mpn",
                matched_identifiers=matched,
                supporting_attributes={"brand_aligned": brand_ok},
                tier=1,
            )
    sku_a, sku_b = _norm(a.sku), _norm(b.sku)
    brand_a, brand_b = _norm(a.brand), _norm(b.brand)
    if sku_a and sku_b and sku_a == sku_b and brand_a and brand_a == brand_b:
        matched["sku"] = sku_a
        matched["brand"] = brand_a
        return MatchResult(
            match_class="HIGH_CONFIDENCE_MATCH",
            score=0.95,
            confidence=0.92,
            method="identifier.sku_brand",
            matched_identifiers=matched,
            tier=1,
        )
    return None


def _spec_overlap(a: ProductSignals, b: ProductSignals) -> Tuple[Dict[str, Any], Dict[str, Any], float]:
    supporting: Dict[str, Any] = {}
    contradict: Dict[str, Any] = {}
    keys = set(a.attributes) & set(b.attributes)
    if not keys:
        return supporting, contradict, 0.0
    agree = 0
    for key in keys:
        va, vb = _norm(str(a.attributes[key])), _norm(str(b.attributes[key]))
        if not va or not vb:
            continue
        if va == vb:
            supporting[key] = va
            agree += 1
        else:
            contradict[key] = {"a": va, "b": vb}
    total = agree + len(contradict)
    return supporting, contradict, (agree / total if total else 0.0)


def _tier2_fuzzy(a: ProductSignals, b: ProductSignals) -> MatchResult:
    title_score = _fuzzy_ratio(_norm(a.title), _norm(b.title))
    brand_score = _fuzzy_ratio(_norm(a.brand), _norm(b.brand))
    model_score = _fuzzy_ratio(_norm(a.model), _norm(b.model))
    supporting, contradict, spec_score = _spec_overlap(a, b)

    # Weighted blend — title dominates when brand/model sparse
    weights = []
    scores = []
    if a.title and b.title:
        weights.append(0.55)
        scores.append(title_score)
    if a.brand and b.brand:
        weights.append(0.2)
        scores.append(brand_score)
    if a.model and b.model:
        weights.append(0.15)
        scores.append(model_score)
    if supporting or contradict:
        weights.append(0.1)
        scores.append(spec_score)
    if not weights:
        return MatchResult(
            match_class="REVIEW_REQUIRED",
            score=0.0,
            confidence=0.2,
            method="fuzzy.insufficient",
            tier=4,
        )
    wsum = sum(weights)
    score = sum(w * s for w, s in zip(weights, scores)) / wsum

    # Brand mismatch: comparable alternative signal when titles still align strongly
    if a.brand and b.brand and brand_score < 0.4:
        contradict["brand"] = {"a": a.brand, "b": b.brand}
        if title_score < 0.75:
            score *= 0.5
        elif title_score < 0.9:
            score *= 0.85

    if score >= MATCH_THRESHOLDS["EXACT_MATCH"] and brand_score >= 0.9:
        klass = "EXACT_MATCH"
        conf = min(0.95, score)
    elif score >= MATCH_THRESHOLDS["HIGH_CONFIDENCE_MATCH"]:
        klass = "HIGH_CONFIDENCE_MATCH"
        conf = score * 0.95
    elif score >= MATCH_THRESHOLDS["POSSIBLE_MATCH"]:
        klass = "POSSIBLE_MATCH"
        conf = score * 0.85
    elif score >= MATCH_THRESHOLDS["COMPARABLE_ALTERNATIVE"]:
        klass = "COMPARABLE_ALTERNATIVE"
        conf = score * 0.7
    else:
        klass = "NO_MATCH"
        conf = max(0.3, 1.0 - score)

    # Ambiguous mid-band with model contradiction → human review
    if (
        0.55 <= score < 0.7
        and "model" in contradict
        and brand_score >= 0.8
        and klass in ("POSSIBLE_MATCH", "COMPARABLE_ALTERNATIVE")
    ):
        klass = "REVIEW_REQUIRED"
        conf = 0.5

    return MatchResult(
        match_class=klass,
        score=round(score, 4),
        confidence=round(conf, 4),
        method="fuzzy.rapidfuzz",
        supporting_attributes={
            "title_score": round(title_score, 4),
            "brand_score": round(brand_score, 4),
            "model_score": round(model_score, 4),
            "spec_score": round(spec_score, 4),
            **supporting,
        },
        contradictory_attributes=contradict,
        tier=2,
    )


def _tier3_semantic(a: ProductSignals, b: ProductSignals, base: MatchResult) -> MatchResult:
    """Optional local embeddings — off by default; no weight download without config."""
    if not semantic_enabled():
        return base
    try:
        from sentence_transformers import SentenceTransformer
        import numpy as np

        model_name = os.getenv("MATCHING_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
        model = SentenceTransformer(model_name)
        texts = [
            " ".join(filter(None, [_norm(a.title), _norm(a.brand), _norm(a.model)])),
            " ".join(filter(None, [_norm(b.title), _norm(b.brand), _norm(b.model)])),
        ]
        emb = model.encode(texts, normalize_embeddings=True)
        sim = float(np.dot(emb[0], emb[1]))
        blended = 0.7 * base.score + 0.3 * max(0.0, sim)
        result = _tier2_fuzzy(a, b)  # reclassify from blended via same thresholds path
        # Override with blended score classification
        if blended >= MATCH_THRESHOLDS["HIGH_CONFIDENCE_MATCH"]:
            klass = "HIGH_CONFIDENCE_MATCH"
        elif blended >= MATCH_THRESHOLDS["POSSIBLE_MATCH"]:
            klass = "POSSIBLE_MATCH"
        elif blended >= MATCH_THRESHOLDS["COMPARABLE_ALTERNATIVE"]:
            klass = "COMPARABLE_ALTERNATIVE"
        else:
            klass = "NO_MATCH"
        return MatchResult(
            match_class=klass,
            score=round(blended, 4),
            confidence=round(min(0.95, blended * 0.9), 4),
            method="semantic.local",
            supporting_attributes={**base.supporting_attributes, "cosine": round(sim, 4)},
            contradictory_attributes=base.contradictory_attributes,
            matched_identifiers=base.matched_identifiers,
            tier=3,
        )
    except Exception as exc:
        base.supporting_attributes["semantic_skipped"] = str(exc)[:200]
        return base


def match_products(merchant: ProductSignals, competitor: ProductSignals) -> MatchResult:
    """Run hybrid matching tiers; returns a single MatchResult."""
    t1 = _tier1_identifier_match(merchant, competitor)
    if t1:
        return t1
    t2 = _tier2_fuzzy(merchant, competitor)
    if t2.match_class in ("EXACT_MATCH", "HIGH_CONFIDENCE_MATCH", "NO_MATCH"):
        return t2
    if semantic_enabled() and t2.match_class in ("POSSIBLE_MATCH", "COMPARABLE_ALTERNATIVE", "REVIEW_REQUIRED"):
        return _tier3_semantic(merchant, competitor, t2)
    if t2.match_class == "POSSIBLE_MATCH" and t2.confidence < 0.6:
        t2.match_class = "REVIEW_REQUIRED"
        t2.tier = 4
        t2.method = "review.ambiguous"
    return t2


def evaluate_labelled_pairs(pairs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute accuracy / precision-oriented metrics over labelled fixture pairs."""
    total = len(pairs)
    correct = 0
    by_label: Dict[str, Dict[str, int]] = {}
    predictions: List[Dict[str, Any]] = []
    for pair in pairs:
        expected = pair.get("label") or pair.get("expected_class")
        m = ProductSignals.from_dict(pair.get("merchant") or {})
        c = ProductSignals.from_dict(pair.get("competitor") or {})
        result = match_products(m, c)
        ok = result.match_class == expected
        # Adjacent-class tolerance for fuzzy / review boundary cases
        adjacent = {
            "EXACT_MATCH": {"HIGH_CONFIDENCE_MATCH"},
            "HIGH_CONFIDENCE_MATCH": {"EXACT_MATCH", "POSSIBLE_MATCH"},
            "POSSIBLE_MATCH": {"HIGH_CONFIDENCE_MATCH", "REVIEW_REQUIRED", "COMPARABLE_ALTERNATIVE"},
            "COMPARABLE_ALTERNATIVE": {"POSSIBLE_MATCH", "NO_MATCH"},
            "REVIEW_REQUIRED": {"POSSIBLE_MATCH"},
            "NO_MATCH": {"COMPARABLE_ALTERNATIVE"},
        }
        if not ok and result.match_class in adjacent.get(expected or "", set()):
            ok = True
        if ok:
            correct += 1
        bucket = by_label.setdefault(expected or "UNKNOWN", {"n": 0, "correct": 0})
        bucket["n"] += 1
        if ok:
            bucket["correct"] += 1
        predictions.append(
            {
                "id": pair.get("id"),
                "expected": expected,
                "predicted": result.match_class,
                "score": result.score,
                "ok": ok,
            }
        )
    accuracy = correct / total if total else 0.0
    return {
        "total": total,
        "correct": correct,
        "accuracy": round(accuracy, 4),
        "by_label": {
            k: {**v, "accuracy": round(v["correct"] / v["n"], 4) if v["n"] else 0.0}
            for k, v in by_label.items()
        },
        "algorithm_version": ALGORITHM_VERSION,
        "semantic_enabled": semantic_enabled(),
        "predictions": predictions,
    }
