import math
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional
import threading


class OperationalMetricsRegistry:
    """
    Step 8.2: Thread-safe Operational Metrics Registry per Blueprint Section 03 & 12.
    Tracks HTTP latencies, throughput, AI token consumption, audit throughput, and Shopify writebacks.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.request_counts: Dict[str, int] = defaultdict(int)
        self.status_counts: Dict[int, int] = defaultdict(int)
        self.latencies_ms: List[float] = []
        self.max_latency_samples = 1000

        # Domain Metrics
        self.total_audits_evaluated = 0
        self.total_issues_detected = 0
        self.total_ai_tokens_prompt = 0
        self.total_ai_tokens_completion = 0
        self.total_suggestions_generated = 0
        self.total_suggestions_rejected_by_gate = 0
        self.total_shopify_publishes = 0
        self.total_shopify_conflicts = 0
        self.total_shopify_throttles = 0

    def record_http_request(self, method: str, path: str, status_code: int, duration_ms: float):
        """Records request latency and status counters."""
        with self._lock:
            key = f"{method} {path}"
            self.request_counts[key] += 1
            self.status_counts[status_code] += 1

            self.latencies_ms.append(duration_ms)
            if len(self.latencies_ms) > self.max_latency_samples:
                self.latencies_ms.pop(0)

    def record_ai_usage(self, prompt_tokens: int, completion_tokens: int, rejected_by_gate: bool = False):
        """Records token consumption and hard validation rejection."""
        with self._lock:
            self.total_ai_tokens_prompt += prompt_tokens
            self.total_ai_tokens_completion += completion_tokens
            self.total_suggestions_generated += 1
            if rejected_by_gate:
                self.total_suggestions_rejected_by_gate += 1

    def record_audit(self, issues_count: int):
        """Records audit evaluation."""
        with self._lock:
            self.total_audits_evaluated += 1
            self.total_issues_detected += issues_count

    def record_shopify_publish(self, status: str):
        """Records publish job outcome."""
        with self._lock:
            self.total_shopify_publishes += 1
            if status in ("CONFLICT", "STALE_CONFLICT"):
                self.total_shopify_conflicts += 1
            elif status == "THROTTLED":
                self.total_shopify_throttles += 1

    def calculate_percentiles(self) -> Dict[str, float]:
        """Calculates p50, p90, p95, and p99 latency in milliseconds."""
        with self._lock:
            if not self.latencies_ms:
                return {"p50": 0.0, "p90": 0.0, "p95": 0.0, "p99": 0.0, "avg": 0.0}

            sorted_samples = sorted(self.latencies_ms)
            n = len(sorted_samples)

            def get_p(p: float) -> float:
                idx = min(int(math.ceil(p * n)) - 1, n - 1)
                return round(sorted_samples[max(0, idx)], 2)

            return {
                "p50": get_p(0.50),
                "p90": get_p(0.90),
                "p95": get_p(0.95),
                "p99": get_p(0.99),
                "avg": round(sum(sorted_samples) / n, 2),
            }

    def get_stats(self) -> Dict[str, Any]:
        """Returns JSON representation of platform metrics."""
        percentiles = self.calculate_percentiles()
        total_reqs = sum(self.status_counts.values())
        err_reqs = sum(cnt for status, cnt in self.status_counts.items() if status >= 400)
        error_rate = round((err_reqs / total_reqs * 100), 2) if total_reqs > 0 else 0.0

        validation_gate_rejection_rate = 0.0
        if self.total_suggestions_generated > 0:
            validation_gate_rejection_rate = round(
                (self.total_suggestions_rejected_by_gate / self.total_suggestions_generated * 100),
                2,
            )

        return {
            "http": {
                "total_requests": total_reqs,
                "error_rate_pct": error_rate,
                "latencies_ms": percentiles,
                "status_breakdown": dict(self.status_counts),
            },
            "audits": {
                "total_evaluated": self.total_audits_evaluated,
                "total_issues_detected": self.total_issues_detected,
            },
            "ai": {
                "tokens_prompt": self.total_ai_tokens_prompt,
                "tokens_completion": self.total_ai_tokens_completion,
                "total_tokens": self.total_ai_tokens_prompt + self.total_ai_tokens_completion,
                "suggestions_generated": self.total_suggestions_generated,
                "gate_rejection_rate_pct": validation_gate_rejection_rate,
            },
            "shopify": {
                "total_publishes": self.total_shopify_publishes,
                "concurrency_conflicts": self.total_shopify_conflicts,
                "throttles": self.total_shopify_throttles,
            },
        }

    def generate_prometheus(self) -> str:
        """Generates Prometheus-compatible exposition format text."""
        stats = self.get_stats()
        lines = [
            "# HELP shelfwise_http_requests_total Total HTTP requests processed.",
            "# TYPE shelfwise_http_requests_total counter",
            f"shelfwise_http_requests_total {stats['http']['total_requests']}",
            "# HELP shelfwise_http_latency_ms HTTP latency in milliseconds.",
            "# TYPE shelfwise_http_latency_ms gauge",
            f'shelfwise_http_latency_ms{{quantile="0.5"}} {stats["http"]["latencies_ms"]["p50"]}',
            f'shelfwise_http_latency_ms{{quantile="0.9"}} {stats["http"]["latencies_ms"]["p90"]}',
            f'shelfwise_http_latency_ms{{quantile="0.95"}} {stats["http"]["latencies_ms"]["p95"]}',
            f'shelfwise_http_latency_ms{{quantile="0.99"}} {stats["http"]["latencies_ms"]["p99"]}',
            "# HELP shelfwise_ai_tokens_total Total tokens consumed by AI Generation.",
            "# TYPE shelfwise_ai_tokens_total counter",
            f"shelfwise_ai_tokens_total {stats['ai']['total_tokens']}",
            "# HELP shelfwise_shopify_publish_jobs_total Total Shopify writeback jobs.",
            "# TYPE shelfwise_shopify_publish_jobs_total counter",
            f"shelfwise_shopify_publish_jobs_total {stats['shopify']['total_publishes']}",
            f"shelfwise_shopify_concurrency_conflicts_total {stats['shopify']['concurrency_conflicts']}",
        ]
        return "\n".join(lines) + "\n"


# Global singleton registry
metrics_registry = OperationalMetricsRegistry()

