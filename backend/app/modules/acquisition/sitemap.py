"""Bounded sitemap ingestion: XML urlset, sitemap index, nested indexes, gzip (SW-017).

Limits (all enforced, all test-covered):
* compressed bytes per fetch      -> ``MAX_SITEMAP_COMPRESSED_BYTES`` (fetcher cap)
* decompressed bytes per document -> ``MAX_SITEMAP_DECOMPRESSED_BYTES`` (gzip-bomb guard)
* URLs per sitemap                -> ``MAX_URLS_PER_SITEMAP``
* nesting depth / total files     -> ``MAX_SITEMAP_DEPTH`` / ``MAX_SITEMAP_FILES``
* total URLs per discovery        -> caller-supplied ``max_urls`` (truncation is reported, never silent)
XML is parsed with ``defusedxml`` (DTD/entities forbidden) so XXE / billion-laughs payloads are rejected.
"""
from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Dict, Iterable, List, Optional, Set

from app.modules.acquisition.domain import url_in_allowlist
from app.modules.catalog.url_ingestion.fetcher import FetchError, RawFetchResult, SafeHttpFetcher

MAX_SITEMAP_COMPRESSED_BYTES = 5 * 1024 * 1024
MAX_SITEMAP_DECOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_URLS_PER_SITEMAP = 50_000
MAX_SITEMAP_DEPTH = 3
MAX_SITEMAP_FILES = 25

SITEMAP_CONTENT_TYPES = (
    "xml",
    "gzip",
    "octet-stream",
    "text/plain",
)

Fetcher = Callable[[str], Awaitable[RawFetchResult]]


class SitemapError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class SitemapEntry:
    loc: str
    lastmod: Optional[str] = None
    source_sitemap: Optional[str] = None


@dataclass
class ParsedSitemap:
    kind: str  # "urlset" | "index"
    entries: List[SitemapEntry] = field(default_factory=list)
    truncated: bool = False


@dataclass
class SitemapCollection:
    entries: List[SitemapEntry] = field(default_factory=list)
    sitemaps_fetched: List[str] = field(default_factory=list)
    errors: List[Dict[str, str]] = field(default_factory=list)
    rejected_offdomain: int = 0
    truncated: bool = False
    robots_text: Optional[str] = None


def safe_decompress(data: bytes, max_out: int = MAX_SITEMAP_DECOMPRESSED_BYTES) -> bytes:
    """Decompress gzip payloads with a hard output cap (gzip-bomb defence). Non-gzip bytes pass through."""
    if len(data) >= 2 and data[0] == 0x1F and data[1] == 0x8B:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            out = d.decompress(data, max_out + 1)
        except zlib.error as exc:
            raise SitemapError("INVALID_GZIP", f"Corrupt gzip sitemap: {exc}")
        if len(out) > max_out or d.unconsumed_tail:
            raise SitemapError("DECOMPRESSED_TOO_LARGE", f"Sitemap exceeds {max_out} decompressed bytes")
        return out
    if len(data) > max_out:
        raise SitemapError("DECOMPRESSED_TOO_LARGE", f"Sitemap exceeds {max_out} bytes")
    return data


def parse_sitemap_xml(data: bytes, max_urls: int = MAX_URLS_PER_SITEMAP) -> ParsedSitemap:
    from defusedxml import ElementTree as SafeET
    from defusedxml.common import DefusedXmlException

    raw = safe_decompress(data)
    try:
        root = SafeET.fromstring(raw, forbid_dtd=True)
    except DefusedXmlException as exc:
        raise SitemapError("XML_FORBIDDEN_CONSTRUCT", f"Sitemap uses forbidden XML construct: {exc}")
    except Exception as exc:
        raise SitemapError("INVALID_XML", f"Sitemap XML could not be parsed: {exc}")

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""

    root_name = local(root.tag)
    if root_name not in ("urlset", "sitemapindex"):
        raise SitemapError("NOT_A_SITEMAP", f"Unexpected root element '{root_name}'")
    kind = "urlset" if root_name == "urlset" else "index"
    child_name = "url" if kind == "urlset" else "sitemap"
    out = ParsedSitemap(kind=kind)
    for child in root:
        if local(child.tag) != child_name:
            continue
        loc = None
        lastmod = None
        for el in child:
            name = local(el.tag)
            if name == "loc" and el.text:
                loc = el.text.strip()
            elif name == "lastmod" and el.text:
                lastmod = el.text.strip()
        if not loc:
            continue
        if len(out.entries) >= max_urls:
            out.truncated = True
            break
        out.entries.append(SitemapEntry(loc=loc, lastmod=lastmod))
    return out


def default_fetcher(allowed_hosts: Iterable[str]) -> Fetcher:
    hosts = list(allowed_hosts)

    async def _fetch(url: str) -> RawFetchResult:
        return await SafeHttpFetcher.fetch_resource(
            url,
            allowed_content_types=SITEMAP_CONTENT_TYPES,
            max_bytes=MAX_SITEMAP_COMPRESSED_BYTES,
            allowed_hosts=hosts,
            accept="application/xml,text/xml,application/gzip,*/*;q=0.5",
        )

    return _fetch


async def collect_sitemap_urls(
    seed_url: str,
    allowed_hosts: List[str],
    *,
    fetcher: Optional[Fetcher] = None,
    explicit_sitemap_url: Optional[str] = None,
    robots_sitemaps: Optional[List[str]] = None,
    max_urls: int = 5000,
) -> SitemapCollection:
    """Walk sitemap(s) breadth-first within limits. Off-domain sitemap/loc URLs are rejected, not fetched."""
    from urllib.parse import urlsplit

    fetch = fetcher or default_fetcher(allowed_hosts)
    result = SitemapCollection()
    parts = urlsplit(seed_url)
    origin = f"{parts.scheme}://{parts.netloc}"

    start: List[str] = []
    if explicit_sitemap_url:
        start.append(explicit_sitemap_url)
    else:
        for u in robots_sitemaps or []:
            start.append(u)
        start.append(f"{origin}/sitemap.xml")

    queue: List[tuple] = [(u, 0) for u in dict.fromkeys(start)]
    visited: Set[str] = set()
    seen_locs: Set[str] = set()

    while queue:
        sm_url, depth = queue.pop(0)
        if sm_url in visited:
            continue
        visited.add(sm_url)
        if not url_in_allowlist(sm_url, allowed_hosts):
            result.rejected_offdomain += 1
            result.errors.append({"url": sm_url, "error_code": "DOMAIN_ESCAPE", "message": "Sitemap URL outside allowed domains"})
            continue
        if len(result.sitemaps_fetched) >= MAX_SITEMAP_FILES:
            result.truncated = True
            result.errors.append({"url": sm_url, "error_code": "SITEMAP_FILE_LIMIT", "message": f"More than {MAX_SITEMAP_FILES} sitemap files"})
            break
        try:
            fetched = await fetch(sm_url)
            parsed = parse_sitemap_xml(fetched.content)
        except FetchError as exc:
            result.errors.append({"url": sm_url, "error_code": exc.code, "message": exc.message})
            continue
        except SitemapError as exc:
            result.errors.append({"url": sm_url, "error_code": exc.code, "message": exc.message})
            continue
        except Exception as exc:  # SSRFSecurityError etc. carry .code
            code = getattr(exc, "code", "SITEMAP_FETCH_FAILED")
            result.errors.append({"url": sm_url, "error_code": str(code), "message": str(exc)[:300]})
            continue

        result.sitemaps_fetched.append(sm_url)
        if parsed.truncated:
            result.truncated = True
        if parsed.kind == "index":
            if depth + 1 > MAX_SITEMAP_DEPTH:
                result.errors.append({"url": sm_url, "error_code": "SITEMAP_DEPTH_LIMIT", "message": f"Nesting deeper than {MAX_SITEMAP_DEPTH}"})
                continue
            for e in parsed.entries:
                queue.append((e.loc, depth + 1))
            continue
        for e in parsed.entries:
            if not url_in_allowlist(e.loc, allowed_hosts):
                result.rejected_offdomain += 1
                continue
            if e.loc in seen_locs:
                continue
            seen_locs.add(e.loc)
            if len(result.entries) >= max_urls:
                result.truncated = True
                break
            e.source_sitemap = sm_url
            result.entries.append(e)
        if len(result.entries) >= max_urls:
            result.truncated = True
            break
    return result
