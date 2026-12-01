"""
Production-Grade Bounded HTTP Fetcher
Per Solution Extension v1.1 Section 04 (Fetch with limits) and Section 09 (Operational Safety).

Enforces:
1. Strict Timeouts: 3s connect, 7s read (10s total maximum).
2. Maximum Payload Size Limit: 5MB streaming cap with immediate abort.
3. Content-Type Enforcement: Rejects binaries, images, PDFs (requires text/html or application/xhtml+xml).
4. Hop-by-Hop Redirect SSRF Validation: Checks target URL against SSRFValidator on every redirect hop.
   Connection pinning (AUD-010): each hop connects to the IP that passed validation (URL host replaced by
   the IP, original Host header + TLS SNI preserved) so DNS cannot change between validate and connect.
5. Standard Safe User-Agent and request sanitization.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Optional, Sequence
from urllib.parse import urljoin
import httpx

from app.modules.catalog.url_ingestion.ssrf import SSRFValidator, SSRFSecurityError


class FetchError(Exception):
    """Exception raised when an HTTP fetch operation fails safely."""

    def __init__(self, code: str, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code

    def to_dict(self):
        return {
            "error_code": self.code,
            "error_message": self.message,
            "status_code": self.status_code,
        }


@dataclass
class FetchResult:
    """Sanitized HTTP fetch outcome."""

    html_content: str
    status_code: int
    final_url: str
    content_type: str
    fetched_at: datetime
    content_length: int


@dataclass
class RawFetchResult:
    """Bounded raw-bytes fetch outcome (sitemaps, robots.txt, collection JSON; SW-016/017)."""

    content: bytes
    status_code: int
    final_url: str
    content_type: str
    fetched_at: datetime
    content_length: int


def _host_allowed(hostname: Optional[str], allowed_hosts: Optional[Iterable[str]]) -> bool:
    if allowed_hosts is None:
        return True
    host = (hostname or "").lower().rstrip(".")
    return host in {h.lower().rstrip(".") for h in allowed_hosts}


class SafeHttpFetcher:
    """
    Asynchronous resource-bounded HTTP client designed specifically for catalog URL ingestion.
    """

    MAX_BYTES: int = 5 * 1024 * 1024  # 5 MB ceiling per Blueprint Section 04
    CONNECT_TIMEOUT: float = 3.0       # 3 seconds
    READ_TIMEOUT: float = 7.0          # 7 seconds
    MAX_REDIRECTS: int = 3             # 3 hops max

    USER_AGENT: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
    )

    ALLOWED_CONTENT_TYPES = (
        "text/html",
        "application/xhtml+xml",
    )

    @classmethod
    async def fetch(cls, url: str) -> FetchResult:
        """
        Safely fetches the HTML content of the target URL with SSRF checks on each redirect.

        Args:
            url: Target URL string to fetch.

        Returns:
            FetchResult with raw HTML and execution metadata.

        Raises:
            SSRFSecurityError: If original URL or any redirect target violates SSRF boundaries.
            FetchError: If HTTP error, timeout, non-HTML content, or size limit occurs.
        """
        # AUD-010: validate once, then connect ONLY to the validated IP (no re-resolution).
        target = SSRFValidator.validate_and_pin(url)
        current_url = target.url
        redirect_count = 0

        # We handle redirects manually so we can enforce SSRF pre-resolution on each hop
        limits = httpx.Limits(max_keepalive_connections=5, max_connections=10)
        timeout = httpx.Timeout(
            timeout=10.0,
            connect=cls.CONNECT_TIMEOUT,
            read=cls.READ_TIMEOUT,
            write=5.0,
            pool=5.0,
        )

        headers = {
            "User-Agent": cls.USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Cache-Control": "no-cache",
        }

        async with httpx.AsyncClient(limits=limits, timeout=timeout, follow_redirects=False) as client:
            while True:
                try:
                    response = await client.get(
                        target.pinned_url,
                        headers={**headers, **target.request_headers},
                        extensions=target.httpx_extensions,
                    )
                except httpx.ConnectTimeout:
                    raise FetchError("TIMEOUT", f"Connection timed out after {cls.CONNECT_TIMEOUT}s for {current_url}")
                except httpx.ReadTimeout:
                    raise FetchError("TIMEOUT", f"Read timed out after {cls.READ_TIMEOUT}s for {current_url}")
                except httpx.RequestError as e:
                    raise FetchError("NETWORK_ERROR", f"Network connection failed: {str(e)}")

                # Check for redirects (301, 302, 303, 307, 308)
                if response.status_code in (301, 302, 303, 307, 308):
                    redirect_count += 1
                    if redirect_count > cls.MAX_REDIRECTS:
                        raise FetchError("TOO_MANY_REDIRECTS", f"Exceeded maximum redirects ({cls.MAX_REDIRECTS})")

                    location = response.headers.get("Location")
                    if not location:
                        raise FetchError("INVALID_REDIRECT", "Server responded with redirect but missing Location header")

                    # Resolve relative redirect URLs against current URL
                    next_url = urljoin(current_url, location)

                    # Re-validate next hop against SSRF defense guard and re-pin it
                    target = SSRFValidator.validate_and_pin(next_url)
                    current_url = target.url
                    continue

                # Check HTTP Status Code
                if response.status_code == 404:
                    raise FetchError("HTTP_404_NOT_FOUND", f"Product page not found at {current_url}", status_code=404)
                if response.status_code == 403:
                    raise FetchError("ACCESS_BLOCKED", f"Access forbidden (403) by merchant server at {current_url}", status_code=403)
                if response.status_code == 429:
                    raise FetchError("RATE_LIMITED", f"Merchant server responded with 429 Too Many Requests", status_code=429)
                if response.status_code >= 400:
                    raise FetchError("HTTP_ERROR", f"HTTP {response.status_code} error from merchant server", status_code=response.status_code)

                # Validate Content-Type
                content_type_header = response.headers.get("content-type", "").lower()
                is_allowed_type = any(t in content_type_header for t in cls.ALLOWED_CONTENT_TYPES)
                if not is_allowed_type:
                    raise FetchError(
                        "INVALID_CONTENT_TYPE",
                        f"Disallowed content-type '{content_type_header}'. Expected HTML.",
                        status_code=response.status_code,
                    )

                # Stream response body with size limit enforcement
                content_chunks = []
                total_bytes = 0

                async for chunk in response.aiter_bytes(chunk_size=65536):
                    total_bytes += len(chunk)
                    if total_bytes > cls.MAX_BYTES:
                        raise FetchError(
                            "PAYLOAD_TOO_LARGE",
                            f"Page content exceeds maximum allowed size of 5MB ({cls.MAX_BYTES} bytes)",
                        )
                    content_chunks.append(chunk)

                raw_bytes = b"".join(content_chunks)

                # Attempt decoding with UTF-8 first, fallback to Latin-1
                try:
                    html_text = raw_bytes.decode(response.encoding or "utf-8", errors="replace")
                except Exception:
                    html_text = raw_bytes.decode("latin-1", errors="replace")

                return FetchResult(
                    html_content=html_text,
                    status_code=response.status_code,
                    final_url=current_url,
                    content_type=content_type_header,
                    fetched_at=datetime.now(timezone.utc),
                    content_length=len(raw_bytes),
                )


async def _fetch_resource(
    cls,
    url: str,
    *,
    allowed_content_types: Sequence[str],
    max_bytes: Optional[int] = None,
    allowed_hosts: Optional[Iterable[str]] = None,
    accept: str = "*/*",
) -> RawFetchResult:
    """
    Bounded, SSRF-pinned fetch of a NON-HTML resource (XML sitemap, gzip sitemap, robots.txt, JSON).

    Same guarantees as ``fetch`` (validate once, connect to the validated IP, re-validate/re-pin every
    redirect hop, size cap, timeouts) plus an optional ``allowed_hosts`` domain allowlist enforced on
    the initial URL AND on every redirect hop (``DOMAIN_ESCAPE``) so discovery can never leave the
    merchant's seed domain.
    """
    from urllib.parse import urlsplit

    limit = int(max_bytes or cls.MAX_BYTES)
    target = SSRFValidator.validate_and_pin(url)
    if not _host_allowed(target.hostname, allowed_hosts):
        raise FetchError("DOMAIN_ESCAPE", f"Host '{target.hostname}' is outside the allowed domain set")
    current_url = target.url
    redirect_count = 0
    limits = httpx.Limits(max_keepalive_connections=5, max_connections=10)
    timeout = httpx.Timeout(timeout=15.0, connect=cls.CONNECT_TIMEOUT, read=10.0, write=5.0, pool=5.0)
    headers = {
        "User-Agent": cls.USER_AGENT,
        "Accept": accept,
        "Cache-Control": "no-cache",
    }
    async with httpx.AsyncClient(limits=limits, timeout=timeout, follow_redirects=False) as client:
        while True:
            try:
                response = await client.get(
                    target.pinned_url,
                    headers={**headers, **target.request_headers},
                    extensions=target.httpx_extensions,
                )
            except httpx.ConnectTimeout:
                raise FetchError("TIMEOUT", f"Connection timed out for {current_url}")
            except httpx.ReadTimeout:
                raise FetchError("TIMEOUT", f"Read timed out for {current_url}")
            except httpx.RequestError as e:
                raise FetchError("NETWORK_ERROR", f"Network connection failed: {str(e)}")

            if response.status_code in (301, 302, 303, 307, 308):
                redirect_count += 1
                if redirect_count > cls.MAX_REDIRECTS:
                    raise FetchError("TOO_MANY_REDIRECTS", f"Exceeded maximum redirects ({cls.MAX_REDIRECTS})")
                location = response.headers.get("Location")
                if not location:
                    raise FetchError("INVALID_REDIRECT", "Redirect missing Location header")
                next_url = urljoin(current_url, location)
                host = urlsplit(next_url).hostname
                if not _host_allowed(host, allowed_hosts):
                    raise FetchError("DOMAIN_ESCAPE", f"Redirect to '{host}' leaves the allowed domain set")
                target = SSRFValidator.validate_and_pin(next_url)
                if not _host_allowed(target.hostname, allowed_hosts):
                    raise FetchError("DOMAIN_ESCAPE", f"Redirect to '{target.hostname}' leaves the allowed domain set")
                current_url = target.url
                continue

            if response.status_code == 404:
                raise FetchError("HTTP_404_NOT_FOUND", f"Resource not found at {current_url}", status_code=404)
            if response.status_code == 403:
                raise FetchError("ACCESS_BLOCKED", f"Access forbidden (403) at {current_url}", status_code=403)
            if response.status_code == 429:
                raise FetchError("RATE_LIMITED", "Server responded with 429 Too Many Requests", status_code=429)
            if response.status_code >= 400:
                raise FetchError("HTTP_ERROR", f"HTTP {response.status_code} error", status_code=response.status_code)

            content_type = response.headers.get("content-type", "").lower()
            if allowed_content_types and not any(t in content_type for t in allowed_content_types):
                raise FetchError(
                    "INVALID_CONTENT_TYPE",
                    f"Disallowed content-type '{content_type}'.",
                    status_code=response.status_code,
                )

            chunks = []
            total = 0
            async for chunk in response.aiter_bytes(chunk_size=65536):
                total += len(chunk)
                if total > limit:
                    raise FetchError("PAYLOAD_TOO_LARGE", f"Resource exceeds maximum allowed size ({limit} bytes)")
                chunks.append(chunk)
            raw = b"".join(chunks)
            return RawFetchResult(
                content=raw,
                status_code=response.status_code,
                final_url=current_url,
                content_type=content_type,
                fetched_at=datetime.now(timezone.utc),
                content_length=len(raw),
            )


SafeHttpFetcher.fetch_resource = classmethod(_fetch_resource)  # type: ignore[attr-defined]
SafeHttpFetcher._original_fetch = SafeHttpFetcher.fetch

