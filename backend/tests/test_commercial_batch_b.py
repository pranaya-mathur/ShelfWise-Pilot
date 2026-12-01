"""Batch B — website discovery, sitemap/collection ingestion, sync (SW-016/017/020)."""
from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import ipaddress
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.main import app
from app.modules.acquisition import discovery as discovery_svc
from app.modules.acquisition import sync as sync_svc
from app.modules.acquisition.domain import (
    DomainPolicyError,
    RobotsRules,
    build_allowlist,
    classify_url,
    normalize_discovered_url,
    url_in_allowlist,
)
from app.modules.acquisition.models import DataSource, DiscoveredUrl, SyncRun
from app.modules.acquisition.sitemap import (
    MAX_SITEMAP_DECOMPRESSED_BYTES,
    SitemapError,
    collect_sitemap_urls,
    parse_sitemap_xml,
    safe_decompress,
)
from app.modules.catalog.models import Product, ProductVersion
from app.modules.catalog.url_ingestion.fetcher import FetchError, FetchResult, RawFetchResult, SafeHttpFetcher
from app.modules.catalog.url_ingestion.ssrf import SSRFValidator
from app.modules.delivery.shopify.client import ShopifyClient
from app.modules.identity.dependencies import get_current_org_id
from tests.support_remediation import db_context, make_org, make_product, make_store

FIX = Path(__file__).parent / "fixtures" / "acquisition"
PUBLIC_IP = "93.184.216.34"


def fx(name: str) -> bytes:
    return (FIX / name).read_bytes()


class FakeWeb:
    """URL -> (bytes, content-type) map standing in for the network. Records every request."""

    def __init__(self, pages: Dict[str, tuple]):
        self.pages = pages
        self.requests = []

    async def fetch_resource(self, url, *, allowed_content_types=(), max_bytes=None, allowed_hosts=None, accept="*/*"):
        from app.modules.catalog.url_ingestion.fetcher import _host_allowed
        from urllib.parse import urlsplit

        self.requests.append(url)
        if not _host_allowed(urlsplit(url).hostname, allowed_hosts):
            raise FetchError("DOMAIN_ESCAPE", "outside allowlist")
        if url not in self.pages:
            raise FetchError("HTTP_404_NOT_FOUND", f"not found {url}", status_code=404)
        content, ctype = self.pages[url]
        if isinstance(content, Exception):
            raise content
        return RawFetchResult(
            content=content,
            status_code=200,
            final_url=url,
            content_type=ctype,
            fetched_at=datetime.now(timezone.utc),
            content_length=len(content),
        )


def _install_web(monkeypatch, pages: Dict[str, tuple]) -> FakeWeb:
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address(PUBLIC_IP)])
    web = FakeWeb(pages)
    monkeypatch.setattr(SafeHttpFetcher, "fetch_resource", web.fetch_resource)
    return web


def _product_html(slug: str, price: str = "10.00") -> str:
    return f"""<html><head><script type="application/ld+json">
    {{"@context":"https://schema.org","@type":"Product","name":"Product {slug} Premium Edition",
      "description":"A detailed description for product {slug} with enough words to pass checks.",
      "sku":"SKU-{slug}","brand":"ShopBrand","category":"General",
      "image":"https://shop.example/img/{slug}.jpg",
      "offers":{{"@type":"Offer","price":"{price}","priceCurrency":"USD"}}}}
    </script></head><body><h1>{slug}</h1></body></html>"""


def _install_product_fetch(monkeypatch, prices: Optional[Dict[str, str]] = None):
    prices = prices or {}
    calls = []

    async def mock_fetch(url: str) -> FetchResult:
        calls.append(url)
        slug = url.rstrip("/").split("/")[-1].split("?")[0]
        html = _product_html(slug, prices.get(slug, "10.00"))
        return FetchResult(
            html_content=html,
            status_code=200,
            final_url=url,
            content_type="text/html",
            fetched_at=datetime.now(timezone.utc),
            content_length=len(html),
        )

    monkeypatch.setattr(SafeHttpFetcher, "fetch", mock_fetch)
    return calls


async def _as_org(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


def _clear_org():
    app.dependency_overrides.pop(get_current_org_id, None)


# =============================================================================
# Domain allowlist (negative / escape tests)
# =============================================================================


def test_allowlist_is_seed_plus_www_only():
    assert build_allowlist("https://shop.example/") == ["shop.example", "www.shop.example"]
    assert build_allowlist("https://www.shop.example/x") == ["www.shop.example", "shop.example"]


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/products/x",
        "https://shop.example.evil.example/products/x",  # suffix look-alike
        "https://evilshop.example/products/x",
        "https://cdn.shop.example/products/x",  # sub-domains are NOT implicitly allowed
        "https://shop.example@evil.example/products/x",  # userinfo trick
        "https://user:pw@shop.example/products/x",  # embedded credentials
        "ftp://shop.example/products/x",
        "javascript:alert(1)",
        "//evil.example/x",
        "https://shop.example.:8443.evil.example/",
        "",
    ],
)
def test_domain_escape_urls_are_rejected(url):
    assert not url_in_allowlist(url, ["shop.example", "www.shop.example"])


def test_allowlist_accepts_seed_variants_case_insensitively():
    allowed = ["shop.example", "www.shop.example"]
    assert url_in_allowlist("https://SHOP.example/products/a", allowed)
    assert url_in_allowlist("http://www.shop.example:8080/products/a", allowed)
    assert url_in_allowlist("https://shop.example./products/a", allowed)  # trailing-dot FQDN


@pytest.mark.parametrize("seed", ["ftp://shop.example", "https://user:pw@shop.example", "notaurl", "https://"])
def test_build_allowlist_rejects_unusable_seeds(seed):
    with pytest.raises(DomainPolicyError):
        build_allowlist(seed)


@pytest.mark.asyncio
async def test_fetcher_blocks_redirect_that_escapes_allowlist(monkeypatch):
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address(PUBLIC_IP)])
    seen = []

    async def fake_get(self, url, **kw):
        seen.append(str(url))
        return httpx.Response(302, headers={"Location": "https://evil.example/sitemap.xml"})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    with pytest.raises(FetchError) as exc:
        await SafeHttpFetcher.fetch_resource(
            "https://shop.example/sitemap.xml",
            allowed_content_types=("xml",),
            allowed_hosts=["shop.example", "www.shop.example"],
        )
    assert exc.value.code == "DOMAIN_ESCAPE"
    assert len(seen) == 1  # the off-domain hop was never requested


@pytest.mark.asyncio
async def test_fetcher_allows_www_redirect_and_pins_ip(monkeypatch):
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address(PUBLIC_IP)])
    hops = []

    async def fake_get(self, url, **kw):
        hops.append((str(url), kw["headers"]["Host"]))
        if len(hops) == 1:
            return httpx.Response(301, headers={"Location": "https://www.shop.example/sitemap.xml"})
        return httpx.Response(200, headers={"content-type": "application/xml"}, content=fx("sitemap_urlset.xml"))

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    res = await SafeHttpFetcher.fetch_resource(
        "https://shop.example/sitemap.xml", allowed_content_types=("xml",), allowed_hosts=["shop.example", "www.shop.example"]
    )
    assert res.final_url == "https://www.shop.example/sitemap.xml"
    assert all(url.startswith(f"https://{PUBLIC_IP}/") for url, _ in hops)  # connection pinned to validated IP
    assert [h for _, h in hops] == ["shop.example", "www.shop.example"]


@pytest.mark.asyncio
async def test_fetcher_rejects_oversize_and_wrong_content_type(monkeypatch):
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address(PUBLIC_IP)])

    async def big(self, url, **kw):
        return httpx.Response(200, headers={"content-type": "application/xml"}, content=b"x" * 5000)

    monkeypatch.setattr(httpx.AsyncClient, "get", big)
    with pytest.raises(FetchError) as exc:
        await SafeHttpFetcher.fetch_resource("https://shop.example/s.xml", allowed_content_types=("xml",), max_bytes=1000)
    assert exc.value.code == "PAYLOAD_TOO_LARGE"

    async def wrong(self, url, **kw):
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    monkeypatch.setattr(httpx.AsyncClient, "get", wrong)
    with pytest.raises(FetchError) as exc2:
        await SafeHttpFetcher.fetch_resource("https://shop.example/s.xml", allowed_content_types=("xml",))
    assert exc2.value.code == "INVALID_CONTENT_TYPE"


@pytest.mark.asyncio
async def test_fetcher_still_ssrf_blocks_internal_for_resources(monkeypatch):
    from app.modules.catalog.url_ingestion.ssrf import SSRFSecurityError

    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address("169.254.169.254")])
    with pytest.raises(SSRFSecurityError):
        await SafeHttpFetcher.fetch_resource("https://shop.example/sitemap.xml", allowed_content_types=("xml",))


# =============================================================================
# Sitemap parsing & limits
# =============================================================================


def test_parse_urlset_and_index_fixtures():
    urlset = parse_sitemap_xml(fx("sitemap_urlset.xml"))
    assert urlset.kind == "urlset" and len(urlset.entries) == 13
    assert urlset.entries[0].lastmod == "2026-11-01"
    index = parse_sitemap_xml(fx("sitemap_index.xml"))
    assert index.kind == "index" and len(index.entries) == 3


def test_gzip_sitemap_roundtrip():
    gz = gzip.compress(fx("sitemap_products_1.xml"))
    parsed = parse_sitemap_xml(gz)
    assert [e.loc for e in parsed.entries] == ["https://shop.example/products/a-1", "https://shop.example/products/a-2"]


def test_gzip_bomb_is_rejected():
    bomb = gzip.compress(b"<urlset>" + b"A" * (MAX_SITEMAP_DECOMPRESSED_BYTES + 10))
    assert len(bomb) < 100_000  # tiny on the wire, huge when expanded
    with pytest.raises(SitemapError) as exc:
        safe_decompress(bomb)
    assert exc.value.code == "DECOMPRESSED_TOO_LARGE"


def test_xxe_and_dtd_sitemaps_are_rejected():
    with pytest.raises(SitemapError) as exc:
        parse_sitemap_xml(fx("sitemap_xxe.xml"))
    assert exc.value.code in ("XML_FORBIDDEN_CONSTRUCT", "INVALID_XML")


def test_invalid_and_non_sitemap_xml():
    with pytest.raises(SitemapError):
        parse_sitemap_xml(b"<urlset><url>")
    with pytest.raises(SitemapError) as exc:
        parse_sitemap_xml(b"<html></html>")
    assert exc.value.code == "NOT_A_SITEMAP"


def test_per_sitemap_url_limit_truncates_visibly():
    body = "<urlset>" + "".join(f"<url><loc>https://shop.example/products/p{i}</loc></url>" for i in range(10)) + "</urlset>"
    parsed = parse_sitemap_xml(body.encode(), max_urls=4)
    assert len(parsed.entries) == 4 and parsed.truncated is True


@pytest.mark.asyncio
async def test_nested_index_walk_rejects_offdomain_children():
    pages = {
        "https://shop.example/sitemap.xml": fx("sitemap_index.xml"),
        "https://shop.example/sitemap_products_1.xml": fx("sitemap_products_1.xml"),
        "https://shop.example/sitemap_nested.xml": fx("sitemap_nested.xml"),
        "https://shop.example/sitemap_products_2.xml": gzip.compress(fx("sitemap_products_2.xml")),
        "https://evil.example/sitemap_products_9.xml": fx("sitemap_products_1.xml"),
    }
    fetched = []

    async def fetcher(url):
        fetched.append(url)
        return RawFetchResult(pages[url], 200, url, "application/xml", datetime.now(timezone.utc), len(pages[url]))

    res = await collect_sitemap_urls("https://shop.example/", ["shop.example", "www.shop.example"], fetcher=fetcher)
    locs = sorted(e.loc for e in res.entries)
    assert locs == [
        "https://shop.example/products/a-1",
        "https://shop.example/products/a-2",
        "https://shop.example/products/b-1",
    ]
    assert "https://evil.example/sitemap_products_9.xml" not in fetched
    assert res.rejected_offdomain == 1
    assert any(e["error_code"] == "DOMAIN_ESCAPE" for e in res.errors)


@pytest.mark.asyncio
async def test_sitemap_depth_and_cycle_protection():
    loop_xml = b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://shop.example/sitemap.xml</loc></sitemap></sitemapindex>'

    async def fetcher(url):
        return RawFetchResult(loop_xml, 200, url, "application/xml", datetime.now(timezone.utc), len(loop_xml))

    res = await collect_sitemap_urls("https://shop.example/", ["shop.example"], fetcher=fetcher)
    assert res.entries == [] and len(res.sitemaps_fetched) == 1  # cycle visited once


@pytest.mark.asyncio
async def test_total_url_cap_marks_truncated():
    body = "<urlset>" + "".join(f"<url><loc>https://shop.example/products/p{i}</loc></url>" for i in range(50)) + "</urlset>"

    async def fetcher(url):
        return RawFetchResult(body.encode(), 200, url, "application/xml", datetime.now(timezone.utc), len(body))

    res = await collect_sitemap_urls("https://shop.example/", ["shop.example"], fetcher=fetcher, max_urls=10)
    assert len(res.entries) == 10 and res.truncated


# =============================================================================
# Classification
# =============================================================================


def test_classification_matrix():
    seen: set = set()
    robots = RobotsRules.parse(fx("robots.txt").decode())

    def c(u):
        return classify_url(u, seen_normalized=seen, robots=robots)[0]

    assert c("https://shop.example/products/blue-widget") == "product"
    assert c("https://www.shop.example/products/blue-widget?utm_source=x") == "duplicate"
    assert c("https://shop.example/collections/widgets/products/blue-widget") == "duplicate"  # canonicalises to /products/
    assert c("https://shop.example/collections/widgets") == "category"
    assert c("https://shop.example/blogs/news/launch") == "non_product"
    assert c("https://shop.example/pages/about-us") == "non_product"
    assert c("https://shop.example/cart") == "excluded"
    assert c("https://shop.example/assets/logo.png") == "excluded"
    assert c("https://shop.example/private/page") == "excluded"  # robots Disallow
    assert c("https://shop.example/products/secret-item") == "excluded"
    assert c("https://shop.example/products/secret-public") == "product"  # robots Allow is more specific
    assert c("https://shop.example/misc/something") == "uncertain"


def test_user_exclusion_patterns_and_normalization():
    seen: set = set()
    assert classify_url("https://shop.example/products/gift-card", seen_normalized=seen, exclude_patterns=["gift-card"])[0] == "excluded"
    assert normalize_discovered_url("https://WWW.Shop.example/Products/A/?utm_campaign=z&b=2&a=1#frag") == normalize_discovered_url(
        "https://shop.example/products/a?a=1&b=2"
    )


# =============================================================================
# Discovery API (end-to-end over sitemap fixtures -> preview -> confirm -> URL import)
# =============================================================================


def _site_pages() -> Dict[str, tuple]:
    return {
        "https://shop.example/robots.txt": (fx("robots.txt"), "text/plain"),
        "https://shop.example/sitemap.xml": (fx("sitemap_urlset.xml"), "application/xml"),
    }


@pytest.mark.asyncio
async def test_discovery_preview_classifies_and_blocks_domain_escape(monkeypatch):
    _install_web(monkeypatch, _site_pages())
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            res = await client.post("/v1/discovery", json={"seed_url": "https://shop.example/", "run_now": True})
            assert res.status_code == 202, res.text
            body = res.json()
            assert body["status"] == "PREVIEW_READY"
            assert body["allowed_hosts"] == ["shop.example", "www.shop.example"]
            counts = body["stats"]["counts"]
            assert counts["product"] == 3  # blue, red, green (www host + utm param normalised)
            assert body["stats"]["rejected_offdomain"] == 3  # evil.example, lookalike suffix, cdn sub-domain
            assert counts["category"] == 1 and counts["duplicate"] == 1  # /collections/x/products/blue == /products/blue
            assert counts["non_product"] == 2 and counts["excluded"] == 2 and counts["uncertain"] == 1

            urls = (await client.get(f"/v1/discovery/{body['id']}/urls", params={"limit": 200})).json()
            all_urls = [u["url"] for u in urls["items"]]
            assert not any("evil.example" in u or "cdn.shop.example" in u for u in all_urls)
            products = (await client.get(f"/v1/discovery/{body['id']}/urls", params={"classification": "product"})).json()
            assert products["total"] == 3 and all(u["selected"] for u in products["items"])
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_discovery_confirm_imports_products_through_url_pipeline(monkeypatch):
    _install_web(monkeypatch, _site_pages())
    fetch_calls = _install_product_fetch(monkeypatch)
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            d = (await client.post("/v1/discovery", json={"seed_url": "https://shop.example/", "run_now": True})).json()
            # nothing imported before confirmation
            async with sf() as db:
                assert (await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all() == []
            assert fetch_calls == []

            # deselect one product, then confirm
            prods = (await client.get(f"/v1/discovery/{d['id']}/urls", params={"classification": "product"})).json()["items"]
            drop = next(p for p in prods if "red-widget" in p["url"])
            sel = await client.patch(f"/v1/discovery/{d['id']}/selection", json={"deselect_ids": [drop["id"]]})
            assert sel.status_code == 200 and sel.json()["selected_total"] == 2

            conf = await client.post(f"/v1/discovery/{d['id']}/confirm", json={"process_now": True, "run_audit": False})
            assert conf.status_code == 202, conf.text
            assert conf.json()["queued_urls"] == 2 and len(conf.json()["import_ids"]) == 1
            assert not any("red-widget" in u for u in fetch_calls)
            assert not any("evil" in u for u in fetch_calls)

            async with sf() as db:
                skus = sorted(p.sku for p in (await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all())
            assert len(skus) == 2

            again = await client.get(f"/v1/discovery/{d['id']}")
            assert again.json()["status"] == "CONFIRMED"
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_discovery_selection_rejects_non_importable_classes(monkeypatch):
    _install_web(monkeypatch, _site_pages())
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            d = (await client.post("/v1/discovery", json={"seed_url": "https://shop.example/", "run_now": True})).json()
            bad = await client.patch(f"/v1/discovery/{d['id']}/selection", json={"select_classification": "excluded"})
            assert bad.status_code == 400
            excluded = (await client.get(f"/v1/discovery/{d['id']}/urls", params={"classification": "excluded"})).json()["items"]
            r = await client.patch(f"/v1/discovery/{d['id']}/selection", json={"select_ids": [excluded[0]["id"]]})
            assert r.status_code == 200 and r.json()["changed"] == 0  # excluded rows cannot be force-selected
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_discovery_rejects_ssrf_and_bad_seed():
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            for seed in ["http://127.0.0.1/", "http://169.254.169.254/latest", "ftp://shop.example/", "https://user:pw@shop.example/"]:
                res = await client.post("/v1/discovery", json={"seed_url": seed})
                assert res.status_code == 400, (seed, res.text)
                assert res.json()["detail"]["error_code"]
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_discovery_tenant_isolation(monkeypatch):
    _install_web(monkeypatch, _site_pages())
    async with db_context() as (sf, client):
        org_a = await make_org(sf, "A")
        org_b = await make_org(sf, "B")
        await _as_org(org_a)
        try:
            d = (await client.post("/v1/discovery", json={"seed_url": "https://shop.example/", "run_now": True})).json()
        finally:
            _clear_org()
        await _as_org(org_b)
        try:
            assert (await client.get(f"/v1/discovery/{d['id']}")).status_code == 404
            assert (await client.get(f"/v1/discovery/{d['id']}/urls")).status_code == 404
            assert (await client.post(f"/v1/discovery/{d['id']}/confirm", json={})).status_code == 404
            assert (await client.get("/v1/discovery")).json() == []
            store_a = await make_store(sf, org_a, platform="csv")
            cross = await client.post("/v1/discovery", json={"seed_url": "https://shop.example/", "store_id": str(store_a)})
            assert cross.status_code in (400, 404)
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_discovery_failure_is_reported_not_silent(monkeypatch):
    _install_web(monkeypatch, {"https://shop.example/robots.txt": (b"User-agent: *\n", "text/plain")})
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            d = (await client.post("/v1/discovery", json={"seed_url": "https://shop.example/", "run_now": True})).json()
            assert d["status"] == "FAILED" and d["error_code"]
            assert d["stats"]["errors"]
            blocked = await client.post(f"/v1/discovery/{d['id']}/confirm", json={})
            assert blocked.status_code == 409
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_html_fallback_when_no_sitemap(monkeypatch):
    pages = {
        "https://shop.example/robots.txt": (b"", "text/plain"),
        "https://shop.example/": (fx("homepage.html"), "text/html"),
        "https://shop.example/collections/shoes": (fx("collection_page1.html"), "text/html"),
        "https://shop.example/collections/widgets?page=2": (fx("collection_page2.html"), "text/html"),
    }
    _install_web(monkeypatch, pages)
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            d = (await client.post("/v1/discovery", json={"seed_url": "https://shop.example/", "run_now": True})).json()
            assert d["status"] == "PREVIEW_READY", d
            prods = (await client.get(f"/v1/discovery/{d['id']}/urls", params={"classification": "product"})).json()["items"]
            found = {p["url"].rsplit("/", 1)[-1] for p in prods}
            assert {"hero-shoe", "c-1", "c-2"} <= found
            assert all(p["source"] == "html" for p in prods)
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_collection_pagination_completes_and_filters_offdomain(monkeypatch):
    pages = {
        "https://shop.example/collections/widgets": (fx("collection_page1.html"), "text/html"),
        "https://shop.example/collections/widgets?page=2": (fx("collection_page2.html"), "text/html"),
        "https://shop.example/collections/widgets?page=3": (fx("collection_page3_empty.html"), "text/html"),
    }
    _install_web(monkeypatch, pages)
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            d = (
                await client.post(
                    "/v1/discovery",
                    json={"seed_url": "https://shop.example/collections/widgets", "source_kind": "collection", "run_now": True},
                )
            ).json()
            assert d["status"] == "PREVIEW_READY", d
            assert d["stats"]["pagination_complete"] is True
            assert d["stats"]["pages_fetched"] == 3
            prods = (await client.get(f"/v1/discovery/{d['id']}/urls", params={"classification": "product"})).json()["items"]
            assert sorted(p["url"].rsplit("/", 1)[-1] for p in prods) == ["c-1", "c-2", "c-3"]
            assert not any("evil" in p["url"] for p in prods)
            job = await client.get("/v1/jobs", params={"job_type": "COLLECTION_INGESTION"})
            assert job.status_code == 200 and len(job.json()) == 1
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_collection_page_limit_reports_truncation(monkeypatch):
    page = '<html><body><a href="/products/p{n}">p</a></body></html>'
    pages = {"https://shop.example/collections/big": (page.format(n=0).encode(), "text/html")}
    for n in range(2, 30):
        pages[f"https://shop.example/collections/big?page={n}"] = (page.format(n=n).encode(), "text/html")
    _install_web(monkeypatch, pages)
    res = await discovery_svc.collect_collection_urls("https://shop.example/collections/big", ["shop.example"], max_pages=4)
    assert res["pages_fetched"] == 4 and res["truncated"] is True and res["pagination_complete"] is False


@pytest.mark.asyncio
async def test_discovery_durable_job_handlers(monkeypatch):
    _install_web(monkeypatch, _site_pages())
    from app.modules.jobs import service as job_service
    from app.modules.jobs.handlers import get_handler

    async with db_context() as (sf, _client):
        org_id = await make_org(sf)
        async with sf() as db:
            session = await discovery_svc.create_discovery(db, org_id=org_id, seed_url="https://shop.example/")
            assert session.durable_job_id is not None
            job, token, _ = await job_service.claim_job(db, job_id=session.durable_job_id, org_id=org_id, owner="w1")
            assert job.job_type == "WEBSITE_DISCOVERY"
            outcome = await get_handler("WEBSITE_DISCOVERY")(db, job)
            assert outcome.status == "COMPLETED" and outcome.summary["product"] == 3
            await job_service.complete_job(
                db, job=job, owner="w1", token=token, status_value=outcome.status, result_summary=outcome.summary
            )
            # a second delivery cannot re-run discovery (atomic claim on status)
            again = await discovery_svc.run_discovery(db, org_id=org_id, discovery_id=session.id)
            assert again.status == "PREVIEW_READY"
            rows = (await db.execute(select(DiscoveredUrl).where(DiscoveredUrl.discovery_id == session.id))).scalars().all()
            assert len(rows) == len({r.url for r in rows})


@pytest.mark.asyncio
async def test_sitemap_source_kind_uses_explicit_sitemap_url(monkeypatch):
    pages = {
        "https://shop.example/custom-sitemap.xml": (gzip.compress(fx("sitemap_products_1.xml")), "application/gzip"),
    }
    _install_web(monkeypatch, pages)
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            d = (
                await client.post(
                    "/v1/discovery",
                    json={"seed_url": "https://shop.example/custom-sitemap.xml", "source_kind": "sitemap", "run_now": True},
                )
            ).json()
            assert d["status"] == "PREVIEW_READY" and d["stats"]["counts"]["product"] == 2
        finally:
            _clear_org()


# =============================================================================
# Sync: Shopify pagination, failure safety, fingerprint skip, schedules, webhook
# =============================================================================


@pytest.fixture(autouse=True)
def _allow_shopify_mock(monkeypatch):
    monkeypatch.setattr(settings, "SHOPIFY_ALLOW_MOCK", True)


def _shopify_node(n: int, title: Optional[str] = None) -> dict:
    return {
        "id": f"gid://shopify/Product/{1000 + n}",
        "title": title or f"Shopify Product {n}",
        "descriptionHtml": f"<p>Description for shopify product {n} long enough.</p>",
        "vendor": "Acme",
        "productType": "Electronics",
        "tags": [],
        "variants": {"edges": [{"node": {"id": f"gid://shopify/ProductVariant/{n}", "sku": f"SH-{n}", "price": "5.00", "title": "Default"}}]},
        "images": {"edges": []},
    }


class PagedShopify:
    """Patchable stand-in for ShopifyClient.fetch_products with cursor pagination + failure injection."""

    def __init__(self, pages, fail_on_call: Optional[int] = None):
        self.pages = pages  # list[list[node]]
        self.calls = []
        self.fail_on_call = fail_on_call

    async def fetch_products(self, first=50, after=None, updated_since=None):
        self.calls.append({"after": after, "updated_since": updated_since})
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            raise RuntimeError("Shopify GraphQL unreachable")
        idx = 0 if after is None else int(after.split("-")[1]) + 1
        nodes = self.pages[idx]
        has_next = idx + 1 < len(self.pages)
        return nodes, {"hasNextPage": has_next, "endCursor": f"cursor-{idx}"}


async def _shopify_source(sf, org_id, **kw):
    store_id = await make_store(sf, org_id, platform="shopify", shop=f"s{uuid.uuid4().hex[:6]}.myshopify.com")
    async with sf() as db:
        ds = await sync_svc.create_data_source(
            db, org_id=org_id, source_type="shopify", name="Shopify", store_id=store_id, **kw
        )
    return store_id, ds.id


@pytest.mark.asyncio
async def test_shopify_full_sync_paginates_to_completion_and_clears_cursor(monkeypatch):
    fake = PagedShopify([[_shopify_node(1), _shopify_node(2)], [_shopify_node(3), _shopify_node(4)], [_shopify_node(5)]])
    monkeypatch.setattr(ShopifyClient, "fetch_products", lambda self, **kw: fake.fetch_products(**kw))
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        store_id, ds_id = await _shopify_source(sf, org_id)
        await _as_org(org_id)
        try:
            res = await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "full", "run_now": True})
            assert res.status_code == 202, res.text
            run = res.json()
            assert run["status"] == "COMPLETED" and run["pagination_complete"] is True
            assert run["pages_fetched"] == 3 and run["items_created"] == 5 and run["deletions_applied"] == 0
            assert [c["after"] for c in fake.calls] == [None, "cursor-0", "cursor-1"]
            from app.modules.catalog.models import Store

            async with sf() as db:
                assert (await db.get(Store, store_id)).sync_cursor is None  # completion clears checkpoint
                assert len((await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all()) == 5

            # second full run: all unchanged -> fingerprint skip, no new versions
            again = (await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "full", "run_now": True})).json()
            assert again["items_created"] == 0 and again["items_unchanged"] == 5
            async with sf() as db:
                versions = (await db.execute(select(ProductVersion))).scalars().all()
                assert len(versions) == 5
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_shopify_failure_midway_keeps_data_checkpoints_and_resumes(monkeypatch):
    fake = PagedShopify([[_shopify_node(1)], [_shopify_node(2)], [_shopify_node(3)]], fail_on_call=2)
    monkeypatch.setattr(ShopifyClient, "fetch_products", lambda self, **kw: fake.fetch_products(**kw))
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        store_id, ds_id = await _shopify_source(sf, org_id)
        await _as_org(org_id)
        try:
            run = (await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "full", "run_now": True})).json()
            assert run["status"] == "PARTIAL" and run["pages_fetched"] == 1 and run["deletions_applied"] == 0
            assert "unreachable" in run["error_message"]
            from app.modules.catalog.models import Store

            async with sf() as db:
                assert (await db.get(Store, store_id)).sync_cursor == "cursor-0"  # checkpoint survives failure
                assert len((await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all()) == 1

            fake.fail_on_call = None
            resumed = (await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "full", "run_now": True})).json()
            assert resumed["status"] == "COMPLETED" and resumed["details"]["resumed_from_checkpoint"] is True
            assert fake.calls[2]["after"] == "cursor-0"  # resumed, not restarted
            async with sf() as db:
                assert len((await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all()) == 3
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_shopify_total_failure_never_touches_existing_products(monkeypatch):
    fake = PagedShopify([[_shopify_node(1), _shopify_node(2)]])
    monkeypatch.setattr(ShopifyClient, "fetch_products", lambda self, **kw: fake.fetch_products(**kw))
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        store_id, ds_id = await _shopify_source(sf, org_id)
        await _as_org(org_id)
        try:
            await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "full", "run_now": True})
            fake.fail_on_call = len(fake.calls) + 1
            run = (await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "full", "run_now": True})).json()
            assert run["status"] == "FAILED" and run["deletions_applied"] == 0
            async with sf() as db:
                prods = (await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all()
                assert len(prods) == 2 and not any(p.archived for p in prods)
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_incremental_sync_passes_updated_since_after_first_success(monkeypatch):
    fake = PagedShopify([[_shopify_node(1)]])
    monkeypatch.setattr(ShopifyClient, "fetch_products", lambda self, **kw: fake.fetch_products(**kw))
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        _store, ds_id = await _shopify_source(sf, org_id)
        await _as_org(org_id)
        try:
            await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "incremental", "run_now": True})
            assert fake.calls[0]["updated_since"] is None  # no baseline yet
            await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "incremental", "run_now": True})
            assert fake.calls[1]["updated_since"] and fake.calls[1]["updated_since"].endswith("Z")
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_overlapping_manual_sync_is_refused(monkeypatch):
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        _store, ds_id = await _shopify_source(sf, org_id)
        await _as_org(org_id)
        try:
            first = await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "full"})
            assert first.status_code == 202 and first.json()["status"] == "QUEUED"
            second = await client.post(f"/v1/sync/data-sources/{ds_id}/sync", json={"mode": "full"})
            assert second.status_code == 409
            jobs = (await client.get("/v1/jobs", params={"job_type": "SHOPIFY_SYNC"})).json()
            assert len(jobs) == 1
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_shopify_sync_durable_job_handler(monkeypatch):
    fake = PagedShopify([[_shopify_node(1)]])
    monkeypatch.setattr(ShopifyClient, "fetch_products", lambda self, **kw: fake.fetch_products(**kw))
    from app.modules.jobs import service as job_service
    from app.modules.jobs.handlers import get_handler

    async with db_context() as (sf, _c):
        org_id = await make_org(sf)
        _store, ds_id = await _shopify_source(sf, org_id)
        async with sf() as db:
            run = await sync_svc.trigger_sync(db, org_id=org_id, data_source_id=ds_id, mode="full")
            job, token, _ = await job_service.claim_job(db, job_id=run.durable_job_id, org_id=org_id, owner="w")
            assert job.job_type == "SHOPIFY_SYNC"
            outcome = await get_handler("SHOPIFY_SYNC")(db, job)
            assert outcome.status == "COMPLETED" and outcome.summary["items_created"] == 1
            assert outcome.summary["deletions_applied"] == 0


# ---- website sync ----------------------------------------------------------


@pytest.mark.asyncio
async def test_website_sync_failure_never_deletes_or_flags(monkeypatch):
    pages = _site_pages()
    web = _install_web(monkeypatch, pages)
    _install_product_fetch(monkeypatch)
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            ds = (await client.post("/v1/sync/data-sources", json={"source_type": "website", "name": "Shop", "seed_url": "https://shop.example/"})).json()
            run1 = (await client.post(f"/v1/sync/data-sources/{ds['id']}/sync", json={"mode": "full", "run_now": True})).json()
            assert run1["status"] == "COMPLETED", run1
            assert run1["items_created"] == 3 and run1["deletions_applied"] == 0

            # crawl failure: sitemap now errors
            web.pages["https://shop.example/sitemap.xml"] = (FetchError("TIMEOUT", "boom"), "application/xml")
            run2 = (await client.post(f"/v1/sync/data-sources/{ds['id']}/sync", json={"mode": "full", "run_now": True})).json()
            assert run2["status"] == "FAILED" and run2["details"]["crawl_failed"] is True
            assert run2["missing_flagged"] == 0 and run2["deletions_applied"] == 0
            async with sf() as db:
                prods = (await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all()
                assert len(prods) == 3 and not any(p.archived for p in prods)
                rows = (await db.execute(select(DiscoveredUrl).where(DiscoveredUrl.missing_since.is_not(None)))).scalars().all()
                assert rows == []  # a failed crawl must never mark URLs as missing
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_website_incremental_fingerprint_skip_and_missing_flag_only(monkeypatch):
    pages = {
        "https://shop.example/robots.txt": (b"", "text/plain"),
        "https://shop.example/sitemap.xml": (
            b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            b"<url><loc>https://shop.example/products/a</loc><lastmod>2026-11-01</lastmod></url>"
            b"<url><loc>https://shop.example/products/b</loc><lastmod>2026-11-01</lastmod></url></urlset>",
            "application/xml",
        ),
    }
    web = _install_web(monkeypatch, pages)
    calls = _install_product_fetch(monkeypatch)
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            ds = (await client.post("/v1/sync/data-sources", json={"source_type": "website", "name": "Shop", "seed_url": "https://shop.example/"})).json()
            r1 = (await client.post(f"/v1/sync/data-sources/{ds['id']}/sync", json={"mode": "incremental", "run_now": True})).json()
            assert r1["items_created"] == 2 and len(calls) == 2

            # b removed from the sitemap, a unchanged (same lastmod), c is new
            web.pages["https://shop.example/sitemap.xml"] = (
                b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                b"<url><loc>https://shop.example/products/a</loc><lastmod>2026-11-01</lastmod></url>"
                b"<url><loc>https://shop.example/products/c</loc><lastmod>2026-11-05</lastmod></url></urlset>",
                "application/xml",
            )
            r2 = (await client.post(f"/v1/sync/data-sources/{ds['id']}/sync", json={"mode": "incremental", "run_now": True})).json()
            assert r2["status"] == "COMPLETED"
            assert r2["items_skipped_fingerprint"] == 1  # a not re-fetched
            assert r2["items_created"] == 1 and r2["missing_flagged"] == 1 and r2["deletions_applied"] == 0
            assert len(calls) == 3 and calls[-1].endswith("/products/c")
            async with sf() as db:
                assert len((await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all()) == 3  # b still present
        finally:
            _clear_org()


@pytest.mark.asyncio
async def test_missing_detection_skipped_when_discovery_incomplete(monkeypatch):
    sm_ok = (
        b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<url><loc>https://shop.example/products/a</loc><lastmod>1</lastmod></url>"
        b"<url><loc>https://shop.example/products/b</loc><lastmod>1</lastmod></url></urlset>"
    )
    sm_partial = (
        b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<sitemap><loc>https://shop.example/sm1.xml</loc></sitemap><sitemap><loc>https://shop.example/sm2.xml</loc></sitemap></sitemapindex>"
    )
    web = _install_web(
        monkeypatch,
        {
            "https://shop.example/robots.txt": (b"", "text/plain"),
            "https://shop.example/sitemap.xml": (sm_ok, "application/xml"),
        },
    )
    _install_product_fetch(monkeypatch)
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await _as_org(org_id)
        try:
            ds = (await client.post("/v1/sync/data-sources", json={"source_type": "website", "name": "S", "seed_url": "https://shop.example/"})).json()
            await client.post(f"/v1/sync/data-sources/{ds['id']}/sync", json={"mode": "full", "run_now": True})
            # second pass: index lists sm1 (works, only product a) and sm2 (404) => incomplete
            web.pages["https://shop.example/sitemap.xml"] = (sm_partial, "application/xml")
            web.pages["https://shop.example/sm1.xml"] = (
                b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://shop.example/products/a</loc><lastmod>1</lastmod></url></urlset>',
                "application/xml",
            )
            r = (await client.post(f"/v1/sync/data-sources/{ds['id']}/sync", json={"mode": "incremental", "run_now": True})).json()
            assert r["missing_flagged"] == 0
            assert "missing_detection_skipped" in r["details"]
        finally:
            _clear_org()


# ---- schedules ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_schedule_validation_and_due_tick_is_idempotent(monkeypatch):
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        store_id = await make_store(sf, org_id, platform="shopify", shop="sched.myshopify.com")
        await _as_org(org_id)
        try:
            bad = await client.post("/v1/sync/data-sources", json={"source_type": "shopify", "name": "x", "store_id": str(store_id), "schedule_minutes": 1})
            assert bad.status_code == 400
            ds = (
                await client.post(
                    "/v1/sync/data-sources",
                    json={"source_type": "shopify", "name": "x", "store_id": str(store_id), "schedule_minutes": 60},
                )
            ).json()
            assert ds["next_run_at"] is not None
            # not yet due
            assert (await client.post("/v1/sync/schedules/tick")).json()["queued"] == []
            async with sf() as db:
                row = await db.get(DataSource, uuid.UUID(ds["id"]))
                row.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
                await db.commit()
            first = (await client.post("/v1/sync/schedules/tick")).json()["queued"]
            assert len(first) == 1 and first[0]["trigger"] == "scheduled" and first[0]["status"] == "QUEUED"
            # a second tick in the same instant finds nothing due (slot already claimed) and creates no duplicate
            second = (await client.post("/v1/sync/schedules/tick")).json()["queued"]
            assert second == []
            runs = (await client.get("/v1/sync/runs", params={"data_source_id": ds["id"]})).json()
            assert len(runs) == 1
            # disabling stops scheduling
            await client.patch(f"/v1/sync/data-sources/{ds['id']}", json={"enabled": False})
            async with sf() as db:
                row = await db.get(DataSource, uuid.UUID(ds["id"]))
                row.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
                await db.commit()
            assert (await client.post("/v1/sync/schedules/tick")).json()["queued"] == []
        finally:
            _clear_org()


# ---- webhook -----------------------------------------------------------------


def _sign(body: bytes, secret: str) -> str:
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


@pytest.mark.asyncio
async def test_shopify_webhook_hmac_enforced_and_enqueues_incremental(monkeypatch):
    monkeypatch.setattr(settings, "SHOPIFY_WEBHOOK_SECRET", "whsec_test")
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        store_id = await make_store(sf, org_id, platform="shopify", shop="hook.myshopify.com")
        body = json.dumps({"id": 1}).encode()
        headers = {
            "X-Shopify-Shop-Domain": "hook.myshopify.com",
            "X-Shopify-Topic": "products/update",
            "X-Shopify-Webhook-Id": "wh-1",
            "Content-Type": "application/json",
        }
        # invalid + missing signature
        assert (await client.post("/v1/sync/webhooks/shopify", content=body, headers={**headers, "X-Shopify-Hmac-Sha256": "bad"})).status_code == 401
        assert (await client.post("/v1/sync/webhooks/shopify", content=body, headers=headers)).status_code == 401
        # signature of a different body must fail (body tamper)
        assert (
            await client.post(
                "/v1/sync/webhooks/shopify", content=body + b" ", headers={**headers, "X-Shopify-Hmac-Sha256": _sign(body, "whsec_test")}
            )
        ).status_code == 401

        ok = await client.post("/v1/sync/webhooks/shopify", content=body, headers={**headers, "X-Shopify-Hmac-Sha256": _sign(body, "whsec_test")})
        assert ok.status_code == 200 and ok.json()["accepted"] is True and len(ok.json()["runs"]) == 1
        # redelivery of the same webhook id does not create a second job
        dup = await client.post("/v1/sync/webhooks/shopify", content=body, headers={**headers, "X-Shopify-Hmac-Sha256": _sign(body, "whsec_test")})
        assert dup.status_code == 200
        async with sf() as db:
            runs = (await db.execute(select(SyncRun).where(SyncRun.org_id == org_id))).scalars().all()
            assert len(runs) == 1 and runs[0].trigger == "webhook" and runs[0].status == "QUEUED"
            from app.modules.jobs.models import DurableJob

            jobs = (await db.execute(select(DurableJob).where(DurableJob.org_id == org_id))).scalars().all()
            assert len(jobs) == 1 and jobs[0].job_type == "SHOPIFY_SYNC"


@pytest.mark.asyncio
async def test_shopify_webhook_unknown_shop_delete_topic_and_missing_secret(monkeypatch):
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        await make_store(sf, org_id, platform="shopify", shop="known.myshopify.com")
        body = b"{}"
        monkeypatch.setattr(settings, "SHOPIFY_WEBHOOK_SECRET", None)
        monkeypatch.setattr(settings, "SHOPIFY_CLIENT_SECRET", None)
        r = await client.post("/v1/sync/webhooks/shopify", content=body, headers={"X-Shopify-Hmac-Sha256": "x"})
        assert r.status_code == 503

        monkeypatch.setattr(settings, "SHOPIFY_WEBHOOK_SECRET", "s3")
        sig = {"X-Shopify-Hmac-Sha256": _sign(body, "s3")}
        unknown = await client.post("/v1/sync/webhooks/shopify", content=body, headers={**sig, "X-Shopify-Shop-Domain": "nope.myshopify.com", "X-Shopify-Topic": "products/update"})
        assert unknown.status_code == 200 and unknown.json()["accepted"] is False

        other = await client.post("/v1/sync/webhooks/shopify", content=body, headers={**sig, "X-Shopify-Shop-Domain": "known.myshopify.com", "X-Shopify-Topic": "orders/create"})
        assert other.json()["reason"] == "unsupported_topic"

        # a remote product delete is recorded but NEVER deletes local data
        pid = await make_product(sf, org_id, None, sku="KEEP-1")
        deleted = await client.post("/v1/sync/webhooks/shopify", content=body, headers={**sig, "X-Shopify-Shop-Domain": "known.myshopify.com", "X-Shopify-Topic": "products/delete"})
        assert deleted.status_code == 200
        async with sf() as db:
            assert await db.get(Product, pid["product_id"]) is not None
            run = (await db.execute(select(SyncRun))).scalars().first()
            assert run.status == "SKIPPED" and run.deletions_applied == 0


# ---- RBAC + migration ----------------------------------------------------------


@pytest.mark.asyncio
async def test_viewer_cannot_write_discovery_or_sources():
    from app.modules.identity.permissions import role_has_permission, Permission

    assert not role_has_permission("viewer", Permission.CATALOG_WRITE)
    assert role_has_permission("viewer", Permission.CATALOG_READ)
    # route wiring uses CATALOG_WRITE for create/run/confirm/sync and STORE_CONNECT for shopify sources
    from app.modules.acquisition.router import discovery_router, sync_router

    paths = {(r.path, tuple(sorted(r.methods))) for r in discovery_router.routes + sync_router.routes}
    assert ("/discovery/{discovery_id}/confirm", ("POST",)) in paths
    assert ("/sync/webhooks/shopify", ("POST",)) in paths


def test_migration_0007_creates_acquisition_tables_and_is_idempotent(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    backend = Path(__file__).resolve().parents[1]
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")

    def run(fn, *args):
        cfg = Config(str(backend / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend / "alembic"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            fn(cfg, *args)

    run(command.upgrade, "head")
    run(command.upgrade, "head")
    tables = set(inspect(engine).get_table_names())
    assert {"discovery_sessions", "discovered_urls", "data_sources", "sync_runs"} <= tables
    cols = {c["name"] for c in inspect(engine).get_columns("sync_runs")}
    assert {"deletions_applied", "pagination_complete", "cursor_end"} <= cols
    engine.dispose()
