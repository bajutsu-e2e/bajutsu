"""A failure that would otherwise leave nothing keeps a screenshot and an element tree."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from _fakes.elements import el
from _orch import FakeClock, _scenario

from bajutsu.common.backend_cli import simctl
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import Artifact, FileSink
from bajutsu.common.orchestrator import RunResult, run_scenario
from bajutsu.common.orchestrator.loop import _functions, _step_runner
from bajutsu.common.orchestrator.loop.failure_evidence import keep_failure_evidence
from bajutsu.common.orchestrator.types import StepOutcome, TargetRuntime, drain_interruptions
from bajutsu.common.scenario import Redact

_OK = {"tap": {"id": "ok"}}
_MISSING = {"exists": {"id": "missing"}}


class _Screen(FakeDriver):
    """A driver that writes real screenshot bytes and fails taps the way a test names."""

    def __init__(self, error: BaseException | None = None, value: str | None = None) -> None:
        super().__init__([el("ok", "OK", ["button"], value=value)])
        self.error = error

    def screenshot(self, path: str) -> None:
        Path(path).write_bytes(b"pixels")

    def tap(self, sel: base.Selector, *, timeout: float | None = None) -> None:
        if self.error is not None:
            raise self.error
        super().tap(sel)


def _run(tmp_path: Path, driver: FakeDriver, **fields: Any) -> RunResult:
    return run_scenario(
        driver,
        _scenario({"name": "s", **fields}),
        clock=FakeClock(),
        sink=FileSink(tmp_path),
    )


def _files(outcome: StepOutcome | RunResult) -> list[str]:
    return [a.name for a in outcome.artifacts]


def test_a_failed_block_step_keeps_the_screen(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _Screen(),
        steps=[{"if": {"condition": {"exists": {"id": "ok"}}, "then": [{"tap": {"id": "no"}}]}}],
    )
    block = result.steps[-1]
    assert (block.action, block.ok) == ("if_", False)
    assert _files(block) == ["s/step0/after.png", "s/step0/elements.json"]
    assert all((tmp_path / name).exists() for name in _files(block))


def test_a_passing_block_step_captures_nothing(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _Screen(),
        steps=[{"if": {"condition": {"exists": {"id": "ok"}}, "then": [_OK]}}],
    )
    assert result.ok
    assert _files(result.steps[-1]) == []


def test_a_device_fault_keeps_the_screen_after_the_fault(tmp_path: Path) -> None:
    result = _run(tmp_path, _Screen(simctl.DeviceError("gone")), steps=[_OK])
    assert result.steps[0].reason == "device fault: gone"
    assert {"s/step0/before.png", "s/step0/after.png", "s/step0/elements.json"} <= set(
        _files(result.steps[0])
    )


def test_a_capture_that_fails_raises_nothing(tmp_path: Path) -> None:
    class _Blind(_Screen):
        def screenshot(self, path: str) -> None:
            raise base.BackendCrashError("dead")

        def query(self) -> list[base.Element]:
            raise base.BackendCrashError("dead")

    artifacts: list[Artifact] = []
    reads = keep_failure_evidence(FileSink(tmp_path), _Blind(), _Blind(), "s/step0", artifacts)
    assert (reads, artifacts) == (0, [])


def test_a_timed_out_screenshot_skips_the_tree(tmp_path: Path) -> None:
    class _Hung(_Screen):
        def screenshot(self, path: str) -> None:
            raise simctl.DeviceTimeout("hung")

    artifacts: list[Artifact] = []
    reads = keep_failure_evidence(FileSink(tmp_path), _Hung(), _Hung(), "s/step0", artifacts)
    assert (reads, artifacts) == (None, [])


def test_an_unexpected_exception_keeps_the_screen_without_its_message(tmp_path: Path) -> None:
    result = _run(tmp_path, _Screen(ValueError("token-abc")), steps=[_OK])
    assert result.failure == "internal error: ValueError: token-abc"
    step = result.steps[0]
    assert (step.ok, step.reason, step.declared_index) == (False, "did not complete: ValueError", 0)
    assert "s/step0/after.png" in _files(step)


def test_a_failed_expect_keeps_the_screen_masked(tmp_path: Path) -> None:
    result = run_scenario(
        _Screen(value="hunter2-secret"),
        _scenario({"name": "s", "steps": [_OK], "expect": [_MISSING]}),
        clock=FakeClock(),
        sink=FileSink(tmp_path, redact=Redact(), secrets=["hunter2-secret"]),
    )
    assert _files(result) == ["s/expect/after.png", "s/expect/elements.json"]
    tree = (tmp_path / "s/expect/elements.json").read_text()
    assert json.loads(tree) and "hunter2-secret" not in tree


def test_a_passing_expect_captures_nothing(tmp_path: Path) -> None:
    result = _run(tmp_path, _Screen(), steps=[_OK], expect=[{"exists": {"id": "ok"}}])
    assert result.ok
    assert not (tmp_path / "s/expect").exists()


def test_a_device_fault_in_expect_keeps_what_it_can(tmp_path: Path) -> None:
    class _Unreadable(_Screen):
        def query(self) -> list[base.Element]:
            raise simctl.DeviceError("gone")

    result = _run(tmp_path, _Unreadable(), steps=[], expect=[_MISSING])
    assert result.failure == "device fault: gone"
    assert _files(result) == ["s/expect/after.png"]


def test_a_failed_expect_captures_each_target_it_names(tmp_path: Path) -> None:
    app, web = _Screen(), _Screen()
    result = run_scenario(
        app,
        _scenario(
            {
                "name": "s",
                "targets": ["app", "web"],
                "primaryTarget": "app",
                "steps": [],
                "expect": [_MISSING, {"target": "web", **_MISSING}],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(tmp_path),
        target_runtimes={
            "app": TargetRuntime(driver=app, sink=FileSink(tmp_path)),
            "web": TargetRuntime(driver=web, sink=FileSink(tmp_path)),
        },
        primary_target="app",
    )
    shots = {a.name: a.target for a in result.artifacts if a.kind == "screenshot"}
    assert shots == {"s/expect/app/after.png": "app", "s/expect/web/after.png": "web"}
    assert (tmp_path / "s/expect/web/elements.json").exists()


def test_cleanup_runs_after_the_expect_capture(tmp_path: Path) -> None:
    driver = _Screen()
    shot_before_cleanup: list[bool] = []

    class _Watch(FileSink):
        def capture(
            self, driver: base.Driver, step_id: str, kinds: list[str], **kwargs: Any
        ) -> list[Artifact]:
            if step_id.startswith("s/cleanup-"):
                shot_before_cleanup.append((tmp_path / "s/expect/after.png").exists())
            return super().capture(driver, step_id, kinds, **kwargs)

    run_scenario(
        driver,
        _scenario(
            {
                "name": "s",
                "steps": [],
                "expect": [_MISSING],
                "cleanup": [{"on": "always", "steps": [_OK]}],
            }
        ),
        clock=FakeClock(),
        sink=_Watch(tmp_path),
    )
    assert shot_before_cleanup and all(shot_before_cleanup)


def test_a_drain_that_fails_after_a_step_capture_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(driver: base.Driver) -> Any:
        raise simctl.DeviceError("still gone")

    monkeypatch.setattr(_step_runner, "drain_interruptions", refuse)
    result = _run(tmp_path, _Screen(simctl.DeviceError("gone")), steps=[_OK])
    assert result.failure == "step 0 (tap): device fault: gone"


def test_a_drain_that_fails_after_an_expect_capture_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drain = drain_interruptions
    calls: list[base.Driver] = []

    def refuse_the_second(driver: base.Driver) -> Any:
        calls.append(driver)
        if len(calls) > 1:
            raise simctl.DeviceError("gone")
        return drain(driver)

    monkeypatch.setattr(_functions, "drain_interruptions", refuse_the_second)
    result = _run(tmp_path, _Screen(), steps=[], expect=[_MISSING])
    assert len(calls) == 2
    assert result.failure is not None and result.failure.startswith("expect: ")
    assert _files(result) == ["s/expect/after.png", "s/expect/elements.json"]


def test_a_cancel_inside_a_block_gives_no_body_step_a_declared_position(tmp_path: Path) -> None:
    driver = _Screen()
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "s",
                "steps": [{"if": {"condition": {"exists": {"id": "ok"}}, "then": [_OK, _OK]}}],
            }
        ),
        clock=FakeClock(),
        sink=FileSink(tmp_path),
        cancelled=lambda: any(a[0] == "tap" for a in driver.actions),
    )
    assert not result.ok
    assert [(o.action, o.declared_index) for o in result.steps] == [("tap", None)]
