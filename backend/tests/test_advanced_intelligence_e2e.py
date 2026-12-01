"""Phase 3 synthetic E2E — 23 demo steps across competitor/visual/commercial/opportunity."""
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
async def test_advanced_intelligence_e2e_23_steps():
    e2e = _load("e2e_advanced_intelligence")
    res = await e2e.run_e2e()
    failed = [s for s in res["steps"] if not s["ok"]]
    assert not failed, failed
    assert res["passed"] is True
    assert res["step_count"] == 23
    assert "SYNTHETIC" in res["label"]
