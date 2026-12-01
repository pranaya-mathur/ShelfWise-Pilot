"""
Production-Grade Scrapy-FastAPI Process-Isolated Bridge.
Per Solution Extension v1.1 Section 04 (URL extraction: processing contract) & Section 08 (Execution plan).

Solves the Twisted vs Asyncio conflict:
- FastAPI runs on standard Python asyncio.
- Scrapy runs on the Twisted reactor.
- ReactorNotRestartable is prevented by isolating each crawl invocation into a dedicated,
  transient child process using multiprocessing (spawn context).
- Non-blocking: FastAPI event loop remains responsive while Scrapy crawls concurrently.
"""

import asyncio
from dataclasses import asdict
import logging
import multiprocessing as mp
from typing import Any, Dict, List, Optional, Tuple

from app.modules.catalog.url_ingestion.extractor import (
    ExtractedProductData,
    ExtractionError,
)

logger = logging.getLogger("scrapy_crawler_bridge")


def _run_scrapy_process_worker(urls: List[str], queue: Any) -> None:
    """
    Top-level worker function executed inside an isolated sub-process.
    Initializes Twisted, runs the Scrapy spider, dumps items into queue, and cleanly exits.
    """
    try:
        from scrapy.crawler import CrawlerProcess
        from scrapy import signals
        from app.modules.catalog.url_ingestion.scrapy_spider import ShelfWiseProductSpider
        from app.modules.catalog.url_ingestion.scrapy_middleware import pinned_dns_settings

        # Production Scrapy settings
        settings = {
            "LOG_LEVEL": "WARNING",
            "DOWNLOAD_TIMEOUT": 10,
            "DOWNLOAD_MAXSIZE": 5 * 1024 * 1024,  # 5MB streaming limit
            "USER_AGENT": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            "ROBOTSTXT_OBEY": False,
            "COOKIES_ENABLED": False,
            "DOWNLOAD_DELAY": 0.05,  # 50ms polite domain spacing
            "CONCURRENT_REQUESTS_PER_DOMAIN": 2,
            "RETRY_ENABLED": True,
            "RETRY_TIMES": 2,
            "DOWNLOADER_MIDDLEWARES": {
                "app.modules.catalog.url_ingestion.scrapy_middleware.SSRFAndSafetyMiddleware": 50,
            },
            # AUD-010: resolver pinned to SSRF-validated IPs (fails closed for unvalidated hosts)
            **pinned_dns_settings(),
        }

        collected_results: Dict[str, Dict[str, Any]] = {}
        collected_errors: Dict[str, Dict[str, Any]] = {}

        process = CrawlerProcess(settings=settings)
        crawler = process.create_crawler(ShelfWiseProductSpider)

        def on_spider_closed(spider):
            for url, data in getattr(spider, "results", {}).items():
                collected_results[url] = asdict(data)
            collected_errors.update(getattr(spider, "errors", {}))

        crawler.signals.connect(on_spider_closed, signal=signals.spider_closed)

        process.crawl(crawler, urls=urls)
        process.start()  # Blocks only inside this isolated subprocess until crawling finishes

        queue.put({
            "success": True,
            "results": collected_results,
            "errors": collected_errors,
        })
    except Exception as e:
        logger.error(f"Error in Scrapy isolated worker process: {e}", exc_info=True)
        try:
            queue.put({
                "success": False,
                "error": str(e),
                "results": {},
                "errors": {u: {"error_code": "WORKER_PROCESS_CRASHED", "error_message": str(e)} for u in urls},
            })
        except Exception:
            pass


class ScrapyCrawlerBridge:
    """
    Asynchronous bridge that enables FastAPI to invoke Scrapy spiders safely
    without blocking the event loop or encountering Twisted ReactorNotRestartable errors.
    """

    DEFAULT_TIMEOUT_SECONDS: float = 25.0

    @classmethod
    async def crawl_urls(
        cls,
        urls: List[str],
        timeout_seconds: Optional[float] = None,
    ) -> Tuple[Dict[str, ExtractedProductData], Dict[str, Dict[str, Any]]]:
        """
        Executes a Scrapy crawl batch across 1 to 20 URLs concurrently in an isolated child process.
        Returns a tuple of:
          - results: Dict[url, ExtractedProductData]
          - errors: Dict[url, Dict[error_code, error_message]]
        """
        if not urls:
            return {}, {}

        # SW-011: Pre-validate SSRF before spawning Scrapy so blocked destinations
        # never become UNRESOLVED_FETCH_ERROR across the process boundary.
        from app.modules.catalog.url_ingestion.ssrf import SSRFValidator, SSRFSecurityError

        pre_errors: Dict[str, Dict[str, Any]] = {}
        safe_urls: List[str] = []
        for url in urls:
            try:
                SSRFValidator.validate_url(url)
                safe_urls.append(url)
            except SSRFSecurityError as exc:
                pre_errors[url] = {"error_code": exc.code, "error_message": exc.message}

        timeout = timeout_seconds or cls.DEFAULT_TIMEOUT_SECONDS
        raw_results: Dict[str, Any] = {}
        raw_errors: Dict[str, Dict[str, Any]] = dict(pre_errors)

        if safe_urls:
            payload = await asyncio.to_thread(cls._run_subprocess_crawl, safe_urls, timeout)
            raw_results = payload.get("results", {}) or {}
            for url, err in (payload.get("errors") or {}).items():
                raw_errors[url] = err

        # Reconstruct ExtractedProductData dataclass instances
        parsed_results: Dict[str, ExtractedProductData] = {}
        for url, item_dict in raw_results.items():
            parsed_results[url] = ExtractedProductData(**item_dict)

        # Mark any missing requested URLs as timed out or failed if not accounted for
        for url in urls:
            if url not in parsed_results and url not in raw_errors:
                raw_errors[url] = {
                    "error_code": "UNRESOLVED_FETCH_ERROR",
                    "error_message": "Crawl worker completed without producing an outcome for this URL",
                }

        return parsed_results, raw_errors

    @classmethod
    async def crawl_single_url(
        cls,
        url: str,
        timeout_seconds: Optional[float] = None,
    ) -> ExtractedProductData:
        """
        Crawl and extract facts for a single URL.
        Returns ExtractedProductData or raises ExtractionError with specific code.
        """
        results, errors = await cls.crawl_urls([url], timeout_seconds=timeout_seconds or 15.0)

        if url in results:
            return results[url]

        err = errors.get(url, {
            "error_code": "EXTRACTION_FAILED",
            "error_message": "Extraction did not produce a product record",
        })
        raise ExtractionError(
            code=err.get("error_code", "EXTRACTION_FAILED"),
            message=err.get("error_message", "Unknown extraction error"),
        )

    @staticmethod
    def _run_subprocess_crawl(urls: List[str], timeout_seconds: float) -> Dict[str, Any]:
        """
        Synchronous helper running in a background thread that manages
        the lifecycle of the spawned Scrapy worker process.
        """
        ctx = mp.get_context("spawn")
        queue = ctx.Queue()
        process = ctx.Process(
            target=_run_scrapy_process_worker,
            args=(urls, queue),
            name="ShelfWiseScrapyWorker",
        )

        try:
            process.start()
            # Wait for worker output with bounded timeout
            # Note: Queue.get has a timeout
            payload = queue.get(timeout=timeout_seconds)
            process.join(timeout=2.0)
            return payload

        except Exception as e:
            # Handle timeout or worker crash
            logger.warning(f"Scrapy child process timed out or crashed after {timeout_seconds}s: {e}")
            if process.is_alive():
                try:
                    process.terminate()
                    process.join(timeout=1.0)
                except Exception:
                    pass

            return {
                "success": False,
                "error": str(e),
                "results": {},
                "errors": {
                    u: {
                        "error_code": "TIMEOUT" if "Empty" in str(type(e)) or "timeout" in str(e).lower() else "SUBPROCESS_ERROR",
                        "error_message": f"Scrapy crawl exceeded {timeout_seconds}s or failed: {str(e)}",
                    }
                    for u in urls
                },
            }
        finally:
            if process.is_alive():
                try:
                    process.kill()
                    process.join()
                except Exception:
                    pass
            queue.close()

