"""Declarative v2 rules. Each rule is a pure function ``ProductView -> Out``.

Honesty contract:
  * PASS / FAIL only when the rule's required inputs are present in the snapshot.
  * NOT_EVALUATED (with ``missing_inputs``) when the source never captured the data.
  * NOT_APPLICABLE when the rule does not apply to this product (e.g. no compare-at price).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from app.modules.audit.rules.base import Dimension, RuleStatus, Severity
from app.modules.audit.rules.policy import BANNED_KEYWORDS, UNSUPPORTED_CLAIMS
from app.modules.audit.rules.v2.view import ProductView, gtin_valid, is_blank, norm_key, words

V2 = "v2.0.0"

AREA_TO_DIMENSION: Dict[str, Dimension] = {
    "completeness": Dimension.COMPLETENESS,
    "images": Dimension.COMPLETENESS,
    "content": Dimension.CONTENT_CLARITY,
    "seo": Dimension.DISCOVERABILITY,
    "accuracy": Dimension.ACCURACY_AND_CONSISTENCY,
    "taxonomy": Dimension.ACCURACY_AND_CONSISTENCY,
    "variants": Dimension.ACCURACY_AND_CONSISTENCY,
    "policy": Dimension.POLICY_AND_CLAIMS,
}
AREAS = tuple(AREA_TO_DIMENSION.keys())


@dataclass
class Out:
    status: RuleStatus
    field_path: str
    evidence: str
    message: str
    missing: List[str] = field(default_factory=list)


def ok(fp: str, ev: str = "", msg: str = "OK") -> Out:
    return Out(RuleStatus.PASS, fp, ev[:300], msg)


def bad(fp: str, ev: str, msg: str) -> Out:
    return Out(RuleStatus.FAIL, fp, ev[:300], msg)


def ne(fp: str, *missing: str, msg: str = "Required input was not captured for this product.") -> Out:
    return Out(RuleStatus.NOT_EVALUATED, fp, "[input not captured: " + ", ".join(missing) + "]", msg, list(missing))


def na(fp: str, why: str) -> Out:
    return Out(RuleStatus.NOT_APPLICABLE, fp, why, why)


CheckFn = Callable[[ProductView], Out]


@dataclass(frozen=True)
class RuleSpec:
    rule_id: str
    area: str
    severity: Severity
    description: str
    fn: CheckFn
    pack: Optional[str] = None  # None = applies to every pack

    @property
    def dimension(self) -> Dimension:
        return AREA_TO_DIMENSION[self.area]


_RULES: List[RuleSpec] = []


def rule(rule_id: str, area: str, severity: Severity, description: str, pack: Optional[str] = None):
    def deco(fn: CheckFn) -> CheckFn:
        _RULES.append(RuleSpec(f"v2.{area}.{rule_id}", area, severity, description, fn, pack))
        return fn

    return deco


C, W, I = Severity.CRITICAL, Severity.WARNING, Severity.INFO

# =========================================================================== completeness (9)


@rule("title_present", "completeness", C, "Title is present (>= 5 characters).")
def _title_present(v: ProductView) -> Out:
    if len(v.title) < 5:
        return bad("title", v.title or "[empty]", "Title missing or too short.")
    return ok("title", v.title[:60])


@rule("description_present", "completeness", C, "Description has visible text after stripping HTML.")
def _desc_present(v: ProductView) -> Out:
    if not v.description:
        return bad("description", "[empty]", "Description is missing.")
    return ok("description", v.description[:60])


@rule("description_min_words", "completeness", W, "Description has at least 30 words.")
def _desc_min_words(v: ProductView) -> Out:
    n = len(words(v.description))
    if n < 30:
        return bad("description", f"{n} words", "Description is thin (< 30 words).")
    return ok("description", f"{n} words")


@rule("brand_present", "completeness", W, "Brand/vendor is populated.")
def _brand_present(v: ProductView) -> Out:
    if not v.brand:
        return bad("brand", "[empty]", "Brand is missing.")
    return ok("brand", v.brand)


@rule("category_present", "completeness", W, "Category/product type is populated.")
def _category_present(v: ProductView) -> Out:
    if not v.category:
        return bad("category", "[empty]", "Category is missing.")
    return ok("category", v.category)


@rule("identifier_present", "completeness", C, "SKU or GTIN is present.")
def _identifier_present(v: ProductView) -> Out:
    if not v.sku and not v.gtin:
        return bad("sku", "[missing]", "Neither SKU nor GTIN is present.")
    return ok("sku", v.sku or v.gtin)


@rule("price_present", "completeness", C, "A price is present.")
def _price_present(v: ProductView) -> Out:
    if not v.price_key_present:
        return ne("price", "price")
    if is_blank(v.price_raw):
        return bad("price", "[empty]", "Price is empty.")
    return ok("price", str(v.price_raw))


@rule("availability_known", "completeness", I, "Availability / inventory status is known.")
def _availability(v: ProductView) -> Out:
    vs = v.variants
    if v.has_key("availability", "in_stock", "available"):
        return ok("availability", str(v.get("availability", "in_stock", "available")))
    if vs is None or not any("availability" in x for x in vs):
        return ne("availability", "availability")
    if any(x.get("availability") for x in vs):
        return ok("variants.availability", "known")
    return bad("variants.availability", "[all unknown]", "No variant reports availability.")


@rule("structured_attributes", "completeness", W, "At least 3 structured attributes are present.")
def _structured_attrs(v: ProductView) -> Out:
    attrs = {k: val for k, val in v._attrs.items() if k not in {"image_urls", "price", "currency", "brand"} and not is_blank(val)}
    if len(attrs) < 3:
        return bad("attributes", f"{len(attrs)} structured attributes", "Fewer than 3 structured attributes.")
    return ok("attributes", f"{len(attrs)} attributes")


# =========================================================================== content (12)


@rule("title_length_range", "content", W, "Title length is between 20 and 150 characters.")
def _title_len(v: ProductView) -> Out:
    n = len(v.title)
    if n == 0:
        return ne("title", "title")
    if n < 20 or n > 150:
        return bad("title", f"{n} chars", "Title should be 20-150 characters.")
    return ok("title", f"{n} chars")


@rule("title_not_all_caps", "content", I, "Title is not written in ALL CAPS.")
def _title_caps(v: ProductView) -> Out:
    letters = [c for c in v.title if c.isalpha()]
    if len(letters) >= 8 and all(c.isupper() for c in letters):
        return bad("title", v.title[:60], "Title is ALL CAPS.")
    return ok("title", "")


@rule("title_no_excess_punctuation", "content", I, "Title has no repeated punctuation or symbols (!!!, $$$, ***).")
def _title_punct(v: ProductView) -> Out:
    m = re.search(r"([!$*?#~=_])\1{1,}", v.title)
    if m:
        return bad("title", m.group(0), "Excessive punctuation in title.")
    return ok("title", "")


@rule("title_no_promo_text", "content", W, "Title does not contain promotional phrases.")
def _title_promo(v: ProductView) -> Out:
    hit = re.search(r"\b(free shipping|best price|on sale|sale!|discount|limited offer|buy now|hot deal)\b", v.title, re.I)
    if hit:
        return bad("title", hit.group(0), "Promotional text belongs outside the title.")
    return ok("title", "")


@rule("title_no_repeated_words", "content", W, "No word appears 3+ times in the title.")
def _title_repeat(v: ProductView) -> Out:
    c = Counter(w.lower() for w in words(v.title) if len(w) > 2)
    worst = c.most_common(1)
    if worst and worst[0][1] >= 3:
        return bad("title", f"'{worst[0][0]}' x{worst[0][1]}", "Repeated word in title (stuffing).")
    return ok("title", "")


@rule("description_no_html_residue", "content", W, "Description has no escaped/raw markup residue.")
def _desc_html(v: ProductView) -> Out:
    raw = v.description_raw
    if re.search(r"&(?:lt|gt|amp|nbsp|quot);|<\s*/?\s*(?:script|style|font|span)\b", raw, re.I):
        return bad("description", raw[:80], "Description contains escaped or unsafe markup residue.")
    return ok("description", "")


@rule("description_no_placeholder", "content", C, "Description is not placeholder text.")
def _desc_placeholder(v: ProductView) -> Out:
    d = v.description.lower()
    if not d:
        return ne("description", "description")
    if re.search(r"lorem ipsum|\btbd\b|coming soon|no description provided|description here|insert description", d):
        return bad("description", v.description[:80], "Placeholder description text detected.")
    return ok("description", "")


@rule("description_not_title_copy", "content", W, "Description is not just a copy of the title.")
def _desc_copy(v: ProductView) -> Out:
    if not v.description or not v.title:
        return ne("description", "title", "description")
    if v.description.strip().lower() == v.title.strip().lower():
        return bad("description", v.description[:60], "Description duplicates the title.")
    return ok("description", "")


@rule("description_has_structure", "content", I, "Description has 2+ sentences or a bullet/list structure.")
def _desc_structure(v: ProductView) -> Out:
    if not v.description:
        return ne("description", "description")
    sentences = [s for s in re.split(r"[.!?]\s+", v.description) if len(words(s)) >= 3]
    has_list = bool(re.search(r"<li\b|^\s*[-*•]\s", v.description_raw, re.I | re.M))
    if len(sentences) < 2 and not has_list:
        return bad("description", f"{len(sentences)} sentence(s)", "Description lacks structure.")
    return ok("description", "")


# =========================================================================== accuracy (9)

_PLACEHOLDER_VALUES = {"n/a", "na", "none", "null", "tbd", "unknown", "-", "--", "?", "undefined", "tba"}


@rule("price_positive_numeric", "accuracy", C, "Price parses as a positive number.")
def _price_positive(v: ProductView) -> Out:
    if not v.price_key_present or is_blank(v.price_raw):
        return ne("price", "price")
    p = v.parse_money(v.price_raw)
    if p is None or p <= 0:
        return bad("price", str(v.price_raw), "Price is not a positive number.")
    return ok("price", str(p))


@rule("compare_at_consistent", "accuracy", W, "Compare-at price (if any) is greater than the selling price.")
def _compare_at(v: ProductView) -> Out:
    pairs = [(x.get("price"), x.get("compare_at_price")) for x in (v.variants or []) if not is_blank(x.get("compare_at_price"))]
    if v.has_key("compare_at_price"):
        pairs.append((v.price_raw, v.get("compare_at_price")))
    if not pairs:
        return na("compare_at_price", "No compare-at price present.")
    for price, cmp_ in pairs:
        p, c = v.parse_money(price), v.parse_money(cmp_)
        if p is None or c is None:
            return ne("price", "price")
        if c <= p:
            return bad("compare_at_price", f"{c} <= {p}", "Compare-at price must exceed selling price.")
    return ok("compare_at_price", "")


@rule("currency_valid", "accuracy", I, "Currency (if given) is a 3-letter ISO code.")
def _currency(v: ProductView) -> Out:
    if not v.has_key("currency"):
        return ne("currency", "currency")
    c = str(v.get("currency") or "")
    if not re.fullmatch(r"[A-Z]{3}", c):
        return bad("currency", c or "[empty]", "Currency should be a 3-letter ISO 4217 code.")
    return ok("currency", c)


@rule("gtin_checksum_valid", "accuracy", W, "GTIN/UPC/EAN (if present) has a valid check digit.")
def _gtin(v: ProductView) -> Out:
    if not v.gtin:
        return na("gtin", "No GTIN present.")
    if not gtin_valid(v.gtin):
        return bad("gtin", v.gtin, "GTIN length or check digit is invalid.")
    return ok("gtin", v.gtin)


@rule("sku_format", "accuracy", I, "SKU has no whitespace or unusual characters.")
def _sku_fmt(v: ProductView) -> Out:
    if not v.sku:
        return ne("sku", "sku")
    if not re.fullmatch(r"[A-Za-z0-9._\-/#]{1,64}", v.sku):
        return bad("sku", v.sku, "SKU contains whitespace/unsupported characters or is too long.")
    return ok("sku", v.sku)


@rule("brand_not_placeholder", "accuracy", W, "Brand is a real value, not a placeholder.")
def _brand_ph(v: ProductView) -> Out:
    if not v.brand:
        return ne("brand", "brand")
    if v.brand.lower() in {"generic", "unbranded", "no brand", "brand", "unknown", "n/a", "none", "other"} | _PLACEHOLDER_VALUES:
        return bad("brand", v.brand, "Brand is a placeholder.")
    return ok("brand", v.brand)


@rule("attribute_values_not_placeholder", "accuracy", W, "No attribute value is a placeholder (n/a, tbd, unknown).")
def _attr_ph(v: ProductView) -> Out:
    if not v._attrs:
        return ne("attributes", "attributes")
    bad_keys = [k for k, val in v._attrs.items() if isinstance(val, str) and val.strip().lower() in _PLACEHOLDER_VALUES]
    if bad_keys:
        return bad(f"attributes.{bad_keys[0]}", ", ".join(bad_keys), "Placeholder attribute values present.")
    return ok("attributes", "")


@rule("units_well_formed", "accuracy", W, "Weight/dimension attributes include a number and a unit.")
def _units(v: ProductView) -> Out:
    keys = [k for k in v._attrs if re.search(r"weight|width|height|length|depth|dimension|capacity|volume", k)]
    keys = [k for k in keys if isinstance(v._attrs[k], str)]
    if not keys:
        return na("attributes", "No measurable attributes present.")
    for k in keys:
        if not re.search(r"\d", v._attrs[k]) or not re.search(r"[A-Za-z\"']", v._attrs[k]):
            return bad(f"attributes.{k}", str(v._attrs[k]), "Measurement lacks a number or a unit.")
    return ok("attributes", "")


# =========================================================================== seo (10)


@rule("seo_title_present", "seo", W, "SEO title tag is present.")
def _seo_title(v: ProductView) -> Out:
    if not v.has_key("seo_title", "meta_title", "page_title"):
        return ne("seo_title", "seo_title")
    if not v.get("seo_title", "meta_title", "page_title"):
        return bad("seo_title", "[empty]", "SEO title is empty.")
    return ok("seo_title", str(v.get("seo_title", "meta_title", "page_title"))[:60])


@rule("seo_title_length", "seo", I, "SEO title is 20-60 characters.")
def _seo_title_len(v: ProductView) -> Out:
    t = v.get("seo_title", "meta_title", "page_title")
    if not v.has_key("seo_title", "meta_title", "page_title"):
        return ne("seo_title", "seo_title")
    if not t:
        return ne("seo_title", "seo_title")
    n = len(str(t))
    if n < 20 or n > 60:
        return bad("seo_title", f"{n} chars", "SEO title should be 20-60 characters.")
    return ok("seo_title", f"{n} chars")


@rule("meta_description_present", "seo", W, "Meta description is present.")
def _meta_desc(v: ProductView) -> Out:
    if not v.has_key("meta_description", "seo_description"):
        return ne("meta_description", "meta_description")
    if not v.get("meta_description", "seo_description"):
        return bad("meta_description", "[empty]", "Meta description is empty.")
    return ok("meta_description", "")


@rule("meta_description_length", "seo", I, "Meta description is 70-160 characters.")
def _meta_desc_len(v: ProductView) -> Out:
    m = v.get("meta_description", "seo_description")
    if not m:
        return ne("meta_description", "meta_description")
    n = len(str(m))
    if n < 70 or n > 160:
        return bad("meta_description", f"{n} chars", "Meta description should be 70-160 characters.")
    return ok("meta_description", f"{n} chars")


@rule("brand_in_title", "seo", W, "Brand appears in the title.")
def _brand_in_title(v: ProductView) -> Out:
    if not v.brand or not v.title:
        return ne("brand", "brand", "title")
    if v.brand.lower() not in v.title.lower():
        return bad("title", f"'{v.brand}' not in title", "Brand missing from title.")
    return ok("title", "")


@rule("category_term_in_title", "seo", I, "A category term appears in title or description.")
def _cat_term(v: ProductView) -> Out:
    if not v.category:
        return ne("category", "category")
    terms = [t for t in words(v.category.lower()) if len(t) > 3]
    if not terms:
        return na("category", "Category too generic to derive a search term.")
    if any(t.rstrip("s") in v.corpus for t in terms):
        return ok("title", "")
    return bad("title", f"none of {terms}", "Title/description never mention the category terms.")


@rule("description_keyword_stuffing", "seo", W, "No single keyword exceeds 8% of description words.")
def _stuffing(v: ProductView) -> Out:
    ws = [w.lower() for w in words(v.description) if len(w) > 3]
    if len(ws) < 40:
        return na("description", "Too short to measure keyword density.")
    word, n = Counter(ws).most_common(1)[0]
    if n / len(ws) > 0.08:
        return bad("description", f"'{word}' = {n / len(ws):.0%}", "Keyword density suggests stuffing.")
    return ok("description", "")


@rule("handle_slug_quality", "seo", I, "URL handle is lowercase, hyphenated and <= 80 characters.")
def _slug(v: ProductView) -> Out:
    h = v.get("handle", "slug")
    if not h:
        src = (v.ctx.get("source_url") or (v.s.get("metadata") or {}).get("source_url") or "")
        if not src:
            return ne("handle", "handle")
        h = urlparse(str(src)).path.rstrip("/").rsplit("/", 1)[-1]
    h = str(h)
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", h.rsplit(".", 1)[0]) or len(h) > 80:
        return bad("handle", h, "Handle should be lowercase-hyphenated and short.")
    return ok("handle", h)


@rule("tags_present", "seo", I, "Product has tags.")
def _tags_present(v: ProductView) -> Out:
    t = v.tags
    if t is None:
        return ne("tags", "tags")
    return ok("tags", f"{len(t)} tags") if t else bad("tags", "[none]", "Product has no tags.")


# =========================================================================== images (6)


@rule("image_present", "images", W, "At least one image is present.")
def _img_present(v: ProductView) -> Out:
    imgs = v.images
    if imgs is None:
        return ne("images", "images")
    return ok("images", f"{len(imgs)}") if imgs else bad("images", "[none]", "No product image.")


@rule("image_count_min", "images", I, "At least 3 images are present.")
def _img_count(v: ProductView) -> Out:
    imgs = v.images
    if imgs is None:
        return ne("images", "images")
    if not imgs:
        return bad("images", "0", "No images.")
    return ok("images", f"{len(imgs)}") if len(imgs) >= 3 else bad("images", f"{len(imgs)}", "Fewer than 3 images.")


@rule("image_urls_https", "images", W, "All image URLs are valid https URLs.")
def _img_https(v: ProductView) -> Out:
    imgs = v.images
    if not imgs:
        return ne("images", "images")
    for it in imgs:
        u = urlparse(it["url"])
        if u.scheme != "https" or not u.netloc:
            return bad("images", it["url"], "Image URL is not an absolute https URL.")
    return ok("images", "")


@rule("image_format_supported", "images", I, "Image URLs use a web-friendly format.")
def _img_fmt(v: ProductView) -> Out:
    imgs = v.images
    if not imgs:
        return ne("images", "images")
    for it in imgs:
        path = urlparse(it["url"]).path.lower()
        ext = path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""
        if ext and ext not in {"jpg", "jpeg", "png", "webp", "gif", "avif"}:
            return bad("images", it["url"], f"Unsupported image format '.{ext}'.")
    return ok("images", "")


@rule("image_alt_text_present", "images", W, "Images carry alt text.")
def _img_alt(v: ProductView) -> Out:
    imgs = v.images
    if not imgs:
        return ne("images", "images")
    if not any(i["alt_known"] for i in imgs):
        return ne("images.alt", "image_alt_text", msg="Source did not capture image alt text; cannot evaluate.")
    missing = [i for i in imgs if not i["alt"]]
    return bad("images.alt", f"{len(missing)}/{len(imgs)} missing", "Images without alt text.") if missing else ok("images.alt", "")


# =========================================================================== taxonomy (3)


@rule("category_not_generic", "taxonomy", W, "Category is specific (not General/Uncategorized/Default).")
def _cat_generic(v: ProductView) -> Out:
    if not v.category:
        return ne("category", "category")
    if v.category.lower() in {"general", "general merchandise", "uncategorized", "default", "other", "misc", "miscellaneous", "all products", "home page"}:
        return bad("category", v.category, "Category is a generic bucket.")
    return ok("category", v.category)


@rule("category_hierarchy", "taxonomy", I, "Category expresses a hierarchy (e.g. 'Home > Sofas').")
def _cat_depth(v: ProductView) -> Out:
    if not v.category:
        return ne("category", "category")
    parts = [p for p in re.split(r"\s*(?:>|/|\|)\s*", v.category) if p]
    return ok("category", "") if len(parts) >= 2 else bad("category", v.category, "Single-level category.")


@rule("category_pack_recognised", "taxonomy", I, "Category maps to a known category pack (else the general pack applies).")
def _cat_pack(v: ProductView) -> Out:
    from app.modules.audit.rules.v2.packs import resolve_pack

    if not v.category:
        return ne("category", "category")
    pack = v.ctx.get("pack") or resolve_pack(v)
    return ok("category", pack) if pack != "general" else bad("category", v.category, "Category not recognised; generic pack used.")


# =========================================================================== variants (7)


def _variants_or_ne(v: ProductView) -> Tuple[Optional[List[Dict[str, Any]]], Optional[Out]]:
    vs = v.variants
    if vs is None:
        return None, ne("variants", "variants")
    if not vs:
        return None, na("variants", "Product has no variants.")
    return vs, None


@rule("variant_skus_unique", "variants", C, "Variant SKUs are unique within the product.")
def _v_sku(v: ProductView) -> Out:
    vs, early = _variants_or_ne(v)
    if early:
        return early
    skus = [x.get("sku") for x in vs if x.get("sku")]
    if len(vs) > 1 and len(skus) < len(vs):
        return bad("variants.sku", f"{len(vs) - len(skus)} without SKU", "Variants missing SKU.")
    if len(set(skus)) != len(skus):
        return bad("variants.sku", "duplicates", "Duplicate variant SKUs.")
    return ok("variants.sku", "")


@rule("variant_prices_present", "variants", W, "Every variant has a positive price.")
def _v_price(v: ProductView) -> Out:
    vs, early = _variants_or_ne(v)
    if early:
        return early
    for x in vs:
        p = v.parse_money(x.get("price"))
        if p is None or p <= 0:
            return bad("variants.price", str(x.get("sku") or x.get("title")), "Variant price missing/invalid.")
    return ok("variants.price", "")


@rule("variant_options_defined", "variants", W, "Multi-variant products define option values on each variant.")
def _v_opts(v: ProductView) -> Out:
    vs, early = _variants_or_ne(v)
    if early:
        return early
    if len(vs) < 2:
        return na("variants", "Single-variant product.")
    if not any("option_values" in x for x in vs):
        return ne("variants.option_values", "variant_option_values")
    for x in vs:
        if not x.get("option_values"):
            return bad("variants.option_values", str(x.get("sku") or x.get("title")), "Variant has no option values.")
    return ok("variants.option_values", "")


@rule("variant_option_combos_unique", "variants", C, "Variant option combinations are unique.")
def _v_combo(v: ProductView) -> Out:
    vs, early = _variants_or_ne(v)
    if early:
        return early
    combos = [tuple(sorted((x.get("option_values") or {}).items())) for x in vs if x.get("option_values")]
    if not combos:
        return na("variants", "No option values to compare.")
    return ok("variants.option_values", "") if len(set(combos)) == len(combos) else bad("variants.option_values", "duplicates", "Duplicate option combinations.")


@rule("variant_barcodes_valid", "variants", I, "Variant barcodes (if present) pass GTIN validation.")
def _v_gtin(v: ProductView) -> Out:
    vs, early = _variants_or_ne(v)
    if early:
        return early
    codes = [str(x.get("barcode")) for x in vs if x.get("barcode")]
    if not codes:
        return na("variants.barcode", "No variant barcodes present.")
    badc = [c for c in codes if not gtin_valid(c)]
    return bad("variants.barcode", ", ".join(badc[:3]), "Invalid variant barcodes.") if badc else ok("variants.barcode", "")


@rule("variant_count_within_limit", "variants", W, "Variant count is at most 100 (Shopify platform limit).")
def _v_limit(v: ProductView) -> Out:
    vs, early = _variants_or_ne(v)
    if early:
        return early
    return ok("variants", f"{len(vs)}") if len(vs) <= 100 else bad("variants", f"{len(vs)}", "Exceeds 100 variants.")


@rule("variant_availability_known", "variants", I, "Variants report availability.")
def _v_avail(v: ProductView) -> Out:
    vs, early = _variants_or_ne(v)
    if early:
        return early
    if not any("availability" in x for x in vs):
        return ne("variants.availability", "variant_availability")
    return ok("variants.availability", "") if all(x.get("availability") for x in vs) else bad("variants.availability", "unknown", "Some variants have unknown availability.")


# =========================================================================== policy (7)


@rule("banned_keywords", "policy", C, "No prohibited marketplace terms.")
def _banned(v: ProductView) -> Out:
    found = [k for k in BANNED_KEYWORDS if re.search(r"\b" + re.escape(k) + r"\b", v.corpus)]
    return bad("description", ", ".join(found), f"Banned term '{found[0]}'.") if found else ok("description", "")


@rule("unsupported_claims", "policy", C, "No unsupported absolute claims.")
def _unsupported(v: ProductView) -> Out:
    found = [k for k in UNSUPPORTED_CLAIMS if k in v.corpus]
    return bad("description", ", ".join(found), f"Unsupported claim '{found[0]}'.") if found else ok("description", "")


@rule("medical_claims", "policy", C, "No unverified medical/therapeutic claims.")
def _medical(v: ProductView) -> Out:
    m = re.search(r"\b(cures?|treats?|heals?|prevents? (?:disease|cancer|covid)|clinically proven|doctor recommended|anti-?viral)\b", v.corpus)
    return bad("description", m.group(0), "Therapeutic claim requires verified evidence.") if m else ok("description", "")


@rule("superlative_claims", "policy", W, "No unsubstantiated superlatives (#1, best in the world, guaranteed).")
def _superlative(v: ProductView) -> Out:
    m = re.search(r"(#1\b|\bnumber one\b|\bbest in the world\b|\bbest ever\b|\bworld'?s best\b|\b100% guaranteed\b|\bguaranteed to\b)", v.corpus)
    return bad("description", m.group(0), "Unsubstantiated superlative claim.") if m else ok("description", "")


@rule("urgency_language", "policy", I, "No pressure/urgency language.")
def _urgency(v: ProductView) -> Out:
    m = re.search(r"\b(act now|hurry|limited time|only \d+ left|while supplies last|last chance)\b", v.corpus)
    return bad("description", m.group(0), "Urgency language in catalog copy.") if m else ok("description", "")


@rule("no_external_contact_info", "policy", W, "No e-mail/phone/external contact details in copy.")
def _contact(v: ProductView) -> Out:
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+|\b(?:\+?\d[\d\s().-]{8,}\d)\b|whatsapp|wechat", v.description, re.I)
    return bad("description", m.group(0)[:40], "Contact details belong outside product copy.") if m else ok("description", "")


@rule("brand_policy_banned_terms", "policy", C, "Product copy avoids merchant brand-policy banned terms and forbidden claims.")
def _brand_policy_banned(v: ProductView) -> Out:
    from app.modules.knowledge.policy import policy_violations

    pol = v.ctx.get("brand_policy")
    if not pol:
        return ne("brand_policy", "brand_policy", msg="No active brand policy; nothing to evaluate against.")
    hits = policy_violations("title", v.title, {**pol, "required_title_terms": [], "max_title_length": None})
    hits += policy_violations("description", v.description, {**pol, "required_title_terms": [], "max_title_length": None})
    return bad("description", "; ".join(hits)[:300], hits[0]) if hits else ok("description", "")


@rule("brand_policy_title_requirements", "policy", W, "Title meets brand-policy required terms and maximum length.")
def _brand_policy_title(v: ProductView) -> Out:
    from app.modules.knowledge.policy import policy_violations

    pol = v.ctx.get("brand_policy")
    if not pol:
        return ne("brand_policy", "brand_policy", msg="No active brand policy; nothing to evaluate against.")
    if not pol.get("required_title_terms") and not pol.get("max_title_length"):
        return na("title", "Brand policy defines no title requirements.")
    if not v.title:
        return ne("title", "title")
    hits = policy_violations("title", v.title, {"required_title_terms": pol.get("required_title_terms", []), "max_title_length": pol.get("max_title_length")})
    return bad("title", "; ".join(hits)[:300], hits[0]) if hits else ok("title", "")


def common_rule_specs() -> List[RuleSpec]:
    return list(_RULES)
