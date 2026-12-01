"""Image quality metrics via Pillow (+ optional OpenCV) — SW-037/038."""
from __future__ import annotations

import hashlib
import io
import os
from typing import Any, Dict, Optional, Tuple


def visual_embedding_enabled() -> bool:
    return os.getenv("VISUAL_EMBEDDING_ENABLED", "").lower() in ("1", "true", "yes")


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def analyze_image_bytes(data: bytes) -> Dict[str, Any]:
    """Return dimensions, format, quality scores. Works with Pillow; OpenCV optional."""
    try:
        from PIL import Image, ImageStat
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("Pillow is required for visual analysis") from exc

    img = Image.open(io.BytesIO(data))
    img.load()
    width, height = img.size
    fmt = (img.format or "UNKNOWN").upper()
    mode = img.mode

    gray = img.convert("L")
    stat = ImageStat.Stat(gray)
    mean = float(stat.mean[0]) if stat.mean else 0.0
    stddev = float(stat.stddev[0]) if stat.stddev else 0.0

    # Simple sharpness proxy: stddev of grayscale (low = blurry/flat)
    sharpness = min(1.0, stddev / 64.0)
    # Exposure: prefer mid-histogram mean
    exposure = 1.0 - min(1.0, abs(mean - 128.0) / 128.0)
    # Resolution score vs 1000px min edge
    min_edge = min(width, height)
    resolution = min(1.0, min_edge / 1000.0)
    # Aspect sanity (extreme panoramas score lower for PDP use)
    aspect = width / height if height else 1.0
    aspect_score = 1.0 if 0.5 <= aspect <= 2.0 else 0.6

    opencv_metrics: Dict[str, Any] = {}
    try:
        import numpy as np
        import cv2  # type: ignore

        arr = np.array(gray)
        lap_var = float(cv2.Laplacian(arr, cv2.CV_64F).var())
        opencv_metrics["laplacian_variance"] = round(lap_var, 2)
        sharpness = min(1.0, max(sharpness, lap_var / 500.0))
    except Exception:
        opencv_metrics["opencv"] = "unavailable"

    quality = round(0.35 * sharpness + 0.25 * exposure + 0.25 * resolution + 0.15 * aspect_score, 4)
    issues = []
    if min_edge < 400:
        issues.append("LOW_RESOLUTION")
    if sharpness < 0.25:
        issues.append("LIKELY_BLURRY")
    if exposure < 0.35:
        issues.append("POOR_EXPOSURE")
    if width * height == 0:
        issues.append("EMPTY_IMAGE")

    phash = None
    try:
        import imagehash

        phash = str(imagehash.phash(img))
    except Exception:
        phash = None

    return {
        "width": width,
        "height": height,
        "format": fmt,
        "mode": mode,
        "byte_size": len(data),
        "quality_score": quality,
        "metrics": {
            "sharpness": round(sharpness, 4),
            "exposure": round(exposure, 4),
            "resolution": round(resolution, 4),
            "aspect_score": round(aspect_score, 4),
            "mean_luminance": round(mean, 2),
            "stddev_luminance": round(stddev, 2),
            **opencv_metrics,
        },
        "issues": issues,
        "perceptual_hash": phash,
        "content_hash": content_hash(data),
    }


def hamming_distance(a: Optional[str], b: Optional[str]) -> Optional[int]:
    if not a or not b or len(a) != len(b):
        return None
    # imagehash hex strings
    try:
        ia, ib = int(a, 16), int(b, 16)
        return bin(ia ^ ib).count("1")
    except ValueError:
        return sum(1 for x, y in zip(a, b) if x != y)
