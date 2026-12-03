"""The evidence library's row facts, read from stored manifests (BE-0554)."""

from __future__ import annotations

from typing import Any

from bajutsu.common.evidence.core.artifact import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report.library import library_summary
from bajutsu.common.report.manifest import manifest_dict


def _shot(sid: str, i: int, moment: str) -> Artifact:
    return Artifact(f"{sid}/step{i}/{moment}.png", "screenshot", "driver")


def _step(
    sid: str, i: int, *, ok: bool = True, crashed: bool = False, d: float = 1.0
) -> StepOutcome:
    return StepOutcome(
        index=i,
        action="tap",
        ok=ok,
        reason="" if ok else "not found",
        duration_s=d,
        artifacts=[_shot(sid, i, "before"), _shot(sid, i, "after")],
        app_crashed=crashed,
    )


def _manifest(*results: RunResult, scenario_hash: str = "sha256:x", **kw: Any) -> dict[str, Any]:
    return manifest_dict("r1", list(results), provenance={"scenarioHash": scenario_hash}, **kw)


def test_a_failing_run_names_its_first_failing_step_and_that_steps_screenshot() -> None:
    r = RunResult(
        scenario="login",
        ok=False,
        sid="00-login",
        steps=[
            _step("00-login", 0),
            _step("00-login", 1, ok=False),
            _step("00-login", 2, ok=False),
        ],
        backend="xcuitest",
        artifacts=[Artifact("00-login/scenario.mp4", "video", "simctl")],
    )
    got = library_summary(_manifest(r))
    assert got["failingStep"] == {
        "scenario": "login",
        "dir": "00-login",
        "step": "main-1",
        "action": "tap",
        "reason": "not found",
    }
    assert got["thumbnail"] == "00-login/step1/after.png"
    assert got["evidence"] == ["video"]
    assert got["fingerprint"] == "sha256:x"
    assert got["platform"] == "xcuitest"


def test_a_passing_run_takes_its_first_screenshot_and_names_no_failing_step() -> None:
    r = RunResult(scenario="a", ok=True, sid="00-a", steps=[_step("00-a", 0)])
    got = library_summary(_manifest(r))
    assert "failingStep" not in got
    assert got["thumbnail"] == "00-a/step0/before.png"


def test_a_setup_failure_is_named_with_the_setup_phase() -> None:
    r = RunResult(
        scenario="a", ok=False, sid="00-a", steps=[], before_outcomes=[_step("00-a", 0, ok=False)]
    )
    assert library_summary(_manifest(r))["failingStep"]["step"] == "setup-0"  # type: ignore[index]


def test_every_evidence_kind_is_badged_in_a_fixed_order() -> None:
    step = _step("00-a", 0, crashed=True)
    step.artifacts.append(Artifact("00-a/device.log", "deviceLog", "simctl"))
    r = RunResult(
        scenario="a",
        ok=True,
        sid="00-a",
        steps=[step],
        artifacts=[
            Artifact("00-a/network.json", "network", "proxy"),
            Artifact("00-a/s.mp4", "video", "x"),
        ],
    )
    assert library_summary(_manifest(r))["evidence"] == ["video", "network", "deviceLog", "crash"]


def test_a_manifest_without_the_facts_yields_none_of_them() -> None:
    assert (
        library_summary({"ok": False, "scenarios": [{"scenario": "a", "ok": False, "steps": []}]})
        == {}
    )
    assert library_summary({"scenarios": "garbage"}) == {}
