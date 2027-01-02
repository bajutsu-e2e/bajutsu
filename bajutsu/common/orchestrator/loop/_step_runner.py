"""The step loop itself: drive a scenario's steps over shared state and run-invariant config."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import partial
from typing import Any, Literal

from bajutsu.common.assertions import AssertionResult, EvalContext, VarScope
from bajutsu.common.cancellation import RunCancelled
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers import base, tracing
from bajutsu.common.drivers.webview import WebContextDriver, WebViewTransportError
from bajutsu.common.evidence import Artifact, NullSink, intervals, start_after_screenshot
from bajutsu.common.orchestrator.actions import (
    _action_of,
    _step_label,
)
from bajutsu.common.orchestrator.actions.handlers.eval_ import record_eval
from bajutsu.common.orchestrator.actions.handlers.http import flag_saved_body, record_http_secret
from bajutsu.common.orchestrator.actions.handlers.parse_json import (
    record_parse_json,
    target_names,
)
from bajutsu.common.orchestrator.actions.handlers.websocket import (
    is_secret_bearing,
    record_websocket_secret,
)
from bajutsu.common.orchestrator.evidence_rules import (
    CssReads,
    _collect_captures,
    _kind_of,
    _run_extract,
)
from bajutsu.common.orchestrator.step_exchanges import current_recorder
from bajutsu.common.orchestrator.substitution import (
    SubstitutedValueError,
    UnresolvedToken,
    _interp_step,
    _require_bound_step,
    _resolve_system_alert,
    _unbound_problem,
    validate_substituted,
)
from bajutsu.common.orchestrator.types import (
    AlertEvent,
    AlertTitleCheck,
    ResolvedAlertRule,
    StepGate,
    StepOutcome,
    StepPause,
    SystemAlertTap,
    UndeclaredInterruption,
    app_text,
    drain_actuations,
    drain_banner_dismissals,
    drain_channel_notes,
    drain_interruptions,
    drain_page_events,
    prompt_title_check,
    push_interruption_policy,
    step_dir_name,
    undeclared_interruption_note,
)
from bajutsu.common.orchestrator.waits import (
    ActuationMark,
    ResolvingReads,
    WaitTick,
    WaitTrace,
    describe_wait,
    settle_after_alert_dismiss,
)
from bajutsu.common.scenario import (
    Gone,
    HandleSystemAlert,
    Interrupt,
    Selector,
    Step,
    UncoveredSystemAlertLocale,
    interp,
    labels_cover,
    system_alert_shapes,
)

from . import app_crash_latches, before_capture
from ._functions import (
    _config_for,
    _dismiss_blocking_tip,
    _run_for_each,
    _run_if,
    _run_step_body,
    _run_while,
    _settle_extract_read,
    _sweep_notification_banner,
    _tip_poll_hook,
)
from ._interrupt_guard import _InterruptGuard
from ._loop_config import _LoopConfig
from ._screen_read import _ScreenRead
from ._shared import _logger
from .before_capture import BeforeCapture
from .failure_evidence import keep_failure_evidence
from .step_loop_state import StepLoopState
from .target_roster import MemberStatus


def _require_bound_block(authored: object, bindings: Mapping[str, str], kind: str) -> None:
    """Fail a `web:` / `app:` block whose own selector or bundle id holds an unbound token.

    Raises:
        base.SelectorError: A runtime token has no value.
    """
    if problem := _unbound_problem(authored, bindings):
        raise base.SelectorError(f"{kind}: {problem}")


def _probe_app_crash(active_driver: base.Driver) -> str | None:
    """A capable driver's app-crash signal, or None when it has none or cannot answer (BE-0424)."""
    if not isinstance(active_driver, base.AppCrashSignal):
        return None
    try:
        return active_driver.app_crash_signal()
    except base.BackendCrashError:
        raise  # a dead backend still belongs to the recovery path that already owns it
    except Exception as exc:  # noqa: BLE001  # a diagnostic probe on a failed step must never abort the run
        # A diagnostic probe on an already-failed step must never abort the run: `run_scenario`
        # converts only `ControlChannelError` / `RunCancelled`, so anything else here escapes
        # `run_all` and discards every scenario's result.
        _logger.debug("the app-crash probe failed (%s)", exc, exc_info=True)
        return None


def _system_alert_rule(authored: HandleSystemAlert, ran: Step, locale: str | None) -> str:
    """How a `handleSystemAlert` step chose its button, in the words the report shows (BE-0445).

    Read off the step as it ran: `_resolve_system_alert` turns `prompt`/`choice` into a `sel` only
    through the label table, and leaves it for the position rule otherwise.
    """
    if authored.sel is not None:
        return "sel"
    assert ran.handle_system_alert is not None
    role = ran.handle_system_alert.role()
    if role is not None:
        return f"position: {role.describe()}"
    # Only a known locale resolves `prompt`/`choice` through the table; with none it keeps the rule.
    assert locale is not None
    return f"label table: {locale}"


def _with_crash_note(reason: str, signal: str) -> str:
    """Name the app's crash in a step's failure, without losing the failure the step itself saw.

    Appended rather than substituted, the same shape `_drain_step_interruptions` uses for an
    undeclared interruption: the selector that could not be found is still the concrete thing the
    step was doing when the app went down (BE-0424).
    """
    note = f"the app under test crashed: {signal}"
    return f"{reason} — {note}" if reason else note


# The step kinds that actuate the app's screen, so one that passed while another device-group member
# took the screen handed it away (BE-0447). A reading step (`assert`, `wait`) fails on its own read
# instead, and a step that drives no screen (`http`, `setClipboard`, `foreground`) has nothing to aim.
_SCREEN_ACTIONS = frozenset(
    {
        "tap",
        "tap_point",
        "double_tap",
        "long_press",
        "type",
        "select",
        "clear",
        "delete",
        "copy_",
        "paste",
        "press",
        "select_option",
        "choose_files",
        "select_photos",
        "set_picker_value",
        "swipe",
        "drag",
        "scroll",
        "back",
        "navigate",
        "open_url",
        "set_viewport",
        "pinch",
        "rotate",
    }
)

# The step kinds that can set the screen moving, so each leaves the mark a later `renderSettled`
# wait opens its onset window at (BE-0547).
_ACTUATING = _SCREEN_ACTIONS | {
    "handle_system_alert",
    "relaunch",
    "foreground",
    "background",
    "set_orientation",
}

# The screen actions that resolve no selector before they act — a `tapPoint`, a coordinate `swipe`,
# `type` or `press` with no `into`, `back`, `navigate`, `openUrl`, `setViewport`, `copy` — so on a
# device a group shares they would land on whichever member is in front (BE-0447). Every other screen
# action resolves a required selector through a read that raises `AppNotInFront`, a `SelectorError`
# the step body already turns into a named failure before anything actuates. `swipe`, `type`, and
# `press` stay whole: their selector-free forms are not distinguishable by kind alone.
_UNRESOLVED_ACTIONS = frozenset(
    {"tap_point", "type", "press", "copy_", "swipe", "back", "navigate", "open_url", "set_viewport"}
)


class _TargetUnavailable(Exception):
    """A step addressed a device-group member that cannot take it now (BE-0447)."""


class _StepRunner:
    """Drives a scenario's steps over shared `state` and run-invariant `cfg`.

    `exec_steps` and `_run_recovery` are bound methods, so each is a `_ExecSteps` value that
    `_run_if` / `_run_for_each` / `_InterruptGuard` take unchanged: the recursion into nested `if` /
    `forEach` / `web` groups and an interrupt's recovery all re-enter through the same runner, so
    they share one `StepLoopState`.
    """

    def __init__(self, state: StepLoopState, cfg: _LoopConfig, target: str = "") -> None:
        self.state = state
        self.cfg = cfg
        # Which declared target this runner drives, "" for a scenario that declares none (BE-0428).
        self.target = target
        # Every declared target's runner, keyed by name and shared by all of them, so a step naming
        # another target is dispatched to the runner holding *that* target's driver, sink, network
        # source, and WebView bridge. Populated by `_run_steps` right after it builds them; a
        # single-target run leaves it empty and every lookup below falls through to `self`.
        self.by_target: dict[str, _StepRunner] = {}

    def _var_scope(self) -> VarScope:
        """The live variables a `var` assertion reads, with the quote-suppression sets (BE-0541)."""
        return self.state.derived.scope(self.state.bindings)

    def _eval_ctx(self) -> EvalContext:
        """This target's evaluation context, with the live variables filled in at each step."""
        return replace(self.cfg.ctx or EvalContext(), vars=self._var_scope())

    def _flag_access_values(self, step: Step, *, completed: bool) -> None:
        """Flag what `email` / `totp` / `otp` wrote, and each `parallel` child's saved body (BE-0541)."""
        derived = self.state.derived
        if step.email is not None:
            derived.unquotable.add(step.email.extract.var)
        for otp_target in (
            step.totp.into if step.totp is not None else None,
            step.otp.into if step.otp is not None else None,
        ):
            if otp_target is not None:
                derived.unquotable.add(otp_target.var)
        if step.parallel is not None:
            for child in step.parallel.steps:
                assert child.http is not None  # the loader allows `http` children alone
                flag_saved_body(child.http, derived, completed=completed)

    def _shares_device(self) -> bool:
        """Whether this runner's target sits in a device group of two or more (BE-0447)."""
        return bool(self.target) and any(
            len(group) >= 2 and self.target in group for group in self.cfg.scenario.device_groups
        )

    def _interrupts(self) -> list[Interrupt]:
        """The `interrupts` entries this runner polls now (BE-0447).

        Without a roster the list is fixed for the run, as before. With one, an entry omitting
        `target` follows the current primary, and a member that is not running polls nothing.
        """
        pinned = self.cfg.interrupts or []
        roster = self.state.roster
        return roster.interrupts_for(self.target, pinned) if roster is not None else pinned

    def _actuation_mark(self) -> ActuationMark | None:
        marks = self.state.actuation_marks
        return None if marks is None else marks.get(self.target)

    def _mark_actuation(self, started: float) -> None:
        """Record when this target's screen was last acted on, on both clocks (BE-0547).

        The runner-clock side is the step's *start*: a screen-transition report can arrive while the
        step is still finishing, and a later stamp would discard it.
        """
        marks = self.state.actuation_marks
        driver = self.cfg.driver
        if marks is None or not isinstance(driver, base.RenderGridProvider):
            return
        marks[self.target] = ActuationMark(driver.render_clock_ms(), started)

    def _bring_up(self, target: str) -> None:
        """Start a later device-group member at its first `foreground` and route to it (BE-0447)."""
        roster = self.state.roster
        if roster is None or roster.activate is None:
            raise RuntimeError(f"target {target!r} has no way to start: no activation was wired")
        try:
            runtime = roster.activate(target)
        except (base.BackendCrashError, RunCancelled):
            raise  # the crash retry and the cancel path own these, as for any other step
        except Exception as exc:
            # A member that cannot start fails its own `foreground` step, with the cause, rather
            # than aborting the run and every verdict already earned in it.
            raise _TargetUnavailable(f"target {target!r} could not start: {exc}") from exc
        # A sink that starts mid-run missed the values derived before it: hand it those, and keep
        # it told of later ones, as every sink present at the start is (BE-0472).
        derived = self.state.derived
        if derived.values:
            runtime.sink.add_secret_values(derived.values)
        derived.listeners.append(runtime.sink.add_secret_values)
        roster.runtimes[target] = runtime
        runner = _StepRunner(self.state, _config_for(self.cfg, runtime), target)
        runner.by_target = self.by_target
        # One dict shared by every runner, so the new member is routable from all of them at once.
        self.by_target[target] = runner
        roster.mark(target, MemberStatus.RUNNING)

    def _route(self, step: Step, active_driver: base.Driver) -> tuple[_StepRunner, base.Driver]:
        """The runner and driver this step executes against (BE-0428).

        A step naming a different declared target switches to that target's own runner and its own
        driver. Anything else keeps `active_driver` rather than falling back to `self.cfg.driver`:
        a step nested inside a `web:` block carries no target of its own, and its active driver is
        already the block's `WebContextDriver` — resetting it would silently run the step against
        the app surface underneath the WebView instead of the WebView itself.
        """
        # `resolved_target`, not `target`: a step omitting `target` under a declared `primaryTarget`
        # resolved to the primary at load time (BE-0436). This reads the step as loaded — never
        # `_interp_step`'s rebuilt copy, which drops that private resolution.
        target = step.resolved_target
        roster = self.state.roster
        if target and roster is not None:
            if (problem := roster.unavailable(target, _action_of(step))) is not None:
                raise _TargetUnavailable(problem)
            if target not in self.by_target:
                if _action_of(step) == "install_app":
                    # Only picks the device, which needs no runner of its own: the install goes
                    # through the roster to whichever lease holds that member's group device.
                    return self, active_driver
                if roster.status_of(target) is MemberStatus.INSTALLED:
                    self._bring_up(target)
        if target and self.by_target:
            other = self.by_target.get(target)
            if other is None:
                # The resolved target — the step's own `target` or the scenario's `primaryTarget` —
                # was checked against `scenario.target_names` at load time, so this is a wiring
                # defect (a target the runner never brought up), not an authoring mistake — fail
                # loudly rather than silently run the step against whichever driver happens to be
                # active (prime directive 2).
                raise RuntimeError(
                    f"step target {target!r} has no live runtime; "
                    f"declared targets: {sorted(self.by_target)}"
                )
            # Compared against the *previous* step's own target, tracked on the shared state — not
            # against `self`, the runner driving *this* loop. `_run_steps` always starts the
            # top-level loop on the primary, so `self` is the primary for every top-level step in
            # it; comparing against `self` alone never resets on a switch *back* to the primary
            # after a detour through another target (`app, web, app`), which would otherwise reuse
            # the web device's tree/screenshot as the third step's `before` (BE-0428 review).
            if other.target != self.state.last_target:
                # A genuinely different device from the one the *previous* step ran on, unlike the
                # same-driver `web:` bridge swap — so the "nothing actuated in between" premise
                # `prev_after`/`prev_after_screenshot` rely on is false across this switch. Reset
                # both, the same way `_handle_web` already does for its own context change.
                self.state.prev_after = None
                self.state.prev_after_screenshot = None
            self.state.last_target = other.target
            if other is not self:
                return other, other.cfg.driver
        elif self.by_target and self.target != self.state.last_target:
            # A step with no resolved target at all stays on `self`, which can still be a
            # different device from the previous step's: in an interrupt's recovery `steps`, a
            # step naming another target can precede one that omits it and falls back to the
            # entry's own runner (BE-0438).
            self.state.prev_after = None
            self.state.prev_after_screenshot = None
            self.state.last_target = self.target
        return self, active_driver

    def _run_recovery(self, steps: list[Step], active_driver: base.Driver) -> str | None:
        self.state.running_recovery = True
        try:
            return self.exec_steps(steps, active_driver)
        finally:
            self.state.running_recovery = False
            if self.by_target and self.target != self.state.last_target:
                # The recovery's own last step can have named another target — its last `_route`
                # call left `last_target` pointing there. The interrupted step resumes on `self`
                # without going back through `_route`, so record `self` as the last-active runner
                # here instead of leaving the next step's own routing match a stale value and skip
                # its reset (BE-0438 review).
                self.state.prev_after = None
                self.state.prev_after_screenshot = None
                self.state.last_target = self.target

    def exec_steps(
        self, steps: list[Step], active_driver: base.Driver, *, declared: bool = False
    ) -> str | None:
        """Run *steps* in order; *declared* marks them as the scenario's own step list."""
        for position, step in enumerate(steps):
            # The step boundary is the cheapest safe point to stop a cancelled run (BE-0370): this
            # step has not acted yet, so nothing is left half-actuated and no artifact is half-written.
            if self.cfg.cancelled():
                raise RunCancelled
            try:
                runner, step_driver = self._route(step, active_driver)
            except _TargetUnavailable as exc:
                reason = self._fail_unrouted(step, str(exc), active_driver)
                if declared:
                    self.state.outcomes[-1].declared_index = position
                return reason
            # Another instance of this same class, not another type's internals — SLF001's own
            # rationale (reaching into a foreign object) does not apply to a sibling runner.
            pause = runner._pause_before(step, step_driver)  # noqa: SLF001
            own_index = self.state.counter.peek()
            try:
                failure = runner._run_one(step, step_driver)  # noqa: SLF001
            finally:
                # This step's own outcome, not a body step's: a container records after its body,
                # and a raise out of that body leaves the body's own outcome on top.
                outcomes = self.state.outcomes
                if declared and outcomes and outcomes[-1].index == own_index:
                    outcomes[-1].declared_index = position
            if failure is not None:
                runner._pause_after_failure(pause, failure)  # noqa: SLF001
                return failure
        return None

    def _gate(self) -> StepGate | None:
        """The `run --step` gate, for the scenario's own steps only.

        Never a `setup` / `cleanup` hook phase, and never an interrupt's recovery steps: those run
        from inside a step already under way (its clock started, or its wait polling), so a pause
        there would spend that step's own timeout and number a step the scenario never wrote.
        """
        if self.cfg.phase != "" or self.state.running_recovery:
            return None
        return self.cfg.step_gate

    def _pause_before(self, step: Step, active_driver: base.Driver) -> StepPause | None:
        """Hold the loop before *step* when a gate asks to, returning the pause for a later failure."""
        gate = self._gate()
        if gate is None:
            return None
        pause = StepPause(
            index=self.state.counter.peek(),
            name=step.name,
            # Unnamed, so the label says what the step does while `name` sits beside it: a named
            # step's own label is just its name, which the prompt already prints.
            label=_step_label(step.model_copy(update={"name": None}), _action_of(step)),
            driver=active_driver,
        )
        if gate.before_step(pause):
            # The operator may have acted, or the app moved on its own while the loop waited, so the
            # previous step's `after` no longer describes the screen this step starts from.
            self.state.prev_after = None
            self.state.prev_after_screenshot = None
        return pause

    def _pause_after_failure(self, pause: StepPause | None, failure: str) -> None:
        """Hold the loop once a step has failed, while the failing screen is still up."""
        gate = self._gate()
        if gate is None or pause is None or self.state.failure_paused:
            return
        self.state.failure_paused = True
        gate.after_failure(replace(pause, failure=failure))

    def _fail_unrouted(self, step: Step, reason: str, active_driver: base.Driver) -> str:
        """Record *step* as failed before it reached any driver, and return *reason* (BE-0447)."""
        outcome = StepOutcome(
            index=self.state.counter.take(),
            action=_action_of(step),
            target=step.resolved_target or self.target,
            ok=False,
            reason=reason,
        )
        # The step's own target has no driver to ask, so the screen last acted on stands for it.
        shown = self.by_target.get(self.state.last_target, self)
        shown._keep_evidence(  # noqa: SLF001  # a sibling runner, as in `exec_steps`
            step,
            active_driver if shown is self else shown.cfg.driver,
            outcome,
            shown_target=shown.target,
        )
        self.state.outcomes.append(outcome)
        return reason

    def _step_id(self, step: Step, idx: int, target: str) -> str:
        """The run-relative directory of this step's evidence."""
        prefix = f"{self.cfg.phase}-" if self.cfg.phase else ""
        # Every declared target's own steps nest under its own name once the scenario declares a
        # second one — otherwise two targets' steps would sit in the same flat `<sid>/<stepId>/`
        # folders with nothing but `manifest.json`'s own `StepOutcome.target` to tell them apart.
        # `self.by_target` is empty with no declared targets and holds exactly one entry with one,
        # so the check is `>= 2` rather than plain truthiness. A roster tracking a later member
        # counts too: that member is declared but has no runner until its `foreground` (BE-0447).
        roster = self.state.roster
        multi = len(self.by_target) >= 2 or (roster is not None and bool(roster.status))
        target_dir = f"{target}/" if multi else ""
        return f"{self.cfg.sid}/{target_dir}{prefix}{step_dir_name(step.name, idx)}"

    def _keep_evidence(
        self,
        step: Step,
        screen_driver: base.Driver,
        outcome: StepOutcome,
        *,
        after_only: bool = False,
        shown_target: str | None = None,
    ) -> None:
        """Give a failed outcome the screenshot and tree it does not have yet.

        *shown_target* names whose screen it is, when that is not the step's own target.
        """
        reads = keep_failure_evidence(
            self.cfg.sink,
            self.cfg.driver,
            screen_driver,
            self._step_id(
                step, outcome.index, outcome.target if shown_target is None else shown_target
            ),
            outcome.artifacts,
            after_only=after_only,
        )
        if reads is None:
            return
        self.state.total_reads += reads
        # What interrupted the read belongs to this step, not to whichever one drains next.
        try:
            self._drain_step_interruptions(screen_driver, outcome)
        except Exception as exc:  # noqa: BLE001  # evidence never becomes a second failure
            _logger.warning("draining after failure evidence failed (%s)", type(exc).__name__)

    def _run_one(self, step: Step, active_driver: base.Driver) -> str | None:
        """Prepare the step's outcome, then dispatch to the handler for its kind.

        The `if` chain keeps the fall-through of the original loop: `if` / `forEach` / `while` / `web` have
        dedicated handlers, and every other kind — the actuating steps, `wait`, `assert`, `email`,
        and any future kind — flows to `_handle_action`, so a new step kind needs no wiring here.
        """
        kind = _action_of(step)
        idx = self.state.counter.take()
        # `self.target`, not `step.target`: a scenario declaring exactly one target lets its steps
        # omit the name, and a step nested inside a `web:` block must omit it — both still ran
        # against a named target, and a report that left them blank would look like a single-target
        # run's (BE-0428).
        outcome = StepOutcome(index=idx, action=kind, target=self.target)
        if self.cfg.progress is not None:
            label = f"{self.cfg.phase} step" if self.cfg.phase else "step"
            shown = app_text(self.cfg.progress, _step_label(step, kind))
            self.cfg.progress(f"{self.cfg.sid} · {label} {idx + 1}: {shown}")
        start = self.cfg.clock.now()
        # The absolute instant this step began, converted through the scenario's anchor pair
        # (BE-0348). The video correction is deliberately not applied here — the report derives it
        # from `video_anchor_s` at render time, so it stays recomputable after the run.
        outcome.started_at = start + self.cfg.wall_offset_s

        # `bajutsu run --trace-driver` (BE-0415): attributes every driver/transport/subprocess
        # record made while this step runs to `f"{idx:02d}:{kind}"`, matching `trace_run.py`'s own
        # step key, and a no-op when no trace is open.
        with tracing.traced_step(f"{idx:02d}:{kind}"):
            try:
                return self._dispatch(step, active_driver, idx, kind, outcome, start)
            except device_errors.DeviceError as exc:
                # The device could not be driven or read. Letting this escape would end the run and
                # discard every scenario's result, so it fails the step that met it. Appended
                # directly, not through `_finish_outcome`: its crash probe would ask the device that
                # just failed to answer.
                if (
                    isinstance(exc, device_errors.DeviceTimeout)
                    and self.cfg.on_device_timeout is not None
                ):
                    self.cfg.on_device_timeout()
                outcome.ok, outcome.reason = False, f"device fault: {exc}"
                outcome.duration_s = self.cfg.clock.now() - start
                self._keep_evidence(step, active_driver, outcome, after_only=True)
                self.state.outcomes.append(outcome)
                return f"step {idx} ({kind}): {outcome.reason}"
            except (base.BackendCrashError, RunCancelled):
                raise  # neither is this step's failure
            except Exception as exc:
                # Recorded so the failure keeps its screen; `run_scenario` still words the verdict.
                outcome.ok, outcome.reason = False, f"did not complete: {type(exc).__name__}"
                outcome.duration_s = self.cfg.clock.now() - start
                self._keep_evidence(step, active_driver, outcome, after_only=True)
                self.state.outcomes.append(outcome)
                raise

    def _dispatch(
        self,
        step: Step,
        active_driver: base.Driver,
        idx: int,
        kind: str,
        outcome: StepOutcome,
        start: float,
    ) -> str | None:
        """Run *step* through the handler for its kind."""
        if kind == "if_":
            return self._handle_if(step, active_driver, idx, kind, outcome, start)
        if kind == "for_each":
            return self._handle_for_each(step, active_driver, idx, kind, outcome, start)
        if kind == "while_":
            return self._handle_while(step, active_driver, idx, kind, outcome, start)
        if kind == "web":
            return self._handle_web(step, active_driver, idx, kind, outcome, start)
        if kind == "app":
            return self._handle_app(step, active_driver, idx, kind, outcome, start)
        if kind in ("install_app", "set_primary_target"):
            return self._handle_lifecycle(step, active_driver, idx, kind, outcome, start)
        return self._handle_action(step, active_driver, idx, kind, outcome, start)

    def _finish_outcome(self, step: Step, active_driver: base.Driver, outcome: StepOutcome) -> None:
        """Settle one step's outcome: classify an app crash behind it, then record it.

        The place every handler appends through, so a step kind added later is covered with no
        wiring of its own — the same property `_drain_step_interruptions` already gives the
        interruption check it shares across the handlers (BE-0424). That includes `_handle_action`'s
        `UncoveredSystemAlertLocale` early return, the exit this file's own comments single out as
        skipping every other shared step. The one append site that bypasses it is `_fail_unrouted`:
        its step never reached a driver, so there is no crash to classify and no driver to ask
        (BE-0447).
        """
        self._classify_app_crash(active_driver, outcome)
        # Here, so every step kind carries the dialogs and page errors seen while it ran.
        outcome.warnings = (*outcome.warnings, *drain_page_events(active_driver))
        if not outcome.ok:
            self._keep_evidence(step, active_driver, outcome)
        self.state.outcomes.append(outcome)

    def _classify_app_crash(self, active_driver: base.Driver, outcome: StepOutcome) -> None:
        """Ask a capable driver whether the app under test is behind this step's failure (BE-0424).

        Reactive by design: a driver is asked only once a step's own action, wait, or assertion has
        already failed, never polled, so a green run pays nothing for a failure mode that is rare by
        construction. Three latches on the scenario-scoped `state.app_crash` bound what it costs and
        keep it from misreading a termination the run itself caused.
        """
        latches = self.state.app_crash
        if outcome.ok:
            self._track_launch(outcome)
            return
        if outcome.action == app_crash_latches.RELAUNCH:
            # The one step that deliberately terminates the app. Latched before any probe, and it
            # suppresses every later probe in this scenario — this step's own wrapping `if`/`forEach`
            # outcomes and any `cleanup: on: failure` step included, each of which carries a
            # different `outcome.action` and would otherwise probe fresh, reading the app's honest
            # `notRunning` as a crash the check itself caused.
            latches.deliberate_termination = True
            return
        if latches.confirmed_signal is not None:
            # Already confirmed further in. Fold the known signal into this outcome's reason for a
            # contributor reading the failure, but leave `app_crashed` at its default and capture
            # nothing: exactly one outcome per scenario carries the classification, which is what
            # keeps `pipeline.py`'s later scan from having to choose among several. Guarded: a
            # wrapping `if`/`forEach` outcome's `reason` is already the inner step's own
            # `exec_steps(...)` result, which already carries this note — appending unconditionally
            # would repeat it once per nesting level.
            if latches.confirmed_signal not in outcome.reason:
                outcome.reason = _with_crash_note(outcome.reason, latches.confirmed_signal)
            return
        if latches.deliberate_termination or latches.unconfirmed_launch:
            return
        signal = _probe_app_crash(active_driver)
        if signal is None:
            # Deliberately not latched: a "cannot confirm" answer for this step teaches nothing about
            # whether the *next* step's own failure is a crash, so latching here would risk missing a
            # real one.
            return
        try:
            # The one raise-within-`try` this item keeps rather than restructuring away: naming this
            # raise/catch pair is `AppCrashedError`'s whole reason to exist, and keeping the
            # classification in-band is what lets `run_scenario` finish the scenario the way it
            # finishes every other terminal step failure.
            raise base.AppCrashedError(signal)  # noqa: TRY301
        except base.AppCrashedError as exc:
            outcome.reason = _with_crash_note(outcome.reason, str(exc))
            outcome.app_crashed = True
            latches.confirmed_signal = str(exc)
            if self.cfg.capture_app_crash is not None:
                # Synchronously, here at confirmation rather than once the scenario finishes: a
                # teardown `relaunch` in this scenario's own `cleanup` phase re-stamps the launch marker
                # the sweep matches against, so a later read would sweep past the crash it is for.
                outcome.app_crash_artifacts = tuple(self.cfg.capture_app_crash())

    def _track_launch(self, outcome: StepOutcome) -> None:
        """Keep the unconfirmed-launch latch in step with a successful step (BE-0424)."""
        latches = self.state.app_crash
        if outcome.action == app_crash_latches.RELAUNCH:
            # Re-arms rather than clears: `relaunch`'s own closure discards the `ReadinessResult`
            # `await_ready` hands it, and `await_ready` never raises — so a `relaunch` reporting
            # `ok=True` says nothing about whether the app it just launched came up at all.
            latches.unconfirmed_launch = True
        elif outcome.action in app_crash_latches.OBSERVES_APP:
            latches.unconfirmed_launch = False

    def _drain_step_interruptions(self, driver: base.Driver, outcome: StepOutcome) -> None:
        """Drain what interrupted this step, and fail it unconditionally on an undeclared one.

        Shared by every step-handling exit point — `_handle_if`, `_handle_for_each`, `_handle_web`,
        and `_handle_action` alike — each of which queries the driver (a condition check, a
        selector resolution, an action) before any nested step runs, so each can be interrupted the
        same way. One place to call from is what keeps a step kind added later from needing its own
        copy of this check (BE-0406 Unit 2b).
        """
        drained = drain_interruptions(driver)
        outcome.alerts.extend(drained.alerts)
        if drained.undeclared:
            # Overrides `outcome.ok` unconditionally, even for a step that otherwise passed: an
            # interruption no rule named is evidence the scenario's assumptions were wrong
            # regardless of what the step itself checked. Appended to whatever reason the step
            # already carries rather than replacing it, so that reason is not lost alongside the
            # alert that caused it.
            outcome.ok = False
            note = undeclared_interruption_note(drained.undeclared)
            outcome.reason = f"{outcome.reason} \u2014 {note}" if outcome.reason else note

    def _reserve_declared_alert(
        self, driver: base.Driver, step: Step
    ) -> tuple[bool, list[AlertEvent], list[UndeclaredInterruption]]:
        """Push the interruption monitor the button a waiting `handleSystemAlert` step will tap.

        Without this, the monitor knows only the `systemAlert` interrupts entries \u2014 so a scenario that
        answers a SpringBoard prompt through a `handleSystemAlert` step alone, never declaring it
        as a rule too, can still meet it here first: an *earlier* action's own interruption reaches
        the monitor before this step's poll ever runs, finds no rule for a prompt only this step
        declares, and fails as undeclared \u2014 even though this very step is a few lines away from
        answering it correctly (BE-0406 Unit 2b review finding). Reserving it for the step's own
        duration closes that gap.

        Only the `prompt`/`choice` form carries the full identifying label set the monitor's exact
        matching needs; a `sel`-form step names one button, not the alert's whole shape, so it keeps
        today's behavior. Returns whether it pushed and whatever this push's own drain-before-push
        (below) found, so the caller knows whether to restore afterward and can fold that catch into
        the step's own outcome \u2014 a plain `wait`/other step kind, a `sel`-form `handleSystemAlert`, a
        disabled guard, a backend without the opt-in, or a shape this surface cannot safely reserve
        (below) all return `(False, [], [])` and push nothing.
        """
        guard = self.cfg.alert_guard
        hsa = step.handle_system_alert
        if (
            guard is None
            or hsa is None
            or hsa.prompt is None
            or hsa.choice is None
            or self.cfg.locale is None
            # A position rule (BE-0445) knows no label to reserve with the monitor until an alert is
            # read, so it keeps a `sel`-form step's behavior: a query before the step's own read that
            # meets its prompt still reaches the monitor unreserved, the exposure a `sel`-form step
            # has always had.
            or not labels_cover(hsa.prompt, self.cfg.locale)
            or not isinstance(driver, base.InterruptionPolicyTarget)
        ):
            return False, [], []
        # Resolvable without raising: the label table covers this locale, checked just above.
        shape = system_alert_shapes(hsa.prompt, hsa.choice, self.cfg.locale)[0]
        # The exclusion travels with it, so the monitor rules out what the guard would: the
        # `notifications` reservation must not answer a Local Network prompt sharing its buttons.
        reservation = ResolvedAlertRule(
            identifying_labels=shape.identifying_labels,
            tap_label=shape.tap_label,
            excluded_labels=shape.excluded_labels,
        )
        # `setPolicy` clears the monitor's pending drain along with the policy it installs
        # (`InterruptionPolicyStore.setPolicy`), so an interruption the pre-step baseline capture,
        # `before` query, or `guard.clear_before_act` met just before this call \u2014 none of them
        # reserved yet \u2014 would otherwise be wiped here, unread, by the very push meant to start
        # covering this step (BE-0406 Unit 2b review finding). Draining first keeps that record;
        # the caller folds it into the step's own outcome once it is safe to (see the call site).
        drained = drain_interruptions(driver)
        push_interruption_policy(driver, replace(guard, rules=[*guard.rules, reservation]))
        return True, drained.alerts, drained.undeclared

    def _before_capture(
        self,
        step_id: str,
        kind: str,
        resolving: ResolvingReads | None,
        outcome: StepOutcome,
        *,
        unrunnable: bool,
    ) -> BeforeCapture:
        """This step's `before.png` holder, already taken unless a read has to decide (BE-0588)."""
        shot = BeforeCapture(
            self.cfg.sink,
            self.cfg.driver,
            step_id,
            outcome,
            self.state.prev_after_screenshot,
            self.state.prev_after,
        )
        # A recovery step and a `handleSystemAlert` step exist to face a surprise screen, so a copy
        # that could predate it would hide the very thing they act on.
        if shot.previous_shot is None:
            shot.take()
        elif unrunnable:
            shot.take(declined=before_capture.DECLINED_UNRUNNABLE)
        elif self.state.running_recovery or kind == "handle_system_alert":
            shot.take(declined=before_capture.DECLINED_EXCLUDED_STEP)
        elif not self.cfg.reuse_before_screenshot:
            shot.take(declined=before_capture.DECLINED_DISABLED)
        elif self.cfg.alert_guard is None:
            # No guard answers a native alert, so no read can report one; a screen interrupt
            # keeps its fresh shot, and a step with none keeps the unconditional copy (BE-0407).
            if self._interrupts():
                shot.take(declined=before_capture.DECLINED_UNGUARDED_INTERRUPTS)
            else:
                shot.take(reuse=True)
        elif (
            base.Capability.HANDLE_SYSTEM_ALERT not in self.cfg.driver.capabilities()
            and not self._interrupts()
        ):
            # The configured guard answers no native alert on this backend, so nothing it does can
            # change the screen between two steps: the unguarded case above (BE-0407).
            shot.take(reuse=True)
        elif resolving is None:
            shot.take(declined=before_capture.DECLINED_NO_REPORT)
        elif shot.previous_tree is None:
            shot.take(declined=before_capture.DECLINED_NO_PREVIOUS_TREE)
        return shot

    def _proof_read(
        self,
        step: Step,
        kind: str,
        shot: BeforeCapture,
        resolving: ResolvingReads | None,
        interrupts: list[Interrupt],
    ) -> Literal["guard", "body"] | None:
        """Which of this step's own reads can prove its `before.png`, when one still has to.

        `guard` is the interrupt guard's pre-action query; `body` is the step's first resolving
        read, for the kinds that read through `Driver.query` before they act. A handle-based action
        such as `tap` resolves inside the driver's plain read (BE-0461), so it offers neither.
        """
        if shot.taken or resolving is None:
            return None
        if interrupts and not self.state.running_recovery and kind in _ACTUATING:
            return "guard"
        wait = step.wait
        if kind == "scroll" or (
            kind == "wait"
            and wait is not None
            and (wait.for_ is not None or isinstance(wait.until, Gone))
        ):
            return "body"
        return None

    def _pre_act_read(
        self,
        driver: base.Driver,
        shot: BeforeCapture,
        resolving: ResolvingReads | None,
        *,
        prove: bool,
    ) -> list[base.Element]:
        """The interrupt guard's pre-action read, which also proves `before.png` when it can."""
        if resolving is None:
            shot.ensure()
            return driver.query()
        try:
            read = resolving.read("true", keep=False)
        except Exception:
            shot.ensure()
            raise
        resolving.pre_act = read
        tapped = bool(read.drained.tapped)
        if tapped:
            # A press is still animating, so both the shot and the guard's tree wait for it.
            self._settle(driver)
        if prove:
            shot.prove(read)
        return driver.query() if tapped else read.elements

    def _resolving_reads(self, driver: base.Driver) -> ResolvingReads | None:
        """This step's resolving reads, when a governing guard runs on a backend that answers alerts
        inside its own reads (BE-0461 Unit 4); otherwise None, and every read stays plain."""
        if (
            self.cfg.alert_guard is None
            or base.Capability.RESOLVE_ALERTS not in driver.capabilities()
            or not isinstance(driver, base.AlertResolvingTarget)
        ):
            return None
        return ResolvingReads(driver)

    def _settle(self, driver: base.Driver) -> None:
        settle_after_alert_dismiss(
            driver,
            self.cfg.clock,
            transitions=self.cfg.transitions,
            cancelled=self.cfg.cancelled,
        )

    def _system_alert_title(self, step: Step) -> AlertTitleCheck | None:
        """The title check of a `prompt`/`choice` `handleSystemAlert` step, else None."""
        hsa = step.handle_system_alert
        if hsa is None or hsa.prompt is None or hsa.choice is None:
            return None
        return prompt_title_check(hsa.prompt, hsa.choice, self.cfg.locale)

    def _clear_entry_alert(self, driver: base.Driver, step: Step) -> None:
        """Answer a prompt raised during launch with one read before the scenario's first act.

        A permission prompt the app raises while it launches (iOS's Local Network prompt, raised by
        the app's first report to a real device's collector) is up before step one, which may not
        read the screen at all, or wait for an element the prompt only covers. One forced resolving
        read answers what the policy names, and costs one SpringBoard check when nothing is up
        (BE-0461). The read runs the in-tree pass too, as every guarded read does; an in-tree rule
        needs each identifying label on an identifier-less button exactly once, so an app's own
        screen rarely matches. A first `handleSystemAlert` step's own prompt is left to that step,
        whose wait answers anything else it meets. The answer is reported by the step's own drain.
        """
        guard = self.cfg.alert_guard
        resolving = self._resolving_reads(driver)
        if guard is None or not guard.native_rules or resolving is None:
            return
        if step.handle_system_alert is not None:
            return
        read = resolving.target.query_resolving("true", force_check=True)
        if read.drained.tapped:
            self._settle(driver)

    def _handle_lifecycle(
        self,
        step: Step,
        active_driver: base.Driver,
        idx: int,
        kind: str,
        outcome: StepOutcome,
        start: float,
    ) -> str | None:
        """Run an `installApp` or `setPrimaryTarget` step against the run's roster (BE-0447).

        Neither touches the screen, so no screenshot or tree read is taken; both change only which
        build is on a group's device and which target an omitted `target` follows.
        """
        roster = self.state.roster
        if roster is None:
            outcome.ok, outcome.reason = False, f"{kind}: the scenario declares no targets"
        elif step.install_app is not None:
            member = step.install_app.from_
            try:
                problem = roster.install_member(
                    step.resolved_target or self.target,
                    member,
                    keep_data=step.install_app.keep_data,
                )
            except (base.BackendCrashError, RunCancelled):
                raise
            except Exception as exc:  # noqa: BLE001  # any install failure becomes the step's failure reason
                problem = f"installApp from {member!r}: {exc}"
            outcome.ok, outcome.reason = problem is None, problem or ""
        else:
            assert step.set_primary_target is not None
            problem = roster.move_primary(step.set_primary_target.target)
            outcome.ok, outcome.reason = problem is None, problem or ""
        outcome.duration_s = self.cfg.clock.now() - start
        self._finish_outcome(step, active_driver, outcome)
        return None if outcome.ok else f"step {idx} ({kind}): {outcome.reason}"

    def _handle_if(
        self,
        step: Step,
        active_driver: base.Driver,
        idx: int,
        kind: str,
        outcome: StepOutcome,
        start: float,
    ) -> str | None:
        assert step.if_ is not None
        outcome.ok, outcome.reason = _run_if(
            active_driver,
            step.if_,
            self.cfg.network,
            self.state.bindings,
            self.exec_steps,
            scope=self._var_scope(),
        )
        outcome.duration_s = self.cfg.clock.now() - start
        self._drain_step_interruptions(active_driver, outcome)
        self._finish_outcome(step, active_driver, outcome)
        return None if outcome.ok else f"step {idx} ({kind}): {outcome.reason}"

    def _handle_for_each(
        self,
        step: Step,
        active_driver: base.Driver,
        idx: int,
        kind: str,
        outcome: StepOutcome,
        start: float,
    ) -> str | None:
        assert step.for_each is not None
        outcome.ok, outcome.reason = _run_for_each(
            active_driver, step.for_each, self.state.bindings, self.exec_steps
        )
        outcome.duration_s = self.cfg.clock.now() - start
        self._drain_step_interruptions(active_driver, outcome)
        self._finish_outcome(step, active_driver, outcome)
        return None if outcome.ok else f"step {idx} ({kind}): {outcome.reason}"

    def _handle_while(
        self,
        step: Step,
        active_driver: base.Driver,
        idx: int,
        kind: str,
        outcome: StepOutcome,
        start: float,
    ) -> str | None:
        assert step.while_ is not None
        outcome.while_checks = []
        outcome.ok, outcome.reason, outcome.while_runs = _run_while(
            active_driver,
            step.while_,
            self.cfg.network,
            self.state.bindings,
            self.exec_steps,
            self._var_scope(),
            outcome.while_checks,
        )
        outcome.duration_s = self.cfg.clock.now() - start
        self._drain_step_interruptions(active_driver, outcome)
        self._finish_outcome(step, active_driver, outcome)
        return None if outcome.ok else f"step {idx} ({kind}): {outcome.reason}"

    def _handle_web(
        self,
        step: Step,
        active_driver: base.Driver,
        idx: int,
        kind: str,
        outcome: StepOutcome,
        start: float,
    ) -> str | None:
        assert step.web is not None
        try:
            source = self.cfg.webview_bridge
            if source is None:
                ok, reason = False, "web: this run has no WebView source for its platform"
            else:
                within = step.web.within.model_dump(by_alias=True)
                _require_bound_block(within, self.state.bindings, "web")
                sel = interp.interpolate(within, self.state.bindings)
                host_sel = validate_substituted(Selector, sel).as_selector()
                # Kept, not discarded: its frame is how a source with no native id (Android's
                # CDP) tells which WebView the block means (BE-0482).
                host_el = base.resolve_unique(active_driver.query(), host_sel)
                host_id = step.web.within.first_id()
                if host_id is None:
                    ok, reason = False, "web: within selector must specify an id"
                else:
                    # The inner steps run against a WebView driver; the active driver is
                    # passed explicitly, so control returns to `active_driver` for the
                    # steps after this block with no shared mutable state (BE-0172).
                    web_driver = WebContextDriver(bridge=source, webview_id=host_id)
                    # The inner steps run on a different driver, so its trees must not seed a
                    # native step's `before`: reset around the block on both sides (BE-0234). The
                    # screenshot reuse marker (BE-0407 Unit 1) is unaffected — the shutter always
                    # targets the native driver, web block or not, so the previous leaf step's
                    # `after.png` still describes the same screen this one is about to act on.
                    self.state.prev_after = None
                    try:
                        with source.session(host_id, host_el["frame"]):
                            failure = self.exec_steps(step.web.steps, web_driver)
                    finally:
                        self.state.prev_after = None
                    ok = failure is None
                    reason = failure or ""
        except (base.SelectorError, SubstitutedValueError) as e:
            ok, reason = False, str(e)
        except WebViewTransportError as e:
            # Caught here, because no layer below does: the inner handlers catch selector and
            # reachability errors only, and an escaping exception would discard every scenario's
            # result in the run, the ones already passed included (BE-0482).
            ok, reason = False, f"web: {e}"
        outcome.ok, outcome.reason = ok, reason
        outcome.duration_s = self.cfg.clock.now() - start
        # `active_driver`, not the inner `web_driver`: the query this drains is the `within`
        # resolution above, on the native driver, before the block ever switches context — the same
        # native-only surface `_handle_action`'s own drain covers (BE-0406 Unit 2b).
        self._drain_step_interruptions(active_driver, outcome)
        self._finish_outcome(step, active_driver, outcome)
        return None if outcome.ok else f"step {idx} ({kind}): {outcome.reason}"

    def _handle_app(
        self,
        step: Step,
        active_driver: base.Driver,
        idx: int,
        kind: str,
        outcome: StepOutcome,
        start: float,
    ) -> str | None:
        assert step.app is not None
        try:
            _require_bound_block(step.app.bundle_id, self.state.bindings, "app")
            bundle_id = interp.interpolate(step.app.bundle_id, self.state.bindings)
            active_driver.enter_app(bundle_id)
            # The inner steps read a different app's tree, so it must not seed a native step's
            # `before` — reset around the block on both sides, the same `web:` reason
            # (BE-0234 Unit 2).
            self.state.prev_after = None
            # `active_driver` is the *same* object throughout — unlike `web:`'s separate
            # `WebContextDriver`, `app:` reuses the native driver's full actuation surface, so
            # nesting (enter A, enter B, leave, leave) is the backend's own stack (the XCUITest
            # runner's, or the adb driver's `_app_stack`); this method's own nesting is just
            # recursion.
            try:
                failure = self.exec_steps(step.app.steps, active_driver)
            except BaseException:
                # Always try to leave, even when a nested step raised: a failing `app:` block must
                # not leave the device foregrounded on the wrong app for every step after it. A
                # leave failure here is logged rather than raised — the same restore-after-failure
                # reasoning `capability_suspended` uses (BE-0365) — because the nested step's own
                # exception (a `RunCancelled` included) is what the caller must see, not whatever
                # leaving the app raised on top of it.
                try:
                    active_driver.leave_app()
                except Exception as exc:  # noqa: BLE001  # the nested step's own exception is what the caller must see
                    _logger.warning(
                        "leaving app %r after a failure also failed: %s", bundle_id, exc
                    )
                self.state.prev_after = None
                raise
            active_driver.leave_app()
            self.state.prev_after = None
            ok, reason = failure is None, failure or ""
        except (base.SelectorError, base.UnsupportedAction) as e:
            ok, reason = False, str(e)
        outcome.ok, outcome.reason = ok, reason
        outcome.duration_s = self.cfg.clock.now() - start
        self._drain_step_interruptions(active_driver, outcome)
        self._finish_outcome(step, active_driver, outcome)
        return None if outcome.ok else f"step {idx} ({kind}): {outcome.reason}"

    def _seed_prev_after(
        self, active_driver: base.Driver, step_id: str, *, why: str, level: int
    ) -> bool:
        """Query `active_driver` into `self.state.prev_after`; return whether it succeeded.

        Best-effort: a connection/capability failure is logged at `level` and swallowed rather than
        raised, since every call site has a fallback for a `prev_after` that stays `None`.
        """
        try:
            self.state.prev_after = active_driver.query()
        except (ConnectionError, base.UnsupportedAction, OSError) as exc:
            _logger.log(level, "%s: %s (query failed: %s)", step_id, why, exc)
            return False
        self.state.total_reads += 1
        return True

    def _instant_captures(
        self,
        step: Step,
        kind: str,
        ok: bool,
        screen_changed: bool,
        active_driver: base.Driver,
    ) -> list[str]:
        """The per-step capture tokens for a step whose verdict is *ok*, ready for the sink."""
        fired = _collect_captures(
            self.cfg.scenario, step, kind, ok, screen_changed, self.cfg.capture
        )
        # Interval kinds are recorded scenario-wide (run_scenario), so only the
        # instant kinds are captured per step here. A `web` block captures against the native
        # `driver`, so it must read the active (web) tree here rather than let the native writer
        # fall back to a mismatched tree (BE-0234 Unit 2).
        instant = [t for t in fired if _kind_of(t) not in intervals.INTERVAL_KINDS]
        if active_driver is not self.cfg.driver:
            # A `web` block's post-step capture call always targets the native `self.cfg.driver` (a
            # `WebContextDriver` cannot screenshot), but `write_raw_tree` would then ask that native
            # driver for `last_raw_source()` — whatever adb/XCUITest read before this block began,
            # an unrelated backend entirely, next to this step's *web* `elements.json`. Drop the
            # request rather than pair the two: no artifact beats a mismatched one.
            instant = [t for t in instant if _kind_of(t) != "rawTree"]
        # `_handle_action` already started `screenshot.after` right after the action; re-taking it
        # would write the same path while that shot may still be in flight (BE-0407 Unit 2), and
        # leave a duplicate entry in the manifest. This also swallows a scenario's own request for
        # it (a bare `screenshot`, normalized in `_collect_captures`, or a `capturePolicy` rule's
        # `screenshot.after`) — that shutter already satisfied it, from a moment closer to the
        # action than the post-step capture could manage.
        return [t for t in instant if t != "screenshot.after"]

    # Genuinely long: the per-action dispatch on the deterministic run path. Splitting it carries
    # real behavioral risk, so it waits for a refactor of its own rather than riding a lint ceiling
    # (BE-0386).
    def _handle_action(  # noqa: C901, PLR0912, PLR0915
        self,
        step: Step,
        active_driver: base.Driver,
        idx: int,
        kind: str,
        outcome: StepOutcome,
        start: float,
    ) -> str | None:
        # The handler signature carries neither, so the recorder learns which step its next
        # exchange belongs to before the `http` handler runs (BE-0524).
        exchanges = current_recorder() if step.http is not None else None
        if exchanges is not None:
            exchanges.at(self.cfg.phase, idx)
        step_id = self._step_id(step, idx, self.target)
        # The report's baseline: the screen this step is about to act on, captured before it acts
        # (BE-0341). It requests only the screenshot, never a tree (BE-0407 Units 3-4): the
        # post-step call below always re-reads and rewrites `elements.json` unconditionally
        # (`_collect_captures` leads with `elements` on every step, success or failure, to the one
        # fixed filename), so a tree written here would be serialized, redacted, and scrubbed only
        # to be clobbered a moment later. The one path that never reaches that post-step call — a
        # step that fails resolving `handleSystemAlert`'s locale, below — writes its own tree
        # explicitly instead, since the baseline is the only capture that path gets.
        # Deliberately ahead of locale resolution below: this baseline depends only on the screen,
        # never on the step's own resolved fields, so a step that fails resolving them still gets it
        # — the run loop's report contract guarantees a pre-step baseline for every leaf step, a
        # failure at this point notwithstanding.
        pre_query_was_fresh = False
        # A `web` block's first nested step resets `prev_after` to `None` around the whole block
        # (BE-0234 Unit 2), so there is nothing to reuse for the `screenChanged` `before` below. A
        # fresh, correctly-targeted `active_driver.query()` here is worth its cost only when
        # `wants_screen_changed` will actually consume it — every later nested step, and every
        # native step, reuses `prev_after` from the previous step's post-step write for free, and
        # neither the interrupt guard nor anything else downstream reads this seed on its own (both
        # only look at `before`, which stays `None` without a screenChanged policy). Not gated on
        # `NullSink`: unlike the elements write BE-0407 dropped, the `before` fallback just below
        # queries regardless of what the sink captures, so skipping this seed under `NullSink` would
        # not save a read — it would only move it to that fallback and lose this one's retry.
        if (
            self.cfg.wants_screen_changed
            and self.state.prev_after is None
            and active_driver is not self.cfg.driver
        ):
            # On success this overlaps with the `before` fallback below, which reads the identical
            # unacted-on screen when `prev_after` is still unset — but on a *transient* web-bridge
            # failure it is what turns that into one retry instead of the fallback's query being the
            # only attempt: this failure is swallowed and logged, and the fallback below tries the
            # same read again. A persistently broken bridge still raises there, uncaught, exactly as
            # it would with no seed at all — this only ever buys one extra try.
            pre_query_was_fresh = self._seed_prev_after(
                active_driver,
                step_id,
                why="pre-step screenChanged seed skipped, web driver query failed",
                level=logging.DEBUG,
            )
        # An inline `rawTree` request stays on the post-step capture below, never on this baseline:
        # `write_raw_tree` persists the driver's *last* read, and the post-step call's always-on
        # `elements` token re-reads the tree on every step, so a dump taken here would describe the
        # pre-action read while the `elements.json` beside it describes the post-action one. Post-step
        # the two land together, where `capture()`'s own stable sort pairs them on the same read.
        # A copy of the previous step's `after.png` stands in for a fresh shot only where it is
        # sound (BE-0407 Unit 1, BE-0588). Where the proof needs this step's own first read, the
        # shot is deferred until that read, still ahead of any actuation.
        resolving = self._resolving_reads(active_driver)
        interrupts = self._interrupts()
        # Decided ahead of the baseline: a refused step reads its tree now, so it shoots now too.
        unrunnable: UnresolvedToken | SubstitutedValueError | None = None
        substituted = step
        try:
            _require_bound_step(step, self.state.bindings)
            substituted = _interp_step(step, self.state.bindings)
        except (UnresolvedToken, SubstitutedValueError) as exc:
            unrunnable = exc
        before_shot = self._before_capture(
            step_id, kind, resolving, outcome, unrunnable=unrunnable is not None
        )
        proof = self._proof_read(step, kind, before_shot, resolving, interrupts)
        # Before anything else can act, such as an interrupt's recovery.
        if proof is None:
            before_shot.ensure()
        # With ${...} tokens interpolated above, turn a `handleSystemAlert` naming a prompt and a
        # choice into the concrete button label this run's locale renders (BE-0320). Resolving
        # here rather than per action kind means nested steps — `if` / `forEach` branches and an
        # interrupt's recovery — all arrive already resolved, since they come back through here.
        # A locale the lookup does not cover leaves the step for its prompt's position rule
        # (BE-0445); for a prompt with none it fails this step loudly, like the blocks above,
        # rather than falling back to a guessed label.
        try:
            if unrunnable is not None:
                raise unrunnable
            interp_step = _resolve_system_alert(substituted, self.cfg.locale)
        except (UncoveredSystemAlertLocale, UnresolvedToken, SubstitutedValueError) as exc:
            before_shot.ensure()
            outcome.ok, outcome.reason = False, str(exc)
            outcome.duration_s = self.cfg.clock.now() - start
            # Drained here too: nothing can have actuated this early today (only the pre-step
            # baseline capture has run), but leaving the one early return as the single path that
            # skips the drain is how a record would later be stranded into the *next* step's
            # outcome, silently and only for this failure.
            drained = drain_actuations(active_driver, self.cfg.wall_offset_s)
            outcome.actuations, outcome.dropped_actuations = drained.records, drained.dropped
            # Drained for the same reason, one step further: the pre-step baseline capture just
            # above is itself an XCUITest query that can be interrupted, and this early return is
            # the only path out of the step that would otherwise leave the decline unread until
            # the next scenario's `setPolicy` wipes it (BE-0406 Unit 2b).
            self._drain_step_interruptions(active_driver, outcome)
            # This return skips the post-step capture entirely, so it is the one path that must
            # still write a tree itself (BE-0407 Unit 3 dropped it from the baseline above, on the
            # assumption that the post-step call always overwrites it). `elements.before`, matching
            # the baseline's own `screenshot.before`, so a viewer pairs the two rather than treating
            # this as a mismatched `web`-block pair. The tree is queried fresh, never a carried-over
            # `prev_after`, and `_before_capture` shoots fresh for every failure that lands here: a
            # locale one (only a `handleSystemAlert` step resolves a label), an unbound token, and
            # an invalid substituted value.
            # Either way a viewer pairs a screenshot and a tree of the same screen. A sink that reads
            # nothing must still pay nothing, so this whole write is skipped under a `NullSink`.
            # Unlike the pre-step seed above, nothing downstream re-reads for this path — the
            # post-step capture never runs — so a failed query here is the step's tree, lost for
            # good rather than merely deferred. Warn, matching the wait-timeout diagnostic's own
            # "disclose the lost evidence loudly" a few hundred lines down. `not isinstance(...,
            # NullSink)` short-circuits `_seed_prev_after` itself, so a sink that reads nothing
            # still pays nothing; gating on the call's own success, not just on `prev_after` being
            # set, matters because `_seed_prev_after` leaves a stale value in place when the query
            # fails, and writing that stale tree next to this step's fresh screenshot is the exact
            # mismatch this whole block exists to avoid.
            if not isinstance(self.cfg.sink, NullSink) and self._seed_prev_after(
                active_driver,
                step_id,
                why="step failed before acting and its element tree could not be captured",
                level=logging.WARNING,
            ):
                outcome.artifacts.extend(
                    self.cfg.sink.capture(
                        self.cfg.driver,
                        step_id,
                        ["elements.before"],
                        elements=self.state.prev_after,
                        elements_source=active_driver.name,
                    )
                )
            self._finish_outcome(step, active_driver, outcome)
            # The step keeps `before.png` (the pre-step baseline) and the tree just written above,
            # both describing the same pre-action screen. Nothing acted, so there is no post-action
            # state to record — adding an `after.png` later would pair pixels from then with a tree
            # from now.
            return f"step {idx} ({kind}): {outcome.reason}"
        # Read before the action: a `parseJson` may overwrite a variable one of its own `var`
        # tokens names, and the secret marking below needs the names it actually wrote (BE-0516).
        parse_json_names = (
            target_names(step.parse_json, self.state.bindings)
            if step.parse_json is not None
            else []
        )
        # `before` is needed only for a `screenChanged` policy. Reuse the previous step's
        # post-step tree when we have one (same device state — nothing actuated in between), so
        # the read drops to (near) zero across the scenario; only the first step, or a step after
        # one that took no read, reads a fresh `before` (BE-0234 Unit 2). `before_is_fresh` tracks
        # which case this was, for the interrupt guard below: a tree just read this iteration is
        # current, but `prev_after` is a snapshot from the *previous* step's boundary — valid for
        # BE-0234's "nothing we actuated in between" assumption, not proof against an interstitial
        # that appeared asynchronously since (a timer/network overlay), which is exactly the case
        # `interrupts` exists to catch.
        # Set when the step's own app is not in front before it acts (BE-0447): the step fails
        # without acting, the way a failed pre-act recovery short-circuits it below.
        front_failure: str | None = None
        before_is_fresh = False
        if not self.cfg.wants_screen_changed:
            before = None
        elif self.state.prev_after is not None:
            before = self.state.prev_after
            # A snapshot seeded by *this* step's own pre-step query above is current, not a
            # carried-over one from the previous step's boundary — recognized as fresh here too,
            # so the interrupt guard below skips its own redundant re-query of the same tree.
            before_is_fresh = pre_query_was_fresh
        else:
            try:
                before = active_driver.query()
            except base.AppNotInFront as exc:
                # Another member holds the screen (BE-0447). A screen action fails by name without
                # acting, as at the guard's read below; a step that reads fails on its own read, and
                # one that drives no screen (`foreground`, `background`, `http`) has nothing to aim.
                if kind in _SCREEN_ACTIONS:
                    front_failure = str(exc)
                before = None
            else:
                self.state.total_reads += 1
                before_is_fresh = True
        # A device-group member checks its app is in front before an action that resolves nothing,
        # whatever the capture and `interrupts` settings: otherwise a `tapPoint` lands on another
        # member's screen and, under a `NullSink` that never reads afterwards, passes. The read
        # doubles as `before` and the guard's tree when a `screenChanged` policy or `interrupts`
        # wants one; a target alone on its device never pays it.
        front_tree: list[base.Element] | None = None
        if (
            front_failure is None
            and not before_is_fresh
            and kind in _UNRESOLVED_ACTIONS
            and active_driver is self.cfg.driver
            and self._shares_device()
        ):
            try:
                front_tree = active_driver.query()
            except base.AppNotInFront as exc:
                front_failure = str(exc)
                before = None
            else:
                self.state.total_reads += 1
                if before is not None:
                    before, before_is_fresh = front_tree, True
        # A fresh interrupt guard per step (BE-0314), so its re-entrancy cap resets each step. A
        # bare act clears any interstitial up front — reusing `before` only when it is a tree just
        # read this iteration (zero extra cost); a carried-over `prev_after` snapshot, or no tree
        # at all, costs one extra query (paid only by interrupt-declaring scenarios) so the guard
        # checks the live screen rather than a possibly-stale one. A `wait` instead hooks the guard
        # into its own polling (`on_interrupt_poll` below), riding the poll tree at zero extra cost.
        # Only the step guard queries here; the recovery `steps` it runs go through `exec_steps`,
        # sharing the counter/outcomes/bindings like `if`'s branches.
        guard = (
            _InterruptGuard(
                interrupts,
                active_driver,
                self.cfg.network,
                self.state.bindings,
                self._run_recovery,
                scope=self._var_scope(),
            )
            if interrupts and not self.state.running_recovery
            else None
        )
        # The mid-wait TipKit dismiss rides the same poll hook, so a wait blocked behind a tip clears
        # it without a query of its own — and a step with no `interrupts` still gets the gate.
        tip_poll = _tip_poll_hook(
            active_driver,
            self.cfg.scenario,
            guard.observe if guard is not None else None,
        )
        # A `sleep` acts on nothing, so it has no screen to clear an interstitial from first.
        # A step already failed on its own app not being in front has nothing for the guard to clear.
        if guard is not None and kind not in ("wait", "sleep") and front_failure is None:
            # A tree already read for another reason is a plain read: it reports no alert.
            if (before is not None and before_is_fresh) or front_tree is not None:
                before_shot.ensure()
            # Re-baseline `before` from the settled post-recovery tree either way, so a cleared
            # interstitial's own screen change is not later misattributed to this step's action by
            # the `screenChanged` capture decision.
            if before is not None and before_is_fresh:
                before = guard.clear_before_act(before)
            elif front_tree is not None:
                guard.clear_before_act(front_tree)
            else:
                try:
                    # Resolving for every action, never only when `before.png` needs proving:
                    # whether an alert is answered before the action must not follow an evidence
                    # setting. An `assert` keeps the plain read, so a check changes nothing.
                    acts = kind in _ACTUATING and kind != "handle_system_alert"
                    before_read = guard.clear_before_act(
                        self._pre_act_read(
                            active_driver,
                            before_shot,
                            resolving if acts else None,
                            prove=proof == "guard",
                        )
                    )
                except base.AppNotInFront:
                    # Another device-group member holds the screen (BE-0447) — or, on Android, a
                    # system dialog the front check cannot attribute to this app — so there is
                    # nothing of this app's to clear. An action that resolves nothing never gets
                    # here: the pre-act read above already failed it. Any other step fails on its own
                    # read or resolve, and one that drives no screen (`foreground`, `background`)
                    # proceeds, so the verdict never hangs on whether a target declares `interrupts`.
                    # A carried-over `prev_after` is another moment's tree: compared against the
                    # post-step read below, that read would raise again, outside any step.
                    before = None
                else:
                    self.state.total_reads += 1
                    if before is not None:
                        before = before_read
        # A `for` wait records its poll timeline so a timeout is diagnosable from artifacts
        # (BE-0231 Unit 1); the alert_guard retry gets a fresh trace so the diagnostic reflects the
        # attempt that actually failed.
        wait_trace = WaitTrace() if kind == "wait" and interp_step.wait is not None else None
        # A wait blocks silently for its whole timeout; stream a "still waiting <condition>" line
        # so the run log shows what it is blocked on, live. Only when progress is wired.
        wait_tick: WaitTick | None = None
        if self.cfg.progress is not None and kind == "wait" and interp_step.wait is not None:
            desc = app_text(self.cfg.progress, describe_wait(interp_step.wait))
            phase_label = f"{self.cfg.phase} step" if self.cfg.phase else "step"
            prefix = f"{self.cfg.sid} · {phase_label} {idx + 1}"

            def wait_tick(remaining: float, _desc: str = desc, _prefix: str = prefix) -> None:
                assert self.cfg.progress is not None
                self.cfg.progress(f"{_prefix}: waiting {_desc} ({remaining:.0f}s left)")

        # Populated only when the reservation below actually pushes (a `prompt`/`choice`
        # `handleSystemAlert` step, guard on) — stays empty for the pre-act short-circuit branch,
        # so the merge below is a no-op there.
        reserved_alerts: list[AlertEvent] = []
        reserved_undeclared: list[UndeclaredInterruption] = []
        if not self.state.entry_alert_checked:
            self.state.entry_alert_checked = True
            if front_failure is None:
                self._clear_entry_alert(active_driver, step)
        # The label a `handleSystemAlert` step tapped, for `outcome.system_alert` (BE-0445).
        system_alert_taps: list[str] = []
        # Non-fatal notes the step's body left for the report, e.g. a `totp` wall-clock jump (BE-0474).
        step_warnings: list[str] = []
        # Evidence writes the step body queued until its secrets are registered (BE-0524).
        deferred_writes: list[Callable[[], None]] = []
        # Every frame a `websocket` step sent or received, for the secret registration below.
        websocket_log: list[dict[str, Any]] = []
        # Decided before the body runs: a secret-bearing step bounds what it saves (BE-0524).
        secret_bearing = step.websocket is not None and is_secret_bearing(
            step.websocket, self.state.derived
        )
        # The title its prompt must show, so the step never taps a look-alike prompt (Local Network
        # shares notifications' buttons) and the guard stays free to answer that one.
        system_alert_title = self._system_alert_title(step)
        if proof == "body" and resolving is not None:
            resolving.on_next_read = before_shot.prove
        else:
            before_shot.ensure()
        if front_failure is not None or (guard is not None and guard.failure is not None):
            before_shot.ensure()
            # The pre-act clear already decided the outcome (a recovery step failed, or the app is
            # behind another member's): skip the step's own action rather than poke a screen that
            # is broken or not this app's — symmetric with how a wait's `on_interrupt_poll` aborts
            # the poll instead of running on. The rest of the pipeline below (evidence capture,
            # outcome bookkeeping) still runs unchanged, exactly as it does for any other failed
            # step.
            ok, snapshot = False, None
            reason = front_failure or (guard.failure if guard is not None else None) or ""
            results: list[AssertionResult] = []
        else:

            def rerun_body(
                trace: WaitTrace | None,
            ) -> tuple[bool, str, list[AssertionResult], list[base.Element] | None]:
                # One more run of the body, for the TipKit retry and the alert retry. Neither re-arms
                # the mid-wait guard (no `alert_guard`), so one cleared blocker buys one more attempt;
                # resolving reads still carry it, since they keep no state a re-run could re-arm.
                if resolving is not None:
                    resolving.start_body()
                return _run_step_body(
                    active_driver,
                    interp_step,
                    kind,
                    self.cfg.clock,
                    self.cfg.network,
                    self.cfg.relaunch,
                    self.state.bindings,
                    self.cfg.control,
                    self.cfg.mailbox,
                    self._eval_ctx(),
                    wait_trace=trace,
                    selection=self.state.selection,
                    # The rerun arms no guard, so this list receives only a step-level `visual`
                    # capture's own banner dismissal (BE-0496), which belongs to this step too.
                    alerts=outcome.alerts,
                    system_alert_taps=system_alert_taps,
                    warnings=step_warnings,
                    system_alert_title=system_alert_title,
                    on_wait_tick=wait_tick,
                    transitions=self.cfg.transitions,
                    on_interrupt_poll=tip_poll,
                    cancelled=self.cfg.cancelled,
                    step_id=step_id,
                    step_index=idx,
                    channel=self.cfg.channel,
                    hide_markers=self.cfg.hide_markers,
                    resolving=resolving,
                    render_settle=self.cfg.render_settle,
                    cycle_settle=self.cfg.cycle_settle,
                    actuation_mark=self._actuation_mark(),
                    sink=self.cfg.sink,
                    artifacts=outcome.artifacts,
                    deferred_writes=deferred_writes,
                    websocket_log=websocket_log,
                    secret_bearing=secret_bearing,
                    mask_text=self.cfg.mask_text,
                )

            # Push the interruption monitor this step's own declared alert for the
            # duration of its own wait, restored below whether it passes, fails, or
            # raises — see `_reserve_declared_alert` for why (BE-0406 Unit 2b).
            reservation_pushed, pushed_alerts, pushed_undeclared = self._reserve_declared_alert(
                active_driver, step
            )
            reserved_alerts.extend(pushed_alerts)
            reserved_undeclared.extend(pushed_undeclared)
            # `setPolicy` clears the monitor's pending drain along with the policy it installs
            # (`InterruptionPolicyStore.setPolicy`) — harmless once per scenario, but the
            # reservation makes the restore below a *second* push inside this one step, which
            # would otherwise wipe whatever the reservation's own window recorded before the
            # step-end drain a few lines down ever reads it (BE-0406 Unit 2b review finding).
            # Captured here in the `finally`, before that restore, and merged into `outcome` after
            # `outcome.ok`/`outcome.reason` are (re)assigned below — merging any earlier would be
            # silently discarded by that assignment.
            if resolving is not None:
                resolving.start_body()
            try:
                ok, reason, results, snapshot = _run_step_body(
                    active_driver,
                    interp_step,
                    kind,
                    self.cfg.clock,
                    self.cfg.network,
                    self.cfg.relaunch,
                    self.state.bindings,
                    self.cfg.control,
                    self.cfg.mailbox,
                    self._eval_ctx(),
                    wait_trace=wait_trace,
                    selection=self.state.selection,
                    alert_guard=self.cfg.alert_guard,
                    alerts=outcome.alerts,
                    system_alert_taps=system_alert_taps,
                    warnings=step_warnings,
                    system_alert_title=system_alert_title,
                    on_wait_tick=wait_tick,
                    transitions=self.cfg.transitions,
                    on_interrupt_poll=tip_poll,
                    cancelled=self.cfg.cancelled,
                    step_id=step_id,
                    step_index=idx,
                    channel=self.cfg.channel,
                    hide_markers=self.cfg.hide_markers,
                    resolving=resolving,
                    exchanges=outcome.parallel_exchanges,
                    render_settle=self.cfg.render_settle,
                    cycle_settle=self.cfg.cycle_settle,
                    actuation_mark=self._actuation_mark(),
                    sink=self.cfg.sink,
                    artifacts=outcome.artifacts,
                    deferred_writes=deferred_writes,
                    websocket_log=websocket_log,
                    secret_bearing=secret_bearing,
                    mask_text=self.cfg.mask_text,
                )
                # Ahead of any retry below, which may act again.
                before_shot.ensure()
                if guard is not None and guard.failure is not None:
                    # A mid-wait recovery failure is a decided outcome — fail on it now rather than
                    # firing the end-of-step alert-guard dismiss/retry against the screen the failed
                    # recovery left, symmetric with the pre-act short-circuit above.
                    ok, reason = False, guard.failure
                else:
                    # The two end-of-step guards are checked in sequence, not as one `elif` ladder: a
                    # tip and a system alert can both be up, so a tip dismissed by the first must not
                    # consume the failure and leave the alert — the case the alert guard exists for —
                    # unhandled. Each still fires at most once per step, so a step's retries stay bounded
                    # at one per guard, and each is skipped once the step passes.
                    #
                    # A failed `handleSystemAlert` step is the one case the alert guard skips outright
                    # (BE-0406): `wait_for_system_alert` already drove this exact guard, reserved against
                    # this step's own selector, for the step's whole timeout — a second, unreserved probe
                    # here adds no coverage the mid-wait one lacked, and could tap the step's own alert
                    # through the guard's looser fallback policy. That would both decide, on the step's
                    # behalf, the very prompt it was placed to answer, and discard the specific reason
                    # (no alert / an unmatched alert / an ambiguous one) for the generic timeout a doomed
                    # retry against an now-cleared screen produces instead.
                    #
                    # A step answering by position (BE-0445) did not drive that guard: it waits without
                    # the gate, so here is the only place a failed one can learn what blocked the
                    # screen. Nothing it could tap is lost — the rule runs only under a language no
                    # guard rule can cover.
                    hsa = interp_step.handle_system_alert
                    guard_done = hsa is not None and hsa.role() is None
                    # The dismiss can refuse loudly: `AmbiguousSelector` on two dismiss regions, or
                    # `ElementNotTappable` when something covers the scrim itself — which is exactly the
                    # tip-plus-system-alert case below. `ElementNotTappable` is not a `SelectorError`
                    # (`_run_step_body`'s own net lists it separately), so both must be named here.
                    # Unlike the mid-wait call, which raises inside that net, this one sits outside every
                    # `try`: an escape would unwind past `run_scenario` and abort the *whole run*,
                    # discarding the verdicts of every scenario that already passed. Convert it to this
                    # step's failure, which is what a refused actuation means everywhere else.
                    tip_cleared = False
                    # Only a step that drives or reads the screen can have been blocked by a tip, so
                    # the retry is limited to those kinds. Every other kind either repeats a side
                    # effect that has to happen exactly once — an `http` request, a `parallel` batch,
                    # a `websocket` frame, a `push`, an app restart (BE-0522, BE-0533) — or never
                    # read the screen it would be retried against.
                    resendable = kind in _SCREEN_ACTIONS or kind in (
                        "wait",
                        "assert_",
                        "handle_system_alert",
                    )
                    if not ok and resendable:
                        try:
                            tip_cleared = _dismiss_blocking_tip(active_driver, self.cfg.scenario)
                        except (base.SelectorError, base.ElementNotTappable) as exc:
                            ok, reason = False, str(exc)
                            # Skip the alert guard too: the driver refused to act on this screen, so
                            # poking it again would be reacting to a state nothing has resolved.
                            guard_done = True
                    if tip_cleared:
                        # A TipKit tip hides what it covers from the tree, so the step it blocked failed
                        # as `ElementNotFound` as readily as `ElementNotTappable` — either way the target
                        # was unreachable for a reason this one dismiss just cleared, so it gets one more
                        # shot. Reached only when a tip was actually dismissed, so a step that failed for
                        # any other reason still fails on its first attempt, with no retry to mask it.
                        wait_trace = WaitTrace() if wait_trace is not None else None
                        ok, reason, results, snapshot = rerun_body(wait_trace)
                    # Re-read `guard.failure`: the tip retry above runs a whole step body, whose own
                    # mid-wait interrupt recovery can newly fail — and that is a decided outcome, so it
                    # must not be followed by an alert dismiss against the screen it left.
                    if guard is not None and guard.failure is not None:
                        ok, reason = False, guard.failure
                    elif not ok and resendable and not guard_done and resolving is not None:
                        # The narrowed retry (BE-0461 Unit 5): at most one per step, here and never
                        # inside the body, so the TipKit retry's second run cannot spend another.
                        hsa_by_position = hsa is not None and hsa.role() is not None
                        if kind == "assert_" or hsa_by_position or resolving.refused:
                            answered_before = resolving.answered
                            recovery = resolving.read("true", force_check=True, keep=False)
                            note = resolving.note(recovery)
                            # The body's own read answering an alert that is gone by now licenses the
                            # retry as much as this read's own answer does.
                            if recovery.drained.tapped or recovery.withheld or answered_before:
                                self._settle(active_driver)
                                wait_trace = WaitTrace() if wait_trace is not None else None
                                ok, reason, results, snapshot = rerun_body(wait_trace)
                            if not ok and note and note not in reason:
                                reason = f"{reason} \u2014 {note}"
                # A failure inside an interrupt's own recovery `steps` fails the step loudly, rather
                # than being swallowed while the run continues against a screen the recovery left
                # broken (determinism first). It overrides a step that otherwise passed — this is the
                # wait path's version of the pre-act short-circuit above (guard.failure can newly
                # become True during `_run_step_body`'s `on_interrupt_poll` calls).
                if guard is not None and guard.failure is not None:
                    ok, reason = False, guard.failure
            finally:
                if reservation_pushed:
                    # Extends rather than replaces: `pushed_alerts`/`pushed_undeclared` above are
                    # whatever the reservation's own push-time drain already caught, and this drain
                    # covers everything since — both windows belong to this one step.
                    drained_reservation = drain_interruptions(active_driver)
                    reserved_alerts.extend(drained_reservation.alerts)
                    reserved_undeclared.extend(drained_reservation.undeclared)
                    push_interruption_policy(active_driver, self.cfg.alert_guard)
        outcome.ok, outcome.reason, outcome.assertion_results = ok, reason, results
        outcome.duration_s = self.cfg.clock.now() - start
        if kind in _ACTUATING:
            self._mark_actuation(start)
        if reserved_alerts or reserved_undeclared:
            outcome.alerts.extend(reserved_alerts)
            if reserved_undeclared:
                outcome.ok = False
                note = undeclared_interruption_note(reserved_undeclared)
                outcome.reason = f"{outcome.reason} \u2014 {note}" if outcome.reason else note
        # A banner sitting on screen with nothing interacting with it never reaches the
        # interruption monitor drained below (BE-0416 Unit 8) — cleared here, against the native
        # driver the shutter below actually captures, so it never reaches `after.png` or a
        # visual-regression comparison built from it. Ahead of the drains just below, not after:
        # the swipe this performs is itself an actuation, and this step's own `drain_actuations`
        # call is what has to carry it — after the drain, it would silently miss this step's
        # outcome and surface as a phantom actuation on whichever step runs next.
        banner_swept = _sweep_notification_banner(
            self.cfg.driver, self.cfg.clock, self.cfg.alert_guard, self.state
        )
        if banner_swept is not None:
            outcome.alerts.append(banner_swept)

        # What the driver actually did to the screen during this step. Drained once, after the body has
        # finished, rather than per attempt: when the alert guard dismissed a prompt and retried, both
        # attempts really happened to the device and belong on this step in the order they occurred —
        # as does the guard's own dismissing tap, on the step it interrupted. `active_driver`, not
        # `cfg.driver`, because a step inside a `web` block actuates the WebView driver — but the
        # banner sweep just above always acts on `cfg.driver` regardless, so a `web`-block step also
        # drains that native log, or the sweep's own swipe would be stranded there until a later
        # native step drains it as a phantom actuation of its own (BE-0416 Unit 8). The sweep's own
        # record is appended last, not prepended: it is the one thing in this step that actuates
        # after the body itself, so it belongs after everything `active_driver` just recorded.
        drained = drain_actuations(active_driver, self.cfg.wall_offset_s)
        if active_driver is not self.cfg.driver:
            swept = drain_actuations(self.cfg.driver, self.cfg.wall_offset_s)
            drained = replace(
                drained,
                records=drained.records + swept.records,
                dropped=drained.dropped + swept.dropped,
            )
        outcome.actuations, outcome.dropped_actuations = drained.records, drained.dropped
        # A prompt the backend answered or declined while it was interrupting one of this step's own
        # interactions. Drained beside the actuations, and for the same reason: it really happened to
        # the device during this step, so it belongs on this step's outcome rather than nowhere.
        self._drain_step_interruptions(active_driver, outcome)
        if active_driver is not self.cfg.driver:
            # The sweep's own swipe can itself be interrupted (Unit 4's banner branch fires on any
            # native interaction, the sweep's included) — draining only `active_driver` would miss
            # that `AlertEvent` here, the same way it would have missed the actuation above.
            # `_drain_step_interruptions` extends `outcome` rather than replacing it, so calling it
            # again for the native driver composes with what `active_driver` already contributed.
            self._drain_step_interruptions(self.cfg.driver, outcome)
        # A banner the native driver swiped away before one of this step's gestures (BE-0496). From
        # `cfg.driver`, never `active_driver`: a `web`-block step's WebView driver clears no banner,
        # and the native store it would otherwise skip outlives the step, so the record would surface
        # on whichever native step drained next.
        outcome.alerts.extend(drain_banner_dismissals(self.cfg.driver))

        # The post-action shutter, taken here rather than down with the rest of the post-step
        # capture. Every step records `after.png` (the capture call below drops `screenshot.after`
        # from its own list, so no token list is needed yet; any other screenshot modifier a rule
        # asks for writes its own filename and stays there). Taking it here puts it ahead of the
        # three consumers that can force a tree read between this point and that call — a
        # `screenChanged` policy's `before` comparison, a `for`-wait timeout diagnostic, and
        # `extract` — where a read costs ~2.4s on adb; shooting after one of those would leave the
        # tree the older half of the pair by that whole read.
        #
        # It is not the first read on a *non-mutating* step, and cannot be: `assert` and `wait`
        # already queried a tree to evaluate themselves, and the runner reuses it rather than paying
        # a second identical query (BE-0259, `_run_step_body`'s `snapshot` seeding `_ScreenRead`
        # below). Such a step's `elements.json` therefore predates its `after.png` by this shutter's
        # own latency — a `wait for` that returns the instant its target appears can pair a tree read
        # mid-transition with pixels a moment later. Dropping the seed here would swap that for the
        # opposite skew and a full tree read per `assert`/`wait` step, so the reuse stays and the
        # guarantee is stated for what it is: the shutter's *start* leads every consumer downstream
        # of it.
        #
        # Its start, not its completion, because the shot is begun here and joined at the end of this
        # step so the post-step tree read runs inside it (BE-0407 Unit 2). What that buys is that the
        # tree no longer waits behind the shot: it starts at the action rather than after the round
        # trip. What it costs is the fixed *direction* of the skew above — the pixels can now be up
        # to the shot's own latency *newer* than the tree. In the other direction the separation is
        # whatever the post-step read costs, an `extract` settle poll included, exactly as before. So
        # a consumer added between here and the post-step capture may rely on neither the order nor a
        # small bound.
        #
        # Only a backend that says its channel admits a second call in flight defers at all — adb
        # does, XCUITest does not (see `base.BackgroundScreenshotProvider`) — so on every other
        # backend the shot both starts and completes right here, order intact.
        after_shot: list[Artifact] = []
        body_completed = False
        finish_after_shot = start_after_screenshot(self.cfg.sink, self.cfg.driver, step_id)
        try:
            # The post-step read is lazy (BE-0234 Unit 2): `.get()` reads (once) only where a
            # consumer needs the tree, so a step with no consumer under a NullSink never reads. A
            # non-mutating step (`assert`/`wait`) hands back the tree it already settled on, so the
            # read reuses that snapshot rather than issuing a second identical query (BE-0259);
            # `snapshot` is None for mutating/tree-less steps, restoring the fresh post-step read.
            #
            # An `extract` on this step consumes the read, so it must observe a value that has stopped
            # propagating, not whichever one the single read caught (BE-0299 Unit 3). Gated on
            # `outcome.ok`, matching where the extract actually runs (below), so a failed step never
            # pays the poll for a value it will not read. A mutating step (or `wait until: request`,
            # which hands back no tree) has no seed, so the property-aware read is deferred into
            # `_ScreenRead` and fires only when a consumer needs the tree; `partial` binds this step's
            # driver/extracts now, not a later iteration's. A seeded non-mutating step cannot poll
            # there — the seed short-circuits `.get()` — so it is refined here, at that earlier read
            # site, before `_ScreenRead` reuses it (keeping `queried` False for it).
            read: Callable[[], list[base.Element]] | None = None
            # The page reads the extract settle agreed on, so a `css` extract binds the settled value.
            ext_css: CssReads = {}
            if outcome.ok and interp_step.extract:
                if snapshot is None:
                    # A mutating step: the extract read must postdate this step's actuation by the
                    # backend's read lag (BE-0332 Unit 1). The one thing that can still actuate
                    # between the step body returning and here is the banner sweep (BE-0416 Unit 8),
                    # which also spends up to its own clearance timeout confirming the banner gone —
                    # so `now` postdates the later of the two, whichever one actually ran, and the
                    # barrier this bounds only ever moves later, never earlier. Bound into the
                    # deferred read so it is measured from that point, not from whenever
                    # `_ScreenRead` later fires.
                    actuated_at = self.cfg.clock.now()
                    read = partial(
                        _settle_extract_read,
                        active_driver,
                        interp_step.extract,
                        self.cfg.clock,
                        actuated_at=actuated_at,
                        css_into=ext_css,
                    )
                else:
                    # A seeded (non-mutating) step did not actuate, so it has no actuation to postdate.
                    snapshot = _settle_extract_read(
                        active_driver,
                        interp_step.extract,
                        self.cfg.clock,
                        initial=snapshot,
                        css_into=ext_css,
                    )
            screen = _ScreenRead(active_driver, seed=snapshot, read=read)
            try:
                screen_changed = before is not None and base.page_layer(
                    screen.get()
                ) != base.page_layer(before)
            except base.AppNotInFront as exc:
                # Another member holds the screen now, so it did change. As at the evidence read
                # below, a step that acted on the screen fails here; so does one with an `extract`,
                # which would otherwise re-read this same screen outside any step. A step that
                # drives no screen (`http`, `background`) only lost a tree it never needed.
                screen_changed = True
                if outcome.ok and (kind in _SCREEN_ACTIONS or interp_step.extract):
                    outcome.ok, outcome.reason = False, str(exc)

            # An unconditional first-wait diagnostic on a `for`-wait timeout: capturePolicy may not
            # request an element dump on failure, so without this the timeout leaves no evidence to
            # decide which cause fired (BE-0231 Unit 1). Deterministic, no LLM (prime directive 1).
            # `polls > 0` fires only after a `for`-wait ran (only that branch records the trace), so
            # the trigger is a structural fact, not the wording of the timeout message.
            # A `renderSettled` wait is recorded whatever its outcome, so a pass that spent the onset
            # cap shows too (BE-0547). It reads no tree, so none is read for the record. A `settled`
            # wait never fails, so what marks it as worth recording is that holding still did not end
            # it (BE-0562).
            render_wait = wait_trace is not None and wait_trace.render
            settle_wait = wait_trace is not None and wait_trace.settle
            if (
                wait_trace is not None
                and wait_trace.polls > 0
                and (render_wait or (wait_trace.closed_by != "quiet" if settle_wait else not ok))
            ):
                try:
                    art = self.cfg.sink.wait_diagnostic(
                        step_id,
                        trace=wait_trace,
                        elements=[] if render_wait or settle_wait else screen.get(),
                    )
                except (OSError, base.AppNotInFront) as exc:
                    # Best-effort evidence (another device-group member in front leaves no tree of
                    # this app's to show): a disk/permission failure writing the diagnostic must not
                    # mask the real timeout with an I/O traceback — keep the timeout as the failure and
                    # disclose the lost evidence loudly. A genuine bug (e.g. a redaction error) still
                    # surfaces rather than being swallowed here.
                    _logger.warning("dropping wait-timeout diagnostic: %s", exc)
                else:
                    if art is not None:
                        outcome.artifacts.append(art)

            if outcome.ok and interp_step.extract:
                ext_ok, ext_reason = _run_extract(
                    screen.get(), interp_step.extract, self.state.bindings, ext_css
                )
                if not ext_ok:
                    outcome.ok, outcome.reason = False, ext_reason

            # Read the produced value back out of the bindings the handler just wrote, so the run's
            # record shows which value this step actually used (BE-0377). Evidence only — the verdict is
            # unchanged either way.
            if outcome.ok and interp_step.generate is not None:
                outcome.generated = self.state.bindings.get(f"vars.{interp_step.generate.into.var}")
            # Registered here, before the post-step capture below writes this step's own evidence,
            # so that capture — and the report row built from `generated` — already masks a value
            # derived from a secret (BE-0472). `step`, not `interp_step`, is read for the tokens:
            # the written form is what says whether an input was a secret. Not gated on
            # `outcome.ok`: a check that fails the step after the handler wrote leaves the value in
            # `bindings` all the same, so a security control cannot skip it.
            if step.eval_ is not None:
                produced = record_eval(
                    step.eval_, self.state.bindings, self.state.derived, completed=outcome.ok
                )
                if outcome.ok:
                    outcome.generated = produced
            # A value that can grant access is flagged unquotable whatever its inputs were (BE-0541):
            # a message's code, or a generated one-time password. No secret input is needed here.
            self._flag_access_values(step, completed=outcome.ok)
            # Marked before the capture for the same reason. Unlike `eval`, the values are not
            # recorded on the outcome: they are often read out of a response no mask knows, such as
            # a login token.
            if step.parse_json is not None:
                record_parse_json(
                    step.parse_json,
                    parse_json_names,
                    self.state.bindings,
                    self.state.derived,
                    completed=outcome.ok,
                )
            # Marked before the capture too: a token a secret-bearing request received must be
            # masked in this step's own evidence and the exchange the pipeline writes (BE-0524).
            if step.websocket is not None:
                record_websocket_secret(
                    step.websocket,
                    websocket_log,
                    self.state.bindings,
                    self.state.derived,
                    completed=outcome.ok,
                )
            # The evidence file is written only now, so it is masked with the token just registered.
            # A cancelled run unwinds past this and writes none, which fails closed.
            for write in deferred_writes:
                write()
            deferred_writes.clear()
            if step.http is not None:
                record_http_secret(
                    step.http,
                    exchanges.latest(self.cfg.phase, idx) if exchanges is not None else None,
                    self.state.bindings,
                    self.state.derived,
                    completed=outcome.ok,
                    events=(
                        exchanges.latest_stream(self.cfg.phase, idx)
                        if exchanges is not None
                        else None
                    ),
                )

            # Evidence only, recorded whatever the verdict: `ok` and `reason` never see it, so a
            # passing step carries no failure text (BE-0474).
            outcome.warnings = (*step_warnings, *drain_channel_notes(active_driver))

            # Which button a `handleSystemAlert` step tapped and why (BE-0445), so a run under a
            # language the label table does not cover still shows what its position rule landed on.
            # Recorded on a failed step too: a step that tapped and then failed on a later check is
            # exactly where a reader needs to know what was pressed.
            if system_alert_taps and step.handle_system_alert is not None:
                outcome.system_alert = SystemAlertTap(
                    label=system_alert_taps[-1],
                    rule=_system_alert_rule(step.handle_system_alert, interp_step, self.cfg.locale),
                )

            # This call records the post-action *tree*: `_collect_captures` always leads with
            # `elements`, so every step keeps one whatever the scenario asked for. The screenshot
            # half is not on that list — `_handle_action` started `screenshot.after` right after
            # the action, and the `instant` filter below drops the token. `elements.json` has one fixed
            # name, so this write replaces the pre-step baseline's pre-action tree.
            # `screenshot.before` is excluded for the mirror-image reason (BE-0341): the baseline
            # above wrote that file from the true pre-action state, so re-taking it here would
            # silently mislabel a post-action pixel as `before.png`.
            instant = self._instant_captures(step, kind, outcome.ok, screen_changed, active_driver)
            # The tree read goes through `screen.get()` rather than being left to the sink's own writer
            # (`write_elements`, when `elements=None`): a read issued inside the sink is invisible to
            # `_ScreenRead`, so it is neither counted in `total_reads` nor carried into `prev_after` —
            # and the next step's pre-step baseline, finding `prev_after` unset, pays a second read for
            # the same screen. Routing it here costs one read per step instead of two, the reuse
            # BE-0234 Unit 2 is built on (~2.4s per read on adb). A sink that writes nothing must still
            # pay nothing, hence the `NullSink` guard the pre-step baseline uses too.
            writes_elements = any(_kind_of(t) == "elements" for t in instant) and not isinstance(
                self.cfg.sink, NullSink
            )
            try:
                els = (
                    screen.get()
                    if active_driver is not self.cfg.driver or writes_elements
                    else screen.cached
                )
            except base.AppNotInFront as exc:
                # This app is no longer in front: another device-group member holds the screen
                # (BE-0447), so its tree is not this step's and the screenshot stands alone. A
                # screen action that passed fails here: it handed the screen to another app, and a
                # device group switches apps only through an explicit `foreground`. A step that
                # drives no screen (`http`, `setClipboard`, `background`) keeps its verdict.
                els = None
                if outcome.ok and kind in _SCREEN_ACTIONS:
                    outcome.ok, outcome.reason = False, str(exc)
                    # The captures were chosen for a passing step; choose again so an
                    # `on: { result: failure }` rule fires on the failure this read just found.
                    instant = self._instant_captures(
                        step, kind, False, screen_changed, active_driver
                    )
                # `rawTree` would persist that same other app's read, so it goes with `elements`.
                instant = [t for t in instant if _kind_of(t) not in ("elements", "rawTree")]
            outcome.artifacts.extend(
                self.cfg.sink.capture(
                    self.cfg.driver,
                    step_id,
                    instant,
                    elements=els,
                    elements_source=active_driver.name,
                )
            )
            body_completed = True
        finally:
            # In a `finally` so a pending shot can never outlive the step that took it and land while
            # the *next* step is actuating — the pixels would then show a screen this step never saw.
            # It is also what keeps `after.png`'s bytes on the path where the step body raises, which
            # the synchronous shutter got for free by running before any of it. The artifact *record*
            # is not kept there, and does not need to be: the outcome carrying it is discarded with
            # the step either way.
            try:
                after_shot = finish_after_shot()
            except Exception as exc:
                # A device that vanished mid-step fails the read and then fails the shot against the
                # same device. Raising here would report the shot's symptom in place of the read's
                # cause, so on a step already failing the lost evidence is disclosed loudly instead —
                # the same trade the wait-timeout diagnostic makes a few lines up. With the body
                # through, the shot's own failure is the step's, exactly as the synchronous one was.
                # A local flag, not `sys.exception()`: that reports whatever exception the *thread*
                # is handling, which would also answer "something failed" for a caller that ran this
                # step from inside its own `except` — none does today, and this cannot start to.
                if body_completed:
                    raise
                _logger.warning("dropping this step's after.png: capture failed: %s", exc)
        outcome.artifacts.extend(after_shot)
        # Remembered for the *next* step's pre-step baseline to reuse as its `before.png` (BE-0407
        # Unit 1) instead of a fresh screenshot — `None` when nothing was actually written (a
        # `NullSink`), so a step with no evidence never looks like it has a file to reuse. Selected
        # by `kind`, not position, so a sink returning something other than one screenshot for this
        # request could never feed the wrong artifact into the next step's reuse.
        self.state.prev_after_screenshot = next(
            (a for a in after_shot if a.kind == "screenshot"), None
        )
        if screen.queried:
            self.state.total_reads += 1
        # Seed the next step's `before` only with a tree we actually read; if we skipped the
        # read, the next `before` reads fresh (BE-0234 Unit 2).
        self.state.prev_after = screen.cached

        self._finish_outcome(step, active_driver, outcome)
        return None if outcome.ok else f"step {idx} ({kind}): {outcome.reason}"
