"""
Unit tests for ShelfWise Scrapy Spider & SSRF Middleware (Step 2 Verification).
Verifies:
1. SSRF and Safety Downloader Middleware (blocks 127.0.0.1, AWS metadata, 5MB cap, non-HTML).
2. ShelfWiseProductSpider Tier 1 JSON-LD extraction via Scrapy XPath.
3. ShelfWiseProductSpider Tier 2 OpenGraph/Semantic HTML fallback via Scrapy CSS.
4. Field provenance tracking with exact extraction method and confidence.
5. Deterministic fallback SKU generation.
"""

import ipaddress
import json
import pytest
from scrapy.exceptions import IgnoreRequest
from scrapy.http import HtmlResponse, Request, Response

from app.modules.catalog.url_ingestion.scrapy_middleware import SSRFAndSafetyMiddleware
from app.modules.catalog.url_ingestion.scrapy_spider import ShelfWiseProductSpider
from app.modules.catalog.url_ingestion.ssrf import SSRFValidator


class TestScrapyMiddleware:
    """Tests for SSRFAndSafetyMiddleware."""

    def test_blocks_loopback_ip(self):
        middleware = SSRFAndSafetyMiddleware()
        spider = ShelfWiseProductSpider()
        req = Request(url="http://127.0.0.1/internal-admin")

        with pytest.raises(IgnoreRequest) as exc_info:
            middleware.process_request(req, spider)

        assert "SSRF_BLOCKED" in str(exc_info.value)
        assert req.meta.get("ssrf_error_code") == "SSRF_BLOCKED"

    def test_blocks_aws_metadata(self):
        middleware = SSRFAndSafetyMiddleware()
        spider = ShelfWiseProductSpider()
        req = Request(url="http://169.254.169.254/latest/meta-data")

        with pytest.raises(IgnoreRequest) as exc_info:
            middleware.process_request(req, spider)

        assert "SSRF_BLOCKED" in str(exc_info.value)
        assert req.meta.get("ssrf_error_code") == "SSRF_BLOCKED"

    def test_permits_public_url(self, monkeypatch):
        middleware = SSRFAndSafetyMiddleware()
        spider = ShelfWiseProductSpider()
        req = Request(url="https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html")

        # Mock DNS resolution to public IP so test runs offline/sandboxed
        monkeypatch.setattr(
            SSRFValidator,
            "_resolve_host_ips",
            lambda hostname: [ipaddress.ip_address("104.21.32.1")],
        )

        # Public URL should return None (allowing request to proceed down the chain)
        res = middleware.process_request(req, spider)
        assert res is None
        assert req.meta.get("resolved_ip") == "104.21.32.1"
        assert "validated_url" in req.meta

    def test_blocks_oversized_payload(self):
        middleware = SSRFAndSafetyMiddleware()
        spider = ShelfWiseProductSpider()
        req = Request(url="https://example.com/huge-file.html")
        huge_body = b"A" * (6 * 1024 * 1024)  # 6MB
        res = Response(url="https://example.com/huge-file.html", body=huge_body)

        with pytest.raises(IgnoreRequest) as exc_info:
            middleware.process_response(req, res, spider)

        assert "5MB maximum" in str(exc_info.value)

    def test_blocks_binary_content_type(self):
        middleware = SSRFAndSafetyMiddleware()
        spider = ShelfWiseProductSpider()
        req = Request(url="https://example.com/product.pdf")
        res = Response(
            url="https://example.com/product.pdf",
            headers={"Content-Type": "application/pdf"},
            body=b"%PDF-1.4...",
        )

        with pytest.raises(IgnoreRequest) as exc_info:
            middleware.process_response(req, res, spider)

        assert "Unsupported content type" in str(exc_info.value)


class TestScrapyProductSpider:
    """Tests for ShelfWiseProductSpider extraction capabilities."""

    def test_tier1_jsonld_extraction(self):
        spider = ShelfWiseProductSpider()
        url = "https://store.example.com/products/wireless-earbuds"

        json_ld_content = {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": "Sony WH-1000XM5 Wireless Headphones",
            "description": "Industry leading noise canceling headphones.",
            "sku": "WH1000XM5-BLK",
            "brand": {"@type": "Brand", "name": "Sony"},
            "offers": {
                "@type": "Offer",
                "price": "399.99",
                "priceCurrency": "USD",
            },
            "image": "https://store.example.com/images/sony-xm5.jpg",
            "additionalProperty": [
                {"name": "Color", "value": "Black"},
                {"name": "Battery Life", "value": "30 Hours"},
            ],
        }

        html = f"""
        <html>
        <head>
            <script type="application/ld+json">
            {json.dumps(json_ld_content)}
            </script>
        </head>
        <body><h1>Sony Headphones</h1></body>
        </html>
        """

        response = HtmlResponse(url=url, body=html.encode("utf-8"), encoding="utf-8")
        response.request = Request(url=url, meta={"original_url": url})

        spider.parse_product(response)

        assert url in spider.results
        data = spider.results[url]

        assert data.title == "Sony WH-1000XM5 Wireless Headphones"
        assert data.sku == "WH1000XM5-BLK"
        assert data.brand == "Sony"
        assert data.price == "399.99"
        assert data.currency == "USD"
        assert data.image_url == "https://store.example.com/images/sony-xm5.jpg"
        assert data.specifications == {"Color": "Black", "Battery Life": "30 Hours"}
        assert data.extraction_tier == "JSON_LD"

        # Verify field provenance
        assert data.field_provenance["title"]["extraction_method"] == "scrapy_xpath_jsonld"
        assert data.field_provenance["title"]["confidence"] == 1.0
        assert data.field_provenance["sku"]["extraction_method"] == "scrapy_xpath_jsonld"

    def test_tier2_opengraph_fallback(self):
        spider = ShelfWiseProductSpider()
        url = "https://store.example.com/products/classic-tee"

        html = """
        <html>
        <head>
            <meta property="og:title" content="Classic Cotton T-Shirt" />
            <meta property="og:description" content="100% organic cotton breathable t-shirt." />
            <meta property="og:image" content="https://store.example.com/images/tee.jpg" />
            <meta property="product:price:amount" content="24.50" />
            <meta property="product:price:currency" content="USD" />
        </head>
        <body>
            <h1>Heading that should be secondary to og:title</h1>
        </body>
        </html>
        """

        response = HtmlResponse(url=url, body=html.encode("utf-8"), encoding="utf-8")
        response.request = Request(url=url, meta={"original_url": url})

        spider.parse_product(response)

        assert url in spider.results
        data = spider.results[url]

        assert data.title == "Classic Cotton T-Shirt"
        assert data.description == "100% organic cotton breathable t-shirt."
        assert data.image_url == "https://store.example.com/images/tee.jpg"
        assert data.price == "24.50"
        assert data.currency == "USD"
        assert data.extraction_tier == "HTML_FALLBACK"

        # Deterministic fallback SKU
        assert data.sku.startswith("URL-")
        assert data.field_provenance["sku"]["extraction_method"] == "deterministic_sha256"
        assert data.field_provenance["title"]["extraction_method"] == "scrapy_css_fallback"
        assert data.field_provenance["title"]["confidence"] == 0.75

    def test_missing_title_records_actionable_error(self):
        spider = ShelfWiseProductSpider()
        url = "https://empty.example.com"
        html = "<html><body><p>No titles or metadata here.</p></body></html>"

        response = HtmlResponse(url=url, body=html.encode("utf-8"), encoding="utf-8")
        response.request = Request(url=url, meta={"original_url": url})

        spider.parse_product(response)

        assert url not in spider.results
        assert url in spider.errors
        assert spider.errors[url]["error_code"] == "REQUIRED_TITLE_MISSING"
