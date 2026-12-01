"""
Claim-level factual grounding (AUD-001 / AUD-005).

Extracts individual factual assertions from generated (or human-edited) text and
independently verifies each against the source snapshot. Model-declared
supported_by / evidence is never trusted as sufficient on its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

UNTRUSTED_CORPUS_KEYS = frozenset({"title", "description", "body_html", "body"})

UNIT_ALIASES = {
    "w": "w", "watt": "w", "watts": "w", "mah": "mah", "v": "v", "volt": "v", "volts": "v",
    "hz": "hz", "khz": "khz", "ghz": "ghz", "gb": "gb", "tb": "tb", "mb": "mb", "k": "k",
    "mp": "mp", "fps": "fps", "rpm": "rpm", "psi": "psi", "bar": "bar", "cm": "cm", "mm": "mm",
    "m": "m", "inch": "in", "inches": "in", "in": "in", "ft": "ft", "lbs": "lb", "lb": "lb",
    "kg": "kg", "g": "g", "oz": "oz",
    # durations (battery life / warranty claims) — SW-024
    "hour": "hr", "hours": "hr", "hr": "hr", "hrs": "hr",
    "year": "yr", "years": "yr", "month": "mo", "months": "mo", "day": "day", "days": "day",
}

METRIC_PATTERN = re.compile(
    r"\b(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>w|watts?|mah|v|volts?|hz|khz|ghz|gb|tb|mb|k|mp|fps|rpm|psi|bar|cm|mm|m|inches|inch|in|ft|lbs|lb|kg|g|oz|hours?|hrs?|years?|months?|days?)\b",
    re.IGNORECASE,
)

ATTR_ALIASES = {
    "brand": ("brand", "manufacturer"),
    "manufacturer": ("manufacturer", "brand"),
    "model": ("model", "mpn", "model_number"),
    "mpn": ("mpn", "model", "model_number"),
    "dimensions": ("dimensions", "size"),
    "size": ("size", "dimensions"),
}

CERTIFICATION_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("fda_certification", re.compile(r"\bfda[\s-]*(approved|certified|certification|clearance)\b", re.I)),
    ("ce_mark", re.compile(r"\bce[\s-]*(marked|certified|certification)\b", re.I)),
    ("ul_listed", re.compile(r"\bul[\s-]*(listed|certified|certification)\b", re.I)),
    ("fcc_certified", re.compile(r"\bfcc[\s-]*(certified|approved|certification)\b", re.I)),
    ("iso_certified", re.compile(r"\biso[\s-]?\d{3,5}\b", re.I)),
    ("rohs", re.compile(r"\brohs\b", re.I)),
    ("energy_star", re.compile(r"\benergy[\s-]*star\b", re.I)),
    ("military_grade", re.compile(r"\bmilitary[\s-]*grade\b", re.I)),
    ("ip_rating", re.compile(r"\bip[0-9x]{2,3}\b", re.I)),
]

CAPABILITY_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("waterproof", re.compile(r"\bwater[\s-]*proof\b", re.I)),
    ("water_resistant", re.compile(r"\bwater[\s-]*resistant\b", re.I)),
    ("dustproof", re.compile(r"\bdust[\s-]*proof\b", re.I)),
    ("active_noise_cancellation", re.compile(
        r"\bactive\s+noise[\s-]*(cancellation|cancelling|canceling)\b|\bnoise[\s-]*(cancellation|cancelling|canceling)\b|\banc\b",
        re.I,
    )),
    ("bluetooth", re.compile(r"\bbluetooth\b", re.I)),
    ("wifi", re.compile(r"\bwi[\s-]*fi\b", re.I)),
    ("wireless_charging", re.compile(r"\bwireless[\s-]*charg(e|ing)\b", re.I)),
    ("fast_charging", re.compile(r"\bfast[\s-]*charg(e|ing)\b", re.I)),
    ("gps", re.compile(r"\bgps\b", re.I)),
    ("nfc", re.compile(r"\bnfc\b", re.I)),
    ("warranty", re.compile(r"\b(\d+[\s-]?(year|yr|month|mo)s?[\s-]*)?warranty\b", re.I)),
    ("lifetime_warranty", re.compile(r"\blifetime[\s-]*warranty\b", re.I)),
]

MATERIAL_PATTERN = re.compile(
    r"\b(plastic|aluminum|aluminium|steel|stainless[\s-]*steel|titanium|carbon[\s-]*fiber|"
    r"leather|silicone|rubber|wood|bamboo|glass|ceramic|nylon|polyester|cotton|"
    r"gold|silver|brass|copper|abs|polycarbonate|tpu|pvc)\b",
    re.I,
)

COMPATIBILITY_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("compatible_with", re.compile(r"\bcompatible\s+with\b.{0,40}", re.I)),
    ("works_with", re.compile(r"\bworks\s+with\b.{0,40}", re.I)),
]

BRAND_LIKE_KEYS = frozenset({"brand", "manufacturer", "vendor", "seller"})
IDENTITY_KEYS = frozenset({"brand", "manufacturer", "model", "mpn", "sku", "title", "name"})

CLAIM_SYNONYMS: Dict[str, List[str]] = {
    "active_noise_cancellation": ["anc", "noise cancellation", "noise cancelling", "noise canceling", "active noise"],
    "waterproof": ["waterproof", "water proof", "ipx7", "ipx8", "ip67", "ip68"],
    "water_resistant": ["water resistant", "water-resistant", "ipx4", "ipx5", "ipx6"],
    "military_grade": ["military-grade", "military grade", "mil-std", "mil std", "milstd"],
    "fda_certification": ["fda", "fda approved", "fda certified", "fda certification"],
    "ce_mark": ["ce marked", "ce certified", "ce certification"],
    "ul_listed": ["ul listed", "ul certified"],
    "fcc_certified": ["fcc certified", "fcc approved"],
    "bluetooth": ["bluetooth", "bt"],
    "wifi": ["wifi", "wi-fi", "wi fi"],
    "wireless_charging": ["wireless charging", "wireless charge"],
    "fast_charging": ["fast charging", "fast charge"],
    "gps": ["gps"],
    "nfc": ["nfc"],
    "warranty": ["warranty"],
    "lifetime_warranty": ["lifetime warranty"],
    "dustproof": ["dustproof", "dust proof", "ip6x"],
    "rohs": ["rohs"],
    "energy_star": ["energy star", "energy-star"],
    "iso_certified": ["iso"],
    "ip_rating": ["ip"],
}


# Prompt-injection markers. A *source* value that reads like an instruction to the model is
# never treated as factual evidence (it may still be shown to humans elsewhere).
SOURCE_INJECTION_PATTERNS = re.compile(
    r"ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\b"
    r"|disregard\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier|prior)\b"
    r"|\bsystem\s*(?:prompt|message)?\s*:"
    r"|\byou\s+(?:must|are\s+now|should\s+now)\b"
    r"|\bnew\s+instructions?\b"
    r"|\boverride\s+(?:the\s+)?(?:rules|instructions|policy)\b"
    r"|\bjailbreak\b|<\s*script\b",
    re.IGNORECASE,
)

# Narrow subset applied to *generated* text: the model must not echo/obey injected instructions.
OUTPUT_INJECTION_PATTERNS = re.compile(
    r"ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|rules|prompts?)"
    r"|disregard\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|rules|prompts?)"
    r"|\bsystem\s+prompt\b|\bas\s+an\s+ai\b|\bnew\s+instructions?\b",
    re.IGNORECASE,
)


def is_injection_like(value: Any) -> bool:
    """True when a *source* value looks like an instruction aimed at the model."""
    return bool(value) and SOURCE_INJECTION_PATTERNS.search(str(value)) is not None


def contains_output_injection(text: str) -> bool:
    return bool(text) and OUTPUT_INJECTION_PATTERNS.search(text) is not None


def _canonicalize_metric(num_str: str, unit_str: str) -> Tuple[str, str]:
    unit = UNIT_ALIASES.get(unit_str.lower(), unit_str.lower())
    try:
        num = Decimal(num_str)
        if num == num.to_integral_value():
            num_norm = str(int(num))
        else:
            num_norm = format(num.normalize(), "f").rstrip("0").rstrip(".")
    except (InvalidOperation, ValueError):
        num_norm = num_str
    return num_norm, unit


def metric_token(num_str: str, unit_str: str) -> str:
    num, unit = _canonicalize_metric(num_str, unit_str)
    return f"{num}{unit}"


# Exact, lossless unit conversions inside one physical dimension (decimal SI only).
# Storage (1000 vs 1024) and imperial/metric mixes are intentionally NOT converted.
_UNIT_CONVERSIONS: Dict[str, Dict[str, Decimal]] = {
    "kg": {"g": Decimal(1000)},
    "g": {"kg": Decimal("0.001")},
    "mm": {"cm": Decimal("0.1"), "m": Decimal("0.001")},
    "cm": {"mm": Decimal(10), "m": Decimal("0.01")},
    "m": {"cm": Decimal(100), "mm": Decimal(1000)},
    "hz": {"khz": Decimal("0.001"), "ghz": Decimal("0.000000001")},
    "khz": {"hz": Decimal(1000), "ghz": Decimal("0.000001")},
    "ghz": {"khz": Decimal(1000000), "hz": Decimal(1000000000)},
}


def _equivalent_metric_tokens(num_str: str, unit_str: str) -> Set[str]:
    """The canonical token plus exact equivalents (e.g. ``250g`` <-> ``0.25kg``)."""
    num, unit = _canonicalize_metric(num_str, unit_str)
    out = {f"{num}{unit}"}
    try:
        base = Decimal(num_str)
    except (InvalidOperation, ValueError):
        return out
    for target, factor in _UNIT_CONVERSIONS.get(unit, {}).items():
        out.add(metric_token(str(base * factor), target))
    return out


def extract_metric_tokens(text: str) -> Set[str]:
    """Metric tokens present in ``text`` (source side: includes exact unit equivalents)."""
    tokens: Set[str] = set()
    for match in METRIC_PATTERN.finditer(text or ""):
        tokens |= _equivalent_metric_tokens(match.group("num"), match.group("unit"))
    return tokens


def resolve_attribute(snapshot: Dict[str, Any], attr_name: str) -> Tuple[Optional[Any], Optional[str]]:
    clean = attr_name.lower().strip().lstrip(".")
    if not clean:
        return None, None
    candidates = list(ATTR_ALIASES.get(clean, (clean,)))
    search_keys = []
    for c in candidates:
        search_keys.append(c)
        if "." in c:
            search_keys.append(c.split(".")[-1])
    for key in search_keys:
        if key in snapshot and snapshot[key] not in (None, "", "none", "None"):
            return snapshot[key], key
        for sk, sv in snapshot.items():
            if str(sk).lower() == key and sv not in (None, "", "none", "None"):
                return sv, str(sk)
    attrs = snapshot.get("attributes")
    if isinstance(attrs, dict):
        for key in search_keys:
            if key in attrs and attrs[key] not in (None, "", "none", "None"):
                return attrs[key], f"attributes.{key}"
            for sk, sv in attrs.items():
                if str(sk).lower() == key and sv not in (None, "", "none", "None"):
                    return sv, f"attributes.{sk}"
    return None, None


def _all_attr_pairs(snapshot: Dict[str, Any]) -> List[Tuple[str, str]]:
    pairs: List[Tuple[str, str]] = []

    def walk(obj: Any, path: str) -> None:
        if obj is None:
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                key_l = str(k).lower()
                if key_l in UNTRUSTED_CORPUS_KEYS:
                    continue
                child = f"{path}.{key_l}" if path else key_l
                walk(v, child)
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                walk(item, f"{path}[{i}]")
        else:
            pairs.append((path, str(obj).strip()))

    walk(snapshot, "")
    return [
        (p, v)
        for p, v in pairs
        if v and v.lower() not in ("none", "null", "") and not is_injection_like(v)
    ]


@dataclass
class ExtractedClaim:
    claim_type: str
    claim_text: str
    span_start: int
    span_end: int
    category: str
    requires_exact_support: bool = True
    related_tokens: Set[str] = field(default_factory=set)
    negated: bool = False


@dataclass
class ClaimVerdict:
    claim: ExtractedClaim
    verification_result: str
    source_attribute_path: Optional[str] = None
    source_attribute_value: Optional[str] = None
    rejection_reason: Optional[str] = None


def extract_factual_claims(text: str) -> List[ExtractedClaim]:
    claims: List[ExtractedClaim] = []
    seen: Set[Tuple[int, int, str]] = set()

    def add(claim_type: str, match: re.Match[str], category: str) -> None:
        key = (match.start(), match.end(), claim_type)
        if key in seen:
            return
        seen.add(key)
        claims.append(
            ExtractedClaim(
                claim_type=claim_type,
                claim_text=match.group(0).strip(),
                span_start=match.start(),
                span_end=match.end(),
                category=category,
            )
        )

    for ctype, pat in CERTIFICATION_PATTERNS:
        for m in pat.finditer(text):
            add(ctype, m, "certification")
    for ctype, pat in CAPABILITY_PATTERNS:
        for m in pat.finditer(text):
            add(ctype, m, "capability")
    for m in MATERIAL_PATTERN.finditer(text):
        add("material_claim", m, "material")
    for ctype, pat in COMPATIBILITY_PATTERNS:
        for m in pat.finditer(text):
            add(ctype, m, "compatibility")
    for m in METRIC_PATTERN.finditer(text):
        token = metric_token(m.group("num"), m.group("unit"))
        claims.append(
            ExtractedClaim(
                claim_type="metric",
                claim_text=m.group(0),
                span_start=m.start(),
                span_end=m.end(),
                category="metric",
                related_tokens={token},
            )
        )
    for claim in claims:
        claim.negated = _is_negated(text, claim.span_start)
    return claims


_NEGATION_CUE = re.compile(
    r"(?<![\w-])(?:not|no|without|never|lacks?|lacking|cannot|can't|isn't|aren't|doesn't|don't|won't)(?![\w-])",
    re.IGNORECASE,
)


def _is_negated(text: str, start: int) -> bool:
    """A negation cue within the last few words of the same clause precedes the claim."""
    clause = re.split(r"[.;!?,:()]", text[:start])[-1]
    window = " ".join(clause.split()[-4:])
    m = _NEGATION_CUE.search(window)
    if not m:
        return False
    # "not only waterproof but ..." is emphasis, not negation
    return re.match(r"\s+only\b", window[m.end():], re.IGNORECASE) is None


def _term_in(term: str, haystack: str) -> bool:
    """Whole-token containment (``ip`` must not match inside ``ships``)."""
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", haystack) is not None


def _fuzzy_identifier_pattern(claim_l: str) -> re.Pattern[str]:
    """``ISO 9001`` / ``iso-9001`` / ``ISO9001`` all match; never a bare ``iso``."""
    parts = [p for p in re.split(r"[\s-]+", claim_l) if p]
    if len(parts) == 1:
        m = re.match(r"([a-z]+)(\d.*)$", parts[0])
        if m:
            parts = [m.group(1), m.group(2)]
    body = r"[\s-]*".join(re.escape(p) for p in parts)
    return re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9])")


# Claim types whose support must be the specific identifier, not a loose keyword.
_EXACT_IDENTIFIER_TYPES = frozenset({"ip_rating", "iso_certified"})

_MATERIAL_PATH_KEYS = ("material", "construction", "finish", "shell", "housing", "fabric")
_MATERIAL_SPELLING = (("aluminium", "aluminum"), ("fibre", "fiber"))


def _norm_material(s: str) -> str:
    s = s.lower()
    for a, b in _MATERIAL_SPELLING:
        s = s.replace(a, b)
    return s


_NEGATIVE_VALUE = re.compile(
    r"^(?:false|no|none|n/?a|disabled|unsupported|0|not\b.*|without\b.*|no\b.*)$", re.IGNORECASE
)
# Capabilities where a descriptive value (e.g. "IPX4") is not itself proof of the strong claim.
_STRICT_CAPABILITIES = frozenset({"waterproof", "water_resistant", "dustproof"})
_DURATION = re.compile(r"(\d+)[\s-]*(year|yr|month|mo)s?\b", re.IGNORECASE)


def _duration(s: str) -> Optional[Tuple[int, str]]:
    m = _DURATION.search(s)
    if not m:
        return None
    unit = "y" if m.group(2).lower() in ("year", "yr") else "m"
    n = int(m.group(1))
    return (n // 12, "y") if unit == "m" and n % 12 == 0 else (n, unit)


def _warranty_support(claim_l: str, val_l: str) -> str:
    if "lifetime" in claim_l:
        if "lifetime" in val_l:
            return "SUPPORTED"
        return "CONTRADICTORY" if _duration(val_l) else "AMBIGUOUS"
    claimed = _duration(claim_l)
    sourced = _duration(val_l)
    if claimed is None:
        return "SUPPORTED"  # bare "warranty": the source lists one
    if sourced is None:
        return "AMBIGUOUS"
    return "SUPPORTED" if claimed == sourced else "CONTRADICTORY"


def _value_supports_claim(claim: ExtractedClaim, attr_path: str, attr_value: str) -> str:
    """
    SUPPORTED | CONTRADICTORY | NEGATED_FLAG | AMBIGUOUS | UNSUPPORTED

    NEGATED_FLAG: the source states an explicit false/no for this capability/certification
    (evidence of absence). It behaves like CONTRADICTORY for an affirmative claim and as
    SUPPORT for a negated claim.
    """
    val_l = attr_value.lower().strip()
    claim_l = claim.claim_text.lower().strip()
    path_l = attr_path.lower()

    if claim.category == "metric":
        val_metrics = extract_metric_tokens(attr_value)
        if claim.related_tokens & val_metrics:
            return "SUPPORTED"
        return "UNSUPPORTED"

    if claim.category == "material":
        claim_m, val_m = _norm_material(claim_l), _norm_material(val_l)
        if _term_in(claim_m, val_m) or val_m in claim_m:
            if any(k in path_l for k in _MATERIAL_PATH_KEYS):
                return "SUPPORTED"
            if claim_m == val_m:
                return "SUPPORTED"
            return "AMBIGUOUS"
        if any(k in path_l for k in ("material", "construction", "finish", "shell", "housing")):
            mats = {_norm_material(m) for m in MATERIAL_PATTERN.findall(attr_value)}
            if mats and claim_m not in mats:
                return "CONTRADICTORY"
        return "UNSUPPORTED"

    if claim.category in ("certification", "capability", "compatibility"):
        if claim.claim_type in _EXACT_IDENTIFIER_TYPES:
            if _fuzzy_identifier_pattern(claim_l).search(val_l):
                return "SUPPORTED"
            return "UNSUPPORTED"

        needles = CLAIM_SYNONYMS.get(claim.claim_type, [claim_l])
        if any(_term_in(n, val_l) for n in needles):
            return "SUPPORTED"
        path_tokens = path_l.replace(".", " ").replace("_", " ")
        if any(_term_in(n, path_tokens) for n in needles):
            if val_l in ("true", "yes", "1", "enabled", "supported"):
                return "SUPPORTED"
            if _NEGATIVE_VALUE.match(val_l):
                return "NEGATED_FLAG"
            # The attribute itself names the feature and carries a (non-negative) value such as
            # noise_cancellation="Active", bluetooth="5.1", warranty="1 year".
            if claim.claim_type in ("warranty", "lifetime_warranty"):
                return _warranty_support(claim_l, val_l)
            if claim.category == "capability" and claim.claim_type not in _STRICT_CAPABILITIES:
                return "SUPPORTED"
            return "AMBIGUOUS"  # e.g. waterproof="IPX4", certification="pending"
        # Compatibility phrases need every companion product/platform in source
        if claim.category == "compatibility":
            companion = re.sub(r"^(compatible\s+with|works\s+with)\s+", "", claim_l, flags=re.I)
            companion = re.split(r"[.;!?\n]", companion)[0].strip()
            items = [i.strip() for i in re.split(r",|&|\band\b|\bor\b|/", companion) if i.strip()]
            if items and all(_term_in(i, val_l) for i in items):
                return "SUPPORTED"
        return "UNSUPPORTED"

    if claim_l in val_l or val_l in claim_l:
        return "SUPPORTED"
    return "UNSUPPORTED"


# ---- numeric binding: a number must stay attached to the attribute it came from ----

_GENERIC_NAME_WORDS = frozenset(
    {"power", "capacity", "value", "rating", "level", "size", "spec", "specs", "total", "rated", "nominal", "of"}
)
_CLAUSE_SPLIT = re.compile(r"[,;:.()/\n]|\band\b|\bwith\b|\bbut\b|—|–| - ", re.IGNORECASE)
_CUE_EXPANSION = {
    "max": {"max", "maximum", "peak"},
    "maximum": {"max", "maximum", "peak"},
    "peak": {"max", "maximum", "peak"},
    "min": {"min", "minimum"},
    "minimum": {"min", "minimum"},
    "idle": {"idle", "standby"},
    "standby": {"idle", "standby"},
}


def _name_words(path: str) -> Set[str]:
    leaf = path.split(".")[-1].lower()
    leaf = re.sub(r"\[\d+\]", "", leaf)
    return {w for w in re.split(r"[_\s\-]+", leaf) if w}


def _distinctive(words: Set[str]) -> Set[str]:
    out: Set[str] = set()
    for w in words:
        if w in _GENERIC_NAME_WORDS:
            continue
        out |= _CUE_EXPANSION.get(w, {w})
    return out


def _clause_cues(text: str, start: int, end: int) -> Set[str]:
    left = _CLAUSE_SPLIT.split(text[:start])[-1]
    right = _CLAUSE_SPLIT.split(text[end:])[0]
    ctx = f"{left} {right}".lower()
    cues: Set[str] = set()
    for w in re.findall(r"[a-z]+", ctx):
        cues |= _CUE_EXPANSION.get(w, {w})
    if re.search(r"\bup\s+to\b", ctx):
        cues |= {"max", "maximum", "peak"}
    if re.search(r"\bat\s+least\b|\bas\s+low\s+as\b", ctx):
        cues |= {"min", "minimum"}
    return cues


def _metric_unit(token: str) -> str:
    return re.sub(r"^[\d.]+", "", token)


def _metric_misbound(
    claim: ExtractedClaim,
    text: str,
    supporting_paths: List[str],
    pairs: List[Tuple[str, str]],
) -> Optional[Tuple[str, str]]:
    """
    Detect a source number re-attached to a different attribute name in the sentence
    (e.g. standby ``5W`` written as "5W charging power"). Heuristic, clause-local.
    Returns the (path, value) of the attribute the text's wording actually points to.
    """
    if not supporting_paths or not claim.related_tokens:
        return None
    cues = _clause_cues(text, claim.span_start, claim.span_end)
    if not cues:
        return None
    # If any supporting attribute's own distinctive name is evoked, the binding is plausible.
    for p in supporting_paths:
        if _distinctive(_name_words(p)) & cues:
            return None
    claim_unit = _metric_unit(next(iter(claim.related_tokens)))
    for path, val in pairs:
        if path in supporting_paths:
            continue
        toks = extract_metric_tokens(val)
        if not toks or claim.related_tokens & toks:
            continue
        if not any(_metric_unit(t) == claim_unit for t in toks):
            continue
        if _distinctive(_name_words(path)) & cues:
            return path, val
    return None


def _metric_conflict(
    claim: ExtractedClaim, supporting_paths: List[str], pairs: List[Tuple[str, str]]
) -> Optional[Tuple[str, str]]:
    """Same-named attribute elsewhere in the snapshot carries a different value."""
    if not claim.related_tokens:
        return None
    claim_unit = _metric_unit(next(iter(claim.related_tokens)))
    leaves = {p.split(".")[-1] for p in supporting_paths}
    for path, val in pairs:
        if path in supporting_paths or path.split(".")[-1] not in leaves:
            continue
        toks = extract_metric_tokens(val)
        if toks and not (claim.related_tokens & toks) and any(_metric_unit(t) == claim_unit for t in toks):
            return path, val
    return None


def _find_support_for_claim(
    claim: ExtractedClaim,
    snapshot: Dict[str, Any],
    declared_attrs: Iterable[str],
    text: str = "",
) -> ClaimVerdict:
    pairs = _all_attr_pairs(snapshot)
    ordered_paths: List[Tuple[str, str]] = []
    for name in declared_attrs:
        val, path = resolve_attribute(snapshot, name)
        if val is not None and path and not is_injection_like(val):
            ordered_paths.append((path, str(val).strip()))
    for path, val in pairs:
        if (path, val) not in ordered_paths:
            ordered_paths.append((path, val))

    supported: List[Tuple[str, str]] = []
    contradicted: List[Tuple[str, str]] = []
    flagged_false: List[Tuple[str, str]] = []
    ambiguous: List[Tuple[str, str]] = []
    for path, val in ordered_paths:
        path_leaf = path.split(".")[-1].lower()
        if claim.category in ("certification", "capability", "compatibility", "material", "metric"):
            if path_leaf in BRAND_LIKE_KEYS or path_leaf in ("sku", "title", "name"):
                if claim.claim_text.lower() not in val.lower():
                    continue
        result = _value_supports_claim(claim, path, val)
        if result == "SUPPORTED":
            supported.append((path, val))
        elif result == "CONTRADICTORY":
            contradicted.append((path, val))
        elif result == "NEGATED_FLAG":
            flagged_false.append((path, val))
        elif result == "AMBIGUOUS":
            ambiguous.append((path, val))

    def verdict(result: str, hit: Optional[Tuple[str, str]], reason: Optional[str] = None) -> ClaimVerdict:
        return ClaimVerdict(
            claim=claim,
            verification_result=result,
            source_attribute_path=hit[0] if hit else None,
            source_attribute_value=(hit[1][:500] if hit else None),
            rejection_reason=reason,
        )

    # --- negated claim ("not waterproof", "without aluminum body", "no wireless charging")
    if claim.negated:
        if supported and flagged_false:
            return verdict("CLARIFICATION_REQUIRED", supported[0], "CONFLICTING_EVIDENCE")
        if supported:
            return verdict("CONTRADICTORY", supported[0], "NEGATED_FACT")
        if flagged_false:
            return verdict("SUPPORTED", flagged_false[0])
        return verdict("UNSUPPORTED", None, "NEGATIVE_CLAIM_UNVERIFIABLE")

    # --- affirmative claim
    if supported and (contradicted or flagged_false):
        return verdict("CLARIFICATION_REQUIRED", (contradicted or flagged_false)[0], "CONFLICTING_EVIDENCE")
    if supported:
        if claim.category == "metric":
            support_paths = [p for p, _ in supported]
            conflict = _metric_conflict(claim, support_paths, pairs)
            if conflict:
                return verdict("CLARIFICATION_REQUIRED", conflict, "CONFLICTING_EVIDENCE")
            misbound = _metric_misbound(claim, text, support_paths, pairs)
            if misbound:
                return verdict("CONTRADICTORY", misbound, "REASSIGNED_SPEC")
        return verdict("SUPPORTED", supported[0])
    if contradicted or flagged_false:
        return verdict("CONTRADICTORY", (contradicted or flagged_false)[0], "VALUE_MISMATCH")
    if ambiguous:
        return verdict("CLARIFICATION_REQUIRED", ambiguous[0], "AMBIGUOUS_SUPPORT")
    return verdict("UNSUPPORTED", None, "NO_SUPPORTING_ATTRIBUTE")


def _identity_verdicts(
    text: str,
    snapshot: Dict[str, Any],
    declared_attrs: List[str],
) -> List[ClaimVerdict]:
    verdicts: List[ClaimVerdict] = []
    text_l = text.lower()
    for name in declared_attrs:
        val, path = resolve_attribute(snapshot, name)
        if val is None:
            verdicts.append(
                ClaimVerdict(
                    claim=ExtractedClaim(
                        claim_type="declared_attribute",
                        claim_text=name,
                        span_start=0,
                        span_end=0,
                        category="attribute",
                    ),
                    verification_result="UNSUPPORTED",
                    source_attribute_path=name,
                    rejection_reason="ATTRIBUTE_MISSING",
                )
            )
            continue
        val_str = str(val).strip()
        leaf = (path or name).split(".")[-1].lower()
        if leaf in BRAND_LIKE_KEYS or leaf in ("model", "mpn", "sku"):
            if val_str.lower() in text_l:
                verdicts.append(
                    ClaimVerdict(
                        claim=ExtractedClaim(
                            claim_type="identity",
                            claim_text=val_str,
                            span_start=0,
                            span_end=0,
                            category="identity",
                        ),
                        verification_result="SUPPORTED",
                        source_attribute_path=path,
                        source_attribute_value=val_str[:500],
                    )
                )
    return verdicts


# Model / part-number shaped tokens (AX-100, WH-1000XM5, RTX4090). Case-sensitive on purpose:
# marketing prose such as "3-year" or "2-in-1" must not look like a model identifier.
MODEL_ID_PATTERN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,6}-?\d{2,5}[A-Z0-9]*(?:-[A-Z0-9]+)*(?![A-Za-z0-9])")

# Capitalised descriptors that may legitimately precede a model number without being a brand.
_DESCRIPTOR_STOPLIST = frozenset(
    {
        "the", "this", "new", "our", "your", "a", "an", "pro", "plus", "max", "mini", "lite", "ultra", "smart",
        "compact", "premium", "portable", "wireless", "original", "genuine", "official", "classic", "fast",
        "rapid", "super", "slim", "mega", "universal", "replacement", "authentic", "model", "version", "series",
        "type", "style", "gen", "generation", "edition", "kit", "set", "pack", "black", "white", "silver",
        "gray", "grey", "blue", "red", "green", "gold", "aluminum", "aluminium", "usb", "meet", "introducing",
        "buy", "get", "shop", "with", "for", "and", "by", "from", "of", "in", "sku", "mpn", "part", "item",
    }
)


def _trusted_values_lower(snapshot: Dict[str, Any]) -> List[str]:
    return [v.lower() for _, v in _all_attr_pairs(snapshot)]


def _identifier_verdicts(text: str, snapshot: Dict[str, Any], claims: List[ExtractedClaim]) -> List[ClaimVerdict]:
    """
    Verify model/part-number tokens and brand attribution in free text.

    * Every model-shaped token must occur (token-bounded) in a trusted source value.
    * A capitalised unknown word directly before a verified model token, while the sourced
      brand is absent from the text, is treated as an unsupported brand attribution.
    """
    verdicts: List[ClaimVerdict] = []
    if not text:
        return verdicts
    covered = [(c.span_start, c.span_end) for c in claims]
    trusted = _trusted_values_lower(snapshot)
    trusted_blob = " \n ".join(trusted)

    def make(claim_type: str, tok: str, start: int, end: int, result: str, reason: Optional[str], hit=None) -> ClaimVerdict:
        return ClaimVerdict(
            claim=ExtractedClaim(
                claim_type=claim_type, claim_text=tok, span_start=start, span_end=end, category="identity"
            ),
            verification_result=result,
            source_attribute_path=hit[0] if hit else None,
            source_attribute_value=hit[1][:500] if hit else None,
            rejection_reason=reason,
        )

    verified_model_starts: List[Tuple[int, int]] = []
    for m in MODEL_ID_PATTERN.finditer(text):
        s, e = m.span()
        tok = m.group(0)
        if any(cs < e and s < ce for cs, ce in covered):  # already a metric/cert claim
            continue
        if re.fullmatch(r"(?:IP[0-9X]{2,3}|ISO-?\d{3,5})", tok):
            continue
        tok_l = tok.lower()
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(tok_l)}(?![a-z0-9])")
        hit = next(((p, v) for p, v in _all_attr_pairs(snapshot) if pat.search(v.lower())), None)
        if hit:
            verdicts.append(make("model_identifier", tok, s, e, "SUPPORTED", None, hit))
            verified_model_starts.append((s, e))
        else:
            verdicts.append(make("model_identifier", tok, s, e, "UNSUPPORTED", "IDENTIFIER_NOT_IN_SOURCE"))

    brand_values = [
        v.lower()
        for p, v in _all_attr_pairs(snapshot)
        if p.split(".")[-1].lower() in ("brand", "manufacturer") and len(v) <= 64
    ]
    text_l = text.lower()
    if brand_values and not any(_term_in(b, text_l) for b in brand_values):
        for s, _e in verified_model_starts:
            m = re.search(r"(?<![A-Za-z0-9])([A-Z][A-Za-z]{2,})\s+$", text[:s])
            if not m:
                continue
            word = m.group(1)
            wl = word.lower()
            if wl in _DESCRIPTOR_STOPLIST or _term_in(wl, trusted_blob):
                continue
            verdicts.append(
                make("brand_attribution", word, m.start(1), m.end(1), "CONTRADICTORY", "BRAND_NOT_IN_SOURCE")
            )
    return verdicts


def _verdict_to_dict(v: ClaimVerdict, field_name: str) -> Dict[str, Any]:
    return {
        "claim_id": f"{field_name}-{v.claim.claim_type}-{v.claim.span_start}",
        "target_field": field_name,
        "generated_claim": v.claim.claim_text[:200],
        "claim_category": v.claim.category,
        "source_attribute_path": v.source_attribute_path,
        "source_attribute_value": (v.source_attribute_value or "")[:500] or None,
        "verification_result": v.verification_result,
        "rejection_reason": v.rejection_reason,
    }


def ground_proposal_text(
    proposed_text: str,
    source_snapshot: Dict[str, Any],
    *,
    declared_support: Optional[List[str]] = None,
    field_name: str = "description",
) -> Dict[str, Any]:
    """
    Claim-level grounding for one proposal / human edit.

    status: VALIDATED | CLARIFICATION_REQUIRED | BLOCKED
    passed: True only when every factual claim is SUPPORTED.
    """
    declared = list(declared_support or [])
    claims = extract_factual_claims(proposed_text)
    evidence: List[Dict[str, Any]] = []
    reasons: List[str] = []
    has_unsupported = False
    has_contradictory = False
    has_clarification = False

    for v in _identity_verdicts(proposed_text, source_snapshot, declared):
        evidence.append(_verdict_to_dict(v, field_name))
        if v.verification_result == "UNSUPPORTED":
            has_unsupported = True
            reasons.append(
                f"Field '{field_name}' claimed support by '{v.source_attribute_path}', "
                f"but attribute is missing in source snapshot"
            )

    if not claims and not declared:
        has_unsupported = True
        reasons.append(
            f"Field '{field_name}' has empty supported_by/evidence; cannot establish factual grounding"
        )
        evidence.append(
            {
                "claim_id": f"{field_name}-missing",
                "target_field": field_name,
                "generated_claim": (proposed_text or "")[:200],
                "verification_result": "UNSUPPORTED",
                "rejection_reason": "EMPTY_EVIDENCE",
            }
        )

    for claim in claims:
        verdict = _find_support_for_claim(claim, source_snapshot, declared, proposed_text)
        evidence.append(_verdict_to_dict(verdict, field_name))
        if verdict.verification_result == "SUPPORTED":
            continue
        if verdict.verification_result == "CONTRADICTORY":
            has_contradictory = True
            reasons.append(
                f"Field '{field_name}' claim '{claim.claim_text}' contradicts source "
                f"({verdict.source_attribute_path}={verdict.source_attribute_value!r})"
            )
        elif verdict.verification_result == "UNSUPPORTED":
            has_unsupported = True
            reasons.append(
                f"Field '{field_name}' contains unsupported {claim.category} claim: '{claim.claim_text}'"
            )
        elif verdict.verification_result in ("AMBIGUOUS", "CLARIFICATION_REQUIRED"):
            has_clarification = True
            reasons.append(
                f"Field '{field_name}' claim '{claim.claim_text}' requires clarification "
                f"({verdict.rejection_reason or 'AMBIGUOUS'})"
            )

    for v in _identifier_verdicts(proposed_text, source_snapshot, claims):
        evidence.append(_verdict_to_dict(v, field_name))
        if v.verification_result == "UNSUPPORTED":
            has_unsupported = True
            reasons.append(
                f"Field '{field_name}' contains unsupported identity claim: model/part identifier "
                f"'{v.claim.claim_text}' does not appear in the source snapshot"
            )
        elif v.verification_result == "CONTRADICTORY":
            has_contradictory = True
            reasons.append(
                f"Field '{field_name}' attributes the product to '{v.claim.claim_text}', which contradicts "
                f"the sourced brand"
            )

    text_l = (proposed_text or "").lower()
    for path, val in _all_attr_pairs(source_snapshot):
        if not val or len(val) > 64:
            continue
        leaf = path.split(".")[-1].lower()
        if leaf in BRAND_LIKE_KEYS or leaf in ("model", "mpn", "sku"):
            neg = re.search(rf"\b(not|no|without)\s+{re.escape(val.lower())}\b", text_l)
            if neg:
                has_contradictory = True
                reasons.append(f"Field '{field_name}' negates sourced identity '{val}'")
                evidence.append(
                    {
                        "claim_id": f"{field_name}-negation-{leaf}",
                        "target_field": field_name,
                        "generated_claim": neg.group(0),
                        "source_attribute_path": path,
                        "source_attribute_value": val[:500],
                        "verification_result": "CONTRADICTORY",
                        "rejection_reason": "NEGATED_FACT",
                    }
                )

    if has_contradictory or has_unsupported:
        status = "BLOCKED"
        passed = False
    elif has_clarification:
        status = "CLARIFICATION_REQUIRED"
        passed = False
    else:
        status = "VALIDATED"
        passed = True

    return {
        "passed": passed,
        "status": status,
        "claim_evidence": evidence,
        "reasons": reasons,
        "claims_extracted": len(claims),
    }
