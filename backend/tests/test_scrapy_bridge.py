"""
Integration tests for ScrapyCrawlerBridge (Step 3 Verification).
Verifies:
1. Multiple consecutive Scrapy crawls execute without ReactorNotRestartable errors.
2. SSRF defense blocks private destinations and returns structured error codes.
3. Asynchronous crawl_urls and crawl_single_url work seamlessly in asyncio event loop.
"""

import pytest
from app.modules.catalog.url_ingestion.extractor import ExtractionError
from app.modules.catalog.url_ingestion.scrapy_bridge import ScrapyCrawlerBridge


@pytest.mark.asyncio
class TestScrapyCrawlerBridge:
    """Tests for the process-isolated ScrapyCrawlerBridge."""

    async def test_ssrf_blocked_url_returns_actionable_error(self):
        """Verify bridge returns SSRF_BLOCKED error code for loopback destination."""
        urls = ["http://127.0.0.1/internal-status"]
        results, errors = await ScrapyCrawlerBridge.crawl_urls(urls, timeout_seconds=5.0)

        assert len(results) == 0
        assert "http://127.0.0.1/internal-status" in errors
        err = errors["http://127.0.0.1/internal-status"]
        assert err["error_code"] == "SSRF_BLOCKED"

    async def test_consecutive_crawls_prevent_reactor_not_restartable(self):
        """
        Critical Test: Execute multiple consecutive crawls to prove that
        Twisted reactor restart crashes are completely eliminated by process isolation.
        """
        urls_run1 = ["http://127.0.0.1/first-run"]
        urls_run2 = ["http://127.0.0.1/second-run"]

        # Run 1
        res1, err1 = await ScrapyCrawlerBridge.crawl_urls(urls_run1, timeout_seconds=5.0)
        assert "http://127.0.0.1/first-run" in err1
        assert err1["http://127.0.0.1/first-run"]["error_code"] == "SSRF_BLOCKED"

        # Run 2 (Would crash with ReactorNotRestartable if not process-isolated)
        res2, err2 = await ScrapyCrawlerBridge.crawl_urls(urls_run2, timeout_seconds=5.0)
        assert "http://127.0.0.1/second-run" in err2
        assert err2["http://127.0.0.1/second-run"]["error_code"] == "SSRF_BLOCKED"

    async def test_crawl_single_url_raises_extraction_error_on_failure(self):
        """Verify crawl_single_url raises ExtractionError when URL is blocked or fails."""
        with pytest.raises(ExtractionError) as exc_info:
            await ScrapyCrawlerBridge.crawl_single_url("http://169.254.169.254/meta-data", timeout_seconds=5.0)

        assert exc_info.value.code == "SSRF_BLOCKED"

