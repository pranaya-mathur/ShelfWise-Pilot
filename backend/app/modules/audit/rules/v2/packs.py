"""Category packs (SW-022): electronics, apparel, beauty, furniture, general.

A pack adds required-attribute rules that are NOT_APPLICABLE for every other pack.
Pack selection is deterministic (keyword hits; category weighted 3x) and may be overridden by
``context['pack']``.
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

from app.modules.audit.rules.base import Severity
from app.modules.audit.rules.v2.rules import RuleSpec, bad, ok
from app.modules.audit.rules.v2.view import ProductView, words

PACK_ORDER = ("electronics", "apparel", "beauty", "furniture")
ALL_PACKS = PACK_ORDER + ("general",)

PACK_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "electronics": ("electronic", "audio", "headphone", "earbud", "speaker", "camera", "laptop", "phone", "charger",
                    "cable", "gadget", "wireless", "battery", "monitor", "tablet", "smartwatch", "bluetooth", "tv"),
    "apparel": ("apparel", "clothing", "shirt", "pant", "dress", "shoe", "jacket", "hoodie", "jeans", "sneaker",
                "sock", "fashion", "skirt", "coat", "wear", "tee", "t-shirt"),
    "beauty": ("beauty", "skincare", "skin care", "cosmetic", "makeup", "lotion", "serum", "shampoo", "perfume",
               "fragrance", "cream", "cleanser", "hair care", "moisturizer", "lipstick"),
    "furniture": ("furniture", "sofa", "chair", "table", "desk", "bed", "shelf", "cabinet", "couch", "wardrobe",
                  "mattress", "bookcase", "stool", "dresser"),
}


def resolve_pack(view: ProductView) -> str:
    override = view.ctx.get("pack")
    if override in ALL_PACKS:
        return override
    cat = view.category.lower()
    tags = " ".join(view.tags or []).lower()
    title = view.title.lower()
    scores: Dict[str, int] = {}
    for pack, kws in PACK_KEYWORDS.items():
        n = 0
        for kw in kws:
            if kw in cat:
                n += 3
            if kw in tags:
                n += 1
            if kw in title:
                n += 1
        scores[pack] = n
    best = max(PACK_ORDER, key=lambda p: (scores[p], -PACK_ORDER.index(p)))
    return best if scores[best] > 0 else "general"


# (rule suffix, human label, attribute aliases, severity)
PACK_REQUIREMENTS: Dict[str, List[Tuple[str, str, Sequence[str], Severity]]] = {
    "electronics": [
        ("power_source", "Power source / battery", ("battery_life", "battery", "battery_capacity", "power_source", "power", "wattage"), Severity.CRITICAL),
        ("connectivity", "Connectivity", ("connectivity", "bluetooth", "wifi", "ports", "interface", "compatibility"), Severity.CRITICAL),
        ("warranty", "Warranty", ("warranty", "warranty_period"), Severity.WARNING),
        ("model_number", "Model number", ("model", "model_number", "mpn"), Severity.WARNING),
    ],
    "apparel": [
        ("material", "Material / composition", ("material", "fabric", "composition"), Severity.CRITICAL),
        ("size", "Size", ("size", "sizes", "size_chart"), Severity.CRITICAL),
        ("care_instructions", "Care instructions", ("care", "care_instructions", "washing", "wash_care"), Severity.WARNING),
        ("gender_or_fit", "Gender / fit", ("gender", "fit", "department", "target_gender", "age_group"), Severity.WARNING),
    ],
    "beauty": [
        ("ingredients", "Ingredients", ("ingredients", "ingredient_list", "inci"), Severity.CRITICAL),
        ("net_content", "Net content / volume", ("volume", "net_content", "net_weight", "size", "weight", "capacity"), Severity.CRITICAL),
        ("skin_or_hair_type", "Skin / hair type", ("skin_type", "hair_type", "suitable_for", "skin_concern"), Severity.WARNING),
        ("usage_directions", "Directions for use", ("directions", "how_to_use", "usage", "instructions"), Severity.WARNING),
    ],
    "furniture": [
        ("dimensions", "Dimensions", ("dimensions", "width", "height", "depth", "length", "size"), Severity.CRITICAL),
        ("material", "Material", ("material", "frame_material", "upholstery"), Severity.CRITICAL),
        ("assembly", "Assembly information", ("assembly", "assembly_required", "assembly_time"), Severity.WARNING),
        ("weight_capacity", "Weight / load capacity", ("weight_capacity", "max_load", "load_capacity", "weight", "max_weight"), Severity.WARNING),
    ],
}

_GENERAL_SPEC_KEYS = ("material", "color", "colour", "size", "dimensions", "weight", "model", "capacity", "power", "type")


def _requirement_fn(label: str, aliases: Sequence[str], field: str):
    def fn(v: ProductView):
        if v.get(*aliases) is not None:
            return ok(f"attributes.{field}", f"{label} present")
        # apparel size can legitimately live in variant options
        for x in v.variants or []:
            ov = {str(k).lower(): val for k, val in (x.get("option_values") or {}).items()}
            if any(a in ov for a in aliases):
                return ok(f"variants.option_values.{field}", f"{label} present in variant options")
        return bad(f"attributes.{field}", f"[{label} missing]", f"{label} is required for this category.")

    return fn


def _general_specs(v: ProductView):
    present = [k for k in _GENERAL_SPEC_KEYS if v.get(k) is not None]
    return ok("attributes", ", ".join(present)) if present else bad("attributes", "[none]", "No concrete specification (material, color, size, weight...) found.")


def pack_rule_specs() -> List[RuleSpec]:
    specs: List[RuleSpec] = []
    for pack, reqs in PACK_REQUIREMENTS.items():
        for suffix, label, aliases, sev in reqs:
            specs.append(
                RuleSpec(
                    rule_id=f"v2.pack.{pack}.{suffix}",
                    area="completeness",
                    severity=sev,
                    description=f"[{pack} pack] {label} is provided.",
                    fn=_requirement_fn(label, aliases, suffix),
                    pack=pack,
                )
            )
    specs.append(
        RuleSpec(
            rule_id="v2.pack.general.concrete_specification",
            area="completeness",
            severity=Severity.WARNING,
            description="[general pack] At least one concrete specification is provided.",
            fn=_general_specs,
            pack="general",
        )
    )
    return specs
