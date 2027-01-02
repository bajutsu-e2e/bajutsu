"""No module under `tests/` imports a test module; shared fakes live in support modules.

Importing `test_*.py` for its helpers ties one suite's collection to another's imports and
module-level skips, so a rename or a skip in one breaks the other.
"""

from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent


def _imported_parts(source: str) -> set[str]:
    """Every dotted segment and imported name in *source*'s imports, function-local ones included."""
    parts: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import | ast.ImportFrom):
            if isinstance(node, ast.ImportFrom) and node.module:
                parts.update(node.module.split("."))
            for alias in node.names:
                parts.update(alias.name.split("."))
    return parts


def test_no_module_imports_a_test_module() -> None:
    test_modules = {p.stem for p in TESTS.rglob("test_*.py")}
    offenders = {
        str(path.relative_to(TESTS)): sorted(found)
        for path in sorted(TESTS.rglob("*.py"))
        if (found := _imported_parts(path.read_text(encoding="utf-8")) & test_modules)
    }
    assert not offenders, f"move the shared helper to a support module: {offenders}"
