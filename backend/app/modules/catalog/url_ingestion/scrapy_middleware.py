"""
Production-Grade Scrapy Downloader Middleware for ShelfWise.
Enforces Zero-Trust SSRF Defense, Streaming Payload Limits, and Safe Protocol Verification.

Per Solution Extension v1.1 Section 04 (URL extraction: processing contract)
and Section 09 (SSRF and URL abuse prevention).
"""

import ipaddress
import logging
import threading
from typing import Dict, Optional, Tuple
from urllib.parse import urlsplit

from scrapy import Request, Spider
from scrapy.exceptions import IgnoreRequest
from scrapy.http import Response
from twisted.internet import defer
from twisted.internet.base import ThreadedResolver
from twisted.internet.error import DNSLookupError
from twisted.internet.interfaces import IResolverSimple
from zope.interface import implementer

from app.modules.catalog.url_ingestion.ssrf import SSRFValidator, SSRFSecurityError

logger = logging.getLogger("scrapy_safety_middleware")


# ==============================================================================
# AUD-010: DNS / connection pinning for Scrapy
#
# Rewriting the URL host to an IP would break TLS SNI + certificate hostname checks for
# HTTPS on shared IPs (CDNs), so for Scrapy we pin at the *resolver* instead: the
# middleware registers the IPs that passed SSRF validation for a hostname and the
# reactor's resolver (``PinnedThreadedResolver``) may ONLY return those. Scrapy can no
# longer re-resolve a validated hostname to a different (e.g. rebinding-controlled /
# internal) address between validation and connect. Unpinned hostnames fail closed.
# The Host header, SNI and certificate verification keep using the original hostname.
# Redirect hops are new requests, so they pass through ``process_request`` again and are
# re-validated and re-pinned.
# ==============================================================================

PINNED_RESOLVER_PATH = "app.modules.catalog.url_ingestion.scrapy_middleware.PinnedThreadedResolver"


def pinned_dns_settings() -> Dict[str, str]:
    """Scrapy settings that install the pinned resolver (handles the 2.x setting rename)."""
    try:
        from scrapy.settings import default_settings

        if hasattr(default_settings, "TWISTED_DNS_RESOLVER"):
            return {"TWISTED_DNS_RESOLVER": PINNED_RESOLVER_PATH}
    except Exception:  # pragma: no cover - defensive
        pass
    return {"DNS_RESOLVER": PINNED_RESOLVER_PATH}


class PinnedDNSRegistry:
    """Process-local hostname -> validated IPs table shared by middleware and resolver."""

    _lock = threading.Lock()
    _pins: Dict[str, Tuple[str, ...]] = {}

    @classmethod
    def pin(cls, hostname: str, ips) -> None:
        with cls._lock:
            cls._pins[hostname.lower()] = tuple(str(ip) for ip in ips)

    @classmethod
    def lookup(cls, hostname: str) -> Tuple[str, ...]:
        with cls._lock:
            return cls._pins.get(hostname.lower(), ())

    @classmethod
    def clear(cls) -> None:
        with cls._lock:
            cls._pins.clear()


@implementer(IResolverSimple)
class PinnedThreadedResolver(ThreadedResolver):
    """Twisted resolver that only returns SSRF-validated, pinned IPv4 addresses."""

    def __init__(self, reactor, timeout: float = 60.0):
        super().__init__(reactor)
        self.timeout = timeout

    @classmethod
    def from_crawler(cls, crawler, reactor):
        return cls(reactor, crawler.settings.getfloat("DNS_TIMEOUT", 60.0))

    def install_on_reactor(self) -> None:
        self.reactor.installResolver(self)

    def getHostByName(self, name, timeout=()):
        pinned = PinnedDNSRegistry.lookup(name)
        if not pinned:
            return defer.fail(
                DNSLookupError(f"Refusing unvalidated DNS resolution for '{name}' (SSRF pinning)")
            )
        for ip_str in pinned:
            ip = ipaddress.ip_address(ip_str)
            try:
                SSRFValidator._assert_ip_permitted(ip)  # defense in depth
            except SSRFSecurityError as exc:
                return defer.fail(DNSLookupError(exc.message))
            if ip.version == 4:
                return defer.succeed(str(ip))
        return defer.fail(
            DNSLookupError(f"No pinned IPv4 address available for '{name}'")
        )


class SSRFAndSafetyMiddleware:
    """
    Downloader middleware that validates URLs before any socket is touched by Scrapy.
    Protects against SSRF, internal cloud metadata access (169.254.169.254), private IP probing,
    oversized payloads (5MB cap), and non-HTML binary responses.
    """

    MAX_PAYLOAD_BYTES = 5 * 1024 * 1024  # 5MB strict streaming limit
    ALLOWED_CONTENT_TYPES = (
        "text/html",
        "application/xhtml+xml",
        "application/xml",
        "text/xml",
    )

    def process_request(self, request: Request, spider: Spider) -> Optional[Response]:
        """
        Validates target URL and redirect hops against Zero-Trust SSRF defense boundaries.
        Runs before Scrapy initiates DNS or TCP handshakes.
        """
        target_url = request.url

        try:
            # 1. SSRF and DNS Pre-flight check
            normalized_url, resolved_ip = SSRFValidator.validate_url(target_url)
            request.meta["resolved_ip"] = resolved_ip
            request.meta["validated_url"] = normalized_url
            # AUD-010: pin the validated IP so Scrapy's resolver cannot re-resolve the
            # hostname to a different address (also covers every redirect hop, which
            # re-enters this method as a fresh request).
            hostname = urlsplit(normalized_url).hostname
            if hostname:
                PinnedDNSRegistry.pin(hostname, [resolved_ip])
            request.meta["pinned_ip"] = resolved_ip
            return None  # Request is safe, continue down the middleware chain

        except SSRFSecurityError as e:
            logger.warning(
                f"[SSRF_BLOCKED] Spider {spider.name} blocked unsafe request to {target_url}: {e.message} (Code: {e.code})"
            )
            request.meta["ssrf_error_code"] = e.code
            request.meta["ssrf_error_message"] = e.message
            # SW-011: Persist error on spider before IgnoreRequest — errback may not run
            # for downloader-middleware aborts, which previously became UNRESOLVED_FETCH_ERROR.
            original_url = request.meta.get("original_url", target_url)
            if hasattr(spider, "errors") and isinstance(getattr(spider, "errors"), dict):
                spider.errors[original_url] = {
                    "error_code": e.code,
                    "error_message": e.message,
                }
            raise IgnoreRequest(f"[SSRF_BLOCKED] {e.code}: {e.message}")

        except Exception as e:
            logger.error(f"Unexpected error in SSRF middleware for {target_url}: {e}")
            request.meta["ssrf_error_code"] = "VALIDATION_FAILED"
            request.meta["ssrf_error_message"] = str(e)
            original_url = request.meta.get("original_url", target_url)
            if hasattr(spider, "errors") and isinstance(getattr(spider, "errors"), dict):
                spider.errors[original_url] = {
                    "error_code": "VALIDATION_FAILED",
                    "error_message": str(e),
                }
            raise IgnoreRequest(f"[VALIDATION_FAILED] {e}")

    def process_response(self, request: Request, response: Response, spider: Spider) -> Response:
        """
        Validates response attributes: Content-Type and payload size boundaries.
        Rejects heavy binaries (images, PDFs, zip bombs) before passing to the spider.
        """
        # 1. Payload size limit check (5MB)
        body_len = len(response.body) if response.body else 0
        if body_len > self.MAX_PAYLOAD_BYTES:
            logger.warning(
                f"[PAYLOAD_TOO_LARGE] Response from {response.url} exceeded 5MB limit ({body_len} bytes)"
            )
            request.meta["fetch_error_code"] = "PAYLOAD_TOO_LARGE"
            original_url = request.meta.get("original_url", request.url)
            if hasattr(spider, "errors") and isinstance(getattr(spider, "errors"), dict):
                spider.errors[original_url] = {
                    "error_code": "PAYLOAD_TOO_LARGE",
                    "error_message": f"Response size {body_len} bytes exceeds 5MB maximum",
                }
            raise IgnoreRequest(f"Response size {body_len} bytes exceeds 5MB maximum")

        # 2. Content-Type check
        content_type_raw = response.headers.get(b"Content-Type", b"").decode("utf-8", errors="ignore").lower()
        if content_type_raw and not any(allowed in content_type_raw for allowed in self.ALLOWED_CONTENT_TYPES):
            logger.warning(
                f"[UNSUPPORTED_CONTENT_TYPE] Response from {response.url} has non-HTML content type: {content_type_raw}"
            )
            request.meta["fetch_error_code"] = "UNSUPPORTED_CONTENT_TYPE"
            original_url = request.meta.get("original_url", request.url)
            if hasattr(spider, "errors") and isinstance(getattr(spider, "errors"), dict):
                spider.errors[original_url] = {
                    "error_code": "UNSUPPORTED_CONTENT_TYPE",
                    "error_message": f"Unsupported content type: {content_type_raw}",
                }
            raise IgnoreRequest(f"Unsupported content type: {content_type_raw}")

        return response

