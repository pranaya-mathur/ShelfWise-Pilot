"""AUD-010: SSRF connection pinning (DNS can change between validate and connect)."""
import ipaddress
import socket

import httpx
import pytest
from scrapy import Request
from twisted.internet.error import DNSLookupError

from app.modules.catalog.url_ingestion.fetcher import SafeHttpFetcher
from app.modules.catalog.url_ingestion.scrapy_middleware import (
    PinnedDNSRegistry,
    PinnedThreadedResolver,
    SSRFAndSafetyMiddleware,
    pinned_dns_settings,
)
from app.modules.catalog.url_ingestion.scrapy_spider import ShelfWiseProductSpider
from app.modules.catalog.url_ingestion.ssrf import SSRFSecurityError, SSRFValidator

PUBLIC_IP = "93.184.216.34"
PUBLIC_IP_2 = "151.101.1.69"


class RebindingDNS:
    """First resolution is public (passes validation); every later one is internal."""

    def __init__(self, mapping=None):
        self.calls = []
        self.mapping = mapping or {}

    def __call__(self, hostname):
        self.calls.append(hostname)
        seq = self.mapping.get(hostname)
        if seq is None:
            seq = [PUBLIC_IP, "127.0.0.1"]
        idx = sum(1 for h in self.calls if h == hostname) - 1
        return [ipaddress.ip_address(seq[min(idx, len(seq) - 1)])]


def _html_response(url="https://merchant.example/p"):
    return httpx.Response(
        200, headers={"content-type": "text/html"}, content=b"<html><body>ok</body></html>"
    )


def test_validate_and_pin_builds_ip_url_host_header_and_sni(monkeypatch):
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address(PUBLIC_IP)])

    t = SSRFValidator.validate_and_pin("https://merchant.example/products/a?x=1#frag")
    assert t.ip == PUBLIC_IP
    assert t.pinned_url == f"https://{PUBLIC_IP}/products/a?x=1"
    assert t.request_headers == {"Host": "merchant.example"}
    assert t.httpx_extensions == {"sni_hostname": "merchant.example"}

    t2 = SSRFValidator.validate_and_pin("http://merchant.example:8080/x")
    assert t2.pinned_url == f"http://{PUBLIC_IP}:8080/x"
    assert t2.request_headers == {"Host": "merchant.example:8080"}
    assert t2.httpx_extensions == {}


def test_validate_and_pin_still_rejects_internal_targets(monkeypatch):
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address("10.0.0.7")])
    with pytest.raises(SSRFSecurityError):
        SSRFValidator.validate_and_pin("https://internal.example/")


@pytest.mark.asyncio
async def test_fetcher_connects_to_validated_ip_even_if_dns_rebinds(monkeypatch):
    dns = RebindingDNS()
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", dns)

    seen = {}

    async def fake_get(self, url, **kwargs):
        seen["url"] = str(url)
        seen["headers"] = kwargs.get("headers", {})
        seen["extensions"] = kwargs.get("extensions", {})
        return _html_response()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    result = await SafeHttpFetcher.fetch("https://merchant.example/p")

    # The connection target is the *validated* public IP, never the rebound 127.0.0.1
    assert seen["url"] == f"https://{PUBLIC_IP}/p"
    assert seen["headers"]["Host"] == "merchant.example"
    assert seen["extensions"] == {"sni_hostname": "merchant.example"}
    # DNS resolved exactly once: no second resolution that could be rebound
    assert dns.calls == ["merchant.example"]
    assert result.final_url == "https://merchant.example/p"  # user-facing URL, not the IP


@pytest.mark.asyncio
async def test_fetcher_revalidates_and_repins_each_redirect_hop(monkeypatch):
    dns = RebindingDNS(
        {
            "merchant.example": [PUBLIC_IP, "127.0.0.1"],
            "cdn.example": [PUBLIC_IP_2, "127.0.0.1"],
        }
    )
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", dns)

    urls = []

    async def fake_get(self, url, **kwargs):
        urls.append((str(url), kwargs["headers"]["Host"]))
        if len(urls) == 1:
            return httpx.Response(302, headers={"Location": "https://cdn.example/final"})
        return _html_response()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    result = await SafeHttpFetcher.fetch("https://merchant.example/start")
    assert urls == [
        (f"https://{PUBLIC_IP}/start", "merchant.example"),
        (f"https://{PUBLIC_IP_2}/final", "cdn.example"),
    ]
    assert result.final_url == "https://cdn.example/final"


@pytest.mark.asyncio
async def test_fetcher_blocks_redirect_hop_to_internal_destination(monkeypatch):
    dns = RebindingDNS(
        {
            "merchant.example": [PUBLIC_IP],
            "evil.example": ["169.254.169.254"],
        }
    )
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", dns)

    connected = []

    async def fake_get(self, url, **kwargs):
        connected.append(str(url))
        return httpx.Response(302, headers={"Location": "http://evil.example/latest/meta-data/"})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    with pytest.raises(SSRFSecurityError) as exc:
        await SafeHttpFetcher.fetch("https://merchant.example/start")
    assert exc.value.code == "SSRF_BLOCKED"
    assert connected == [f"https://{PUBLIC_IP}/start"]  # never connected to the internal hop


def test_scrapy_middleware_pins_validated_ip_in_resolver_registry(monkeypatch):
    PinnedDNSRegistry.clear()
    dns = RebindingDNS()
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", dns)

    mw = SSRFAndSafetyMiddleware()
    spider = ShelfWiseProductSpider()
    req = Request(url="https://merchant.example/p/1")
    assert mw.process_request(req, spider) is None
    assert req.meta["pinned_ip"] == PUBLIC_IP
    assert PinnedDNSRegistry.lookup("merchant.example") == (PUBLIC_IP,)

    # Scrapy's reactor resolver must return the pinned IP and NEVER touch real DNS
    def no_dns(*a, **k):
        raise AssertionError("pinned resolver must not perform DNS lookups")

    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    monkeypatch.setattr(socket, "gethostbyname", no_dns)

    resolver = PinnedThreadedResolver(reactor=None)
    results = []
    resolver.getHostByName("merchant.example").addCallback(results.append)
    assert results == [PUBLIC_IP]
    # case-insensitive host match
    resolver.getHostByName("MERCHANT.example").addCallback(results.append)
    assert results[-1] == PUBLIC_IP
    PinnedDNSRegistry.clear()


def test_scrapy_pinned_resolver_fails_closed_for_unvalidated_or_internal_hosts():
    PinnedDNSRegistry.clear()
    resolver = PinnedThreadedResolver(reactor=None)

    failures = []
    resolver.getHostByName("never-validated.example").addErrback(failures.append)
    assert len(failures) == 1 and failures[0].check(DNSLookupError)

    # Defense in depth: even a corrupted pin pointing at an internal IP is refused
    PinnedDNSRegistry.pin("poisoned.example", ["127.0.0.1"])
    resolver.getHostByName("poisoned.example").addErrback(failures.append)
    assert len(failures) == 2 and failures[1].check(DNSLookupError)
    PinnedDNSRegistry.clear()


def test_scrapy_redirect_hop_is_revalidated_by_middleware(monkeypatch):
    """Redirect hops re-enter process_request as fresh requests; internal hops are dropped."""
    from scrapy.exceptions import IgnoreRequest

    PinnedDNSRegistry.clear()
    dns = RebindingDNS({"merchant.example": [PUBLIC_IP], "rebind.example": ["10.1.2.3"]})
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", dns)
    mw = SSRFAndSafetyMiddleware()
    spider = ShelfWiseProductSpider()

    assert mw.process_request(Request(url="https://merchant.example/a"), spider) is None
    with pytest.raises(IgnoreRequest):
        mw.process_request(Request(url="https://rebind.example/b"), spider)
    assert PinnedDNSRegistry.lookup("rebind.example") == ()
    PinnedDNSRegistry.clear()


def test_spider_and_bridge_install_the_pinned_resolver():
    settings = pinned_dns_settings()
    assert list(settings.values()) == [
        "app.modules.catalog.url_ingestion.scrapy_middleware.PinnedThreadedResolver"
    ]
    for key, value in settings.items():
        assert ShelfWiseProductSpider.custom_settings[key] == value


def test_pinned_resolver_installs_into_real_scrapy_reactor_subprocess():
    """Isolated process: Scrapy loads the resolver from settings and it fails closed."""
    import subprocess
    import sys
    import textwrap
    from pathlib import Path

    code = textwrap.dedent(
        """
        from app.modules.catalog.url_ingestion.scrapy_middleware import pinned_dns_settings
        from scrapy.crawler import CrawlerProcess
        p = CrawlerProcess(settings={"LOG_LEVEL": "ERROR", **pinned_dns_settings()})
        p._setup_reactor(False)
        from twisted.internet import reactor
        assert type(reactor.nameResolver._simpleResolver).__name__ == "PinnedThreadedResolver"
        out = []
        reactor.resolver.getHostByName("example.com").addErrback(out.append)
        assert out and "Refusing unvalidated DNS resolution" in str(out[0].value)
        print("OK")
        """
    )
    backend_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=backend_dir, capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0 and "OK" in proc.stdout, proc.stderr[-800:]
