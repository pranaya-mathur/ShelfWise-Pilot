import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any, Dict
from contextvars import ContextVar

correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="")
tenant_id_ctx: ContextVar[str] = ContextVar("tenant_id", default="")


class StructuredJsonFormatter(logging.Formatter):
    """
    Step 8.2: Production Structured JSON Log Formatter.
    Formats logs as single-line JSON objects with correlation IDs, tenant contexts,
    and timing metadata compatible with CloudWatch Logs Insights, Datadog, and Loki.
    """

    def format(self, record: logging.LogRecord) -> str:
        log_obj: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "funcName": record.funcName,
            "lineNo": record.lineno,
        }

        # Contextual metadata
        cid = correlation_id_ctx.get()
        if cid:
            log_obj["correlation_id"] = cid

        tid = tenant_id_ctx.get()
        if tid:
            log_obj["org_id"] = tid

        # Extra attributes passed via logging
        if hasattr(record, "duration_ms"):
            log_obj["duration_ms"] = round(getattr(record, "duration_ms"), 2)
        if hasattr(record, "http_method"):
            log_obj["http_method"] = getattr(record, "http_method")
        if hasattr(record, "path"):
            log_obj["path"] = getattr(record, "path")
        if hasattr(record, "status_code"):
            log_obj["status_code"] = getattr(record, "status_code")

        if record.exc_info:
            log_obj["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_obj)


def configure_structured_logging(level: int = logging.INFO) -> logging.Logger:
    """Configures structured JSON logging on root and shelfwise logger."""
    logger = logging.getLogger("shelfwise")
    logger.setLevel(level)
    logger.propagate = False

    # Avoid adding duplicate handlers on reload
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(StructuredJsonFormatter())
        logger.addHandler(handler)

    return logger


logger = configure_structured_logging()

