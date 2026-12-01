"""OCR via pytesseract (fixture-friendly) — SW-040."""
from __future__ import annotations

import io
import re
from typing import Any, Dict, List, Optional


def run_ocr(data: bytes, *, fixture_text: Optional[str] = None) -> Dict[str, Any]:
    """Extract text from image bytes. ``fixture_text`` bypasses Tesseract for CI."""
    if fixture_text is not None:
        text = fixture_text
        engine = "fixture"
    else:
        try:
            from PIL import Image
            import pytesseract  # type: ignore

            img = Image.open(io.BytesIO(data))
            text = pytesseract.image_to_string(img) or ""
            engine = "tesseract"
        except Exception as exc:
            return {
                "text": "",
                "engine": "unavailable",
                "error": str(exc)[:300],
                "candidates": [],
            }

    candidates = extract_candidates(text)
    return {"text": text.strip(), "engine": engine, "error": None, "candidates": candidates}


def extract_candidates(text: str) -> List[Dict[str, Any]]:
    """Heuristic attribute candidates from OCR text for evidence workflow."""
    candidates: List[Dict[str, Any]] = []
    if not text:
        return candidates

    # GTIN / UPC / EAN
    for m in re.finditer(r"\b(\d{8}|\d{12}|\d{13}|\d{14})\b", text):
        candidates.append({"attribute": "gtin", "value": m.group(1), "quote": m.group(0)})

    # Simple key: value lines
    for line in text.splitlines():
        if ":" in line:
            key, _, val = line.partition(":")
            key_n = key.strip().lower().replace(" ", "_")
            val_n = val.strip()
            if key_n and val_n and len(key_n) < 40 and len(val_n) < 200:
                if key_n in ("brand", "model", "sku", "mpn", "size", "color", "material", "weight", "volume"):
                    candidates.append({"attribute": key_n, "value": val_n, "quote": line.strip()})

    # Brand-like ALLCAPS token near start
    tokens = re.findall(r"\b[A-Z][A-Za-z0-9&\-]{2,}\b", text)
    if tokens and not any(c["attribute"] == "brand" for c in candidates):
        candidates.append({"attribute": "brand", "value": tokens[0], "quote": tokens[0]})

    # Dedupe by attribute+value
    seen = set()
    unique = []
    for c in candidates:
        key = (c["attribute"], c["value"].lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(c)
    return unique
