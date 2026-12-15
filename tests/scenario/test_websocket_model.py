"""The `websocket` step's model and load checks (BE-0533 unit 1).

A scenario that breaks a rule stops loading, and a `send: file` ref resolves against the file that
holds the step and stays inside the suite root, like the `http` step's fixtures (BE-0535).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from bajutsu.common.orchestrator.substitution import _interp_step
from bajutsu.common.scenario import Scenario, Step, Websocket, load_expanded_scenarios
from bajutsu.common.scenario.fixture_refs import fixture_digests, holds_fixture_ref

_UNTIL = {"json": [{"path": "type", "equals": "ready"}]}


def _ws(**over: Any) -> dict[str, Any]:
    return {"url": "wss://api.example.test/ws", "until": _UNTIL, "timeout": 5, **over}


def test_a_minimal_step_loads() -> None:
    step = Step.model_validate({"websocket": _ws()})
    assert isinstance(step.websocket, Websocket)
    assert step.websocket.send is None


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"timeout": 0}, "greater than 0"),
        ({"timeout": 301}, "less than or equal to 300"),
        ({"url": "https://x.test"}, "ws:// or wss://"),
        ({"send": [{"text": "a", "file": "b"}]}, "exactly one of text, json, file"),
        ({"send": [{}]}, "exactly one of text, json, file"),
        ({"until": {}}, "exactly one of json, text"),
        (
            {"until": {"json": [{"path": "a", "equals": 1}], "text": {"contains": "x"}}},
            "exactly one of json, text",
        ),
        ({"until": {"json": []}}, "at least 1 item"),
        ({"until": {"json": [{"path": "a"}]}}, "exactly one of equals, in"),
        ({"until": {"json": [{"path": "a[x]", "equals": 1}]}}, "path"),
        ({"until": {"text": {}}}, "exactly one of contains, matches"),
        ({"until": {"text": {"matches": "("}}}, "does not compile"),
    ],
)
def test_a_broken_rule_stops_loading(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Step.model_validate({"websocket": _ws(**data)})


@pytest.mark.parametrize("missing", ["url", "until", "timeout"])
def test_url_until_and_timeout_are_mandatory(missing: str) -> None:
    data = _ws()
    del data[missing]
    with pytest.raises(ValidationError, match=missing):
        Step.model_validate({"websocket": data})


def test_a_token_may_supply_the_scheme() -> None:
    Step.model_validate({"websocket": _ws(url="${vars.base}/ws")})


def test_interpolation_keeps_until_as_authored() -> None:
    step = Step.model_validate(
        {
            "websocket": _ws(
                headers={"X-Token": "${vars.tok}"},
                until={"json": [{"path": "id", "equals": "${vars.want}"}]},
            )
        }
    )
    out = _interp_step(step, {"vars.tok": "abc", "vars.want": "w"})
    assert out.websocket is not None
    assert out.websocket.headers == {"X-Token": "abc"}
    assert out.websocket.until.json_ is not None
    assert out.websocket.until.json_[0].equals == "${vars.want}"


def _load(tmp_path: Path, steps: str) -> list[Scenario]:
    path = tmp_path / "scenarios" / "s.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"- name: s\n  steps:\n{steps}", encoding="utf-8")
    return load_expanded_scenarios(path, root=tmp_path, config_dir=tmp_path)


_STEP = (
    "    - websocket:\n"
    "        url: ws://x.test/ws\n"
    "        timeout: 5\n"
    "        until: {{ text: {{ contains: ok }} }}\n"
    "        send: [ {{ file: '{ref}' }} ]\n"
)


def test_a_send_file_resolves_beside_the_scenario(tmp_path: Path) -> None:
    (tmp_path / "scenarios" / "fixtures").mkdir(parents=True)
    (tmp_path / "scenarios" / "fixtures" / "a.bin").write_bytes(b"\x00\x01")
    [s] = _load(tmp_path, _STEP.format(ref="fixtures/a.bin"))
    ws = s.steps[0].websocket
    assert ws is not None and ws.send is not None
    assert ws.send[0].resolved_file == (tmp_path / "scenarios" / "fixtures" / "a.bin").resolve()
    [(ref, digest)] = fixture_digests([s])
    assert ref == "fixtures/a.bin" and digest.startswith("sha256:")
    # The description names the file, which is what tells an author which step to change.
    assert "a websocket step sends 'fixtures/a.bin'" in (holds_fixture_ref([s]) or "")


def test_a_send_file_cannot_leave_the_root(tmp_path: Path) -> None:
    (tmp_path.parent / "outside.bin").write_bytes(b"x")
    with pytest.raises(ValueError, match=r"outside\.bin"):
        _load(tmp_path, _STEP.format(ref="../../outside.bin"))


def test_a_send_file_that_is_missing_fails_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not name a readable file"):
        _load(tmp_path, _STEP.format(ref="nope.bin"))


def test_a_send_file_takes_no_runtime_token(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="holds a"):
        _load(tmp_path, _STEP.format(ref="${vars.f}"))
