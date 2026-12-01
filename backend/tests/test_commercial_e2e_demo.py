"""Batch F: the synthetic E2E demo runs green against the real app + schema (in-memory SQLite, mock AI/Shopify)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.asyncio
async def test_e2e_demo_passes_end_to_end():
    e2e = _load("e2e_demo")
    res = await e2e.run_e2e(110, "sqlite+aiosqlite:///:memory:")
    failed = [s for s in res["steps"] if not s["ok"]]
    assert not failed, failed
    assert res["passed"] is True
    assert "SYNTHETIC" in res["label"]
    steps = {s["step"] for s in res["steps"]}
    # the full publish -> post-publish -> rollback loop must have been exercised
    assert any("post-publish" in s for s in steps) and any("rollback" in s for s in steps)
    assert res["counts"]["products_org_a"] >= 100
