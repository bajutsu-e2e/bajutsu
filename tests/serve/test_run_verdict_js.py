"""The run lists share one reading of a run's verdict, so a cancel never paints as a failure.

`serve.pure.mjs` imports nothing, so node runs the shipped module itself.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR


@pytest.mark.parametrize(
    ("run", "expected"),
    [
        ({"ok": True}, ["passed", "ok", ""]),
        ({"ok": False}, ["failed", "ng", ""]),
        ({"ok": False, "cancelled": True}, ["cancelled", "cancel", " · cancelled"]),
    ],
)
def test_a_run_reads_as_passed_failed_or_cancelled(
    run: dict[str, bool], expected: list[str]
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "const m = await import(process.argv[1]);\n"
        f"const r = {json.dumps(run)};\n"
        "console.log(JSON.stringify([m.runVerdict(r), m.runDot(r), m.runCancelNote(r)]));"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, (TEMPLATES_DIR / "serve.pure.mjs").as_uri()],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(done.stdout) == expected
