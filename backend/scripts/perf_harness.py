#!/usr/bin/env python
"""Performance harness: times core operations against the real app + schema at 100 / 1k / 10k SYNTHETIC products.

Honest scope: SQLite (aiosqlite) on a single dev machine, in-process ASGI (no network), mock AI, no Postgres, no
concurrent load. Numbers show algorithmic scaling of this codebase, not production capacity.

    cd backend && .venv/bin/python scripts/perf_harness.py --sizes 100 1000 10000 [--json out.json]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import platform
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
os.environ.setdefault("ENVIRONMENT", "local")


def hardware() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "database": "SQLite via aiosqlite (file DB in a temp dir) - NOT PostgreSQL",
    }
    try:
        import subprocess

        if sys.platform == "darwin":
            info["cpu"] = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
            info["memory_gb"] = round(int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True)) / 2**30, 1)
        else:
            info["cpu"] = platform.processor() or "unknown"
            with open("/proc/meminfo") as fh:
                info["memory_gb"] = round(int(fh.readline().split()[1]) / 2**20, 1)
    except Exception:  # noqa: BLE001
        info.setdefault("cpu", "unknown")
    try:
        import aiosqlite
        import sqlalchemy

        info["sqlalchemy"], info["aiosqlite"] = sqlalchemy.__version__, aiosqlite.__version__
    except Exception:  # noqa: BLE001
        pass
    return info


async def measure(size: int) -> Dict[str, Any]:
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.core.database import get_async_db
    from app.main import app
    from app.modules.identity.dependencies import get_current_org_id
    from scripts.synthetic_demo import build_fixture, create_schema

    tmp = tempfile.mkdtemp(prefix="shelfwise_perf_")
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp}/perf.db", connect_args={"timeout": 60})
    await create_schema(engine)
    sf = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with sf() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db
    out: Dict[str, Any] = {"products": size, "timings_s": {}, "notes": []}
    try:
        t = time.perf_counter()
        fx = await build_fixture(sf, products_org_a=size, products_org_b=min(12, size))
        out["timings_s"]["fixture_build"] = round(time.perf_counter() - t, 3)
        org = fx["orgs"]["A"]["org_id"]
        out["counts"] = fx["counts"]

        async def _org():
            return org

        app.dependency_overrides[get_current_org_id] = _org
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://perf", timeout=1800) as c:

            async def timed(name: str, coro):
                t0 = time.perf_counter()
                r = await coro
                out["timings_s"][name] = round(time.perf_counter() - t0, 3)
                if r.status_code >= 400:
                    out["notes"].append(f"{name}: HTTP {r.status_code}")
                return r

            await timed("workspace_list_page(limit=50)", c.get("/v1/products?workspace=true&limit=50"))
            await timed("workspace_list_search(q=Synthetic)", c.get("/v1/products?workspace=true&limit=50&q=Synthetic"))
            r1 = await timed("audit_run_v1.0.0", c.post("/v1/audits", json={"rule_set_version": "v1.0.0"}))
            r2 = await timed("audit_run_v2.0.0", c.post("/v1/audits", json={"rule_set_version": "v2.0.0"}))
            for label, r in (("v1.0.0", r1), ("v2.0.0", r2)):
                body = r.json() if r.status_code < 400 else {}
                out.setdefault("audit_items_evaluated", {})[label] = (body.get("summary_scores") or {}).get("items_evaluated")
            await timed("seo_overview", c.get("/v1/seo/overview"))
            await timed("monitoring_scan", c.post("/v1/monitoring/scan"))
            await timed("monitoring_scan_repeat(dedupe)", c.post("/v1/monitoring/scan"))
            await timed("analytics_overview", c.get("/v1/analytics/overview"))
            await timed("analytics_impact", c.get("/v1/analytics/impact"))
        t = out["timings_s"]
        for k in ("audit_run_v1.0.0", "audit_run_v2.0.0"):
            if k in t and size:
                out["timings_s"][k + "_per_product_ms"] = round(t[k] / size * 1000, 3)
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        app.dependency_overrides.pop(get_current_org_id, None)
        await engine.dispose()
    return out


async def main_async(sizes: List[int]) -> Dict[str, Any]:
    logging.disable(logging.CRITICAL)
    res: Dict[str, Any] = {"hardware": hardware(), "label": "SYNTHETIC DEMO DATA - not real merchant data", "runs": []}
    for n in sizes:
        print(f"== {n} products ...", flush=True)
        r = await measure(n)
        res["runs"].append(r)
        print(json.dumps(r["timings_s"], indent=1), flush=True)
        for note in r["notes"]:
            print("NOTE", note)
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", type=int, nargs="+", default=[100, 1000])
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    res = asyncio.run(main_async(a.sizes))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
