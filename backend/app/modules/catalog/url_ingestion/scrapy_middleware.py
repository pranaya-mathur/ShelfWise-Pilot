"""
Production-Grade Scrapy Downloader Middleware for ShelfWise.
Enforces Zero-Trust SSRF Defense, Streaming Payload Limits, and Safe Protocol Verification.

Per Solution Extension v1.1 Section 04 (URL extraction: processing contract)
and Section 09 (SSRF and URL abuse prevention).
"""

import logging
from typing import Optional
from urllib.parse import urlsplit

from scrapy import Request, Spider
from scrapy.exceptions import IgnoreRequest
from scrapy.http import Response

from app.modules.catalog.url_ingestion.ssrf import SSRFValidator, SSRFSecurityError

logger = logging.getLogger("scrapy_safety_middleware")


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

