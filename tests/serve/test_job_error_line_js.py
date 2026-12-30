"""A job that failed with a reason shows it in the panel's log when it finishes.

`serve.pure.mjs` imports nothing, so node runs the shipped module itself.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR


def _line(job: dict[str, Any]) -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "const m = await import(process.argv[1]);\n"
        f"console.log(JSON.stringify(m.jobErrorLine({json.dumps(job)})));"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, (TEMPLATES_DIR / "serve.pure.mjs").as_uri()],
        capture_output=True,
        text=True,
        check=True,
    )
    return str(json.loads(done.stdout))


@pytest.mark.parametrize(
    "job",
    [
        {"ok": False, "error": "bundle unavailable"},
        # A reclaimed job's stored result carries no `ok`.
        {"error": "bundle unavailable", "reason": "lease-expired"},
    ],
)
def test_a_failed_job_yields_its_reason(job: dict[str, Any]) -> None:
    assert _line(job) == "error: bundle unavailable"


@pytest.mark.parametrize(
    "job", [{"ok": True}, {"ok": False}, {"cancelled": True, "error": "stopped"}]
)
def test_other_endings_add_no_line(job: dict[str, Any]) -> None:
    assert _line(job) == ""


@pytest.mark.parametrize(
    ("module", "handler"),
    [
        ("serve.panels.mjs", "recDone"),
        ("serve.panels.mjs", "recRunDone"),
        ("serve.panels.mjs", "runDone"),
        ("serve.panels.mjs", "triageDone"),
        ("serve.crawl.mjs", "crawlDone"),
        ("serve.runset.mjs", "toggleRow"),
    ],
)
def test_each_completion_handler_shows_it(module: str, handler: str) -> None:
    source = (TEMPLATES_DIR / module).read_text(encoding="utf-8")
    body = re.search(rf"function {handler}\(.*?\n}}\n", source, re.DOTALL)
    assert body is not None
    assert "showJobError(" in body.group(0)
