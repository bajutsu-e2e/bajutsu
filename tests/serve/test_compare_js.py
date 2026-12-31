"""The evidence library's run comparison and list filters (BE-0554).

`serve.compare.mjs` imports nothing, so node runs the shipped module itself.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bajutsu import serve as srv

_MODULE = Path(srv.__file__).parents[1] / "templates" / "serve.compare.mjs"


def _node(expression: str, *, tz: str | None = None, **data: Any) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "const m = await import(process.argv[1]);\n"
        f"const d = {json.dumps(data)};\n"
        f"console.log(JSON.stringify({expression}));"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, _MODULE.as_uri()],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "TZ": tz} if tz else None,
    )
    return json.loads(done.stdout)


def _step(i: int, *, ok: bool = True, d: float = 1.0) -> dict[str, Any]:
    return {
        "index": i,
        "action": "tap",
        "ok": ok,
        "duration_s": d,
        "reason": "" if ok else "not found",
        "artifacts": [{"name": f"00-a/step{i}/after.png", "kind": "screenshot"}],
    }


def _manifest(*steps: dict[str, Any], h: str = "sha256:x", **extra: Any) -> dict[str, Any]:
    scenario = {"scenario": "a", "sid": "00-a", "ok": True, "steps": list(steps), **extra}
    return {"provenance": {"scenarioHash": h}, "scenarios": [scenario]}


def test_steps_align_by_position_and_a_differing_outcome_is_marked() -> None:
    a = _manifest(_step(0, d=1.0), _step(1, d=2.0))
    b = _manifest(_step(0, d=1.5), _step(1, ok=False), _step(2))
    got = _node("m.compareRuns(d.a, d.b, null)", a=a, b=b)
    assert got["scenario"] == "00-a"
    assert got["firstDiff"] == "main-1"
    rows = [[r["step"], r["delta"], r["differs"]] for r in got["rows"]]
    assert rows == [["main-0", 0.5, False], ["main-1", -1, True], ["main-2", None, True]]
    assert got["rows"][2]["a"] is None
    assert got["rows"][1]["b"]["reason"] == "not found"


def test_setup_and_cleanup_steps_keep_their_phase_names_and_order() -> None:
    m = _manifest(_step(0), before_outcomes=[_step(0)], after_outcomes=[_step(0)])
    got = _node("m.compareRuns(d.m, d.m, null)", m=m)
    assert [r["step"] for r in got["rows"]] == ["setup-0", "main-0", "cleanup-0"]
    assert got["firstDiff"] is None


def test_runs_of_different_scenario_content_do_not_compare() -> None:
    a, b = _manifest(_step(0), h="sha256:x"), _manifest(_step(0), h="sha256:y")
    assert "error" in _node("m.compareRuns(d.a, d.b, null)", a=a, b=b)
    assert "error" in _node("m.compareRuns({}, {}, null)")


def test_a_scenario_is_picked_by_directory_or_name() -> None:
    two = {
        "provenance": {"scenarioHash": "sha256:x"},
        "scenarios": [
            {"scenario": "a", "sid": "00-a", "steps": [_step(0)]},
            {"scenario": "b", "sid": "01-b", "steps": [_step(0)]},
        ],
    }
    assert "error" in _node("m.compareRuns(d.t, d.t, null)", t=two)
    assert _node("m.compareRuns(d.t, d.t, '01-b').scenario", t=two) == "01-b"
    assert _node("m.compareRuns(d.t, d.t, 'b').scenario", t=two) == "01-b"
    assert _node("m.sharedScenarios(d.t, d.t)", t=two) == ["00-a", "01-b"]


def test_a_nested_scenario_directory_is_read_from_its_artifacts() -> None:
    s = {"sid": "00-a", "engine": "webkit", "artifacts": [{"name": "webkit/00-a/scenario.mp4"}]}
    assert _node("m.scenarioDir(d.s)", s=s) == "webkit/00-a"
    assert _node("m.scenarioDir(d.s)", s={"sid": "00-a", "coordinates": "ios=18"}) is None


_RUNS = [
    {
        "id": "20261203-100000",
        "ok": False,
        "platform": "xcuitest",
        "evidence": ["video", "crash"],
        "scenarios": ["login"],
        "failingStep": {"action": "tap", "reason": "Sign in not found"},
    },
    {"id": "20261120-100000", "ok": True, "platform": "playwright", "scenarios": ["cart"]},
    {"id": "garbage", "ok": True, "scenarios": []},
]
_NOW = "Date.UTC(2026, 11, 3, 12)"


def _kept(f: str) -> list[str]:
    ids: list[str] = _node(f"m.filterRuns(d.runs, {f}, {_NOW}).map(r => r.id)", runs=_RUNS)
    return ids


def test_the_filters_narrow_by_verdict_evidence_platform_text_and_time() -> None:
    assert _kept("{}") == ["20261203-100000", "20261120-100000", "garbage"]
    assert _kept("{verdict: 'fail'}") == ["20261203-100000"]
    assert _kept("{verdict: 'pass'}") == ["20261120-100000", "garbage"]
    assert _kept("{evidence: ['video', 'crash']}") == ["20261203-100000"]
    assert _kept("{evidence: ['network']}") == []
    assert _kept("{platform: 'playwright'}") == ["20261120-100000"]
    assert _kept("{q: 'sign in'}") == ["20261203-100000"]
    assert _kept("{q: 'CART'}") == ["20261120-100000"]
    # A run id that is no timestamp has no time, so a time filter drops it rather than guessing.
    assert _kept("{since: '7d'}") == ["20261203-100000"]
    assert _kept("{since: '30d'}") == ["20261203-100000", "20261120-100000"]
    assert _kept("{ids: new Set(['garbage'])}") == ["garbage"]


@pytest.mark.parametrize("tz", ["UTC", "Asia/Tokyo", "America/Los_Angeles"])
def test_a_run_id_is_read_as_utc_whatever_the_viewers_time_zone(tz: str) -> None:
    # 16 hours before _NOW: a local-time reading would shift it out of (or into) the 24h window.
    runs = [{"id": "20261202-200000", "ok": True}]
    got = _node(f"m.filterRuns(d.runs, {{since: '24h'}}, {_NOW}).length", tz=tz, runs=runs)
    assert got == 1
    assert _node("m.runTime('20261202-200000')", tz=tz) == _node("Date.UTC(2026, 11, 2, 20)")


def test_the_collection_list_filters_on_slug_and_title() -> None:
    rows = [
        {"slug": "release-1", "title": "Release sign-off"},
        {"slug": "bug-42", "title": "Checkout crash"},
        {"slug": "x"},
    ]
    assert [c["slug"] for c in _node("m.filterCollections(d.rows, 'CHECKOUT')", rows=rows)] == [
        "bug-42"
    ]
    assert [c["slug"] for c in _node("m.filterCollections(d.rows, 'release')", rows=rows)] == [
        "release-1"
    ]
    assert len(_node("m.filterCollections(d.rows, '  ')", rows=rows)) == 3


def test_the_trash_note_names_the_collections_that_hold_the_runs() -> None:
    assert _node("m.heldNote([])") == ""
    one = _node("m.heldNote(['rel'])")
    assert "collection rel" in one and "missing" in one
    assert "collections a, b" in _node("m.heldNote(['a', 'b'])")


# --- holds (BE-0594) ---


def test_an_entry_is_held_by_its_own_hold_or_a_protected_collection() -> None:
    rows = [
        {},
        {"hold": None, "protectedBy": []},
        {"hold": {"reason": "audit", "by": "alice"}, "protectedBy": []},
        {"hold": None, "protectedBy": [{"slug": "rel", "reason": "", "by": None}]},
    ]
    assert _node("d.rows.map(m.isHeld)", rows=rows) == [False, False, True, True]
    assert _node("d.rows.map(m.holdLines)", rows=rows) == [
        [],
        [],
        ["Held: audit (by alice)"],
        ["Protected by collection rel: no reason recorded"],
    ]


def test_the_delete_confirmation_notes_the_held_runs() -> None:
    notes = _node("[m.holdNote(0,3), m.holdNote(1,1), m.holdNote(1,3), m.holdNote(2,3)]")
    assert notes == [
        "",
        "\n\nThis run is held, so it stays in the Trash until released.",
        "\n\n1 of them is held, so it stays in the Trash until released.",
        "\n\n2 of them are held, so they stay in the Trash until released.",
    ]


def test_the_failed_filter_leaves_a_cancelled_run_to_its_own_filter() -> None:
    runs = [{"id": "a", "ok": False}, {"id": "b", "ok": False, "cancelled": True}]

    def kept(verdict: str) -> Any:
        return _node(f"m.filterRuns(d.runs, {{verdict: '{verdict}'}}, 0).map(r => r.id)", runs=runs)

    assert kept("fail") == ["a"]
    assert kept("cancelled") == ["b"]
