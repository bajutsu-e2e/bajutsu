"""Tests for `interrupts` — deterministic handlers for unpredictable interstitial screens (BE-0314).

The runner checks each `interrupts` entry's `condition` opportunistically against trees it has
already fetched (a `wait`'s poll tick, an act step's pre-action read) and runs the entry's `steps`
to clear the screen wherever it surfaces. The check is the assertion DSL — a machine predicate,
never a model call (prime directive 1) — so the whole feature is covered here with a FakeDriver.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _fakes.elements import el
from _fakes.guard import AlertingDriver, guard_rule
from _orch import FakeClock, _scenario, _tap_ids
from pydantic import ValidationError

from bajutsu.common.config import load_config, load_config_file, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import Artifact, intervals
from bajutsu.common.orchestrator import AlertGuardConfig, run_scenario
from bajutsu.common.orchestrator.waits import WaitTrace
from bajutsu.common.scenario import Interrupt, Scenario, dump_scenarios, load_scenarios


def _interrupt(condition: dict[str, object], steps: list[dict[str, object]]) -> Interrupt:
    return Interrupt.model_validate({"condition": condition, "steps": steps})


class _RecordingSink:
    """A minimal sink that records the instant-capture kinds fired per step (BE-0314 screenChanged)."""

    def add_secret_values(self, values: object) -> None:  # EvidenceSink shape
        return None  # these doubles write no artifact, so there is nothing to mask

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    def capture(
        self,
        driver: base.Driver,
        step_id: str,
        kinds: list[str],
        *,
        elements: list[base.Element] | None = None,
        elements_source: str | None = None,
        reuse_before_screenshot: Artifact | None = None,
    ) -> list[Artifact]:
        if kinds:
            self.calls.append((step_id, kinds))
        # Named the way a `FileSink` names them — `evidence.capture` returns the bare filename
        # (`after.png`) and `FileSink.capture` re-roots it under the step id — so a caller reading
        # the returned artifacts sees what a real run's manifest would carry.
        return [
            Artifact(f"{step_id}/{token.partition('.')[2] or 'after'}.png", "screenshot", "driver")
            for token in kinds
            if token.partition(".")[0] == "screenshot"
        ]

    def write_step_document(self, *args: object, **kwargs: object) -> Artifact | None:
        return None

    def wait_diagnostic(
        self, step_id: str, *, trace: WaitTrace, elements: list[base.Element]
    ) -> Artifact | None:
        return None  # these tests assert on instant captures, never on a wait diagnostic

    def start_scenario_intervals(self, sid: str, kinds: list[str]) -> list[intervals.Interval]:
        return []

    def finish_scenario_intervals(
        self, sid: str, started: list[intervals.Interval]
    ) -> list[Artifact]:
        return []


# --- schema (Units 1) ---------------------------------------------------------------------------


def test_scenario_interrupts_parse() -> None:
    s = load_scenarios(
        """
        - name: t
          interrupts:
            - condition: { exists: { id: att.dialog } }
              steps:
                - tap: { id: att.allow }
          steps:
            - tap: { id: login.button }
        """
    )[0]
    assert len(s.interrupts) == 1
    assert s.screens[0].condition.exists is not None
    assert s.screens[0].steps[0].tap is not None


def test_empty_interrupts_prunes_from_dump() -> None:
    s = load_scenarios("- name: t\n  steps:\n    - tap: { id: x }\n")
    assert s[0].interrupts == []
    assert "interrupts" not in dump_scenarios(s)


def test_config_interrupts_resolve() -> None:
    cfg = load_config(
        "targets:\n"
        "  myapp:\n"
        "    platform: web\n"
        "    subject: {url: 'http://x'}\n"
        "    hooks:\n"
        "      interrupts:\n"
        "      - condition:\n"
        "          exists: {id: onboarding.skip}\n"
        "        steps:\n"
        "        - tap: {id: onboarding.skip}\n"
    )
    eff = resolve(cfg, "myapp")
    assert len(eff.run_defaults.interrupts) == 1
    assert eff.run_defaults.interrupts[0].condition.exists is not None


def test_config_interrupts_resolve_a_component(tmp_path: Path) -> None:
    # BE-0452: a component an interrupt's recovery calls resolves when the config loads, against the
    # config file's directory, so no `use:` reaches the run loop as an action-less step.
    (tmp_path / "skip-onboarding.yaml").write_text(
        "steps:\n  - tap: { id: onboarding.skip }\n", encoding="utf-8"
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n"
        "  myapp:\n"
        "    platform: web\n"
        "    subject: {url: 'http://x'}\n"
        "    hooks:\n"
        "      interrupts:\n"
        "      - condition:\n"
        "          exists: {id: onboarding.title}\n"
        "        steps:\n"
        "        - use: {component: skip-onboarding.yaml}\n",
        encoding="utf-8",
    )
    (entry,) = resolve(load_config_file(cfg), "myapp").run_defaults.interrupts
    assert [st.tap.id for st in entry.steps if st.tap is not None] == ["onboarding.skip"]


def test_config_interrupts_reject_group() -> None:
    # Same reason as `use:` above — `group` is expanded over scenarios only, too.
    with pytest.raises(ValidationError, match="hooks cannot use a group"):
        load_config(
            "targets:\n"
            "  myapp:\n"
            "    platform: web\n"
            "    subject: {url: 'http://x'}\n"
            "    hooks:\n"
            "      interrupts:\n"
            "      - condition:\n"
            "          exists: {id: onboarding.title}\n"
            "        steps:\n"
            "        - group:\n"
            "            name: skip\n"
            "            steps:\n"
            "            - tap: {id: skip.btn}\n"
        )


def test_config_interrupts_reject_an_entry_target() -> None:
    # BE-0438: an entry under `targets.<name>.interrupts` already belongs to that block's target,
    # so naming a target there could only repeat or contradict it.
    with pytest.raises(ValidationError, match="interrupts entries cannot set `target`"):
        load_config(
            "targets:\n"
            "  myapp:\n"
            "    platform: web\n"
            "    subject: {url: 'http://x'}\n"
            "    hooks:\n"
            "      interrupts:\n"
            "      - target: other\n"
            "        condition:\n"
            "          exists: {id: onboarding.skip}\n"
            "        steps:\n"
            "        - tap: {id: onboarding.skip}\n"
        )


@pytest.mark.parametrize(
    "step",
    [
        "{ target: other, tap: { id: onboarding.skip } }",
        # Nested too: the scenario-side validator never sees a target config, so nothing else
        # would stop `_StepRunner._route` from dispatching this to another target's runner.
        "{ if: { condition: { exists: { id: a } }, then: [{ target: other, tap: { id: a } }] } }",
        "{ if: { condition: { exists: { id: a } }, then: [], else: [{ target: other, tap: { id: a } }] } }",
        "{ forEach: { sel: { id: a }, as: x, steps: [{ target: other, tap: { id: a } }] } }",
        "{ web: { within: { id: wv }, steps: [{ target: other, tap: { id: a } }] } }",
        "{ app: { bundleId: com.x, steps: [{ target: other, tap: { id: a } }] } }",
    ],
)
def test_config_interrupts_reject_a_recovery_step_target(step: str) -> None:
    with pytest.raises(ValidationError, match="recovery steps run on the target"):
        load_config(
            "targets:\n"
            "  myapp:\n"
            "    platform: web\n"
            f"    subject: {{url: 'http://x'}}\n"
            "    hooks:\n"
            "      interrupts:\n"
            "      - condition:\n"
            f"          exists: {{id: onboarding.skip}}\n"
            f"        steps: [{step}]\n"
        )


# --- opportunistic check + resume (Units 2/3) ---------------------------------------------------


def test_interrupt_clears_overlay_before_a_tap() -> None:
    """A bare act step: the interstitial is cleared on the pre-action read, then the act proceeds."""

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and getattr(arg, "get", lambda _k: None)("id") == "ov.close":
            d.screen = [el("login.button", "Login", ["button"])]

    driver = FakeDriver(
        [el("ov.close", "X", ["button"]), el("login.button", "Login", ["button"])], react=react
    )
    result = run_scenario(
        driver,
        _scenario({"name": "a", "steps": [{"tap": {"id": "login.button"}}]}),
        clock=FakeClock(),
        interrupts=[_interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "ov.close"}}])],
    )
    assert result.ok, result.failure
    taps = _tap_ids(driver)
    assert taps == ["ov.close", "login.button"]  # overlay cleared, then the real act


def test_interrupt_fires_mid_wait_and_resumes_to_target() -> None:
    """A `for` wait: the screen surfaces mid-poll; recovery clears it and the wait finds its target."""

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and getattr(arg, "get", lambda _k: None)("id") == "ov.close":
            d.screen = [el("home.title", "Home")]

    driver = FakeDriver([el("ov.close", "X", ["button"])], react=react)
    result = run_scenario(
        driver,
        _scenario({"name": "b", "steps": [{"wait": {"for": {"id": "home.title"}, "timeout": 10}}]}),
        clock=FakeClock(),
        interrupts=[_interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "ov.close"}}])],
    )
    assert result.ok, result.failure
    assert ("tap", {"id": "ov.close"}) in driver.actions


def test_interrupt_fires_during_a_screen_changed_wait() -> None:
    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and getattr(arg, "get", lambda _k: None)("id") == "ov.close":
            d.screen = [el("home.title", "Home")]

    driver = FakeDriver([el("ov.close", "X", ["button"])], react=react)
    result = run_scenario(
        driver,
        _scenario({"name": "sc", "steps": [{"wait": {"until": "screenChanged", "timeout": 10}}]}),
        clock=FakeClock(),
        interrupts=[_interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "ov.close"}}])],
    )
    assert result.ok, result.failure
    assert ("tap", {"id": "ov.close"}) in driver.actions


def test_interrupt_fires_during_a_settled_wait() -> None:
    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and getattr(arg, "get", lambda _k: None)("id") == "ov.close":
            d.screen = [el("home.title", "Home")]

    driver = FakeDriver([el("ov.close", "X", ["button"])], react=react)
    result = run_scenario(
        driver,
        _scenario({"name": "st", "steps": [{"wait": {"until": "settled", "timeout": 10}}]}),
        clock=FakeClock(),
        interrupts=[_interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "ov.close"}}])],
    )
    assert result.ok, result.failure  # settle is best-effort; the point is the recovery ran
    assert ("tap", {"id": "ov.close"}) in driver.actions


# --- re-entrancy cap (Unit 4) -------------------------------------------------------------------


def test_reentrancy_cap_falls_back_to_the_steps_ordinary_outcome() -> None:
    """A recovery that never clears its condition fires a bounded number of times, then gives up."""

    driver = FakeDriver([el("ov.close", "X", ["button"])])  # the tap changes nothing
    result = run_scenario(
        driver,
        _scenario({"name": "c", "steps": [{"wait": {"for": {"id": "home.title"}, "timeout": 5}}]}),
        clock=FakeClock(),
        interrupts=[_interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "ov.close"}}])],
    )
    assert not result.ok  # the wait falls back to its own timeout instead of hanging
    assert "wait timeout" in (result.failure or "")
    tap_count = sum(1 for k, _ in driver.actions if k == "tap")
    assert tap_count == 3  # _INTERRUPT_MAX_FIRES; a mis-set entry cannot loop forever


def test_two_entries_handing_off_to_each_other_fail_the_step_instead_of_looping() -> None:
    """Alternating recoveries reset each other's consecutive count; the total budget still stops them."""

    page_a = [el("pageA", "A", []), el("next", "Next", ["button"]), el("go", "Go", ["button"])]
    page_b = [el("pageB", "B", []), el("back", "Back", ["button"]), el("go", "Go", ["button"])]

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap":
            ident = getattr(arg, "get", lambda _k: None)("id")
            if ident == "next":
                d.screen = list(page_b)
            elif ident == "back":
                d.screen = list(page_a)

    driver = FakeDriver(list(page_a), react=react)
    result = run_scenario(
        driver,
        _scenario({"name": "h", "steps": [{"tap": {"id": "go"}}]}),
        clock=FakeClock(),
        interrupts=[
            _interrupt({"exists": {"id": "pageA"}}, [{"tap": {"id": "next"}}]),
            _interrupt({"exists": {"id": "pageB"}}, [{"tap": {"id": "back"}}]),
        ],
    )
    assert not result.ok
    assert "handing off" in (result.failure or "")
    assert "go" not in _tap_ids(driver)  # the step never acted
    assert len(_tap_ids(driver)) == 7  # one past _INTERRUPT_MAX_FIRES * len(interrupts)


def test_two_entries_handing_off_inside_a_wait_fail_the_step() -> None:
    """Alternating recoveries reset each other's consecutive count; the total budget still stops them."""

    page_a = [el("pageA", "A", []), el("next", "Next", ["button"]), el("go", "Go", ["button"])]
    page_b = [el("pageB", "B", []), el("back", "Back", ["button"]), el("go", "Go", ["button"])]

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap":
            ident = getattr(arg, "get", lambda _k: None)("id")
            if ident == "next":
                d.screen = list(page_b)
            elif ident == "back":
                d.screen = list(page_a)

    driver = FakeDriver(list(page_a), react=react)
    result = run_scenario(
        driver,
        _scenario({"name": "hw", "steps": [{"wait": {"for": {"id": "never"}, "timeout": 30}}]}),
        clock=FakeClock(),
        interrupts=[
            _interrupt({"exists": {"id": "pageA"}}, [{"tap": {"id": "next"}}]),
            _interrupt({"exists": {"id": "pageB"}}, [{"tap": {"id": "back"}}]),
        ],
    )
    assert not result.ok
    assert "handing off" in (result.failure or "")
    assert len(_tap_ids(driver)) == 7  # one past _INTERRUPT_MAX_FIRES * len(interrupts)


def test_a_recurring_banner_during_a_long_wait_is_not_mistaken_for_a_handoff() -> None:
    """Quiet polls between appearances reset the total, so a legitimate banner never trips the budget."""

    class _Flaky(FakeDriver):
        polls = 0

        def query(self) -> list[base.Element]:
            self.polls += 1
            shown = [el("ov", "X", ["button"])] if self.polls % 2 == 1 else []
            done = [el("done", "Done", [])] if self.polls >= 20 else []
            self.screen = shown + done
            return super().query()

    driver = _Flaky()
    result = run_scenario(
        driver,
        _scenario({"name": "r", "steps": [{"wait": {"for": {"id": "done"}, "timeout": 60}}]}),
        clock=FakeClock(),
        interrupts=[_interrupt({"exists": {"id": "ov"}}, [{"tap": {"id": "ov"}}])],
    )
    assert result.ok, result.failure
    assert len(_tap_ids(driver)) > 3  # more recoveries than the single-entry budget, all legitimate


def test_budget_exhaustion_keeps_a_more_specific_failure() -> None:
    """A recovery's own failure recorded on the same pass is not replaced by the handoff message."""
    from bajutsu.common.orchestrator.loop._interrupt_guard import _InterruptGuard

    guard = _InterruptGuard(
        interrupts=[_interrupt({"exists": {"id": "a"}}, [{"tap": {"id": "a"}}])],
        driver=FakeDriver(),
        network=list,
        bindings={},
        run_recovery=lambda _steps, _driver: None,
    )
    guard._total_fires = 99
    guard.failure = "tap: no element matched id=back"
    assert guard._budget_spent()
    assert guard.failure == "tap: no element matched id=back"


def test_single_entry_that_clears_pre_act_then_stops_clearing_goes_inert_not_a_handoff() -> None:
    """A quiet pre-act pass restarts the run, so the entry hits its own cap instead of the budget."""
    from bajutsu.common.orchestrator.loop._interrupt_guard import _InterruptGuard

    banner = [el("banner.close", "X", ["button"])]
    driver = FakeDriver()
    recoveries: list[int] = []

    def recover(_steps: object, _driver: object) -> None:
        recoveries.append(1)
        if len(recoveries) == 1:
            driver.screen = []  # the first recovery clears the banner, later ones do not

    guard = _InterruptGuard(
        interrupts=[_interrupt({"exists": {"id": "banner.close"}}, [{"tap": {"id": "x"}}])],
        driver=driver,
        network=list,
        bindings={},
        run_recovery=recover,
    )
    driver.screen = list(banner)
    guard.clear_before_act(
        driver.query()
    )  # pre-act: one recovery clears it, the next pass is quiet
    driver.screen = list(banner)  # the act brings it back and the recovery stops working
    aborted = [guard.observe(driver.query()) for _ in range(6)]
    assert not any(aborted)
    assert guard.failure is None
    assert len(recoveries) == 4  # 1 pre-act + the entry's own cap of 3 after


# --- vars sharing + recovery failure (Unit 7) ---------------------------------------------------


def test_recovery_steps_share_the_scenario_vars() -> None:
    """An entry's `condition` and `steps` interpolate against the same `vars.*` as the scenario."""

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and getattr(arg, "get", lambda _k: None)("id") == "att.allow":
            d.screen = [el("login.button", "Login", ["button"])]

    driver = FakeDriver(
        [
            el("att.dialog", "Allow tracking?"),
            el("att.allow", "Allow", ["button"]),
            el("login.button", "Login", ["button"]),
        ],
        react=react,
    )
    result = run_scenario(
        driver,
        _scenario({"name": "v", "steps": [{"tap": {"id": "login.button"}}]}),
        clock=FakeClock(),
        bindings={"vars.dialog": "att.dialog", "vars.close": "att.allow"},
        interrupts=[
            _interrupt({"exists": {"id": "${vars.dialog}"}}, [{"tap": {"id": "${vars.close}"}}])
        ],
    )
    assert result.ok, result.failure
    assert ("tap", {"id": "att.allow"}) in driver.actions  # var-resolved recovery target


def test_recovery_step_failure_fails_the_step_loudly() -> None:
    """A failing recovery step surfaces as the step's failure rather than being swallowed."""

    driver = FakeDriver([el("ov.close", "X", ["button"])])
    result = run_scenario(
        driver,
        _scenario({"name": "f", "steps": [{"tap": {"id": "ov.close"}}]}),
        clock=FakeClock(),
        interrupts=[
            _interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "does.not.exist"}}])
        ],
    )
    assert not result.ok


def test_recovery_failure_before_the_act_skips_the_steps_own_action() -> None:
    """A pre-act recovery failure is a decided outcome: the step's own action must not still run
    against the screen a failed recovery left broken."""

    driver = FakeDriver([el("ov.close", "X", ["button"]), el("go", "Go", ["button"])])
    result = run_scenario(
        driver,
        _scenario({"name": "g", "steps": [{"tap": {"id": "go"}}]}),
        clock=FakeClock(),
        interrupts=[
            _interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "does.not.exist"}}])
        ],
    )
    assert not result.ok
    assert "does.not.exist" in (result.failure or "")
    assert ("tap", {"id": "go"}) not in driver.actions


def test_recovery_failure_mid_wait_ends_the_wait_immediately() -> None:
    """A recovery failure decided on the first poll must not poll on toward a long wait timeout.

    Before the interrupt guard's failure could short-circuit a wait's own poll loop, a recovery
    failure discovered on the first poll still let `for`/`settled`/`screenChanged` keep polling
    all the way to their own `timeout` — the verdict was still correct (the guard's failure
    overrides once the step returns), but "fail loudly" became "fail loudly, slowly": a long
    `timeout:` turned a decided failure into a real-time stall. `on_interrupt_poll` now returns a
    bool the wait checks alongside its deadline, so the wait ends on the very poll the recovery
    failed, before any `_adaptive_sleep` — `sleep_calls` stays empty, not filled with ~2000
    entries toward a 100s timeout.
    """
    sleep_calls: list[float] = []

    driver = FakeDriver([el("ov.close", "X", ["button"])])  # target never appears
    result = run_scenario(
        driver,
        _scenario(
            {"name": "d", "steps": [{"wait": {"for": {"id": "home.title"}, "timeout": 100}}]}
        ),
        clock=FakeClock(sleep_calls.append),
        interrupts=[
            _interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "does.not.exist"}}])
        ],
    )
    assert not result.ok
    assert "does.not.exist" in (result.failure or "")
    assert sleep_calls == []


def test_recovery_failure_mid_wait_skips_the_end_of_step_alert_guard() -> None:
    """A decided mid-wait recovery failure must not also fire the *outer* step's alert-guard retry.

    The recovery's own failing tap is an ordinary step, so it goes through the standard
    `on_blocked` retry once, like any failing step — that one call is expected and unrelated to
    this fix. What must NOT also happen is the *outer* wait step's own post-`_run_step_body`
    check firing a second, redundant `on_blocked` call: `_run_step_body` returns not-ok once the
    wait aborts on the guard's failure signal, and without a check ahead of that retry, the bare
    not-ok status would trigger a second AI-vision dismiss attempt (and a possible full step
    retry) against a screen the failed recovery already left broken — symmetric with the pre-act
    short-circuit that skips the step's own action for the same reason. So the total stays at 1,
    not 2.
    """
    driver = AlertingDriver([el("ov.close", "X", ["button"])])  # target never appears
    result = run_scenario(
        driver,
        _scenario({"name": "d", "steps": [{"wait": {"for": {"id": "home.title"}, "timeout": 5}}]}),
        clock=FakeClock(),
        alert_guard=AlertGuardConfig(rules=[guard_rule()]),
        interrupts=[
            _interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "does.not.exist"}}])
        ],
    )
    assert not result.ok
    assert "does.not.exist" in (result.failure or "")
    # 1 dismissal: the recovery step's own retry. Not 2: the outer wait step's decided failure must
    # not also trigger the end-of-step alert-guard retry.
    assert driver.dismissals == 1


# --- screenChanged capture is not misattributed to the step (Unit 3) ----------------------------


def test_cleared_interstitial_is_not_misattributed_as_the_steps_screen_change() -> None:
    """A `screenChanged` policy must not fire on the recovery's own screen change, only the step's.

    The rule requests `actionLog` rather than a `screenshot` modifier: `.before` is always filtered
    out of the post-step call as redundant with the pre-step baseline (BE-0341), so it could no
    longer distinguish "the rule fired" from "every step's own baseline" — see the identical fix in
    `tests/orchestrator/test_capture_firing.py` and `tests/orchestrator/test_read_count.py`.
    """

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        # The recovery clears the overlay (a real screen change); the `go` tap changes nothing.
        if kind == "tap" and getattr(arg, "get", lambda _k: None)("id") == "ov.close":
            d.screen = [el("go", "Go", ["button"])]

    driver = FakeDriver([el("ov.close", "X", ["button"]), el("go", "Go", ["button"])], react=react)
    sink = _RecordingSink()
    run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [{"tap": {"id": "go"}}],
                "capturePolicy": [{"on": {"event": "screenChanged"}, "capture": ["actionLog"]}],
            }
        ),
        clock=FakeClock(),
        sink=sink,
        interrupts=[_interrupt({"exists": {"id": "ov.close"}}, [{"tap": {"id": "ov.close"}}])],
    )
    # step0 is the `go` tap; its `before` is re-baselined to the post-recovery tree, so its own
    # (no-op) action fires no screenChanged capture — the middle `actionLog` call the rule would
    # add is absent. It carries only the always-on captures every leaf step gets: the pre-step
    # baseline, the post-action shutter, and the tree read that pairs with it (BE-0341).
    step0 = [kinds for sid, kinds in sink.calls if sid == "x/step0"]
    assert step0 == [
        ["screenshot.before"],
        ["screenshot.after"],
        ["elements"],
    ]


def test_a_tagged_runs_tag_only_layer_does_not_fire_screen_changed() -> None:
    """A run-wide tagged read must not make a markup-only move count as a screen change (BE-0577)."""

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap":
            # A new dict, so the snapshot taken before the tap keeps the old frame.
            d.tagged_layer[1] = {**d.tagged_layer[1], "frame": (0.0, 50.0, 10.0, 10.0)}

    driver = FakeDriver([el("go", "Go", ["button"])], react=react)
    mirror = {**driver.screen[0], "tag": "button", "tagOnly": True}
    bystander = {**el("", "", []), "tag": "div", "tagOnly": True, "frame": (0.0, 0.0, 10.0, 10.0)}
    driver.tagged_layer = [mirror, bystander]  # type: ignore[list-item]
    sink = _RecordingSink()
    run_scenario(
        driver,
        _scenario(
            {
                "name": "x",
                "steps": [{"tap": {"id": "go", "tag": "button"}}],
                "capturePolicy": [{"on": {"event": "screenChanged"}, "capture": ["actionLog"]}],
            }
        ),
        clock=FakeClock(),
        sink=sink,
    )
    step0 = [kinds for sid, kinds in sink.calls if sid == "x/step0"]
    assert all("actionLog" not in kinds for kinds in step0)


def test_pre_act_guard_reads_fresh_not_a_stale_prev_after_snapshot() -> None:
    """The pre-act check must catch an overlay that appears after the previous step's read.

    On a `screenChanged`-policy step, `before` can be the *previous* step's post-step tree
    (`prev_after`), reused under BE-0234's "nothing we actuated in between" assumption. That
    assumption doesn't cover an interstitial that surfaces asynchronously (a timer/network
    overlay) in the gap between the previous step's read and this step's pre-act check — exactly
    the case `interrupts` exists to catch. The guard must read the live screen there, not trust a
    carried-over snapshot that predates the overlay.
    """

    def react(d: FakeDriver, kind: str, arg: object) -> None:
        if kind == "tap" and getattr(arg, "get", lambda _k: None)("id") == "overlay.close":
            d.screen = [e for e in d.screen if e["identifier"] != "overlay.close"]

    driver = FakeDriver(
        [el("go", "Go", ["button"]), el("home.button", "Home", ["button"])], react=react
    )

    calls = {"n": 0, "triggered": False}
    original_query = driver.query

    def counting_query() -> list[base.Element]:
        calls["n"] += 1
        # The 1st call is step 0's `before`; the 2nd is step 0's post-step read (becomes step 1's
        # `prev_after`). From the 3rd call on (step 1's pre-act guard check onward), an overlay
        # "appears" once — simulating it surfacing in the gap `prev_after` cannot see.
        if calls["n"] >= 3 and not calls["triggered"]:
            calls["triggered"] = True
            driver.screen = [*driver.screen, el("overlay.close", "X", ["button"])]
        return original_query()

    driver.query = counting_query  # type: ignore[method-assign]

    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "stale-before",
                "capturePolicy": [
                    {"on": {"event": "screenChanged"}, "capture": ["screenshot.before"]}
                ],
                "steps": [{"tap": {"id": "go"}}, {"tap": {"id": "home.button"}}],
            }
        ),
        clock=FakeClock(),
        interrupts=[
            _interrupt({"exists": {"id": "overlay.close"}}, [{"tap": {"id": "overlay.close"}}])
        ],
    )
    assert result.ok, result.failure
    taps = _tap_ids(driver)
    assert taps == ["go", "overlay.close", "home.button"]  # caught mid-gap, then step 1 proceeded


# --- config-then-scenario order (Units 1/2) -----------------------------------------------------


def test_config_interrupts_run_before_scenario_interrupts() -> None:
    """The effective list is config entries first, then the scenario's own — checked in that order."""

    driver = FakeDriver(
        [
            el("ov", "overlay"),
            el("cfg.btn", "Cfg", ["button"]),
            el("scn.btn", "Scn", ["button"]),
            el("go", "Go", ["button"]),
        ]
    )
    scenario: Scenario = _scenario(
        {
            "name": "order",
            "interrupts": [
                {"condition": {"exists": {"id": "ov"}}, "steps": [{"tap": {"id": "scn.btn"}}]}
            ],
            "steps": [{"tap": {"id": "go"}}],
        }
    )
    config_interrupts = [_interrupt({"exists": {"id": "ov"}}, [{"tap": {"id": "cfg.btn"}}])]
    # Exactly the concatenation `pipeline` performs: config entries first, then the scenario's own.
    result = run_scenario(
        driver,
        scenario,
        clock=FakeClock(),
        interrupts=[*config_interrupts, *scenario.screens],
    )
    assert result.ok, result.failure
    first_two = _tap_ids(driver)[:2]
    assert first_two == ["cfg.btn", "scn.btn"]  # config handler acts before the scenario's
