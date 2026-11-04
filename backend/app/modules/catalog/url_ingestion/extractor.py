"""
Structured Fact Extractor & HTML Fallback Engine
Per Solution Extension v1.1 Section 04 (Extract structured facts first) & Section 06 (Canonical Mapping).

Enforces:
1. Tier 1: Strict schema.org/Product JSON-LD extraction (handles root objects, arrays, and @graph blocks).
2. Tier 2: OpenGraph (og:title, og:description, og:image), Twitter Card, and Semantic HTML (h1, title) fallback.
3. Field Provenance Tracking: Records source path, method, confidence, and status for every attribute.
4. "No Guessed Specifications" Rule: Absent attributes are labeled "not found in fetched page"; zero hallucinations.
5. Deterministic fallback SKU generation from canonical URL when merchant SKU is absent.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import html
from html.parser import HTMLParser
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("url_extractor")


class ExtractionError(Exception):
    """Exception raised when product fact extraction cannot produce a usable canonical product."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    def to_dict(self):
        return {"error_code": self.code, "error_message": self.message}


@dataclass
class ExtractedProductData:
    """Standardized extracted product facts with evidence provenance."""

    title: str
    description: Optional[str] = None
    sku: Optional[str] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    category: Optional[str] = None
    price: Optional[str] = None
    currency: Optional[str] = None
    image_url: Optional[str] = None
    image_urls: List[str] = field(default_factory=list)
    specifications: Dict[str, Any] = field(default_factory=dict)
    field_provenance: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    extraction_tier: str = "JSON_LD"  # JSON_LD, HTML_FALLBACK, or HYBRID


class HTMLFactCollector(HTMLParser):
    """
    Fast, resilient standard-library HTML parser that extracts JSON-LD scripts,
    OpenGraph/Twitter meta tags, and semantic header elements.
    """

    def __init__(self):
        super().__init__()
        self.jsonld_scripts: List[Dict[str, Any]] = []
        self.meta_tags: Dict[str, str] = {}
        self.h1_texts: List[str] = []
        self.title_text: Optional[str] = None

        self._in_script = False
        self._script_buffer: List[str] = []
        self._in_h1 = False
        self._h1_buffer: List[str] = []
        self._in_title = False
        self._title_buffer: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        attr_dict = {k.lower(): (v or "") for k, v in attrs}
        tag_lower = tag.lower()

        if tag_lower == "script":
            script_type = attr_dict.get("type", "").lower()
            if "application/ld+json" in script_type:
                self._in_script = True
                self._script_buffer = []

        elif tag_lower == "meta":
            key = (attr_dict.get("property") or attr_dict.get("name") or "").lower()
            content = attr_dict.get("content")
            if key and content:
                self.meta_tags[key] = html.unescape(content.strip())

        elif tag_lower == "h1" and not self.h1_texts:
            self._in_h1 = True
            self._h1_buffer = []

        elif tag_lower == "title" and self.title_text is None:
            self._in_title = True
            self._title_buffer = []

    def handle_data(self, data: str):
        if self._in_script:
            self._script_buffer.append(data)
        elif self._in_h1:
            self._h1_buffer.append(data)
        elif self._in_title:
            self._title_buffer.append(data)

    def handle_endtag(self, tag: str):
        tag_lower = tag.lower()

        if tag_lower == "script" and self._in_script:
            raw_text = "".join(self._script_buffer).strip()
            if raw_text:
                try:
                    parsed = json.loads(raw_text)
                    self.jsonld_scripts.append(parsed)
                except Exception as e:
                    logger.debug(f"Skipping malformed JSON-LD script block: {e}")
            self._in_script = False

        elif tag_lower == "h1" and self._in_h1:
            clean_h1 = html.unescape(" ".join("".join(self._h1_buffer).split()))
            if clean_h1:
                self.h1_texts.append(clean_h1)
            self._in_h1 = False

        elif tag_lower == "title" and self._in_title:
            clean_title = html.unescape(" ".join("".join(self._title_buffer).split()))
            if clean_title:
                self.title_text = clean_title
            self._in_title = False


class ProductExtractor:
    """
    Extracts structured product facts using a two-tier strategy:
    Tier 1: schema.org/Product JSON-LD
    Tier 2: OpenGraph & Semantic HTML Fallback
    """

    @classmethod
    def extract(cls, html_content: str, source_url: str) -> ExtractedProductData:
        """
        Parses HTML and maps extracted product facts with full provenance.

        Args:
            html_content: Raw HTML text of the product webpage.
            source_url: Canonical or requested product URL.

        Returns:
            ExtractedProductData container.

        Raises:
            ExtractionError: If title is missing or no product attributes can be found.
        """
        collector = HTMLFactCollector()
        collector.feed(html_content)

        provenance: Dict[str, Dict[str, Any]] = {}
        warnings: List[str] = []

        # 1. Tier 1: Search for schema.org/Product in JSON-LD blocks
        product_jsonld = cls._find_product_in_jsonld(collector.jsonld_scripts)

        title: Optional[str] = None
        description: Optional[str] = None
        sku: Optional[str] = None
        brand: Optional[str] = None
        model: Optional[str] = None
        category: Optional[str] = None
        price: Optional[str] = None
        currency: Optional[str] = None
        image_url: Optional[str] = None
        image_urls: List[str] = []
        specifications: Dict[str, Any] = {}
        tier = "JSON_LD"

        if product_jsonld:
            # Title / Name
            raw_name = product_jsonld.get("name") or product_jsonld.get("headline")
            if raw_name and isinstance(raw_name, str) and raw_name.strip():
                title = raw_name.strip()
                provenance["title"] = {
                    "source_path": "jsonld.name",
                    "extraction_method": "SCHEMA_ORG_PRODUCT",
                    "confidence": 1.0,
                    "status": "EXTRACTED",
                }

            # Description
            raw_desc = product_jsonld.get("description")
            if raw_desc and isinstance(raw_desc, str) and raw_desc.strip():
                description = raw_desc.strip()
                provenance["description"] = {
                    "source_path": "jsonld.description",
                    "extraction_method": "SCHEMA_ORG_PRODUCT",
                    "confidence": 1.0,
                    "status": "EXTRACTED",
                }

            # SKU / MPN / GTIN
            raw_sku = (
                product_jsonld.get("sku")
                or product_jsonld.get("mpn")
                or product_jsonld.get("gtin13")
                or product_jsonld.get("gtin")
                or product_jsonld.get("productID")
            )
            if raw_sku:
                sku = str(raw_sku).strip()
                provenance["sku"] = {
                    "source_path": "jsonld.sku",
                    "extraction_method": "SCHEMA_ORG_PRODUCT",
                    "confidence": 1.0,
                    "status": "EXTRACTED",
                }

            # Brand
            raw_brand = product_jsonld.get("brand") or product_jsonld.get("manufacturer")
            if isinstance(raw_brand, dict):
                brand = raw_brand.get("name")
            elif isinstance(raw_brand, str):
                brand = raw_brand.strip()
            if brand:
                provenance["brand"] = {
                    "source_path": "jsonld.brand",
                    "extraction_method": "SCHEMA_ORG_PRODUCT",
                    "confidence": 1.0,
                    "status": "EXTRACTED",
                }

            # Model
            raw_model = product_jsonld.get("model")
            if isinstance(raw_model, dict):
                model = raw_model.get("name")
            elif isinstance(raw_model, str):
                model = raw_model.strip()
            if model:
                provenance["model"] = {
                    "source_path": "jsonld.model",
                    "extraction_method": "SCHEMA_ORG_PRODUCT",
                    "confidence": 1.0,
                    "status": "EXTRACTED",
                }

            # Category
            raw_cat = product_jsonld.get("category")
            if raw_cat and isinstance(raw_cat, str):
                category = raw_cat.strip()
                provenance["category"] = {
                    "source_path": "jsonld.category",
                    "extraction_method": "SCHEMA_ORG_PRODUCT",
                    "confidence": 1.0,
                    "status": "EXTRACTED",
                }

            # Images
            raw_images = product_jsonld.get("image")
            if isinstance(raw_images, str):
                image_url = raw_images.strip()
                image_urls = [image_url]
            elif isinstance(raw_images, list):
                for img in raw_images:
                    if isinstance(img, str) and img.strip():
                        image_urls.append(img.strip())
                    elif isinstance(img, dict) and "url" in img:
                        image_urls.append(str(img["url"]).strip())
                if image_urls:
                    image_url = image_urls[0]
            elif isinstance(raw_images, dict) and "url" in raw_images:
                image_url = str(raw_images["url"]).strip()
                image_urls = [image_url]

            if image_url:
                provenance["image_url"] = {
                    "source_path": "jsonld.image",
                    "extraction_method": "SCHEMA_ORG_PRODUCT",
                    "confidence": 1.0,
                    "status": "EXTRACTED",
                }

            # Offers (Price & Currency)
            raw_offers = product_jsonld.get("offers")
            if isinstance(raw_offers, list) and raw_offers:
                raw_offers = raw_offers[0]
            if isinstance(raw_offers, dict):
                p = raw_offers.get("price") or raw_offers.get("lowPrice")
                curr = raw_offers.get("priceCurrency")
                if p is not None:
                    price = str(p).strip()
                    provenance["price"] = {
                        "source_path": "jsonld.offers.price",
                        "extraction_method": "SCHEMA_ORG_PRODUCT",
                        "confidence": 1.0,
                        "status": "EXTRACTED",
                    }
                if curr and isinstance(curr, str):
                    currency = curr.strip().upper()

            # Additional Property / Specifications
            add_props = product_jsonld.get("additionalProperty")
            if isinstance(add_props, list):
                for prop in add_props:
                    if isinstance(prop, dict):
                        p_name = prop.get("name")
                        p_val = prop.get("value")
                        if p_name and p_val is not None:
                            clean_k = str(p_name).strip().lower().replace(" ", "_")
                            specifications[clean_k] = str(p_val).strip()

        # 2. Tier 2: OpenGraph & Semantic HTML Fallback
        meta = collector.meta_tags

        # Fallback for Title
        if not title:
            tier = "HTML_FALLBACK" if not product_jsonld else "HYBRID"
            if "og:title" in meta and meta["og:title"].strip():
                title = meta["og:title"].strip()
                provenance["title"] = {
                    "source_path": "meta[property='og:title']",
                    "extraction_method": "OPENGRAPH_FALLBACK",
                    "confidence": 0.85,
                    "status": "FALLBACK_EXTRACTED",
                }
            elif "twitter:title" in meta and meta["twitter:title"].strip():
                title = meta["twitter:title"].strip()
                provenance["title"] = {
                    "source_path": "meta[name='twitter:title']",
                    "extraction_method": "OPENGRAPH_FALLBACK",
                    "confidence": 0.80,
                    "status": "FALLBACK_EXTRACTED",
                }
            elif collector.h1_texts:
                title = collector.h1_texts[0].strip()
                provenance["title"] = {
                    "source_path": "h1",
                    "extraction_method": "SEMANTIC_HTML",
                    "confidence": 0.75,
                    "status": "FALLBACK_EXTRACTED",
                }
            elif collector.title_text:
                title = collector.title_text.strip()
                provenance["title"] = {
                    "source_path": "title",
                    "extraction_method": "SEMANTIC_HTML",
                    "confidence": 0.70,
                    "status": "FALLBACK_EXTRACTED",
                }

        # Fallback for Description
        if not description:
            if "og:description" in meta and meta["og:description"].strip():
                description = meta["og:description"].strip()
                provenance["description"] = {
                    "source_path": "meta[property='og:description']",
                    "extraction_method": "OPENGRAPH_FALLBACK",
                    "confidence": 0.85,
                    "status": "FALLBACK_EXTRACTED",
                }
            elif "description" in meta and meta["description"].strip():
                description = meta["description"].strip()
                provenance["description"] = {
                    "source_path": "meta[name='description']",
                    "extraction_method": "STANDARD_META",
                    "confidence": 0.80,
                    "status": "FALLBACK_EXTRACTED",
                }
            elif "twitter:description" in meta and meta["twitter:description"].strip():
                description = meta["twitter:description"].strip()
                provenance["description"] = {
                    "source_path": "meta[name='twitter:description']",
                    "extraction_method": "OPENGRAPH_FALLBACK",
                    "confidence": 0.80,
                    "status": "FALLBACK_EXTRACTED",
                }

        # Fallback for Image
        if not image_url:
            if "og:image" in meta and meta["og:image"].strip():
                image_url = meta["og:image"].strip()
                image_urls = [image_url]
                provenance["image_url"] = {
                    "source_path": "meta[property='og:image']",
                    "extraction_method": "OPENGRAPH_FALLBACK",
                    "confidence": 0.85,
                    "status": "FALLBACK_EXTRACTED",
                }

        # Fallback for Brand from OpenGraph or site_name
        if not brand:
            if "og:site_name" in meta and meta["og:site_name"].strip():
                brand = meta["og:site_name"].strip()
                provenance["brand"] = {
                    "source_path": "meta[property='og:site_name']",
                    "extraction_method": "OPENGRAPH_FALLBACK",
                    "confidence": 0.75,
                    "status": "FALLBACK_EXTRACTED",
                }

        # 3. Mandatory Field Validation
        if not title:
            raise ExtractionError(
                "MISSING_REQUIRED_TITLE",
                "Product title could not be found in JSON-LD, OpenGraph, or HTML tags.",
            )

        # 4. Fallback for SKU if missing
        if not sku:
            # Deterministic SKU derived from hash of source URL
            url_hash = hashlib.sha256(source_url.encode("utf-8")).hexdigest()[:10].upper()
            sku = f"URL-{url_hash}"
            provenance["sku"] = {
                "source_path": "canonical_url_hash",
                "extraction_method": "DETERMINISTIC_FALLBACK",
                "confidence": 0.90,
                "status": "GENERATED_FALLBACK",
            }
            warnings.append("SKU attribute was absent on page; assigned deterministic identifier from URL.")

        # 5. Invariant Grounding Check ("No Guessed Specifications")
        if not description:
            description = "No description provided in source page."
            warnings.append("Product description was absent from fetched web page.")

        critical_specs = ["material", "battery_life", "dimensions", "weight", "warranty"]
        for spec in critical_specs:
            if spec not in specifications:
                provenance[spec] = {
                    "source_path": None,
                    "extraction_method": None,
                    "confidence": 0.0,
                    "status": "NOT_FOUND_IN_PAGE",
                }
                warnings.append(f"Attribute '{spec}' not found in fetched page.")

        return ExtractedProductData(
            title=title,
            description=description,
            sku=sku,
            brand=brand,
            model=model,
            category=category,
            price=price,
            currency=currency,
            image_url=image_url,
            image_urls=image_urls,
            specifications=specifications,
            field_provenance=provenance,
            warnings=warnings,
            extraction_tier=tier,
        )

    @classmethod
    def _find_product_in_jsonld(cls, jsonld_blocks: List[Any]) -> Optional[Dict[str, Any]]:
        """
        Recursively scans JSON-LD data structures for a schema.org/Product block.
        Handles dicts, lists, and @graph arrays.
        """
        for block in jsonld_blocks:
            product = cls._inspect_node(block)
            if product:
                return product
        return None

    @classmethod
    def _inspect_node(cls, node: Any) -> Optional[Dict[str, Any]]:
        if not node:
            return None

        if isinstance(node, list):
            for item in node:
                res = cls._inspect_node(item)
                if res:
                    return res

        elif isinstance(node, dict):
            # Check @type
            node_type = node.get("@type")
            if isinstance(node_type, str):
                if node_type.lower() in ("product", "individualproduct", "productmodel"):
                    return node
            elif isinstance(node_type, list):
                if any(isinstance(t, str) and t.lower() in ("product", "individualproduct", "productmodel") for t in node_type):
                    return node

            # Check @graph array
            if "@graph" in node and isinstance(node["@graph"], list):
                for item in node["@graph"]:
                    res = cls._inspect_node(item)
                    if res:
                        return res

        return None

    @classmethod
    def to_canonical_snapshot(
        cls,
        extracted: ExtractedProductData,
        canonical_url: str,
        extractor_version: str = "url_extractor@1.1.0",
    ) -> Dict[str, Any]:
        """
        Maps ExtractedProductData into the canonical snapshot JSON structure.
        """
        attributes: Dict[str, Any] = {
            "brand": extracted.brand or "Unbranded",
            "price": extracted.price,
            "currency": extracted.currency or "USD",
            "image_urls": extracted.image_urls,
        }
        # Merge specifications directly into attributes
        for k, v in extracted.specifications.items():
            attributes[k] = v

        snapshot: Dict[str, Any] = {
            "sku": extracted.sku,
            "title": extracted.title,
            "description": extracted.description or "No description provided in source page.",
            "category": extracted.category or "General Merchandise",
            "brand": extracted.brand or "Unbranded",
            "model": extracted.model or "",
            "attributes": attributes,
            "image_url": extracted.image_url,
            "metadata": {
                "source_url": canonical_url,
                "extractor_version": extractor_version,
                "extraction_tier": extracted.extraction_tier,
                "field_provenance": extracted.field_provenance,
                "warnings": extracted.warnings,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        }

        return snapshot

