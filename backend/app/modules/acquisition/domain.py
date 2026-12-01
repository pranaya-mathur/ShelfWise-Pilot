"""Domain allowlist, URL normalization and classification for website discovery (SW-016).

Security posture:
* The allowlist is exactly the seed host plus its ``www.`` counterpart (or the bare host when the seed
  is ``www.``). Sub-domains, parent domains, look-alike suffixes and userinfo tricks are rejected.
* Every candidate URL (sitemap ``<loc>``, HTML anchor, redirect hop) is checked against it.
* SSRF/DNS pinning remains the job of ``SafeHttpFetcher``; this module never opens sockets.
"""
from __future__ import annotations

import hashlib
import re
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {
    "gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "ref", "ref_", "_ga", "_gl", "igshid", "yclid",
}
STATIC_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".css", ".js", ".json", ".woff", ".woff2",
    ".ttf", ".mp4", ".mp3", ".zip", ".pdf", ".xml", ".txt", ".csv", ".xlsx",
)
EXCLUDED_PATH_PREFIXES = (
    "/cart", "/checkout", "/account", "/login", "/logout", "/register", "/signin", "/signup", "/admin",
    "/wp-admin", "/wp-login", "/search", "/wishlist", "/compare", "/password", "/orders", "/customer",
    "/tags/", "/tag/", "/cdn-cgi", "/apps/", "/services/", "/gift_cards",
)
NON_PRODUCT_PATH_PREFIXES = (
    "/blogs", "/blog", "/pages", "/page/", "/about", "/contact", "/policies", "/policy", "/faq", "/terms",
    "/privacy", "/news", "/articles", "/article", "/returns", "/shipping", "/stores", "/store-locator",
    "/careers", "/press", "/help", "/support", "/sitemap", "/home", "/index",
)
PRODUCT_PATH_RE = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:products?|p|item|items|pd|dp|goods)/[^/]+/?$", re.I)
SHOPIFY_COLLECTION_PRODUCT_RE = re.compile(r"^/collections/[^/]+/products/([^/]+)/?$", re.I)
CATEGORY_PATH_RE = re.compile(
    r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:collections|collection|category|categories|c|cat|department|departments|shop|catalog)(?:/[^/]+)*/?$",
    re.I,
)


class DomainPolicyError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def build_allowlist(seed_url: str) -> List[str]:
    """Seed host plus ``www.`` variant. Raises ``DomainPolicyError`` for unusable seeds."""
    try:
        parsed = urlsplit((seed_url or "").strip())
    except Exception as exc:  # pragma: no cover - urlsplit is permissive
        raise DomainPolicyError("MALFORMED_URL", f"Unable to parse URL: {exc}")
    if (parsed.scheme or "").lower() not in ("http", "https"):
        raise DomainPolicyError("INVALID_PROTOCOL", "Only http and https seed URLs are allowed.")
    if parsed.username or parsed.password:
        raise DomainPolicyError("EMBEDDED_CREDENTIALS_DISALLOWED", "Seed URL must not embed credentials.")
    try:
        _ = parsed.port
    except ValueError:
        raise DomainPolicyError("MALFORMED_URL", "Seed URL has an invalid port.")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise DomainPolicyError("MISSING_HOSTNAME", "Seed URL must contain a hostname.")
    hosts = [host]
    if host.startswith("www."):
        hosts.append(host[4:])
    else:
        hosts.append("www." + host)
    # de-dup preserving order
    return list(dict.fromkeys(hosts))


def url_in_allowlist(url: str, allowed_hosts: Iterable[str]) -> bool:
    try:
        parsed = urlsplit((url or "").strip())
    except Exception:
        return False
    if (parsed.scheme or "").lower() not in ("http", "https"):
        return False
    if parsed.username or parsed.password:
        return False
    try:
        _ = parsed.port  # malformed/ambiguous ports (``host.:80.evil``) are rejected, not guessed at
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not host:
        return False
    allowed = {h.lower().rstrip(".") for h in allowed_hosts}
    return host in allowed


def normalize_discovered_url(url: str) -> str:
    """Canonical form used for duplicate detection (never used for fetching)."""
    parsed = urlsplit((url or "").strip())
    host = (parsed.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    scheme = "https" if parsed.scheme.lower() in ("http", "https") else parsed.scheme.lower()
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    m = SHOPIFY_COLLECTION_PRODUCT_RE.match(path)
    if m:
        path = f"/products/{m.group(1)}"
    kept: List[Tuple[str, str]] = []
    for k, v in parse_qsl(parsed.query, keep_blank_values=False):
        lk = k.lower()
        if lk.startswith("utm_") or lk in TRACKING_PARAMS:
            continue
        kept.append((k, v))
    kept.sort()
    port = f":{parsed.port}" if parsed.port and parsed.port not in (80, 443) else ""
    return urlunsplit((scheme, f"{host}{port}", path.lower(), urlencode(kept), ""))


def url_fingerprint(normalized_url: str, lastmod: Optional[str]) -> str:
    return hashlib.sha256(f"{normalized_url}|{lastmod or ''}".encode("utf-8")).hexdigest()


class RobotsRules:
    """Minimal robots.txt (User-agent: * group) Disallow/Allow evaluation + Sitemap lines."""

    def __init__(self, disallow: Optional[List[str]] = None, allow: Optional[List[str]] = None, sitemaps: Optional[List[str]] = None):
        self.disallow = [d for d in (disallow or []) if d]
        self.allow = [a for a in (allow or []) if a]
        self.sitemaps = sitemaps or []

    @classmethod
    def parse(cls, text: str) -> "RobotsRules":
        disallow: List[str] = []
        allow: List[str] = []
        sitemaps: List[str] = []
        group_agents: List[str] = []
        collecting_agents = True
        for raw in (text or "").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, _, value = line.partition(":")
            key = key.strip().lower()
            value = value.strip()
            if key == "sitemap":
                sitemaps.append(value)
                continue
            if key == "user-agent":
                if not collecting_agents:
                    group_agents = []
                    collecting_agents = True
                group_agents.append(value)
                continue
            collecting_agents = False
            if "*" not in group_agents:
                continue
            if key == "disallow":
                disallow.append(value)
            elif key == "allow":
                allow.append(value)
        return cls(disallow, allow, sitemaps)

    def is_allowed(self, path_and_query: str) -> bool:
        path = path_and_query or "/"
        best_allow = max((len(a) for a in self.allow if path.startswith(a)), default=-1)
        best_dis = max((len(d) for d in self.disallow if path.startswith(d)), default=-1)
        if best_dis < 0:
            return True
        return best_allow >= best_dis


def classify_url(
    url: str,
    *,
    seen_normalized: Set[str],
    robots: Optional[RobotsRules] = None,
    exclude_patterns: Optional[List[str]] = None,
    source: str = "sitemap",
) -> Tuple[str, str, str]:
    """Returns ``(classification, reason, normalized_url)``. Mutates ``seen_normalized`` for non-duplicates."""
    normalized = normalize_discovered_url(url)
    parsed = urlsplit(url.strip())
    path = parsed.path or "/"
    lpath = path.lower()

    if normalized in seen_normalized:
        return "duplicate", "Same canonical URL already discovered", normalized

    def done(cls: str, reason: str) -> Tuple[str, str, str]:
        if cls not in ("excluded",):
            seen_normalized.add(normalized)
        return cls, reason, normalized

    for pat in exclude_patterns or []:
        if pat and pat.lower() in url.lower():
            return "excluded", f"Matched user exclusion pattern '{pat}'", normalized
    if lpath.endswith(STATIC_EXTENSIONS):
        return "excluded", "Static asset / non-HTML resource", normalized
    if any(lpath == p.rstrip("/") or lpath.startswith(p) for p in EXCLUDED_PATH_PREFIXES):
        return "excluded", "Transactional / account / search path", normalized
    if robots is not None and not robots.is_allowed(path + (f"?{parsed.query}" if parsed.query else "")):
        return "excluded", "Disallowed by robots.txt", normalized

    if SHOPIFY_COLLECTION_PRODUCT_RE.match(path) or PRODUCT_PATH_RE.match(path):
        return done("product", "Product URL pattern")
    if any(lpath == p or lpath.startswith(p + "/") for p in NON_PRODUCT_PATH_PREFIXES) or lpath in ("/", ""):
        return done("non_product", "Content/utility page pattern")
    if CATEGORY_PATH_RE.match(path):
        return done("category", "Category/collection URL pattern")
    return done("uncertain", "No product or category pattern matched; review before importing")


def extract_same_domain_links(html: str, base_url: str, allowed_hosts: Iterable[str], limit: int = 2000) -> List[str]:
    """Extract same-domain anchor hrefs with lxml (no JS execution). Off-domain links are dropped."""
    from urllib.parse import urljoin

    try:
        from lxml import html as lxml_html  # type: ignore
    except Exception:  # pragma: no cover
        return []
    try:
        doc = lxml_html.fromstring(html)
    except Exception:
        return []
    out: List[str] = []
    seen: Set[str] = set()
    for el in doc.iter("a"):
        href = (el.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(base_url, href)
        if not url_in_allowlist(absolute, allowed_hosts):
            continue
        absolute = absolute.split("#", 1)[0]
        if absolute in seen:
            continue
        seen.add(absolute)
        out.append(absolute)
        if len(out) >= limit:
            break
    return out


def find_next_page_link(html: str, base_url: str, allowed_hosts: Iterable[str]) -> Optional[str]:
    """``<link rel=next>`` / ``<a rel=next>`` pagination hint, same-domain only."""
    from urllib.parse import urljoin

    try:
        from lxml import html as lxml_html  # type: ignore

        doc = lxml_html.fromstring(html)
    except Exception:
        return None
    for el in list(doc.iter("link")) + list(doc.iter("a")):
        rel = (el.get("rel") or "").lower().split()
        if "next" in rel and el.get("href"):
            candidate = urljoin(base_url, el.get("href"))
            if url_in_allowlist(candidate, allowed_hosts):
                return candidate
    return None
