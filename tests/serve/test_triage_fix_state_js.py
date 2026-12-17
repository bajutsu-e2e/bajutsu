"""What the serve triage panel may do with a proposed fix (BE-0023, BE-0147).

`serve.pure.mjs` imports nothing, so node runs the shipped module itself.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR
from bajutsu.triage import heuristic as triage
from bajutsu.triage.heuristic import Fix, Triage, TriageContext

_MODULE = TEMPLATES_DIR / "serve.pure.mjs"

_SCENARIO = """\
- name: s
  steps:
    - wait: { for: { id: home.title }, timeout: 10 }
    - tap: { id: home.title }
"""


def _state(payload: dict[str, Any]) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "const m = await import(process.argv[1]);\n"
        f"console.log(JSON.stringify(m.triageFixState({json.dumps(payload)})));"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, _MODULE.as_uri()],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def _payload(fix: Fix) -> dict[str, Any]:
    """The `triage.json` the panel reads, built by the code that writes it."""
    context = TriageContext(
        scenario="s",
        failure="f",
        failed_step=None,
        failed_expectations=[],
        elements=[],
        scenario_yaml=_SCENARIO,
        target_id=None,
    )
    result = Triage(summary="x", category="timing", suggestions=[], fix=fix)
    applied = triage.apply_result(_SCENARIO, "s.yaml", fix)
    return triage.result_payload(context, result, applied)


def test_an_unflagged_fix_is_offered() -> None:
    payload = _payload(Fix("raiseTimeout", "raise", "timeout: 10", "timeout: 20"))
    assert payload["laxer"] == []
    assert _state(payload) == {"kind": "apply", "warnings": []}


def test_a_fix_the_laxer_guard_flags_is_refused_with_its_warnings() -> None:
    payload = _payload(Fix("raiseTimeout", "lower", "timeout: 10", "timeout: 1"))
    assert payload["laxer"]
    assert _state(payload) == {"kind": "refused", "warnings": payload["laxer"]}


def test_a_payload_without_the_guard_result_is_refused() -> None:
    payload = _payload(Fix("raiseTimeout", "raise", "timeout: 10", "timeout: 20"))
    del payload["laxer"]
    got = _state(payload)
    assert got["kind"] == "refused"
    assert len(got["warnings"]) == 1


def test_a_fix_with_nothing_to_patch_and_no_fix_stay_advisory() -> None:
    fix = {"kind": "renameId", "find": "a", "replace": "b", "summary": "s"}
    assert _state({"fix": fix, "apply": {"count": 0}, "laxer": []})["kind"] == "missing"
    assert _state({"fix": fix, "apply": None, "laxer": []})["kind"] == "missing"
    assert _state({"fix": None, "apply": None, "laxer": []})["kind"] == "none"


def test_the_panel_writes_only_a_fix_the_guard_let_through() -> None:
    panels = (TEMPLATES_DIR / "serve.panels.mjs").read_text(encoding="utf-8")
    render = panels[
        panels.index("function renderTriage(") : panels.index("async function applyTriage(")
    ]
    refused = render[render.index("fixState.kind==='refused'") : render.index("}else if(d.fix){")]
    # The refused branch lists the warnings and draws no control that could write the patch.
    assert "fixState.warnings.map" in refused
    assert "triage-apply" not in refused
    # The apply controls hang off the cleared state, not merely off "a fix exists".
    assert "hasFix=fixState.kind==='apply'" in render
    apply = panels[panels.index("async function applyTriage(") :]
    assert apply.index("triageFixState(d).kind!=='apply')return") < apply.index("/api/scenario")
