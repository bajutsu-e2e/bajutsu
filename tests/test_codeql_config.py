"""The CodeQL analysis skips the test suite and nothing else."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

_ROOT = Path(__file__).resolve().parent.parent


def _yaml(path: str) -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((_ROOT / path).read_text(encoding="utf-8"))
    return loaded


def test_the_analyze_job_reads_the_config() -> None:
    steps = _yaml(".github/workflows/codeql.yml")["jobs"]["analyze"]["steps"]
    init = next(step for step in steps if "codeql-action/init@" in step.get("uses", ""))
    assert init["with"]["config-file"] == "./.github/codeql/codeql-config.yml"


def test_the_config_ignores_the_test_suite_and_no_product_code() -> None:
    assert _yaml(".github/codeql/codeql-config.yml") == {"paths-ignore": ["tests"]}
