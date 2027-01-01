"""Page events observed while `expect` runs are kept on the scenario's result."""

from __future__ import annotations

from _orch import FakeClock, _scenario

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.orchestrator import RunResult, run_scenario
from bajutsu.common.orchestrator.types import mask_derived_text
from bajutsu.common.report import html_report

_HOME: base.Element = {
    "identifier": "home",
    "label": "Home",
    "traits": [],
    "value": None,
    "frame": (0.0, 0.0, 10.0, 10.0),
    "nativeZ": None,
}
_PRESENT = [{"exists": {"id": "home"}}]


class _Noisy(FakeDriver):
    """Hands out one batch of page events per drain, in order."""

    def __init__(self, *batches: list[str]) -> None:
        super().__init__([_HOME])
        self.batches = list(batches)

    def drain_page_events(self) -> list[str]:
        return self.batches.pop(0) if self.batches else []


def test_events_seen_during_expect_stay_with_the_scenario_not_with_cleanup() -> None:
    result = run_scenario(
        _Noisy(["during the step"], ["uncaught page error: boom"], ["during cleanup"]),
        _scenario(
            {
                "name": "e",
                "steps": [{"assert": _PRESENT}],
                "expect": _PRESENT,
                "cleanup": [{"on": "always", "steps": [{"assert": _PRESENT}]}],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    assert result.steps[0].warnings == ("during the step",)
    assert result.expect_warnings == ["uncaught page error: boom"]
    assert result.after_outcomes[0].warnings == ("during cleanup",)
    assert "uncaught page error: boom" in html_report("r", [result])


def test_a_derived_secret_is_masked_in_expect_warnings() -> None:
    result = RunResult(
        scenario="e", ok=True, steps=[], expect_warnings=["uncaught page error: tok-123456"]
    )
    mask_derived_text(result, Redactor(None).with_values(["tok-123456"]))
    assert "tok-123456" not in result.expect_warnings[0]


def test_an_unevaluated_expect_still_shows_what_the_page_said() -> None:
    result = RunResult(
        scenario="e", ok=False, steps=[], expect_warnings=["uncaught page error: boom"]
    )
    definition = _scenario({"name": "e", "steps": [{"assert": _PRESENT}], "expect": _PRESENT})
    for definitions in ([definition.model_dump(by_alias=True, exclude_none=True)], None):
        page = html_report("r", [result], definitions=definitions)
        assert "expectations (not evaluated)" in page
        assert "uncaught page error: boom" in page
