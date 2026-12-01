#!/usr/bin/env python3
"""Static validation for the ShelfWise Claude plugin package (SW-061)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "shelfwise"
REQUIRED = [
    ROOT / ".claude-plugin" / "plugin.json",
    ROOT / ".mcp.json",
    ROOT / "README.md",
    ROOT / "LICENSE",
    ROOT / "skills" / "catalog-health" / "SKILL.md",
    ROOT / "skills" / "competitive-intelligence" / "SKILL.md",
    ROOT / "skills" / "governed-optimization" / "SKILL.md",
]
FORBIDDEN_SUBSTRINGS = [
    "SECRET_KEY=",
    "AI_API_KEY=",
    "BEGIN PRIVATE KEY",
    "postgres://",
    "encrypted_credentials",
]


def main() -> int:
    errors = []
    for path in REQUIRED:
        if not path.is_file():
            errors.append(f"missing {path.relative_to(ROOT.parent)}")
            continue
        text = path.read_text(encoding="utf-8")
        for bad in FORBIDDEN_SUBSTRINGS:
            if bad in text:
                errors.append(f"secret-like content in {path.name}: {bad}")
        if path.suffix == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                errors.append(f"invalid JSON {path.name}: {exc}")
        if path.name == "SKILL.md" and not text.lstrip().startswith("---"):
            errors.append(f"{path} missing YAML frontmatter")

    mcp = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    url = mcp["mcpServers"]["shelfwise"]["url"]
    if "approved-shelfwise-domain" not in url and not url.startswith("https://"):
        errors.append("MCP URL must be https:// or the approved-domain placeholder")

    # Ensure package does not ship backend
    backend_leak = list(ROOT.rglob("alembic")) + list(ROOT.rglob("*.py"))
    if backend_leak:
        errors.append(f"unexpected code files in plugin package: {backend_leak[:5]}")

    if errors:
        print("FAIL")
        for e in errors:
            print(" -", e)
        return 1
    print("PASS: static plugin validation OK (claude CLI validate pending)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
