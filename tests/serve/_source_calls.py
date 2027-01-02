"""Find the `bajutsu/` modules that call a given name."""

from __future__ import annotations

import ast
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]


def calls_of(name: str) -> set[str]:
    """Every module under `bajutsu/` that calls *name*, as a repo-relative path."""
    found: set[str] = set()
    for path in (_REPO / "bajutsu").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if called == name:
                found.add(path.relative_to(_REPO).as_posix())
    return found
