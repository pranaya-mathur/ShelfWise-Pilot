"""
URL Ingestion & Audit Adapter Package per Solution Extension v1.1.
Contains SSRF defense guard, safe bounded HTTP fetcher, structured parser, and canonical mapper.
"""

from app.modules.catalog.url_ingestion.ssrf import (
    SSRFValidator,
    SSRFSecurityError,
)
from app.modules.catalog.url_ingestion.fetcher import (
    SafeHttpFetcher,
    FetchError,
    FetchResult,
)
from app.modules.catalog.url_ingestion.extractor import (
    ProductExtractor,
    ExtractedProductData,
    ExtractionError,
)

__all__ = [
    "SSRFValidator",
    "SSRFSecurityError",
    "SafeHttpFetcher",
    "FetchError",
    "FetchResult",
    "ProductExtractor",
    "ExtractedProductData",
    "ExtractionError",
]
