"""`saveEvents`: its duplicate-name checks and the scenario's masked `events.json` (BE-0540)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from _fakes.elements import el
from _runner import _eff, _lease
from _sse_server import Script, events, serving
from pydantic import ValidationError

from bajutsu.common.config import Effective
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.evidence.stream_events import (
    DuplicateStreamName,
    SavedStream,
    StreamEvent,
    StreamStore,
)
from bajutsu.common.runner import Lease, RunOptions, run_and_report
from bajutsu.common.scenario import Scenario, _check_stream_names


def _save(name: str, url: str = "http://x") -> dict[str, Any]:
    return {"http": {"url": url, "stream": {"kind": "sse", "timeout": 5}, "saveEvents": name}}


def _scenario(steps: list[dict[str, Any]], **extra: Any) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": steps, **extra})


# --- the store ----------------------------------------------------------------------------------


def test_store_refuses_a_second_write() -> None:
    store = StreamStore()
    store.save("a", SavedStream())
    with pytest.raises(DuplicateStreamName, match="already saved"):
        store.reserve("a")
    with pytest.raises(DuplicateStreamName):
        store.save("a", SavedStream())
    assert list(store.snapshot()) == ["a"] and store.get("b") is None


def test_saved_stream_serializes_each_field() -> None:
    saved = SavedStream([StreamEvent(1, "done", "x", "7", 12.345)], until_position=1, complete=True)
    assert saved.to_json() == {
        "complete": True,
        "untilPosition": 1,
        "events": [{"position": 1, "event": "done", "id": "7", "data": "x", "offsetMs": 12.3}],
    }


# --- the load-time check --------------------------------------------------------------------------


def test_two_visible_saves_of_one_name_fail_at_load() -> None:
    with pytest.raises(ValidationError, match="two steps save events as 'chat'"):
        _scenario([_save("chat"), _save("chat")])


def test_a_save_in_setup_and_one_in_steps_collide() -> None:
    with pytest.raises(ValidationError, match="two steps save events"):
        _scenario([_save("chat")], setup=[_save("chat")])


def test_a_save_nested_in_foreach_collides_with_a_top_level_one() -> None:
    loop = {"forEach": {"sel": {"idMatches": "item.*"}, "as": "x", "steps": [_save("chat")]}}
    with pytest.raises(ValidationError, match="two steps save events"):
        _scenario([loop, _save("chat")])


def test_a_save_inside_a_group_collides_with_one_outside_it() -> None:
    group = {"group": {"name": "g", "steps": [_save("chat")]}}
    with pytest.raises(ValidationError, match="two steps save events"):
        _scenario([group, _save("chat")])


def test_then_and_else_of_one_if_are_exempt() -> None:
    branch = {
        "if": {
            "condition": {"exists": {"id": "x"}},
            "then": [_save("chat")],
            "else": [_save("chat")],
        }
    }
    _scenario([branch])


def test_two_saves_inside_one_branch_still_collide() -> None:
    branch = {"if": {"condition": {"exists": {"id": "x"}}, "then": [_save("chat"), _save("chat")]}}
    with pytest.raises(ValidationError, match="two steps save events"):
        _scenario([branch])


def test_a_branch_save_collides_with_one_outside_the_if() -> None:
    branch = {"if": {"condition": {"exists": {"id": "x"}}, "then": [_save("chat")]}}
    with pytest.raises(ValidationError, match="two steps save events"):
        _scenario([branch, _save("chat")])


def test_an_interpolated_name_is_left_to_the_run() -> None:
    _scenario([_save("chat-${vars.n}"), _save("chat-${vars.n}")])


def test_the_check_runs_on_a_rebuilt_scenario() -> None:
    s = _scenario([_save("chat")])
    s.setup = [Scenario.model_validate({"name": "t", "steps": [_save("chat")]}).steps[0]]
    with pytest.raises(ValueError, match="two steps save events"):
        _check_stream_names(s)


# --- the sink -----------------------------------------------------------------------------------


def test_sink_masks_events_but_keeps_structure(tmp_path: Path) -> None:
    secret = "fixture-stream-secret"
    lists = {
        "chat": SavedStream(
            [StreamEvent(1, "token", f"value {secret}", secret, 1.0)], complete=True
        ).to_json()
    }
    RunArtifactWriter(tmp_path, Redactor(None, [secret])).write_stream_events("e.json", lists)
    text = (tmp_path / "e.json").read_text(encoding="utf-8")
    assert secret not in text
    data = json.loads(text)
    assert data["chat"]["complete"] is True
    assert data["chat"]["events"][0]["position"] == 1
    assert data["chat"]["events"][0]["event"] == "token"


# --- the run --------------------------------------------------------------------------------------


def _two_items(eff: Effective, scenario: Scenario) -> Lease:
    lease = _lease(eff, scenario)
    lease.driver = FakeDriver([el("item.a", "A", ["button"]), el("item.b", "B", ["button"])])
    return lease


def _run(tmp_path: Path, scenario: Scenario, **kw: Any) -> Path:
    run_and_report(_eff(), [scenario], _two_items, tmp_path / "runs", "run1", **kw)
    return tmp_path / "runs" / "run1"


def test_a_run_writes_events_json_masked(tmp_path: Path) -> None:
    credential, received = "fixture-credential-value", "fixture-received-token"
    script = Script(events(f"data: {received}\n\n", "event: done\ndata: end\n\n"))
    with serving(script) as url:
        step = _save("chat", url)
        step["http"]["headers"] = {"X-Api-Key": "${secrets.KEY}"}
        step["http"]["stream"]["until"] = {"event": "done"}
        run_dir = _run(
            tmp_path,
            _scenario([step]),
            options=RunOptions(bindings={"secrets.KEY": credential}, secret_values=[credential]),
        )
    data = json.loads((run_dir / "00-s" / "events.json").read_text(encoding="utf-8"))
    assert [e["event"] for e in data["chat"]["events"]] == ["message", "done"]
    assert data["chat"]["untilPosition"] == 2 and data["chat"]["complete"] is True
    # A token a secret-bearing request received is masked everywhere, as `saveBody`'s is.
    for path in run_dir.rglob("*"):
        if path.is_file() and path.suffix in {".json", ".html", ".yaml", ".txt"}:
            text = path.read_text(encoding="utf-8", errors="replace")
            assert credential not in text, path
            assert received not in text, path
    manifest = (run_dir / "manifest.json").read_text(encoding="utf-8")
    assert "events.json" in manifest


def test_a_failed_read_still_saves_what_arrived(tmp_path: Path) -> None:
    with serving(Script(events("data: 1\n\n"))) as url:
        step = _save("chat", url)
        step["http"]["stream"]["until"] = {"event": "done"}
        run_dir = _run(tmp_path, _scenario([step]))
    data = json.loads((run_dir / "00-s" / "events.json").read_text(encoding="utf-8"))
    assert data["chat"]["complete"] is False and len(data["chat"]["events"]) == 1
    result = json.loads((run_dir / "00-s" / "result.json").read_text(encoding="utf-8"))
    assert "stream ended before `done`" in json.dumps(result)


def test_a_refused_response_saves_no_list(tmp_path: Path) -> None:
    with serving(Script(events("data: 1\n\n"), status=500)) as url:
        run_dir = _run(tmp_path, _scenario([_save("chat", url)]))
    assert not (run_dir / "00-s" / "events.json").exists()


def test_a_second_write_at_run_time_fails_the_step(tmp_path: Path) -> None:
    script = Script(events("data: 1\n\n"))
    with serving(script) as url:
        loop = {
            "forEach": {"sel": {"idMatches": "item.*"}, "as": "x", "steps": [_save("chat", url)]}
        }
        run_dir = _run(tmp_path, _scenario([loop]))
    result = json.loads((run_dir / "00-s" / "result.json").read_text(encoding="utf-8"))
    assert "was already saved in this scenario" in json.dumps(result)
    # The second request is never sent.
    assert len(script.requests) == 1
    data = json.loads((run_dir / "00-s" / "events.json").read_text(encoding="utf-8"))
    assert list(data) == ["chat"]


def test_an_interpolated_name_saves_one_list_per_iteration(tmp_path: Path) -> None:
    with serving(Script(events("data: 1\n\n"))) as url:
        loop = {
            "forEach": {
                "sel": {"idMatches": "item.*"},
                "as": "x",
                "steps": [_save("chat-${vars.x}", url)],
            }
        }
        run_dir = _run(tmp_path, _scenario([loop]))
    data = json.loads((run_dir / "00-s" / "events.json").read_text(encoding="utf-8"))
    assert sorted(data) == ["chat-item.a", "chat-item.b"]
