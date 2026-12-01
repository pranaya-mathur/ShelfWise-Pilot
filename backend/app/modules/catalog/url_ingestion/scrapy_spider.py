"""
Production-Grade Scrapy Product Spider for ShelfWise.
Per Solution Extension v1.1 Section 04 (Extract structured facts first) & Section 06 (Canonical Mapping).

Enforces:
1. Tier 1: Scrapy XPath schema.org/Product JSON-LD extraction (handles root objects, arrays, and @graph blocks).
2. Tier 2: Scrapy CSS Selectors OpenGraph (og:title, og:description, og:image), Twitter Card, and Semantic HTML (h1) fallback.
3. Field Provenance Tracking: Records exact source paths, extraction methods, confidence scores, and timestamps.
4. "No Guessed Specifications" Invariant: Zero hallucinations; absent fields remain empty or None.
5. Deterministic fallback SKU generation from canonical URL when merchant SKU is absent.
"""

from datetime import datetime, timezone
import hashlib
import html
import json
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

import scrapy
from scrapy import Request
from scrapy.spidermiddlewares.httperror import HttpError
from twisted.internet.error import DNSLookupError, TCPTimedOutError, TimeoutError

from app.modules.catalog.url_ingestion.extractor import ExtractedProductData
from app.modules.catalog.url_ingestion.scrapy_middleware import pinned_dns_settings

logger = logging.getLogger("scrapy_product_spider")


class ShelfWiseProductSpider(scrapy.Spider):
    """
    Asynchronous Scrapy Spider for extracting structured e-commerce product data.
    Designed for single URL audits or concurrent bulk URL batches (≤20 URLs).
    """

    name = "shelfwise_product_spider"

    custom_settings = {
        "LOG_LEVEL": "WARNING",
        "DOWNLOAD_TIMEOUT": 10,
        "DOWNLOAD_MAXSIZE": 5 * 1024 * 1024,  # 5MB streaming cap
        "USER_AGENT": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "ROBOTSTXT_OBEY": False,
        "COOKIES_ENABLED": False,
        "DOWNLOAD_DELAY": 0.05,  # 50ms polite domain spacing
        "CONCURRENT_REQUESTS_PER_DOMAIN": 2,
        "RETRY_ENABLED": True,
        "RETRY_TIMES": 2,
        "DOWNLOADER_MIDDLEWARES": {
            "app.modules.catalog.url_ingestion.scrapy_middleware.SSRFAndSafetyMiddleware": 50,
        },
        # AUD-010: resolver pinned to SSRF-validated IPs (fails closed for unvalidated hosts)
        **pinned_dns_settings(),
    }

    def __init__(self, urls: Optional[List[str]] = None, target_url: Optional[str] = None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if target_url:
            self.start_urls_list = [target_url]
        elif urls:
            self.start_urls_list = urls if isinstance(urls, list) else [urls]
        else:
            self.start_urls_list = []

        # Store outputs and errors directly on spider instance
        self.results: Dict[str, ExtractedProductData] = {}
        self.errors: Dict[str, Dict[str, Any]] = {}

    def start_requests(self):
        """Dispatches Scrapy requests for each target URL."""
        for url in self.start_urls_list:
            yield Request(
                url=url,
                callback=self.parse_product,
                errback=self.handle_error,
                dont_filter=True,
                meta={"original_url": url},
            )

    def parse_product(self, response: scrapy.http.Response):
        """
        Parses fetched HTML response into a standardized ExtractedProductData DTO
        using two-tier extraction: XPath JSON-LD first, then CSS Selectors fallback.
        """
        original_url = response.meta.get("original_url", response.url)
        canonical_url = self._extract_canonical_url(response) or response.url

        field_provenance: Dict[str, Dict[str, Any]] = {}
        warnings: List[str] = []

        # Tier 1: Extract structured JSON-LD data via XPath
        json_ld_facts = self._extract_json_ld(response)

        # Tier 2: Extract HTML / OpenGraph fallback facts via CSS Selectors
        html_facts = self._extract_html_fallback(response)

        # Merge facts with Tier 1 precedence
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
        extraction_tier = "HTML_FALLBACK"

        now_iso = datetime.now(timezone.utc).isoformat()

        # 1. Title Resolution
        if json_ld_facts.get("title"):
            title = json_ld_facts["title"]
            field_provenance["title"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }
            extraction_tier = "JSON_LD"
        elif html_facts.get("title"):
            title = html_facts["title"]
            field_provenance["title"] = {
                "source_path": html_facts.get("title_source", "meta[property='og:title']"),
                "extraction_method": "scrapy_css_fallback",
                "confidence": 0.75,
                "extracted_at": now_iso,
                "status": "FALLBACK",
            }
            warnings.append("Extracted title from fallback meta/heading tags (schema.org JSON-LD absent)")

        if not title:
            # Cannot produce a usable canonical product without a title
            self.errors[original_url] = {
                "error_code": "REQUIRED_TITLE_MISSING",
                "error_message": "Could not extract a product title from JSON-LD, OpenGraph, or semantic HTML",
            }
            return

        # 2. Description Resolution
        if json_ld_facts.get("description"):
            description = json_ld_facts["description"]
            field_provenance["description"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }
        elif html_facts.get("description"):
            description = html_facts["description"]
            field_provenance["description"] = {
                "source_path": html_facts.get("description_source", "meta[property='og:description']"),
                "extraction_method": "scrapy_css_fallback",
                "confidence": 0.75,
                "extracted_at": now_iso,
                "status": "FALLBACK",
            }

        # 3. Brand & Model Resolution
        if json_ld_facts.get("brand"):
            brand = json_ld_facts["brand"]
            field_provenance["brand"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }
        if json_ld_facts.get("model"):
            model = json_ld_facts["model"]
            field_provenance["model"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }

        # 4. Category Resolution
        if json_ld_facts.get("category"):
            category = json_ld_facts["category"]
            field_provenance["category"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }

        # 5. Price & Currency Resolution
        if json_ld_facts.get("price"):
            price = json_ld_facts["price"]
            currency = json_ld_facts.get("currency")
            field_provenance["price"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }
        elif html_facts.get("price"):
            price = html_facts["price"]
            currency = html_facts.get("currency")
            field_provenance["price"] = {
                "source_path": "meta[property='product:price:amount']",
                "extraction_method": "scrapy_css_fallback",
                "confidence": 0.8,
                "extracted_at": now_iso,
                "status": "FALLBACK",
            }

        # 6. Image URLs Resolution
        if json_ld_facts.get("image_urls"):
            image_urls = json_ld_facts["image_urls"]
            image_url = image_urls[0] if image_urls else None
            field_provenance["image_url"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }
        elif html_facts.get("image_url"):
            image_url = html_facts["image_url"]
            image_urls = [image_url]
            field_provenance["image_url"] = {
                "source_path": html_facts.get("image_source", "meta[property='og:image']"),
                "extraction_method": "scrapy_css_fallback",
                "confidence": 0.75,
                "extracted_at": now_iso,
                "status": "FALLBACK",
            }

        # 7. Specifications (No Guessed Specifications Invariant)
        if json_ld_facts.get("specifications"):
            specifications = json_ld_facts["specifications"]
            field_provenance["specifications"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }

        # 8. Deterministic SKU Generation / Extraction
        if json_ld_facts.get("sku"):
            sku = json_ld_facts["sku"]
            field_provenance["sku"] = {
                "source_path": "//script[@type='application/ld+json']",
                "extraction_method": "scrapy_xpath_jsonld",
                "confidence": 1.0,
                "extracted_at": now_iso,
                "status": "VERIFIED",
            }
        else:
            sku_hash = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:10].upper()
            sku = f"URL-{sku_hash}"
            field_provenance["sku"] = {
                "source_path": "canonical_url_hash",
                "extraction_method": "deterministic_sha256",
                "confidence": 0.85,
                "extracted_at": now_iso,
                "status": "GENERATED",
            }
            warnings.append(f"Merchant SKU absent; generated deterministic fallback SKU: {sku}")

        # Determine hybrid tier
        if json_ld_facts.get("title") and html_facts.get("image_url") and not json_ld_facts.get("image_urls"):
            extraction_tier = "HYBRID"

        self.results[original_url] = ExtractedProductData(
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
            field_provenance=field_provenance,
            warnings=warnings,
            extraction_tier=extraction_tier,
        )

    def handle_error(self, failure):
        """Translates Scrapy and network failures into actionable ShelfWise error structures."""
        original_url = failure.request.meta.get("original_url", failure.request.url)

        # Check for SSRF or Safety middleware abort
        if failure.request.meta.get("ssrf_error_code"):
            self.errors[original_url] = {
                "error_code": failure.request.meta["ssrf_error_code"],
                "error_message": failure.request.meta.get("ssrf_error_message", "Blocked by SSRF security policy"),
            }
            return

        # Fallback: parse IgnoreRequest message if meta was not preserved
        err_msg = str(failure.getErrorMessage() or failure.value or "")
        if "[SSRF_BLOCKED]" in err_msg:
            code = "SSRF_BLOCKED"
            # Message format: [SSRF_BLOCKED] {code}: {message}
            try:
                after = err_msg.split("[SSRF_BLOCKED]", 1)[1].strip()
                if ":" in after:
                    maybe_code, maybe_msg = after.split(":", 1)
                    if maybe_code.strip():
                        code = maybe_code.strip()
                    err_msg = maybe_msg.strip() or err_msg
            except Exception:
                pass
            self.errors[original_url] = {
                "error_code": code,
                "error_message": err_msg,
            }
            return

        if failure.request.meta.get("fetch_error_code"):
            self.errors[original_url] = {
                "error_code": failure.request.meta["fetch_error_code"],
                "error_message": str(failure.value),
            }
            return

        # Check for HTTP status errors (404, 429, 403, 500)
        if failure.check(HttpError):
            response = failure.value.response
            status = response.status
            if status == 404:
                self.errors[original_url] = {"error_code": "HTTP_404_NOT_FOUND", "error_message": "Product page not found (404)"}
            elif status == 429:
                self.errors[original_url] = {"error_code": "RATE_LIMITED", "error_message": "Rate limited by target storefront (429)"}
            elif status == 403:
                self.errors[original_url] = {"error_code": "ACCESS_FORBIDDEN", "error_message": "Access denied / Cloudflare challenge (403)"}
            else:
                self.errors[original_url] = {"error_code": f"HTTP_{status}", "error_message": f"Storefront returned HTTP status {status}"}
            return

        # Check for DNS or Connection Timeouts
        if failure.check(DNSLookupError):
            self.errors[original_url] = {"error_code": "DNS_RESOLUTION_FAILED", "error_message": "Could not resolve hostname"}
            return

        if failure.check(TimeoutError, TCPTimedOutError):
            self.errors[original_url] = {"error_code": "TIMEOUT", "error_message": "Connection timed out"}
            return

        # Generic network / extraction failure
        self.errors[original_url] = {
            "error_code": "FETCH_FAILED",
            "error_message": str(failure.getErrorMessage()),
        }

    def _extract_json_ld(self, response: scrapy.http.Response) -> Dict[str, Any]:
        """Extracts and normalizes schema.org/Product data from all JSON-LD blocks using Scrapy XPath."""
        facts: Dict[str, Any] = {}
        script_texts = response.xpath('//script[@type="application/ld+json"]/text()').getall()

        for text in script_texts:
            clean_text = text.strip()
            if not clean_text:
                continue
            try:
                data = json.loads(clean_text)
            except Exception:
                continue

            product_obj = self._find_product_object(data)
            if not product_obj:
                continue

            # Title / Name
            name = product_obj.get("name") or product_obj.get("headline")
            if name and isinstance(name, str) and not facts.get("title"):
                facts["title"] = html.unescape(name.strip())

            # Description
            desc = product_obj.get("description")
            if desc and isinstance(desc, str) and not facts.get("description"):
                facts["description"] = html.unescape(desc.strip())

            # SKU
            sku = product_obj.get("sku") or product_obj.get("productID") or product_obj.get("gtin")
            if sku and isinstance(sku, str) and not facts.get("sku"):
                facts["sku"] = sku.strip()

            # Brand
            brand_val = product_obj.get("brand")
            if isinstance(brand_val, dict):
                facts["brand"] = brand_val.get("name")
            elif isinstance(brand_val, str):
                facts["brand"] = brand_val.strip()

            # Model
            model_val = product_obj.get("model")
            if isinstance(model_val, dict):
                facts["model"] = model_val.get("name")
            elif isinstance(model_val, str):
                facts["model"] = model_val.strip()

            # Category
            cat_val = product_obj.get("category")
            if isinstance(cat_val, str):
                facts["category"] = cat_val.strip()

            # Offers (Price & Currency)
            offers = product_obj.get("offers")
            if offers:
                if isinstance(offers, list) and offers:
                    first_offer = offers[0]
                elif isinstance(offers, dict):
                    first_offer = offers
                else:
                    first_offer = None

                if first_offer and isinstance(first_offer, dict):
                    p = first_offer.get("price")
                    c = first_offer.get("priceCurrency")
                    if p is not None:
                        facts["price"] = str(p).strip()
                    if c is not None:
                        facts["currency"] = str(c).strip().upper()

            # Images
            imgs: List[str] = []
            img_val = product_obj.get("image")
            if isinstance(img_val, list):
                for item in img_val:
                    if isinstance(item, str) and item.strip():
                        imgs.append(item.strip())
                    elif isinstance(item, dict) and item.get("url"):
                        imgs.append(item["url"].strip())
            elif isinstance(img_val, str) and img_val.strip():
                imgs.append(img_val.strip())
            elif isinstance(img_val, dict) and img_val.get("url"):
                imgs.append(img_val["url"].strip())

            if imgs and not facts.get("image_urls"):
                facts["image_urls"] = imgs

            # Specifications from additionalProperty
            specs: Dict[str, Any] = {}
            add_props = product_obj.get("additionalProperty")
            if isinstance(add_props, list):
                for prop in add_props:
                    if isinstance(prop, dict) and prop.get("name") and prop.get("value") is not None:
                        specs[str(prop["name"]).strip()] = str(prop["value"]).strip()
            if specs and not facts.get("specifications"):
                facts["specifications"] = specs

        return facts

    def _find_product_object(self, data: Any) -> Optional[Dict[str, Any]]:
        """Recursively resolves schema.org/Product or @graph arrays."""
        if isinstance(data, dict):
            type_val = data.get("@type")
            if type_val == "Product" or (isinstance(type_val, list) and "Product" in type_val):
                return data

            graph = data.get("@graph")
            if isinstance(graph, list):
                for item in graph:
                    p = self._find_product_object(item)
                    if p:
                        return p

        elif isinstance(data, list):
            for item in data:
                p = self._find_product_object(item)
                if p:
                    return p

        return None

    def _extract_html_fallback(self, response: scrapy.http.Response) -> Dict[str, Any]:
        """Extracts OpenGraph, Twitter Cards, and semantic HTML fallback tags using Scrapy CSS."""
        facts: Dict[str, Any] = {}

        # 1. Fallback Title
        og_title = response.css('meta[property="og:title"]::attr(content)').get()
        twitter_title = response.css('meta[name="twitter:title"]::attr(content)').get()
        h1 = response.css("h1::text").get()
        title_tag = response.css("title::text").get()

        if og_title and og_title.strip():
            facts["title"] = html.unescape(og_title.strip())
            facts["title_source"] = "meta[property='og:title']"
        elif twitter_title and twitter_title.strip():
            facts["title"] = html.unescape(twitter_title.strip())
            facts["title_source"] = "meta[name='twitter:title']"
        elif h1 and h1.strip():
            facts["title"] = html.unescape(h1.strip())
            facts["title_source"] = "h1"
        elif title_tag and title_tag.strip():
            # Clean common title site suffixes (e.g. "Product Name | Brand")
            raw_title = title_tag.strip().split("|")[0].split(" - ")[0].strip()
            facts["title"] = html.unescape(raw_title)
            facts["title_source"] = "title"

        # 2. Fallback Description
        og_desc = response.css('meta[property="og:description"]::attr(content)').get()
        meta_desc = response.css('meta[name="description"]::attr(content)').get()
        if og_desc and og_desc.strip():
            facts["description"] = html.unescape(og_desc.strip())
            facts["description_source"] = "meta[property='og:description']"
        elif meta_desc and meta_desc.strip():
            facts["description"] = html.unescape(meta_desc.strip())
            facts["description_source"] = "meta[name='description']"

        # 3. Fallback Image
        og_img = response.css('meta[property="og:image"]::attr(content)').get()
        if og_img and og_img.strip():
            facts["image_url"] = urljoin(response.url, og_img.strip())
            facts["image_source"] = "meta[property='og:image']"

        # 4. Fallback Price
        price_amount = response.css('meta[property="product:price:amount"]::attr(content)').get()
        price_curr = response.css('meta[property="product:price:currency"]::attr(content)').get()
        if price_amount and price_amount.strip():
            facts["price"] = price_amount.strip()
            if price_curr and price_curr.strip():
                facts["currency"] = price_curr.strip().upper()

        return facts

    def _extract_canonical_url(self, response: scrapy.http.Response) -> Optional[str]:
        """Extracts <link rel='canonical' href='...'> if present."""
        canonical = response.css('link[rel="canonical"]::attr(href)').get()
        if canonical and canonical.strip():
            return urljoin(response.url, canonical.strip())
        return None

