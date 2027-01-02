"""Reusing the previous `after.png` as `before.png` under a proof (BE-0588).

The proof is the step's own first resolving read: the tree equals the previous step's post-step tree,
and that read reports no interruption and ran its SpringBoard check. `ResolvingFakeDriver` answers
both, so every rule is exercised with no Simulator.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import pytest
from _fakes.elements import el
from _fakes.guard import guard_rule
from _orch import FakeClock, _scenario

from bajutsu.common.config import load_config, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver, ResolvingFakeDriver
from bajutsu.common.drivers.tracing import note_step, open_trace, traced_step
from bajutsu.common.evidence import FileSink
from bajutsu.common.orchestrator import AlertGuardConfig, BeforeScreenshot, run_scenario
from bajutsu.common.orchestrator.loop import before_capture
from bajutsu.common.orchestrator.loop.before_capture import declined_reason, same_screen
from bajutsu.common.orchestrator.types import RunResult, StepOutcome
from bajutsu.common.orchestrator.waits import ResolvingReads
from bajutsu.common.report.html import html_report
from bajutsu.common.report.load import results_from_manifest
from bajutsu.common.report.manifest import manifest_dict
from bajutsu.common.scenario import Interrupt


def _screen() -> list[base.Element]:
    return [el("a", "A", ["button"]), el("b", "B", ["button"])]


class _Shooting(ResolvingFakeDriver):
    """Writes a distinct file per shot, so a copy is told apart from a fresh capture by its bytes."""

    shots = 0

    def screenshot(self, path: str) -> None:
        super().screenshot(path)
        self.shots += 1
        Path(path).write_bytes(f"shot{self.shots}".encode())


_TAPS = {"name": "x", "steps": [{"tap": {"id": "a"}}, {"tap": {"id": "b"}}]}
_WAITS = {
    "name": "x",
    "steps": [{"tap": {"id": "a"}}, {"wait": {"for": {"id": "b"}, "timeout": 5}}],
}


def _never_matches() -> list[Interrupt]:
    return [
        Interrupt.model_validate(
            {"condition": {"exists": {"id": "never"}}, "steps": [{"tap": {"id": "a"}}]}
        )
    ]


def _run(
    tmp_path: Path,
    driver: FakeDriver,
    scenario: Mapping[str, object] = _TAPS,
    *,
    guarded: bool = True,
    interrupts: list[Interrupt] | None = None,
    reuse: bool = True,
    bindings: dict[str, str] | None = None,
) -> RunResult:
    return run_scenario(
        driver,
        _scenario(dict(scenario)),
        clock=FakeClock(),
        sink=FileSink(tmp_path),
        alert_guard=AlertGuardConfig(rules=[guard_rule()]) if guarded else None,
        interrupts=interrupts,
        reuse_before_screenshot=reuse,
        bindings=bindings,
    )


def _second(result: RunResult) -> BeforeScreenshot | None:
    return result.steps[1].before_screenshot


@pytest.mark.parametrize(
    ("scenario", "interrupts"),
    [(_TAPS, _never_matches()), (_WAITS, None), (_WAITS, _never_matches())],
    ids=["interrupts-pre-action-read", "wait-first-read", "wait-first-read-with-interrupts"],
)
def test_a_proven_unchanged_screen_reuses_the_after_png(
    tmp_path: Path, scenario: Mapping[str, object], interrupts: list[Interrupt] | None
) -> None:
    driver = _Shooting(screen=_screen())
    result = _run(tmp_path, driver, scenario, interrupts=interrupts)
    assert result.ok, result.failure
    assert _second(result) == BeforeScreenshot("reused")
    assert (tmp_path / "x/step1/before.png").read_bytes() == (
        tmp_path / "x/step0/after.png"
    ).read_bytes()
    # step0's before and both after.png; no fourth shot.
    assert driver.shots == 3


def test_the_first_step_has_nothing_to_decline(tmp_path: Path) -> None:
    result = _run(tmp_path, _Shooting(screen=_screen()), interrupts=_never_matches())
    assert result.steps[0].before_screenshot == BeforeScreenshot("fresh")


def test_a_handle_based_tap_with_no_interrupts_offers_no_proof(tmp_path: Path) -> None:
    result = _run(tmp_path, _Shooting(screen=_screen()))
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_NO_READ)


def test_a_backend_without_resolving_reads_keeps_fresh_shots(tmp_path: Path) -> None:
    result = _run(tmp_path, FakeDriver(_screen()), _WAITS)
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_NO_REPORT)


class _NoSystemAlerts(FakeDriver):
    """A backend such as Playwright, which the configured guard has nothing to answer on."""

    CAPABILITIES = FakeDriver.CAPABILITIES - {base.Capability.HANDLE_SYSTEM_ALERT}
    shots = 0

    def screenshot(self, path: str) -> None:
        super().screenshot(path)
        self.shots += 1
        Path(path).write_bytes(f"shot{self.shots}".encode())


def test_a_guard_on_a_backend_without_system_alerts_takes_one_shot_per_step(
    tmp_path: Path,
) -> None:
    driver = _NoSystemAlerts(_screen())
    result = _run(tmp_path, driver)
    assert result.ok, result.failure
    assert _second(result) == BeforeScreenshot("reused")
    # step0's before and both after.png.
    assert driver.shots == 3


def test_such_a_backend_with_screen_interrupts_keeps_fresh_shots(tmp_path: Path) -> None:
    result = _run(tmp_path, _NoSystemAlerts(_screen()), interrupts=_never_matches())
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_NO_REPORT)


def test_never_keeps_every_before_png_fresh(tmp_path: Path) -> None:
    result = _run(tmp_path, _Shooting(screen=_screen()), _WAITS, reuse=False)
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_DISABLED)


def test_no_guard_and_no_screen_interrupts_copies_as_before(tmp_path: Path) -> None:
    result = _run(tmp_path, _Shooting(screen=_screen()), guarded=False)
    assert _second(result) == BeforeScreenshot("reused")


def test_no_guard_with_screen_interrupts_shoots_fresh(tmp_path: Path) -> None:
    result = _run(tmp_path, _Shooting(screen=_screen()), guarded=False, interrupts=_never_matches())
    assert _second(result) == BeforeScreenshot(
        "fresh", before_capture.DECLINED_UNGUARDED_INTERRUPTS
    )


def test_a_screen_that_changed_between_steps_shoots_fresh(tmp_path: Path) -> None:
    driver = _Shooting(screen=_screen())
    original = driver.query_resolving
    calls = 0

    def query_resolving(mode: base.ResolveMode, *, force_check: bool = False) -> base.ResolvingRead:
        nonlocal calls
        calls += 1
        # Call 1 is the entry read and call 2 step 0's; the label ticks before step 1's.
        if calls == 3:
            driver.screen = [el("a", "A", ["button"]), el("b", "B2", ["button"])]
        return original(mode, force_check=force_check)

    driver.query_resolving = query_resolving  # type: ignore[method-assign]
    result = _run(tmp_path, driver, interrupts=_never_matches())
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_TREE_CHANGED)


def test_an_alert_answered_in_the_gap_shoots_fresh(tmp_path: Path) -> None:
    driver = _Shooting(screen=_screen())
    original = driver.query_resolving
    calls = 0

    def query_resolving(mode: base.ResolveMode, *, force_check: bool = False) -> base.ResolvingRead:
        nonlocal calls
        calls += 1
        read = original(mode, force_check=force_check)
        # The second step's pre-action read finds the alert raised since step 0.
        if calls == 3:
            return base.ResolvingRead(
                elements=read.elements,
                drained=base.DrainedInterruptions(tapped=["Allow"], declined=[], banners=[]),
            )
        return read

    driver.query_resolving = query_resolving  # type: ignore[method-assign]
    result = _run(tmp_path, driver, interrupts=_never_matches())
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_INTERRUPTED)


def test_the_switch_never_changes_which_reads_resolve_alerts(tmp_path: Path) -> None:
    calls: dict[bool, list[object]] = {}
    for reuse in (True, False):
        driver = _Shooting(screen=_screen())
        _run(tmp_path / str(reuse), driver, interrupts=_never_matches(), reuse=reuse)
        calls[reuse] = [arg for kind, arg in driver.actions if kind == "query_resolving"]
    # The entry read, then one pre-action read for each tap.
    assert calls[True] == calls[False]
    assert len(calls[True]) == 3


def test_before_png_is_taken_before_the_step_acts(tmp_path: Path) -> None:
    # Declined reuse, so each `before.png` is a shot the action log can order.
    driver = _Shooting(screen=_screen())
    _run(tmp_path, driver, interrupts=_never_matches(), reuse=False)
    order = [
        "tap" if kind == "tap" else Path(str(arg)).name
        for kind, arg in driver.actions
        if kind in ("screenshot", "tap")
    ]
    assert order == ["before.png", "tap", "after.png", "before.png", "tap", "after.png"]


def test_a_failing_pre_action_read_still_leaves_a_fresh_before_png(tmp_path: Path) -> None:
    driver = _Shooting(screen=_screen())
    original = driver.query_resolving
    calls = 0

    def query_resolving(mode: base.ResolveMode, *, force_check: bool = False) -> base.ResolvingRead:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise base.AppNotInFront("another app is in front")
        return original(mode, force_check=force_check)

    driver.query_resolving = query_resolving  # type: ignore[method-assign]
    result = _run(tmp_path, driver, interrupts=_never_matches())
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_NO_READ)
    assert (tmp_path / "x/step1/before.png").is_file()


def test_a_failed_copy_records_why_the_shot_is_fresh(tmp_path: Path) -> None:
    driver = _Shooting(screen=_screen())
    original = driver.query_resolving

    def query_resolving(mode: base.ResolveMode, *, force_check: bool = False) -> base.ResolvingRead:
        if not force_check:
            (tmp_path / "x/step0/after.png").unlink(missing_ok=True)
        return original(mode, force_check=force_check)

    driver.query_resolving = query_resolving  # type: ignore[method-assign]
    result = _run(tmp_path, driver, interrupts=_never_matches())
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_COPY_FAILED)
    # The replacement shot comes from inside the proving read, so it must still precede the tap.
    assert [
        "tap" if kind == "tap" else Path(str(arg)).name
        for kind, arg in driver.actions
        if kind in ("screenshot", "tap")
    ] == ["before.png", "tap", "after.png", "before.png", "tap", "after.png"]


def test_a_step_after_an_app_block_has_no_previous_tree(tmp_path: Path) -> None:
    # Leaving the block drops the carried tree, but the previous `after.png` is still there.
    scenario = {
        "name": "x",
        "steps": [
            {"app": {"bundleId": "com.example.other", "steps": [{"tap": {"id": "a"}}]}},
            {"wait": {"for": {"id": "b"}, "timeout": 5}},
        ],
    }
    driver = _Shooting(screen=_screen())
    driver.apps = {"com.example.other": _screen()}
    result = _run(tmp_path, driver, scenario)
    assert result.ok, result.failure
    wait = next(s for s in result.steps if s.action == "wait")
    assert wait.before_screenshot == BeforeScreenshot(
        "fresh", before_capture.DECLINED_NO_PREVIOUS_TREE
    )


@pytest.mark.parametrize(
    "step",
    [
        {"wait": {"until": {"gone": {"id": "zzz"}}, "timeout": 5}},
        {"scroll": {"to": {"id": "b"}, "direction": "down"}},
    ],
    ids=["gone", "scroll"],
)
def test_other_first_reads_prove_the_screen(tmp_path: Path, step: dict[str, object]) -> None:
    result = _run(
        tmp_path, _Shooting(screen=_screen()), {"name": "x", "steps": [{"tap": {"id": "a"}}, step]}
    )
    assert result.ok, result.failure
    assert _second(result) == BeforeScreenshot("reused")


def test_a_recovery_step_always_shoots_fresh(tmp_path: Path) -> None:
    driver = _Shooting(screen=_screen())

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        # The interstitial arrives after step 0 and clears on its own recovery tap.
        if kind == "tap" and arg == {"id": "a"}:
            d.screen = [*_screen(), el("block", "X", ["button"])]
        elif kind == "tap" and arg == {"id": "block"}:
            d.screen = _screen()

    driver._react = react
    result = _run(
        tmp_path,
        driver,
        interrupts=[
            Interrupt.model_validate(
                {"condition": {"exists": {"id": "block"}}, "steps": [{"tap": {"id": "block"}}]}
            )
        ],
    )
    assert result.ok, result.failure
    assert BeforeScreenshot("fresh", before_capture.DECLINED_EXCLUDED_STEP) in [
        s.before_screenshot for s in result.steps
    ]


def test_a_handle_system_alert_step_always_shoots_fresh(tmp_path: Path) -> None:
    driver = _Shooting(screen=_screen())
    driver.system_alert_buttons = [el(None, "Allow", ["button"])]
    scenario = {
        "name": "x",
        "steps": [
            {"tap": {"id": "a"}},
            {"handleSystemAlert": {"sel": {"label": "Allow"}, "timeout": 5}},
        ],
    }
    result = _run(tmp_path, driver, scenario, guarded=False)
    assert _second(result) == BeforeScreenshot("fresh", before_capture.DECLINED_EXCLUDED_STEP)


def test_a_blocked_prompt_note_survives_the_pre_action_read() -> None:
    reads = ResolvingReads(ResolvingFakeDriver(screen=_screen()))
    reads.pre_act = base.ResolvingRead(
        elements=_screen(),
        drained=base.DrainedInterruptions(
            tapped=[],
            declined=[],
            banners=[],
            gave_up=[base.GaveUpAlert(identify=["Allow"], surface="native", tap="Allow")],
        ),
    )
    reads.start_body()
    quiet = base.ResolvingRead(elements=_screen(), drained=base.DrainedInterruptions.empty())
    assert "Allow" in reads.note(quiet)


def test_same_screen_compares_the_fields_selectors_read() -> None:
    a = el("a", "A", ["button"])
    assert same_screen([a], [dict(a, nativeZ=3.0)])  # type: ignore[list-item]
    assert not same_screen([a], [el("a", "A", ["button"], value="1")])
    assert not same_screen([a], [a, a])
    assert not same_screen([], [])


@pytest.mark.parametrize(
    ("read", "reason"),
    [
        ({"springboard_checked": True}, ""),
        ({"springboard_checked": False}, before_capture.DECLINED_NOT_CHECKED),
        ({"springboard_checked": True, "withheld": True}, before_capture.DECLINED_INTERRUPTED),
    ],
)
def test_the_read_must_probe_and_report_nothing(read: dict[str, bool], reason: str) -> None:
    tree = _screen()
    proof = base.ResolvingRead(elements=tree, drained=base.DrainedInterruptions.empty(), **read)
    assert declined_reason(tree, proof) == reason


def test_the_config_switch_resolves() -> None:
    base_cfg = "targets:\n  app:\n    platform: web\n    subject: {url: 'http://x'}\n"
    assert resolve(load_config(base_cfg), "app").reuse_before_screenshot
    off = base_cfg + "    evidence: {reuseBeforeScreenshot: never}\n"
    assert not resolve(load_config(off), "app").reuse_before_screenshot


def test_the_source_survives_the_manifest_and_shows_in_the_report(tmp_path: Path) -> None:
    result = _run(tmp_path, _Shooting(screen=_screen()), _WAITS)
    loaded = results_from_manifest(json.loads(json.dumps(manifest_dict("r1", [result]))))[0]
    assert loaded.steps[1].before_screenshot == BeforeScreenshot("reused")
    assert "before: reused" in html_report("r1", [result], tmp_path)


@pytest.mark.parametrize("stored", ["not-a-record", {"source": "stale", "declined": ""}])
def test_a_malformed_record_loads_as_none(stored: object) -> None:
    data = manifest_dict("r1", [RunResult(scenario="x", ok=True, steps=[StepOutcome(0, "tap")])])
    data["scenarios"][0]["steps"][0]["before_screenshot"] = stored  # type: ignore[index]
    assert results_from_manifest(data)[0].steps[0].before_screenshot is None


def test_the_driver_trace_carries_the_source() -> None:
    with open_trace() as trace, traced_step("01:tap"):
        note_step(before_screenshot="reused")
    assert trace.steps[0]["before_screenshot"] == "reused"


@pytest.mark.parametrize(
    ("sel", "bindings"),
    [({"id": "${vars.typo}"}, None), ({"labelMatches": "${vars.x}"}, {"vars.x": "("})],
    ids=["unbound-token", "invalid-substituted-value"],
)
def test_a_step_refused_before_acting_never_reuses_the_previous_shot(
    tmp_path: Path, sel: dict[str, str], bindings: dict[str, str] | None
) -> None:
    # Its `elements.before` is read now, so a copied `before.png` would pair an older screen with it.
    scenario = {
        "name": "x",
        "steps": [{"tap": {"id": "a"}}, {"tap": sel}],
    }

    result = _run(tmp_path, _Shooting(_screen()), scenario, guarded=False, bindings=bindings)

    assert not result.ok
    assert _second(result) == BeforeScreenshot(
        source="fresh", declined=before_capture.DECLINED_UNRUNNABLE
    )
