"""
Production-Grade SSRF Defense Guard
Per Solution Extension v1.1 Section 04 (Validate URL) and Section 09 (SSRF & URL Abuse Prevention).

Enforces:
1. Scheme Whitelist: Only http and https.
2. Embedded Credential Stripping / Rejection.
3. Pre-flight DNS Resolution via socket.getaddrinfo.
4. Comprehensive IP Blacklist: Loopback, RFC-1918 Private, Link-Local (Cloud Metadata 169.254.169.254),
   Carrier-Grade NAT, Multicast, Reserved, and Unspecified addresses (IPv4 & IPv6).
5. Safe Port Whitelist (80, 443, 8080, 8443).
6. Connection pinning (AUD-010): the IP that passed validation is the ONLY address the
   connection may use. ``SSRFValidator.validate_and_pin`` returns a ``PinnedTarget``
   (URL with the host replaced by the validated IP + original ``Host`` header / SNI name)
   so the HTTP client never re-resolves DNS between validation and connect (closes the
   DNS-rebinding TOCTOU window). Every redirect hop is re-validated and re-pinned.
"""

import ipaddress
import socket
from dataclasses import dataclass
from typing import Dict, List, Tuple, Union
from urllib.parse import urlsplit, urlunsplit


class SSRFSecurityError(Exception):
    """Exception raised when a URL fails security or SSRF validation."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    def to_dict(self):
        return {"error_code": self.code, "error_message": self.message}


@dataclass(frozen=True)
class PinnedTarget:
    """A validated URL together with the single IP the connection must use."""

    url: str  # sanitized, normalized, hostname-based URL (what the user/redirect asked for)
    ip: str  # validated IP — the only address the socket may connect to
    hostname: str
    scheme: str
    port: int  # effective port (explicit or scheme default)

    @property
    def host_header(self) -> str:
        default_port = 443 if self.scheme == "https" else 80
        host = f"[{self.hostname}]" if ":" in self.hostname else self.hostname
        return host if self.port == default_port else f"{host}:{self.port}"

    @property
    def pinned_url(self) -> str:
        """``url`` with the hostname replaced by the validated IP (Host header must be set)."""
        parsed = urlsplit(self.url)
        ip_host = f"[{self.ip}]" if ":" in self.ip else self.ip
        default_port = 443 if self.scheme == "https" else 80
        netloc = ip_host if self.port == default_port else f"{ip_host}:{self.port}"
        return urlunsplit((parsed.scheme, netloc, parsed.path or "/", parsed.query, ""))

    @property
    def request_headers(self) -> Dict[str, str]:
        return {"Host": self.host_header}

    @property
    def httpx_extensions(self) -> Dict[str, str]:
        """TLS SNI + certificate verification must still use the original hostname."""
        return {"sni_hostname": self.hostname} if self.scheme == "https" else {}


class SSRFValidator:
    """
    Validates target URLs before any network connection is opened.
    Protects against internal cloud metadata theft (AWS/GCP/Azure) and intranet scanning.
    """

    ALLOWED_SCHEMES = {"http", "https"}
    ALLOWED_PORTS = {80, 443, 8080, 8443}

    # Additional private/reserved CIDRs to ensure complete coverage
    BLOCKED_CIDRS = [
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
        ipaddress.ip_network("127.0.0.0/8"),
        ipaddress.ip_network("169.254.0.0/16"),  # AWS/GCP/Azure metadata (169.254.169.254)
        ipaddress.ip_network("100.64.0.0/10"),   # Shared address space / CGNAT
        ipaddress.ip_network("0.0.0.0/8"),
        ipaddress.ip_network("224.0.0.0/4"),     # Multicast
        ipaddress.ip_network("240.0.0.0/4"),     # Reserved
        ipaddress.ip_network("::1/128"),         # IPv6 Loopback
        ipaddress.ip_network("fc00::/7"),        # IPv6 Unique Local Address
        ipaddress.ip_network("fe80::/10"),       # IPv6 Link-Local
        ipaddress.ip_network("ff00::/8"),        # IPv6 Multicast
        ipaddress.ip_network("::/128"),          # IPv6 Unspecified
    ]

    @classmethod
    def validate_url(cls, raw_url: str) -> Tuple[str, str]:
        """
        Validates URL against scheme, credentials, ports, and SSRF address policies.

        Args:
            raw_url: Input URL string from user or redirect.

        Returns:
            Tuple[str, str]: (sanitized_normalized_url, resolved_ip)

        Raises:
            SSRFSecurityError: If URL fails any security check.
        """
        if not raw_url or not isinstance(raw_url, str):
            raise SSRFSecurityError("INVALID_URL", "Target URL must be a non-empty string.")

        clean_url = raw_url.strip()

        try:
            parsed = urlsplit(clean_url)
        except Exception as e:
            raise SSRFSecurityError("MALFORMED_URL", f"Unable to parse URL: {str(e)}")

        # 1. Scheme Check
        scheme = (parsed.scheme or "").lower()
        if scheme not in cls.ALLOWED_SCHEMES:
            raise SSRFSecurityError(
                "INVALID_PROTOCOL",
                f"Protocol '{scheme}' is disallowed. Only HTTP and HTTPS are permitted.",
            )

        # 2. Hostname Check
        hostname = parsed.hostname
        if not hostname:
            raise SSRFSecurityError("MISSING_HOSTNAME", "Target URL must contain a valid hostname.")

        # 3. Reject Embedded Credentials (user:pass@host)
        if parsed.username or parsed.password:
            raise SSRFSecurityError(
                "EMBEDDED_CREDENTIALS_DISALLOWED",
                "URLs containing embedded credentials (user:password@host) are prohibited.",
            )

        # 4. Port Check
        port = parsed.port
        if port is not None and port not in cls.ALLOWED_PORTS:
            raise SSRFSecurityError(
                "DISALLOWED_PORT",
                f"Port {port} is not permitted. Only standard web ports (80, 443, 8080, 8443) are allowed.",
            )

        # 5. DNS Pre-Resolution & IP Address Validation
        resolved_ips = cls._resolve_host_ips(hostname)
        if not resolved_ips:
            raise SSRFSecurityError(
                "DNS_RESOLUTION_FAILED",
                f"Hostname '{hostname}' could not be resolved via DNS.",
            )

        for ip_obj in resolved_ips:
            cls._assert_ip_permitted(ip_obj)

        # Construct sanitized normalized URL
        normalized_url = urlunsplit(
            (
                scheme,
                f"{hostname}:{port}" if port and port not in (80, 443) else hostname,
                parsed.path or "/",
                parsed.query,
                "",  # Strip fragment (#) per web scraping standards
            )
        )

        return normalized_url, str(resolved_ips[0])

    @classmethod
    def validate_and_pin(cls, raw_url: str) -> PinnedTarget:
        """
        Validate ``raw_url`` (exactly one DNS resolution) and return a ``PinnedTarget``
        bound to the validated IP. Callers MUST connect to ``pinned_url`` (with
        ``request_headers`` / ``httpx_extensions``) instead of re-resolving the hostname.
        """
        normalized_url, resolved_ip = cls.validate_url(raw_url)
        parsed = urlsplit(normalized_url)
        scheme = (parsed.scheme or "").lower()
        port = parsed.port or (443 if scheme == "https" else 80)
        return PinnedTarget(
            url=normalized_url,
            ip=resolved_ip,
            hostname=parsed.hostname or "",
            scheme=scheme,
            port=port,
        )

    @classmethod
    def _resolve_host_ips(cls, hostname: str) -> List[Union[ipaddress.IPv4Address, ipaddress.IPv6Address]]:
        """Resolves hostname to a list of IP address objects."""
        # Check if hostname is already a direct literal IP
        try:
            return [ipaddress.ip_address(hostname)]
        except ValueError:
            pass

        resolved: List[Union[ipaddress.IPv4Address, ipaddress.IPv6Address]] = []
        try:
            addr_info = socket.getaddrinfo(
                hostname,
                None,
                socket.AF_UNSPEC,
                socket.SOCK_STREAM,
            )
            for entry in addr_info:
                sockaddr = entry[4]
                ip_str = sockaddr[0]
                try:
                    ip_obj = ipaddress.ip_address(ip_str)
                    if ip_obj not in resolved:
                        resolved.append(ip_obj)
                except ValueError:
                    continue
        except (socket.gaierror, socket.herror, OSError):
            return []

        return resolved

    @classmethod
    def _assert_ip_permitted(cls, ip: Union[ipaddress.IPv4Address, ipaddress.IPv6Address]) -> None:
        """Checks if a resolved IP address violates any SSRF boundary."""
        if ip.is_loopback:
            raise SSRFSecurityError(
                "SSRF_BLOCKED",
                f"Target resolves to loopback address '{ip}', which is prohibited.",
            )

        if ip.is_private:
            raise SSRFSecurityError(
                "SSRF_BLOCKED",
                f"Target resolves to private intranet address '{ip}', which is prohibited.",
            )

        if ip.is_link_local:
            raise SSRFSecurityError(
                "SSRF_BLOCKED",
                f"Target resolves to link-local/cloud metadata address '{ip}', which is prohibited.",
            )

        if ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise SSRFSecurityError(
                "SSRF_BLOCKED",
                f"Target resolves to reserved/multicast address '{ip}', which is prohibited.",
            )

        # Check against comprehensive CIDRs
        for cidr in cls.BLOCKED_CIDRS:
            if ip in cidr:
                raise SSRFSecurityError(
                    "SSRF_BLOCKED",
                    f"Target resolves to prohibited IP range {cidr} ('{ip}').",
                )
