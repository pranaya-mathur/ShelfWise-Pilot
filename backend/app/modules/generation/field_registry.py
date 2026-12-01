"""Field capability registry (SW-024).

Single source of truth for which catalog fields the AI optimisation pipeline may propose, how their
values are shaped/limited, and whether they can be written back to Shopify. Anything not listed
here is rejected at Gate 1 and at review time.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class FieldCapability:
    name: str
    label: str
    kind: str  # "text" | "list"
    snapshot_keys: Tuple[str, ...]
    shopify_writable: bool
    min_len: int = 5
    max_len: Optional[int] = None  # total characters for text fields
    min_items: int = 1
    max_items: Optional[int] = None
    max_item_len: Optional[int] = None
    separator: str = "\n"
    shopify_target: Optional[str] = None
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "kind": self.kind,
            "shopify_writable": self.shopify_writable,
            "shopify_target": self.shopify_target,
            "max_len": self.max_len,
            "max_items": self.max_items,
            "max_item_len": self.max_item_len,
            "format": "one item per line" if self.kind == "list" and self.separator == "\n"
            else ("comma-separated" if self.kind == "list" else "text"),
            "note": self.note,
        }


FIELD_CAPABILITIES: Dict[str, FieldCapability] = {
    c.name: c
    for c in (
        FieldCapability("title", "Product title", "text", ("title",), True, shopify_target="title"),
        FieldCapability("description", "Product description", "text", ("description",), True, shopify_target="descriptionHtml"),
        FieldCapability(
            "seo_title", "SEO title tag", "text", ("seo_title", "meta_title", "page_title"), False,
            max_len=70, note="Not written to Shopify yet; available for review and CSV export.",
        ),
        FieldCapability(
            "meta_description", "Meta description", "text", ("meta_description", "seo_description"), False,
            min_len=20, max_len=320, note="Not written to Shopify yet; available for review and CSV export.",
        ),
        FieldCapability(
            "bullet_points", "Feature bullet points", "list", ("bullet_points", "features"), False,
            max_items=10, max_item_len=250, note="Not a native Shopify field; export only.",
        ),
        FieldCapability(
            "tags", "Product tags", "list", ("tags",), False,
            max_items=25, max_item_len=50, separator=",", note="Not written to Shopify yet; export only.",
        ),
        FieldCapability(
            "image_alt_text", "Image alt text", "list", ("image_alt_text",), False,
            max_items=20, max_item_len=125, note="Requires Shopify media API; export only.",
        ),
    )
}

DEFAULT_FIELDS: Tuple[str, ...] = ("title", "description")
ALL_FIELD_NAMES: Tuple[str, ...] = tuple(FIELD_CAPABILITIES.keys())
LEGACY_FIELDS = frozenset(DEFAULT_FIELDS)


def get_capability(field: str) -> Optional[FieldCapability]:
    return FIELD_CAPABILITIES.get((field or "").lower().strip())


def shopify_writable_fields() -> List[str]:
    return [n for n, c in FIELD_CAPABILITIES.items() if c.shopify_writable]


def parse_list_value(cap: FieldCapability, text: str) -> List[str]:
    if cap.separator == "\n":
        parts = re.split(r"[\r\n]+", text or "")
    else:
        parts = (text or "").split(cap.separator)
    out = []
    for p in parts:
        p = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", "", p).strip()
        if p:
            out.append(p)
    return out


def check_field_constraints(field: str, text: str) -> List[str]:
    """Return human-readable constraint violations (empty list = OK). Legacy fields are unconstrained."""
    cap = get_capability(field)
    if cap is None:
        return [f"FIELD_NOT_SUPPORTED: '{field}' is not in the field capability registry"]
    if cap.name in LEGACY_FIELDS:
        return []
    problems: List[str] = []
    if cap.kind == "text":
        n = len((text or "").strip())
        if n < cap.min_len:
            problems.append(f"FIELD_CONSTRAINT: '{field}' is shorter than {cap.min_len} characters")
        if cap.max_len and n > cap.max_len:
            problems.append(f"FIELD_CONSTRAINT: '{field}' is {n} characters (max {cap.max_len})")
    else:
        items = parse_list_value(cap, text)
        if len(items) < cap.min_items:
            problems.append(f"FIELD_CONSTRAINT: '{field}' needs at least {cap.min_items} item(s)")
        if cap.max_items and len(items) > cap.max_items:
            problems.append(f"FIELD_CONSTRAINT: '{field}' has {len(items)} items (max {cap.max_items})")
        if cap.max_item_len:
            for it in items:
                if len(it) > cap.max_item_len:
                    problems.append(f"FIELD_CONSTRAINT: '{field}' item exceeds {cap.max_item_len} characters")
                    break
        if cap.name == "tags" and len({i.lower() for i in items}) != len(items):
            problems.append("FIELD_CONSTRAINT: 'tags' contains duplicates")
    return problems


def current_value(field: str, snapshot: Dict[str, Any]) -> Any:
    cap = get_capability(field)
    if not cap:
        return None
    attrs = snapshot.get("attributes") if isinstance(snapshot.get("attributes"), dict) else {}
    for k in cap.snapshot_keys:
        if snapshot.get(k) not in (None, "", []):
            return snapshot.get(k)
        if attrs.get(k) not in (None, "", []):
            return attrs.get(k)
    return None
