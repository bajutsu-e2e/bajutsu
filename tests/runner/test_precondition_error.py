"""A precondition the backend refuses fails its own scenario and leaves the rest running."""

from __future__ import annotations

from _runner import _eff, _lease

from bajutsu.common.devices.errors import PreconditionError
from bajutsu.common.runner.pipeline import run_all
from bajutsu.common.scenario import Scenario


def test_a_refused_precondition_fails_only_its_own_scenario() -> None:
    scenarios = [
        Scenario.model_validate({"name": name, "steps": [{"tap": {"id": "ok"}}]})
        for name in ("bad", "good")
    ]

    def lease(e: object, s: Scenario) -> object:
        if s.name == "bad":
            raise PreconditionError("the browser refused cookie 'a=b'")
        return _lease(e, s)  # type: ignore[arg-type]

    lines: list[str] = []
    bad, good = run_all(_eff(), scenarios, lease, progress=lines.append)  # type: ignore[arg-type]
    assert not bad.ok and bad.failure == "the browser refused cookie 'a=b'"
    assert good.ok, good.failure
    assert any("refused cookie" in line for line in lines)
