"""PDF text extraction for TEXT-layer PDFs only (SW-025).

No OCR is performed or claimed: scanned/image-only PDFs return ``NO_TEXT_LAYER`` and yield no evidence.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Dict, List

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 40
MAX_TEXT_CHARS = 200_000
MIN_TEXT_CHARS = 40  # below this we consider the PDF to have no usable text layer
MAX_CANDIDATES = 60

_KV_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 /&()._\-]{1,60}?)\s*[:\-\u2013]\s+(\S.{0,400})$")


class PdfError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class PdfExtraction:
    status: str  # OK | NO_TEXT_LAYER
    pages: int
    chars: int
    message: str
    text: str = ""
    candidates: List[Dict[str, str]] = field(default_factory=list)  # {attribute, value, quote}


def extract_pdf_text(data: bytes) -> PdfExtraction:
    if not data or not data.lstrip()[:5] == b"%PDF-":
        raise PdfError("NOT_A_PDF", "File is not a PDF (missing %PDF header).")
    if len(data) > MAX_PDF_BYTES:
        raise PdfError("PDF_TOO_LARGE", f"PDF exceeds {MAX_PDF_BYTES // (1024 * 1024)} MB.")
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except Exception as exc:  # pragma: no cover
        raise PdfError("PDF_SUPPORT_UNAVAILABLE", f"PDF library unavailable: {exc}")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise PdfError("PDF_ENCRYPTED", "Encrypted PDFs are not supported.")
        n_pages = len(reader.pages)
        if n_pages > MAX_PDF_PAGES:
            raise PdfError("PDF_TOO_MANY_PAGES", f"PDF has {n_pages} pages (max {MAX_PDF_PAGES}).")
        parts: List[str] = []
        total = 0
        for page in reader.pages:
            t = page.extract_text() or ""
            parts.append(t)
            total += len(t)
            if total > MAX_TEXT_CHARS:
                break
    except PdfError:
        raise
    except PdfReadError as exc:
        raise PdfError("PDF_UNREADABLE", f"PDF could not be parsed: {exc}")
    except Exception as exc:
        raise PdfError("PDF_UNREADABLE", f"PDF could not be parsed: {type(exc).__name__}")

    text = "\n".join(parts)[:MAX_TEXT_CHARS]
    visible = re.sub(r"\s+", "", text)
    if len(visible) < MIN_TEXT_CHARS:
        return PdfExtraction(
            status="NO_TEXT_LAYER",
            pages=n_pages,
            chars=len(visible),
            message="No usable text layer found. Scanned or image-only PDFs need OCR, which is not supported; no evidence was extracted.",
        )
    candidates: List[Dict[str, str]] = []
    seen = set()
    for line in text.splitlines():
        m = _KV_RE.match(line)
        if not m:
            continue
        attr = re.sub(r"[^a-z0-9]+", "_", m.group(1).strip().lower()).strip("_")
        val = m.group(2).strip()
        if not attr or len(attr) > 64 or (attr, val.lower()) in seen:
            continue
        seen.add((attr, val.lower()))
        candidates.append({"attribute": attr, "value": val, "quote": line.strip()[:400]})
        if len(candidates) >= MAX_CANDIDATES:
            break
    return PdfExtraction(
        status="OK",
        pages=n_pages,
        chars=len(visible),
        message=f"Extracted {len(candidates)} labelled fact(s) from the text layer.",
        text=text[:2000],
        candidates=candidates,
    )
