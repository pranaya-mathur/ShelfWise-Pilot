"""Normalised, read-only view over heterogeneous product snapshots (Shopify, URL import, CSV).

The view never invents data. Accessors return ``None`` when the source simply does not carry a
field (=> rules emit NOT_EVALUATED) and an empty value when the source carries the field but it is
blank (=> rules emit FAIL).
"""
from __future__ import annotations

import html
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional

_TAG_RE = re.compile(r"<[^>]+>")
_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\-]*")


def norm_key(key: Any) -> str:
    return re.sub(r"[\s\-]+", "_", str(key).strip().lower())


def strip_html(text: str) -> str:
    return html.unescape(_TAG_RE.sub(" ", text or "")).strip()


def words(text: str) -> List[str]:
    return _WORD_RE.findall(text or "")


def is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, tuple, dict, set)):
        return len(v) == 0
    return False


class ProductView:
    def __init__(self, snapshot: Optional[Dict[str, Any]], context: Optional[Dict[str, Any]] = None):
        self.s: Dict[str, Any] = snapshot or {}
        self.ctx: Dict[str, Any] = context or {}
        attrs = self.s.get("attributes")
        raw_attrs = attrs if isinstance(attrs, dict) else {}
        self._attrs: Dict[str, Any] = {norm_key(k): v for k, v in raw_attrs.items()}
        self._top: Dict[str, Any] = {norm_key(k): v for k, v in self.s.items()}

    # ---- generic lookups -------------------------------------------------------------------
    def has_key(self, *names: str) -> bool:
        return any(norm_key(n) in self._attrs or norm_key(n) in self._top for n in names)

    def get(self, *names: str) -> Any:
        """First non-blank value among aliases (attributes first, then top-level)."""
        for n in names:
            k = norm_key(n)
            for src in (self._attrs, self._top):
                if k in src and not is_blank(src[k]):
                    return src[k]
        return None

    # ---- text ----------------------------------------------------------------------------------
    @property
    def title(self) -> str:
        return str(self.s.get("title") or "").strip()

    @property
    def description_raw(self) -> str:
        return str(self.s.get("description") or "")

    @property
    def description(self) -> str:
        return strip_html(self.description_raw)

    @property
    def brand(self) -> str:
        return str(self.get("brand", "vendor") or "").strip()

    @property
    def category(self) -> str:
        return str(self.s.get("category") or self.get("product_type") or "").strip()

    @property
    def sku(self) -> str:
        return str(self.s.get("sku") or "").strip()

    @property
    def gtin(self) -> str:
        return str(self.get("gtin", "barcode", "upc", "ean") or "").strip()

    @property
    def model(self) -> str:
        return str(self.get("model", "model_number", "mpn") or "").strip()

    # ---- structured collections ------------------------------------------------------------
    @property
    def tags(self) -> Optional[List[str]]:
        if not self.has_key("tags"):
            return None
        v = self.get("tags")
        if v is None:
            return []
        if isinstance(v, str):
            return [t.strip() for t in v.split(",") if t.strip()]
        return [str(t).strip() for t in v if str(t).strip()]

    @property
    def images(self) -> Optional[List[Dict[str, Any]]]:
        found = False
        out: List[Dict[str, Any]] = []

        def add(v: Any) -> None:
            if isinstance(v, str):
                if v.strip():
                    out.append({"url": v.strip(), "alt": None, "alt_known": False})
            elif isinstance(v, dict):
                url = v.get("url") or v.get("src")
                if url:
                    alt_known = "alt" in v or "altText" in v or "alt_text" in v
                    out.append(
                        {
                            "url": str(url).strip(),
                            "alt": v.get("alt") or v.get("altText") or v.get("alt_text"),
                            "alt_known": alt_known,
                        }
                    )

        for key in ("images", "image_urls", "image_url", "image"):
            for src in (self._top, self._attrs):
                if key in src:
                    found = True
                    v = src[key]
                    if isinstance(v, (list, tuple)):
                        for it in v:
                            add(it)
                    elif v is not None:
                        add(v)
        if not found:
            return None
        seen = set()
        uniq: List[Dict[str, Any]] = []
        for it in out:  # same URL listed under several aliases is one image
            if it["url"] not in seen:
                seen.add(it["url"])
                uniq.append(it)
        return uniq

    @property
    def variants(self) -> Optional[List[Dict[str, Any]]]:
        v = self.ctx.get("variants")
        if v is None:
            v = self.s.get("variants")
        if v is None:
            return None
        return [x for x in v if isinstance(x, dict)]

    # ---- price -----------------------------------------------------------------------------------
    @property
    def price_key_present(self) -> bool:
        if self.has_key("price"):
            return True
        vs = self.variants
        return bool(vs) and any("price" in v for v in vs)

    @property
    def price_raw(self) -> Any:
        p = self.get("price")
        if p is None:
            for v in self.variants or []:
                if not is_blank(v.get("price")):
                    return v.get("price")
        return p

    @staticmethod
    def parse_money(v: Any) -> Optional[Decimal]:
        if v is None:
            return None
        if isinstance(v, (int, float, Decimal)):
            return Decimal(str(v))
        cleaned = re.sub(r"[^0-9.,\-]", "", str(v))
        if not cleaned:
            return None
        if "," in cleaned and "." in cleaned:
            cleaned = cleaned.replace(",", "")
        elif "," in cleaned:
            cleaned = cleaned.replace(",", ".") if re.search(r",\d{1,2}$", cleaned) else cleaned.replace(",", "")
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            return None

    @property
    def corpus(self) -> str:
        return f"{self.title} {self.description}".lower()


def gtin_valid(code: str) -> bool:
    digits = re.sub(r"\D", "", code or "")
    if len(digits) not in (8, 12, 13, 14) or digits != (code or "").strip():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits[:-1])):
        total += int(ch) * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10 == int(digits[-1])


def first(iterable: Iterable[Any], default: Any = None) -> Any:
    for x in iterable:
        return x
    return default
