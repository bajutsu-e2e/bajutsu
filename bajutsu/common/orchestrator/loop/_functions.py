"""Run one scenario's steps to a verdict — the deterministic core of `run`."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, replace
from typing import Any, cast

from bajutsu.common import assertions
from bajutsu.common.assertions import AssertionResult, EvalContext, VarScope, VisualContext
from bajutsu.common.cancellation import (
    CANCELLED_FAILURE,
    CancelSource,
    RunCancelled,
    cancelled_teardown_seconds,
    grace_seconds,
    not_cancelled,
)
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers import base, tracing
from bajutsu.common.drivers.actuation import Actuation
from bajutsu.common.drivers.webview import DomSource
from bajutsu.common.evidence import Artifact, EvidenceSink, NullSink, intervals
from bajutsu.common.evidence.core import DroppedCaptureSink
from bajutsu.common.evidence.network import (
    Collector,
    InAppCapability,
    TransitionSource,
    _no_transitions,
)
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.mailbox import UnknownNewestError, extract_value, select
from bajutsu.common.orchestrator.actions import _do_action, handle_system_alert_selector
from bajutsu.common.orchestrator.actions.handlers.http import _do_http
from bajutsu.common.orchestrator.actions.handlers.parallel import _do_parallel
from bajutsu.common.orchestrator.actions.handlers.scroll import render_settle_scope
from bajutsu.common.orchestrator.actions.handlers.totp import generator_key
from bajutsu.common.orchestrator.actions.handlers.websocket import _do_websocket, bound_entries
from bajutsu.common.orchestrator.control_channel import (
    ControlChannelError,
    capability_suspended,
    replace_stub_table,
)
from bajutsu.common.orchestrator.css_target import css_matches
from bajutsu.common.orchestrator.evidence_rules import (
    CssReads,
    _extract_stable_key,
    requested_intervals,
)
from bajutsu.common.orchestrator.substitution import (
    SubstitutedValueError,
    _interp_asserts,
    _unbound_assert_names,
    _unbound_asserts,
    _unbound_problem,
    validate_substituted,
)
from bajutsu.common.orchestrator.types import (
    DEFAULT_ALERT_POLL_INTERVAL,
    AlertEvent,
    AlertGuardConfig,
    AlertTitleCheck,
    Clock,
    DerivedSecrets,
    DeviceControl,
    MailboxReader,
    MailboxTimeout,
    NetworkSource,
    ParallelExchange,
    ProgressFn,
    RealClock,
    RelaunchFn,
    RunResult,
    SelectionState,
    SkippedCapture,
    StepGate,
    StepOutcome,
    TargetRuntime,
    UndeclaredInterruption,
    WallClock,
    _no_network,
    channel_degraded,
    drain_actuations,
    drain_banner_dismissals,
    drain_channel_notes,
    drain_interruptions,
    drain_page_events,
    scenario_slug,
    undeclared_interruption_note,
)
from bajutsu.common.orchestrator.types.pumping_clock import PumpingClock
from bajutsu.common.orchestrator.waits import (
    ActuationMark,
    ResolvingReads,
    WaitTick,
    WaitTrace,
    _adaptive_sleep,
    _timeout_floor,
    _wait,
    records_note,
    settle_after_alert_dismiss,
    wait_for_system_alert,
)
from bajutsu.common.run_identity.step_chain import ScenarioChainEmitter
from bajutsu.common.scenario import (
    Assertion,
    CleanupRule,
    CycleSettle,
    ElementSelector,
    Email,
    Extract,
    ForEach,
    If,
    Interrupt,
    RenderSettle,
    Scenario,
    Step,
    While,
    find_tag,
    interp,
)
from bajutsu.common.scenario.models.actions import Otp, Totp
from bajutsu.common.scenario.models.posture import DEFAULT_POSTURE_STRATEGY
from bajutsu.common.scenario.step_walk import nested_steps
from bajutsu.common.totp import TOTP_PERIOD_SECONDS

from ._emitting_outcomes import _EmittingOutcomes
from ._loop_config import _LoopConfig
from ._shared import _ExecSteps, _logger, _with_attributes, raise_on_invalid_css
from ._step_counter import _StepCounter
from .app_crash_latches import AppCrashLatches
from .failure_evidence import keep_failure_evidence
from .internal_errors import InternalErrors
from .step_loop_state import StepLoopState
from .target_roster import MemberStatus, TargetRoster

# BE-0572: what a result that did not pass says about a webcam clip whose first frame never arrived,
# the counterpart of the screen recording's stalled-start note (BE-0520). It states the observation
# only; the assertions alone decide the verdict.
STALLED_WEBCAM_NOTE = "the webcam recording never confirmed it started; the camera may not have been delivering frames"
# How often `email` re-polls the mailbox. Unlike the UI's 50 ms `_POLL`, each tick opens a mail
# connection and logs in, which a (often rate-limited) server should see only about once a second.
_EMAIL_POLL = 1.0
# How often a `sleep` step looks up from its pause to notice a cancelled run.
_SLEEP_SLICE = 0.25


# Assertion kinds whose result a tree re-read cannot change: the clipboard and screenshot are read
# once, a variable changes only through a step (`var`), and the network kinds have their own
# `wait until: request`. Waiting on one of these would
# only idle to the deadline, so the poll stops as soon as every *still-failing* assertion is one of
# them. Any other (tree-derived) kind — value / label / exists / count / state / golden, and any
# future UI kind — keeps the wait, which is the read-race this poll exists to close.
_READ_ONCE_KINDS = frozenset(
    {
        "clipboard",
        "visual",
        "request",
        "responseSchema",
        "requestSequence",
        "event",
        "var",
        "streamEvents",
    }
)

# Mid-wait TipKit dismisses allowed within one step, for the same reason as the two ceilings above.
# TipKit dismisses on its own rules, so "the scrim tap did not clear the tip" is a state the guard has
# to survive rather than one it can rule out. Unbounded, a guarded wait would then synthesize a tap
# every tick for its whole timeout, each recorded as an actuation, and land one on whatever is
# underneath the moment the tip finally closes on its own. Bounded, "the dismiss didn't take" degrades
# to the step's ordinary failure or timeout, exactly as a mis-set `interrupts` entry does. One hook is
# built per step and shared by both retries, so the total per step is this plus the end-of-step
# dismiss's own single attempt — the same composition the alert guard already documents for
# _GUARD_MAX_ATTEMPTS.
_TIP_MAX_DISMISSES = 2


def _fail_reason(results: list[AssertionResult]) -> str:
    return "; ".join(r.reason for r in results if not r.ok)


def _poll_asserts(
    driver: base.Driver,
    asserts: list[Assertion],
    network: NetworkSource,
    clock: Clock,
    *,
    ctx: EvalContext,
    cancelled: CancelSource = not_cancelled,
) -> tuple[list[AssertionResult], list[base.Element]]:
    """Evaluate `asserts` as a condition wait: re-read the tree until it passes or the deadline.

    Polling `query()` until `passed()` — bounded by a wall-clock deadline, never a fixed sleep — is
    what keeps a fast read (the resident channel, ~0.1s) no more flaky than a slow one (`uiautomator
    dump`, ~2.4s, which incidentally waited out an action's async-mirrored value: a value an action
    mirrors into the tree can land a beat after the action returns, as Compose recomposes the
    `content-desc` asynchronously). The wait budget is the lane's wait floor
    (`BAJUTSU_MIN_WAIT_TIMEOUT`), the same knob every other condition wait honors — so it is zero
    (a single read, today's behavior) on lanes that don't set it, and the Android e2e lane's 15s
    where the race lives. Only the UI tree goes stale, so only it is re-read; the caller takes the
    screenshot and reads the clipboard once, and the poll ends the moment nothing a tree re-read
    could fix is still failing (`_READ_ONCE_KINDS`).

    Returns the final results and the last tree read, so a step-level caller can reuse that settled
    tree as its `after` snapshot instead of re-querying (BE-0299 Unit 1 / BE-0259).

    `cancelled` (BE-0370) raises `RunCancelled` out of the poll, like every other condition wait, once
    the results are in — so an `assert` already satisfied on that poll still passes.
    """
    deadline = clock.now() + _timeout_floor()
    while True:
        t0 = clock.now()
        tree = driver.query()
        # An `attribute` assertion's element is read beside each tree, never once up front: the
        # attributes it targets (`data-state`, `aria-busy`) settle a beat after an action (BE-0466).
        tick_ctx = _with_attributes(ctx, driver, asserts)
        results = assertions.evaluate(tree, asserts, network(), ctx=tick_ctx)
        if assertions.passed(results) or clock.now() >= deadline:
            return results, tree
        if cancelled():
            raise RunCancelled
        if all(r.ok or r.kind in _READ_ONCE_KINDS for r in results):
            return results, tree  # only read-once assertions are left failing; a re-read can't help
        _adaptive_sleep(clock, t0)


def _evaluate_expect(
    driver: base.Driver,
    expect: list[Assertion],
    network: NetworkSource,
    clock: Clock,
    *,
    ctx: EvalContext,
    expect_actuations: list[Actuation],
    wall_offset_s: float,
    control: DeviceControl | None = None,
    channel: Collector | None = None,
    hide_markers: bool = False,
    cancelled: CancelSource = not_cancelled,
    target_runtimes: Mapping[str, TargetRuntime] | None = None,
    primary_target: str = "",
    expect_alerts: list[AlertEvent] | None = None,
    scope: VarScope | None = None,
) -> tuple[list[AssertionResult], int]:
    """Evaluate the trailing `expect` block as a condition wait (BE-0245), via `_poll_asserts`.

    Entries are grouped by the target each names (BE-0428) and polled once per referenced target,
    against that target's own driver and network source — one condition wait per target rather than
    one per entry, so two assertions on the same target still settle together the way they do
    today. The results merge back in the scenario's own declared order, so a reader of
    `expect_results` sees the block as it was written rather than regrouped.

    The pre-poll setup a `visual` or `clipboard` entry needs — clearing a notification banner,
    shooting the actual screenshot, reading the pasteboard — runs once per referenced target here
    too, against that target's own driver/context/control, rather than once up front against the
    primary's: a `visual` entry naming a second target would otherwise read a screenshot that was
    never captured, and a `clipboard` entry naming it would read the wrong device's pasteboard.
    `control`/`channel`/`hide_markers`/`cancelled` describe the *primary* target only, exactly like
    `driver`/`network`/`ctx`; a referenced `TargetRuntime` supplies its own `driver`/`ctx`/
    `control`/`network`/`channel` for every other one. `expect_actuations` stays one flat list for
    the whole phase regardless of which target's banner sweep drained into it — it is evidence
    bookkeeping, not a per-target verdict input, so nothing needs it split apart.
    `expect_alerts` likewise receives every target's banner-sweep dismissal (BE-0496).

    Returns the merged results and how many actuations the banner sweep(s) this triggers had to
    drop — the caller's own share of `RunResult.dropped_expect_actuations`.
    """
    groups: dict[str, list[int]] = {}
    for i, a in enumerate(expect):
        groups.setdefault(a.target or primary_target, []).append(i)
    merged: list[AssertionResult | None] = [None] * len(expect)
    dropped = 0
    for name, indexes in groups.items():
        rt = (target_runtimes or {}).get(name)
        group_driver = driver if rt is None else rt.driver
        group_ctx = ctx if rt is None else (rt.ctx or ctx)
        group_control = control if rt is None else rt.control
        group_channel = channel if rt is None else cast("Collector | None", rt.channel)
        group_entries = [expect[i] for i in indexes]
        dropped += _clear_notification_banner_before_visual_capture(
            group_ctx, group_driver, clock, expect_actuations, wall_offset_s, expect_alerts
        )
        _capture_visual_actual(
            group_ctx,
            group_driver,
            channel=group_channel,
            hide_markers=hide_markers,
            cancelled=cancelled,
            full_page=_wants_full_page(group_entries),
        )
        clip = _clipboard_for(group_entries, group_control)
        results, _ = _poll_asserts(
            group_driver,
            group_entries,
            network if rt is None else rt.network,
            clock,
            # Every group gets the scenario's one variable scope: a group naming another target
            # evaluates against that target's own context, and a `var` entry still reads the
            # scenario's variables (BE-0541).
            ctx=replace(group_ctx, clipboard=clip, vars=scope),
        )
        for i, r in zip(indexes, results, strict=True):
            merged[i] = replace(r, target=name)
    return [r for r in merged if r is not None], dropped


def _settle_extract_read(
    driver: base.Driver,
    extracts: Mapping[str, Extract],
    clock: Clock,
    *,
    css_into: CssReads,
    initial: list[base.Element] | None = None,
    actuated_at: float | None = None,
) -> list[base.Element]:
    """Read the post-step tree, polling until the properties `extract` reads stop changing.

    An `extract` has no assertion to satisfy — it copies a value out — so this is the settle-shaped
    sibling of `_poll_asserts`: it stops when two consecutive reads share the extract projection
    (`_extract_stable_key`), or the same wall-clock deadline (`BAJUTSU_MIN_WAIT_TIMEOUT`) elapses.
    With no wait floor the budget is zero, so it reads exactly once — today's single-read behavior on
    every lane that does not set the floor (BE-0299 Unit 3).

    `actuated_at` anchors an actuation-anchored barrier (BE-0332 Unit 1): on a backend that declares a
    `read_lag()`, two agreeing reads are not trusted until they also postdate `actuated_at` by that
    budget. On Android the tree can keep publishing the pre-tap value for a beat, so the first reads
    after an action agree with each other on a value the action already superseded (`extract.yaml`
    binds the counter's previous value); the barrier holds the poll across that window. It is passed
    only on the mutating path, where an actuation this step is what a read must postdate — a seeded
    (`initial=`) read did not actuate, so it has no window to wait out. A backend reporting no lag,
    and any read with no `actuated_at`, keep the plain two-agreeing-reads settle byte-for-byte.

    The backend's read mark (`ReadOrderProvider`, BE-0332 Unit 3) deliberately does **not** release this
    poll early, though it did until `smoke (adb)` reproduced the very failure BE-0332 set out to close
    (`step 4 (assert_): expected equals='2' but actual='3'`). The mark answers "an accessibility event
    postdates the gesture", and this poll needs "the property I am copying out has been republished".
    They are not the same question, because one gesture produces several events: Compose publishes the
    tapped button's own event before the `Text` mirroring the new count recomposes. A read taken between
    the two postdates the tap and still carries the previous value, and the read after it agrees — so
    the mark and the two-agreeing-reads test both pass on a stale pair. Ordering is the right question
    for the driver's own catch-up barrier, which waits on *frames* the mark does speak for; it is the
    wrong question for a *value*. So the wall-clock budget stays this poll's only release, and a lag
    exceeding the lane's floor is simply never met and falls through to the latest read.

    `initial`, when given, is the seed a non-mutating step (`assert` / `wait`) already settled on: it
    is taken as the first sample so the poll refines that seed in place rather than re-reading it,
    which is why this is applied at that earlier read site — the seed short-circuits `_ScreenRead`, so
    the poll cannot live there for a seeded step. A mutating step passes no seed and reads fresh.
    """
    lag = driver.read_lag() if isinstance(driver, base.ReadLagProvider) else 0.0
    barrier = actuated_at + lag if actuated_at is not None else None
    deadline = clock.now() + _timeout_floor()
    tree = initial if initial is not None else driver.query()
    css: CssReads = {}
    key = _extract_stable_key(tree, extracts, driver, css)
    while clock.now() < deadline:
        t0 = clock.now()
        next_tree = driver.query()
        next_css: CssReads = {}
        next_key = _extract_stable_key(next_tree, extracts, driver, next_css)
        settled = next_key == key
        # `barrier` is the wall-clock ceiling the wait falls through at, and the only thing separating
        # a pair that agrees because the value settled from one that agrees because both reads landed
        # before it republished. The docstring above says why the read mark cannot stand in for it.
        if settled and (barrier is None or clock.now() >= barrier):
            css_into.update(next_css)
            return next_tree
        tree, css = next_tree, next_css
        if not settled:
            key = next_key
        _adaptive_sleep(clock, t0)
    # Deadline hit while the extract projection was still moving (or still inside the read-lag window):
    # return the latest read (best-effort, like the driver `_settle`), and say so, so a later assert
    # failing on a still-propagating value is traceable to an un-settled extract rather than looking
    # inexplicable (BE-0299 Unit 3).
    _logger.debug(
        "extract settle: projection still changing at the wait deadline; using latest read"
    )
    css_into.update(css)
    return tree


def _clipboard_for(block: list[Assertion], control: DeviceControl | None) -> str | None:
    """The device pasteboard, read once when `block` has a `clipboard` assertion; None otherwise.

    None when no `clipboard` assertion is present, when no device-control channel is available
    (fake driver / parallel run), or when the read itself fails (`simctl pbpaste` errored). In every
    None case a `clipboard` assertion fails cleanly via `evaluate` rather than aborting the run —
    the read is a verification input, not a scenario step."""
    if control is None or not any(a.clipboard is not None for a in block):
        return None
    try:
        return control.get_clipboard()
    except (OSError, subprocess.CalledProcessError):
        return None


def _do_email(
    email: Email,
    clock: Clock,
    mailbox: MailboxReader | None,
    bindings: dict[str, str] | None,
    cancelled: CancelSource = not_cancelled,
) -> tuple[bool, str]:
    """Poll the mailbox until a matching message arrives, then extract its value into `vars.*`.

    A condition wait bounded by `email.timeout` (never a fixed sleep): it records the ids present at
    the start so only mail arriving *after* counts (skew-free), then fetches each unseen message once
    until one matches or the deadline passes. A missing mailbox, a timeout, an unknowable newest
    match, or a matched message whose body the regex can't hit is a clean failure — never a silent
    wrong value. A reader raising `SelectorError` (connection, login, certificate) propagates to the
    caller's handler, which records it as a failure.

    `cancelled` (BE-0370) raises `RunCancelled` out of the poll, like every other condition wait. This
    wait needs the check as much as any: `email.timeout` is whatever the scenario asked for — a wait
    for a one-time password commonly runs to a minute or more — so a cancelled run stuck here could
    otherwise outlive the grace window and be killed before it wrote its manifest.
    """
    if mailbox is None:
        return False, "email: no mailbox configured (set targets.<name>.services.mailbox)"
    if bindings is None:  # defensive: the run loop always passes a dict for a step
        return True, ""
    deadline = clock.now() + email.timeout
    baseline = mailbox.list_ids(email.timeout)
    seen = set(baseline)
    stalled: MailboxTimeout | None = None
    while True:
        remaining = deadline - clock.now()
        if remaining <= 0:
            # Keep the server's silence on the last poll visible, since that can be the cause.
            note = f" (last poll: {stalled})" if stalled else ""
            return False, f"email: no matching message within {email.timeout:g}s{note}"
        # Bound each call by the time left, so a single hung server can't overrun email.timeout.
        try:
            listed = mailbox.list_ids(remaining)
            mailbox.check_same_inbox(baseline, listed)
            new_ids = listed - seen
            remaining = deadline - clock.now()
            messages = mailbox.fetch(new_ids, remaining) if new_ids and remaining > 0 else []
            stalled = None
        except MailboxTimeout as e:
            # One socket operation is capped well below a long `email.timeout`, so a stall with
            # time left is retried; the deadline above is the only thing that ends the wait.
            stalled, messages = e, []
        try:
            picked = select(messages, email.match)
        except UnknownNewestError as e:
            return False, f"email: {e}"
        if picked is not None:
            value = extract_value(picked.body, email.extract)
            if value is None:
                return False, "email: matched a message but extract regex did not match its body"
            bindings[f"vars.{email.extract.var}"] = value
            return True, ""
        seen.update(m.id for m in messages)
        if cancelled():
            raise RunCancelled
        clock.sleep(max(0.0, min(_EMAIL_POLL, deadline - clock.now())))


def _do_sleep(seconds: float, clock: Clock, cancelled: CancelSource) -> None:
    """Pause for `seconds` in slices, so a cancelled run leaves within one slice (BE-0370).

    The one fixed pause the loop takes; everywhere else it waits on a condition. It reads no tree and
    sends no input, so neither the `BAJUTSU_MIN_WAIT_TIMEOUT` floor nor the alert guard applies.
    """
    deadline = clock.now() + seconds
    while (remaining := deadline - clock.now()) > 0:
        if cancelled():
            raise RunCancelled
        clock.sleep(min(_SLEEP_SLICE, remaining))


def _websocket_recorder(
    sink: EvidenceSink | None,
    artifacts: list[Artifact] | None,
    step_id: str | None,
    step_index: int | None,
    deferred: list[Callable[[], None]],
    log: list[dict[str, Any]],
) -> Callable[[list[dict[str, Any]]], None]:
    """The callback that queues a `websocket` step's `websocket-<n>.json` write.

    `<n>` is the step's outcome index, so a retry or a `forEach` iteration never overwrites another
    file, as `visual-<n>` already works (BE-0533). The write is queued, not made: a token the peer
    returned is registered as a secret only after the step body, and the file must be masked with
    it, so the step runner runs the queue once `record_websocket_secret` has run (BE-0524). `log`
    collects the entries as well, whether or not a sink writes them, since that registration reads
    every frame the peer sent.
    """

    def record(entries: list[dict[str, Any]]) -> None:
        log.extend(entries)
        if sink is None or step_id is None or step_index is None:
            return

        def write() -> None:
            art = sink.write_step_document(
                step_id,
                f"websocket-{step_index}.json",
                entries,
                kind="websocket",
                bound=bound_entries,
            )
            if art is not None and artifacts is not None:
                artifacts.append(art)

        deferred.append(write)

    return record


def _do_clocked_step(
    step: Step,
    clock: Clock,
    bindings: dict[str, str] | None,
    cancelled: CancelSource,
    selection: SelectionState | None,
    exchanges: list[ParallelExchange] | None,
    on_exchange: Callable[[list[dict[str, Any]]], None] | None = None,
    secret_bearing: bool = False,
    mask_text: Callable[[str], str] = str,
) -> str:
    """Run a step that needs the clock: `sleep`, `parallel`, `websocket`, or any `http` step. Every
    `http` step sends on this path, so `requestTimeout` and cancellation apply with or without
    `timeout` (BE-0515, BE-0534). Returns the failure reason of a `parallel` that did not pass
    (BE-0522), or an empty string; the others fail by raising.
    """
    if step.sleep is not None:
        _do_sleep(step.sleep.seconds, clock, cancelled)
        return ""
    failure = ""
    if step.parallel is not None:
        records = exchanges if exchanges is not None else []
        failure = _do_parallel(step.parallel, bindings, clock, cancelled, records)
    elif step.websocket is not None:
        _do_websocket(
            step.websocket, bindings, clock, cancelled, on_exchange, secret_bearing, mask_text
        )
    else:
        assert step.http is not None
        _do_http(step.http, bindings, clock, cancelled)
    # Bypassing `_do_action` skips its selection invalidation, so repeat it, as that function does
    # for every other step.
    if selection is not None:
        selection.invalidate()
    return failure


def _wait_for_totp_window(
    min_remaining: int,
    clock: Clock,
    cancelled: CancelSource,
    wall: Callable[[], float] = time.time,
    kind: str = "totp",
) -> str | None:
    """Wait for the next TOTP window when the current one has under `min_remaining` seconds left.

    A condition wait the clock decides (BE-0474): it ends on the window boundary itself, so
    `minRemaining: 30` terminates, and a monotonic deadline of one window plus one slice bounds it
    whatever the wall clock does. `wall` supplies the window phase, which `clock` — monotonic — cannot.
    `kind` names the step (`totp` / `otp`) the warning lands on, so its report row reads true.

    Returns:
        A warning naming the jump when the wall clock moved apart from the monotonic one during the
        wait, so the code may have less time left than asked; `None` otherwise, including when no
        wait was needed and when the host merely woke late.

    Raises:
        RunCancelled: the run was cancelled mid-wait, noticed within one slice (BE-0370).
    """
    start_wall = wall()
    if TOTP_PERIOD_SECONDS - start_wall % TOTP_PERIOD_SECONDS >= min_remaining:
        return None
    target = (start_wall // TOTP_PERIOD_SECONDS + 1) * TOTP_PERIOD_SECONDS
    start_mono = clock.now()
    deadline = start_mono + (target - start_wall) + _SLEEP_SLICE
    # Re-read the wall clock each slice: a monotonic sleep can return just before the wall clock
    # crosses the boundary, and the code must be for the window that has begun.
    while (now_wall := wall()) < target and (left := deadline - clock.now()) > 0:
        if cancelled():
            raise RunCancelled
        clock.sleep(min(_SLEEP_SLICE, left, target - now_wall))
    end_wall = wall()
    drift = (end_wall - start_wall) - (clock.now() - start_mono)
    # A late wake-up moves both clocks together, so only a gap between them names a jump. One second,
    # not one slice: `{drift:+.0f}` below would print a smaller gap as "+0s".
    if abs(drift) <= 1.0:
        return None
    left_s = TOTP_PERIOD_SECONDS - end_wall % TOTP_PERIOD_SECONDS
    return f"{kind}: wall clock jumped {drift:+.0f}s during window wait; {left_s:.0f}s left"


def _align_step_window(
    step: Step,
    bindings: dict[str, str] | None,
    clock: Clock,
    cancelled: CancelSource,
    warnings: list[str] | None,
) -> None:
    """Run a `totp` / `otp` step's window wait before its handler generates the code."""
    if bindings is None:
        return  # no var scope means the handler writes nothing, so no code to keep fresh either
    if step.totp is not None:
        _align_totp_window("totp", step.totp, clock, cancelled, warnings)
    # An unregistered generator skips the wait, so the `otp` handler fails the step at once instead
    # of after up to a window's pause.
    elif step.otp is not None and generator_key(step.otp.from_) in bindings:
        _align_totp_window("otp", step.otp, clock, cancelled, warnings)


def _align_totp_window(
    kind: str,
    totp: Totp | Otp,
    clock: Clock,
    cancelled: CancelSource,
    warnings: list[str] | None,
) -> None:
    """Run a `totp` / `otp` step's `minRemaining` wait, if it asks for one, and keep any warning."""
    if totp.min_remaining is None:
        return
    warning = _wait_for_totp_window(totp.min_remaining, clock, cancelled, kind=kind)
    if warning is not None and warnings is not None:
        warnings.append(warning)


def _run_step_body(
    driver: base.Driver,
    step: Step,
    kind: str,
    clock: Clock,
    network: NetworkSource,
    relaunch: RelaunchFn | None = None,
    bindings: dict[str, str] | None = None,
    control: DeviceControl | None = None,
    mailbox: MailboxReader | None = None,
    ctx: EvalContext | None = None,
    wait_trace: WaitTrace | None = None,
    selection: SelectionState | None = None,
    alert_guard: AlertGuardConfig | None = None,
    alerts: list[AlertEvent] | None = None,
    system_alert_taps: list[str] | None = None,
    warnings: list[str] | None = None,
    system_alert_title: AlertTitleCheck | None = None,
    on_wait_tick: WaitTick | None = None,
    transitions: TransitionSource = _no_transitions,
    on_interrupt_poll: Callable[[list[base.Element]], bool] | None = None,
    cancelled: CancelSource = not_cancelled,
    step_id: str | None = None,
    step_index: int | None = None,
    channel: Collector | None = None,
    hide_markers: bool = False,
    resolving: ResolvingReads | None = None,
    exchanges: list[ParallelExchange] | None = None,
    render_settle: RenderSettle | None = None,
    cycle_settle: CycleSettle | None = None,
    actuation_mark: ActuationMark | None = None,
    sink: EvidenceSink | None = None,
    artifacts: list[Artifact] | None = None,
    deferred_writes: list[Callable[[], None]] | None = None,
    websocket_log: list[dict[str, Any]] | None = None,
    secret_bearing: bool = False,
    mask_text: Callable[[str], str] = str,
) -> tuple[bool, str, list[AssertionResult], list[base.Element] | None]:
    """Execute one step's effect, returning (ok, reason, assertion_results, snapshot).

    ``snapshot`` is the settled tree a non-mutating step (`assert`, `wait`) already queried to
    evaluate itself; the caller reuses it as the step's `after` instead of re-querying (BE-0259). It
    is ``None`` for steps that mutate the screen (`tap`, `type`, …) or read no tree (`email`,
    `wait until: request`), so the post-step read falls back to a fresh query for exactly the steps
    where "before" and "after" may differ.

    The caller is responsible for interpolation (``_interp_step``) before
    calling this function. ``wait_trace``, when given for a wait step, records the poll timeline so a
    timeout is diagnosable from artifacts (BE-0231 Unit 1). ``alert_guard``/``alerts``, when given
    for a ``wait`` or ``handleSystemAlert`` step, drive the alert guard while that step's own wait
    runs (BE-0269, BE-0406); other step kinds ignore them. ``system_alert_taps`` receives the label
    a ``handleSystemAlert`` step tapped, for the report (BE-0445), and ``system_alert_title`` is
    that step's title check (``prompt_title_check``). ``warnings`` receives the non-fatal note a
    ``totp`` / ``otp`` step's window wait leaves when the wall clock jumped (BE-0474). ``on_interrupt_poll``, when given for a
    wait step, is passed to ``_wait`` so a scenario's ``interrupts`` handlers can clear an
    interstitial screen mid-wait (BE-0314). ``cancelled`` reaches the step kinds that poll —
    ``wait``, ``handleSystemAlert``, ``assert``, ``email``, and ``http`` with a ``timeout`` — so each notices a cancelled run
    within one polling tick (BE-0370), as does ``setMocks``, whose acknowledgement wait also reads
    ``channel`` (BE-0365 unit 4). ``step_id``/``step_index``/``channel``/``hide_markers``, when
    given for an ``assert`` step whose block carries a ``visual`` entry, back that entry's own
    single-shot screenshot: ``step_id`` and ``step_index`` scope the capture's evidence path to this
    step's own execution, and ``channel``/``hide_markers`` back the same touch-marker suspension
    ``expect``'s own visual capture already gets. ``exchanges`` receives a ``parallel`` step's
    per-request records (BE-0522). ``resolving`` (reset by the caller with
    ``start_body`` before each run), on a backend that answers alerts
    inside its own reads under a governing guard (BE-0461 Unit 4), carries a ``wait``'s polls, a
    ``handleSystemAlert`` step's tree reads, and an action's selector-resolution reads; an
    ``assert`` keeps the plain read, so a check never changes the screen it is checking."""
    try:
        if kind == "wait":
            assert step.wait is not None
            ok, reason, tree = _wait(
                driver,
                step.wait,
                clock,
                network,
                trace=wait_trace,
                alert_guard=alert_guard,
                on_tick=on_wait_tick,
                transitions=transitions,
                on_interrupt_poll=on_interrupt_poll,
                cancelled=cancelled,
                resolving=resolving,
                render_settle=render_settle,
                cycle_settle=cycle_settle,
                actuation_mark=actuation_mark,
            )
            return ok, reason, [], tree
        if kind == "handle_system_alert":
            assert step.handle_system_alert is not None
            # Handled here rather than through `_do_action` for the same reason `wait` is: the wait
            # needs the clock and the scenario's alert guard, and the action-handler signature
            # carries neither (BE-0406).
            ok, reason = wait_for_system_alert(
                driver,
                handle_system_alert_selector(step),
                step.handle_system_alert.timeout,
                clock,
                alert_guard=alert_guard,
                alerts=alerts,
                tapped=system_alert_taps,
                title_check=system_alert_title,
                cancelled=cancelled,
                resolving=resolving,
            )
            if ok and selection is not None:
                # `_do_action` invalidates the live selection after every action but `select` and
                # `copy` (BE-0265), and this branch bypasses it. The step actuates the device, so a
                # `copy` after it must fail for want of a selection rather than copy whatever the
                # tap left — and only on a tap that landed, matching `_do_action`, which skips the
                # invalidation when its handler raises.
                selection.invalidate()
            return ok, reason, [], None
        if kind == "set_mocks":
            assert step.set_mocks is not None
            # Here rather than through `_do_action`, like `wait`: the command rides the collector
            # and waits on the app's acknowledgement, and the action-handler signature carries
            # neither the channel nor the cancel source (BE-0365 unit 4). A table the app never
            # confirmed fails this step, so the next one never runs against stubs it lacks.
            try:
                replace_stub_table(channel, step.set_mocks, cancelled=cancelled)
            except ControlChannelError as exc:
                return False, f"control channel: {exc}", [], None
            return True, "", [], None
        if kind in ("sleep", "parallel", "http", "websocket"):
            # Here rather than through `_do_action`, like `wait`: each needs the clock and the
            # cancel source, which the action-handler signature carries neither of.
            failure = _do_clocked_step(
                step,
                clock,
                bindings,
                cancelled,
                selection,
                exchanges,
                _websocket_recorder(
                    sink,
                    artifacts,
                    step_id,
                    step_index,
                    deferred_writes if deferred_writes is not None else [],
                    websocket_log if websocket_log is not None else [],
                ),
                secret_bearing,
                mask_text,
            )
            return not failure, failure, [], None
        if kind == "email":
            assert step.email is not None
            ok, reason = _do_email(step.email, clock, mailbox, bindings, cancelled)
            return ok, reason, [], None
        if kind == "assert_":
            assert step.assert_ is not None
            clip = _clipboard_for(step.assert_, control)
            visual_ctx: VisualContext | None = None
            if (
                ctx is not None
                and ctx.visual is not None
                and step_id is not None
                and step_index is not None
                and any(a.visual is not None for a in step.assert_)
            ):
                # A step-level visual entry gets its own fresh screenshot, taken once here rather
                # than reused from `expect`'s own capture — scoped under this step's own evidence
                # prefix and outcome index so it never collides with the scenario's own
                # `visual-actual.png`, nor with another execution of the same step (a retry, a
                # `for_each` iteration, both of which can share one step's `step_id`).
                step_prefix = f"{step_id}/visual-{step_index}"
                visual_ctx = replace(
                    ctx.visual,
                    prefix=step_prefix,
                    screenshot_path=ctx.visual.writer.reserve(f"{step_prefix}/visual-actual.png"),
                )
                # The banner clear a step-level capture needs runs here, ahead of the shutter, not
                # through `_clear_notification_banner_before_visual_capture`: that wrapper drains its
                # swipe into the expect-phase actuations list, but this swipe belongs to this step —
                # the ordinary end-of-step `drain_actuations` call already picks it up from the
                # driver's own log, the same way it picks up every other actuation the step made.
                # Its dismissal record joins this step's alerts for the same reason (BE-0496).
                swept = _clear_notification_banner(driver, clock)
                if swept is not None and alerts is not None:
                    alerts.append(swept)
                _capture_visual_actual(
                    EvalContext(visual=visual_ctx),
                    driver,
                    channel=channel,
                    hide_markers=hide_markers,
                    cancelled=cancelled,
                    full_page=_wants_full_page(step.assert_),
                )
            step_ctx = replace(ctx or EvalContext(), visual=visual_ctx, clipboard=clip)
            # A condition wait, not a single snapshot: a value the prior action mirrors into the tree
            # a beat late is caught, the same race the trailing `expect` already closes (BE-0299
            # Unit 2). Zero-budget (no wait floor) reads exactly once, as before; `visual` is a
            # `_READ_ONCE_KINDS` entry, so the poll never re-shoots the screenshot taken above.
            results, tree = _poll_asserts(
                driver, step.assert_, network, clock, ctx=step_ctx, cancelled=cancelled
            )
            ok = assertions.passed(results)
            return ok, "" if ok else _fail_reason(results), results, tree
        # Here rather than in the handler, like `sleep`: the wait needs the clock and the cancel
        # source, which the action-handler signature carries neither of (BE-0474).
        _align_step_window(step, bindings, clock, cancelled, warnings)
        # Noted before the action, since a step that fails to pose the device is the one whose
        # evidence most needs the route it tried.
        _note_posture_strategy(step, control, warnings)
        # A `scroll`, or a `tap`'s scroll recovery, judges the rendered screen by this (BE-0547).
        with render_settle_scope(render_settle):
            _do_action(
                _action_driver(driver, resolving),
                step,
                relaunch,
                control,
                bindings,
                selection,
            )
        # Four branches return from this block; hoisting only the last into an `else` would suggest
        # the other three are not on the success path.
        return True, "", [], None  # noqa: TRY300
    except (
        base.SelectorError,
        base.ElementNotTappable,
        base.NotificationBannerBlocking,
        base.TouchNotDelivered,
        base.UnsupportedAction,
        NotImplementedError,
    ) as e:
        _note_refusal(resolving, e)
        return False, str(e), [], None


def _note_posture_strategy(
    step: Step, control: DeviceControl | None, notes: list[str] | None
) -> None:
    """Record which strategy posed the device, so a run read back later shows the route (BE-0582).

    A route the config opted into (a private HID event, a team's own command) can behave differently
    across Xcode versions, so a report that shows a layout in a pose must also show what posed it. The
    default native route adds no note. Evidence only.
    """
    if step.set_posture is None or notes is None:
        return
    name = control.posture_strategy_name if control is not None else None
    # The default route is what a run does anyway; only a route the config opted into is provenance.
    if name is not None and name != DEFAULT_POSTURE_STRATEGY:
        notes.append(f"setPosture posed through the {name} strategy")


def _action_driver(driver: base.Driver, resolving: ResolvingReads | None) -> base.Driver:
    """The driver an action's handler reads its target through: resolving under the capability."""
    return resolving.view(driver, "true") if resolving is not None else driver


def _note_refusal(resolving: ResolvingReads | None, error: Exception) -> None:
    """Mark a body run that failed the way an alert covering the screen explains (BE-0461 Unit 5).

    A refused actuation or a target a read could not find; an ambiguous selector is the author's to
    fix, so it is left out.
    """
    if resolving is not None and isinstance(error, base.ElementNotFound | base.ElementNotTappable):
        resolving.refused = True


def _without_webcam(kinds: list[str]) -> list[str]:
    """An extra target never records the webcam: one camera, one clip, on the primary's lane."""
    return [k for k in kinds if k.partition(".")[0] != "webcam"]


def _dropped_captures(sink: EvidenceSink) -> list[SkippedCapture]:
    """The recordings `sink` discarded while finalizing, as result disclosures."""
    if not isinstance(sink, DroppedCaptureSink):
        return []
    return [SkippedCapture(kind, reason) for kind, reason in sink.take_dropped_captures()]


def _resolve_video_start_offset(
    video_interval: intervals.Interval | None, scenario_start: float
) -> float:
    """The correction the report's video anchor (`RunResult.video_anchor_s`) is offset by.

    Resolved from the *finished* recording where it can be: `Interval.measured_start` is
    the recorder's own answer — the instant it was stopped, minus the duration the finalized file
    states — so it names the moment the first frame was captured rather than the moment some side
    signal fired. It is trusted in both directions, because a recording whose footage begins after
    `scenario_start` is an ordinary outcome of a start that lagged its confirmation, not the
    anomaly the `true_start` branch below treats it as; the report's own `max(0.0, …)` floor keeps
    an early step on the recording.

    `video_interval.true_start` (confirmed or driver-stamped) is the fallback for a recording whose
    duration could not be read, and the only answer where a better start signal switched the
    measurement off (`Interval.measure_origin` — Android's `screenrecord` once its first muxed
    bytes confirmed the start). It may precede or follow `scenario_start` — a prestarted device
    recording begins before it, an on-demand iOS recording's confirmation wait completes just
    before it — so this offset places the anchor near the video's origin instead of at the moment
    `scenario_start` happened to be stamped. An adopted recording with neither answer anchors at
    `spawned_at` (BE-0586). `0.0` (no correction) both when no confirmed
    `true_start` exists on a recording started at scenario start and when the resolved offset is positive: a video starting *after*
    `scenario_start` is not a case that branch expects in production (see BE-0346's Motivation), so
    it is surfaced with a warning rather than trusted. The guard is one-sided by construction: a
    *negative* offset is trusted unconditionally, so a stale `true_start` — necessarily an older
    instant than `scenario_start`, and so always negative — is not caught here.

    Mixing the two time sources is deliberate but load-bearing: both `measured_start` and
    `true_start` are raw `time.monotonic()` instants, so `clock` must share that epoch
    (`RealClock`). A clock with a different origin makes this offset — and so every video-relative
    second a report derives from the anchor — meaningless rather than merely shifted.
    """
    if video_interval is None:
        return 0.0
    if video_interval.measured_start is not None:
        return video_interval.measured_start - scenario_start
    if video_interval.true_start is None:
        # An adopted recording opened before the app launched, possibly seconds ahead of
        # `scenario_start`, so zero would miss by the whole launch. Its spawn needs no confirmation.
        if video_interval.adopted and video_interval.spawned_at is not None:
            return video_interval.spawned_at - scenario_start
        return 0.0
    offset = video_interval.true_start - scenario_start
    if offset > 0:
        _logger.warning(
            "video true_start (%s) is after scenario_start (%s) for kind=%s provider=%s; this is "
            "not expected in production, so the video-sync correction is skipped for this "
            "scenario rather than trusted",
            video_interval.true_start,
            scenario_start,
            video_interval.kind,
            video_interval.provider,
        )
        return 0.0
    return offset


def _dispatch_cleanup(
    rules: list[CleanupRule],
    failure: str | None,
    run_steps: Callable[[list[Step], CancelSource], str | None],
    clock: Clock,
    cancelled: CancelSource,
) -> tuple[str | None, str]:
    """Run the `cleanup` rules this run's verdict selects; return the run's composed failure (BE-0392).

    Entries run in declaration order — interleaved, not grouped by `on` — so the scenario-then-config
    merge order holds across the whole phase rather than only within one outcome group. The verdict
    is fixed before the first entry runs: an entry's own failure never re-dispatches the ones after
    it. A failing entry does not stop the phase either, since skipping the remaining cleanup is the
    outcome teardown exists to avoid. A backend crash is the exception: once there is a failure,
    the remaining entries are abandoned and the failure is returned.

    Args:
        failure: The run's failure so far, or None if it was passing. A failing entry becomes the
            failure on a passing run and is appended to it otherwise, so the reason a reader sees
            first stays the original cause rather than a symptom of the cleanup it triggered.
        run_steps: Runs one entry's steps under the `CancelSource` handed to it, returning that
            entry's failure or None.
        cancelled: The run's own cancel source, used only when the run was *not* cancelled.

    Returns:
        The run's failure after the phase, and the verdict it dispatched on — the report needs the
        latter to know which rules ran, which `failure` alone can no longer say once a cleanup
        step's own reason has been folded into it.

    Raises:
        base.BackendCrashError: The backend crashed and the run had no failure yet.
    """
    verdict = "success" if failure is None else "failure"
    # A run that is shutting down cannot be bounded by `cancelled`: that source is latched, so its
    # first read inside this phase would raise and no cleanup step would run at all. Give the phase
    # its own deadline instead — cleanup gets a bounded chance to run without pushing the shutdown
    # tail past the window `serve` waits before an unconditional kill. The latch is read here rather
    # than inferred from `failure` alone, because a cancel arriving after the last step's boundary
    # check leaves `steps`/`expect` to finish and `failure` unset (BE-0370 keeps that scenario's real
    # verdict) while the process is shutting down all the same.
    bounded = cancelled() or (failure is not None and failure.startswith(CANCELLED_FAILURE))
    phase_cancelled = cancelled
    if bounded:
        deadline = clock.now() + cancelled_teardown_seconds(grace_seconds())

        def phase_cancelled() -> bool:
            return clock.now() >= deadline

    for rule in rules:
        if rule.on != "always" and rule.on != verdict:
            continue
        try:
            reason = run_steps(rule.steps, phase_cancelled)
        except RunCancelled:
            if bounded:
                # The teardown budget above, spent. Abandoning the rest is the designed bound, not a
                # new failure: a run cancelled early already carries that as its reason, and one
                # cancelled after its last boundary keeps the real verdict BE-0370 gives it. Either
                # way the cleanup block's not-run rows are what disclose the abandoned entries.
                _logger.debug("cleanup: teardown budget spent; abandoning the remaining entries")
                break
            # A cancel that arrived *during* teardown. On a passing run the failure must still lead
            # with the cancellation spelling downstream reads (BE-0370).
            if failure is None:
                return CANCELLED_FAILURE, verdict
            return f"{failure}; cleanup: {CANCELLED_FAILURE}", verdict
        except base.BackendCrashError as crash:
            # A crash normally propagates so the pipeline re-runs the scenario on a fresh lease, but
            # that re-run could come back green and discard a failure already observed.
            if failure is None:
                raise
            _logger.warning("cleanup: backend crashed; keeping the run's failure: %s", crash)
            return f"{failure}; cleanup: backend crashed: {crash}", verdict
        if reason is not None:
            failure = f"cleanup: {reason}" if failure is None else f"{failure}; cleanup: {reason}"
    return failure, verdict


def _hides_touch_markers(
    scenario: Scenario, target_launch_env: Mapping[str, str] | None = None
) -> bool:
    """Whether this scenario's `visual` capture has to hide the in-app touch markers (BE-0365).

    Both launch-env keys, never either alone: the markers are what would land in the compared image,
    and the channel is the only way to take them back out of it. `run --touch-markers` sets the pair
    only on the screenshot-comparing scenarios that can carry the channel, and never on one whose
    verdict reads no screenshot, so a scenario drawing markers without the channel — one that pinned
    the marker key itself on a run that armed no channel for it, say — is left alone rather than
    failed for a capture it never asked bajutsu to correct.

    `target_launch_env` is the target's own `subject.launch.env`, which the launch merges *underneath* the
    scenario's (`environments/xcuitest.py`'s `_launch_params`); this predicate merges the same two
    layers, in the same order, before reading either key — so a target pinning
    `BAJUTSU_TOUCH_MARKERS` for every scenario is seen here exactly as the app that actually launched
    sees it, matching `_apply_touch_markers` (`run/cli.py`), which reads the same merge. A caller
    that passes `None` (a test constructing a scenario directly) sees the unchanged
    scenario-launch-env-only behavior.
    """
    env = {**(target_launch_env or {}), **scenario.preconditions.subject.launch.env}
    return env.get("BAJUTSU_TOUCH_MARKERS") == "1" and env.get("BAJUTSU_CONTROL_CHANNEL") == "1"


def _capture_visual_actual(
    ctx: EvalContext,
    driver: base.Driver,
    *,
    channel: Collector | None,
    hide_markers: bool,
    cancelled: CancelSource,
    full_page: bool = False,
) -> None:
    """Capture the image this scenario's `visual` assertions read, marker-free when it must be.

    `full_page` adds the whole-page image a `fullPage: true` assertion at this capture point reads
    (BE-0536); a scenario that never asks takes no extra capture.
    """
    if ctx.visual is None:
        return
    if not hide_markers:
        ctx.visual.capture_actual(driver, full_page=full_page)
        return
    # The suspension is acknowledged at both edges, so the shutter fires against a screen the app
    # confirmed is clear of markers rather than one it was merely asked to clear (BE-0365 unit 3).
    with capability_suspended(channel, InAppCapability.TOUCH_VISUALIZATION, cancelled=cancelled):
        ctx.visual.capture_actual(driver, full_page=full_page)


def _wants_full_page(assertions: Sequence[Assertion]) -> bool:
    """Whether any of *assertions* is a `visual` one with `fullPage: true` (BE-0536)."""
    return any(a.visual is not None and a.visual.full_page for a in assertions)


# C901 and PLR0915 fold each nested function's count into the function enclosing it, so this score
# measures the closures defined below (`run_phase` among them), not genuine branching here — the
# same reasoning `pool.py`'s own `lease()` exemption gives (BE-0386). BE-0428's own-target interval
# start/finish loop pushed the plain statement count over the line for the first time, and BE-0466's
# `UnsupportedAction` handler the branch count.
def _warn_unbound_interrupts(
    scenario: Scenario,
    target_runtimes: Mapping[str, TargetRuntime] | None,
    interrupts: list[Interrupt] | None,
    bindings: Mapping[str, str],
) -> None:
    """Name the variables that left an `interrupts` condition unable to match all scenario long.

    Such an entry is inert rather than a failure, since a later step may bind its variable, so a
    mistyped name would otherwise leave no trace. Bindings only accumulate, so a name still missing
    at the end had no value on any step.
    """
    declared = [
        *scenario.interrupts,
        *(interrupts or []),
        *(entry for rt in (target_runtimes or {}).values() for entry in rt.interrupts),
    ]
    conditions = [e.condition for e in declared if isinstance(e, Interrupt)]
    if names := _unbound_assert_names(conditions, bindings):
        _logger.warning(
            "scenario %r: an interrupts condition never matched, no value was bound for %s",
            scenario.name,
            ", ".join("${" + n + "}" for n in names),
        )


def _uses_render_settled(
    scenario: Scenario,
    target_runtimes: Mapping[str, TargetRuntime] | None,
    interrupts: list[Interrupt] | None,
) -> bool:
    """Whether any step this run can execute is a `wait until: renderSettled` (BE-0547)."""
    bodies = [scenario.setup, scenario.steps, *(rule.steps for rule in scenario.cleanup)]
    declared = [
        *scenario.interrupts,
        *(interrupts or []),
        *(entry for rt in (target_runtimes or {}).values() for entry in rt.interrupts),
    ]
    bodies.extend(entry.steps for entry in declared if isinstance(entry, Interrupt))
    return any(
        step.wait is not None and step.wait.until == "renderSettled"
        for body in bodies
        for step in nested_steps(body)
    )


def _uses_tag_selector(
    scenario: Scenario,
    target_runtimes: Mapping[str, TargetRuntime] | None,
    interrupts: list[Interrupt] | None,
) -> bool:
    """Whether a `tag` selector sits anywhere this run can evaluate one (BE-0577).

    The scenario's own phases, `expect`, and interrupts, plus the interrupts a target's config and
    the runner pass in: one walk over the typed models, so no position that takes a selector is
    left to a per-place rule that a new position could miss.
    """
    declared = [
        scenario,
        *(interrupts or []),
        *(entry for rt in (target_runtimes or {}).values() for entry in rt.interrupts),
    ]
    return find_tag(declared) is not None


def run_scenario(  # noqa: C901, PLR0912, PLR0915
    driver: base.Driver,
    scenario: Scenario,
    clock: Clock | None = None,
    sink: EvidenceSink | None = None,
    alert_guard: AlertGuardConfig | None = None,
    scenario_id: str | None = None,
    network: NetworkSource = _no_network,
    relaunch: RelaunchFn | None = None,
    bindings: Mapping[str, str] | None = None,
    control: DeviceControl | None = None,
    progress: ProgressFn | None = None,
    ctx: EvalContext | None = None,
    mailbox: MailboxReader | None = None,
    webview_bridge: DomSource | None = None,
    transitions: TransitionSource = _no_transitions,
    interrupts: list[Interrupt] | None = None,
    locale: str | None = None,
    wall_clock: WallClock = time.time,
    capture: list[str] | None = None,
    cancelled: CancelSource = not_cancelled,
    step_gate: StepGate | None = None,
    channel: Collector | None = None,
    target_launch_env: Mapping[str, str] | None = None,
    target_runtimes: Mapping[str, TargetRuntime] | None = None,
    primary_target: str = "",
    capture_app_crash: Callable[[], list[tuple[str, bytes]]] | None = None,
    app_launch_unconfirmed: bool = False,
    roster: TargetRoster | None = None,
    derived_secrets: DerivedSecrets | None = None,
    on_device_timeout: Callable[[], None] | None = None,
    render_settle: RenderSettle | None = None,
    cycle_settle: CycleSettle | None = None,
    chain: ScenarioChainEmitter | None = None,
    reuse_before_screenshot: bool = True,
    redactor: Redactor | None = None,
    write_error_log: Callable[[str], object] | None = None,
) -> RunResult:
    """Run one scenario deterministically, firing capturePolicy rules into `sink`.

    Heavy scenario-wide intervals (video / deviceLog / appTrace) are opt-in (BE-0028): the sink
    starts only the interval kinds the scenario actually requests (`requested_intervals`) before
    the first step and finalizes them after verification, attaching them to the result. A scenario
    that requests none records no intervals; the instant baseline still fires every step.

    If a step fails and `alert_guard` clears a blocking condition (e.g. dismisses a
    system alert), the step is retried once before being recorded as a failure.

    `transitions` (BE-0310) is the read-only screen-transition signal a `wait until: settled` step
    consults in place of tree-diff polling; the default reports none, so a caller that doesn't pass
    one (most callers, and every non-iOS backend) sees the unchanged tree-diff behavior.

    `wall_clock` (BE-0348) is read exactly once, beside `clock.now()`, to form the anchor pair every
    recorded timestamp is derived from. Every timing *decision* still reads `clock` alone, so a
    backward wall-clock jump can never shorten a wait or a duration.

    `capture` (the resolved `Effective.capture`, config's `defaults.capture`) is a baseline
    guarantee applied on top of every step, alongside `capturePolicy` rules and inline
    `capture:` tokens — the default is empty, so a caller that doesn't pass one (a test
    constructing a scenario directly) sees the unchanged capturePolicy/inline-only behavior.

    The scenario's `setup` / `cleanup` lifecycle phases (BE-0392) are read off `scenario` itself,
    not passed alongside it the way `interrupts` is: `runner.pipeline` folds the target config's own
    phases into each scenario before the run, so the scenario this function executes and the scenario
    the report renders are the same object. A caller that builds a `Scenario` directly therefore gets
    exactly the phases it declared.

    `channel` (BE-0365) is the run's collector, carried here only so a `visual` verdict can hide the
    in-app touch markers for the capture it compares and restore them after. It is `None` on every
    caller that has no collector, and that is *not* inert: the toggle is attempted whenever this
    scenario's effective launch env — `target_launch_env` merged with the scenario's own, the same
    order the launch itself merges them in — sets both `BAJUTSU_TOUCH_MARKERS` and
    `BAJUTSU_CONTROL_CHANNEL` to `"1"` and it has a `visual` capture to take — at `expect`, or in a
    step's own `assert` — which a scenario or target pinning the pair reaches whether or not
    `run --touch-markers` was passed — so a `None` channel there fails the scenario loudly rather
    than skipping the suspension.
    `target_launch_env` is the target's own `subject.launch.env` (`Effective.launch_env`); a caller that omits
    it (a test constructing a scenario directly) sees only the scenario's own launch env, as before.

    `cancelled` (BE-0370) makes a cancelled run land as an ordinary failed scenario: it is read at
    each step boundary and inside the poll loops that back every condition wait, and the resulting
    `RunCancelled` is turned into `failure: "cancelled"` here. The trailing `expect` re-check is
    deliberately left to finish — a scenario whose every step passed gets its real verdict rather
    than a cancellation label, and that block is bounded by the wait floor (zero on every lane that
    doesn't raise it).

    `capture_app_crash` (BE-0424) is the lease's sweep for the platform's own report of a crash of the
    *app under test*, called from inside the step loop the moment a driver confirms one. Unlike
    `base.BackendCrashError` below, that event is classified in-band: it fails the step that observed
    it, and this function's ordinary `RunResult` assembly — the steps, the artifacts, the running
    video, the `cleanup: on: failure` dispatch — finishes exactly as it would for an `ElementNotFound`.
    `app_launch_unconfirmed` says the lease's readiness gate never established that the app reached
    the foreground, which suppresses the probe until a step succeeds against the app: without it a
    scenario's very first failing step, having no earlier step to have observed the app running, would
    read an app that never launched as one that crashed. Both default to the inert value, so a caller
    with no lease behind it (a test constructing a scenario directly) sees the unchanged behavior.

    `on_device_timeout` is called when a device command ran out its deadline. The scenario fails like
    on any other device fault, but the host stopped answering, so the caller can spare later scenarios
    the same wait (BE-0374).

    An exception nothing here expects, from a step, `setup`, `cleanup`, or `expect`, fails this
    scenario alone as `internal error: …`, so the run keeps every other result. The message is
    masked by `redactor` (the run's own), and `write_error_log` receives the masked traceback.

    Unlike every other exception this catches, `base.BackendCrashError` is never turned into a
    `failure` here (`cleanup` after an existing failure aside) — it propagates, so the run pipeline's own crash-retry loop can see it. The
    interval finalize still runs first (this function's own `finally`), so a recording that was in
    flight when the backend died may already be finalized on disk; that result is attached to the
    exception itself (`crash.partial_artifacts`) before it propagates, so the pipeline's
    exhausted-retry `RunResult` can still show a video that *was* captured on the doomed attempt.
    """
    # Every pause goes through the drivers that must keep delivering browser events (BE-0565), the
    # roster's later members included.
    clock = PumpingClock(
        clock or RealClock(),
        lambda: list(
            {
                id(d): d
                for d in [
                    driver,
                    *(
                        rt.driver
                        for rt in (
                            roster.live(target_runtimes)
                            if roster is not None
                            else (target_runtimes or {})
                        ).values()
                    ),
                ]
            }.values()
        ),
    )
    sink = sink or NullSink()
    ctx = ctx or EvalContext()
    sid = scenario_id or scenario_slug(scenario.name)
    hide_markers = _hides_touch_markers(scenario, target_launch_env)
    # Every *other* declared target gets its own scenario-wide recording too (BE-0428): the single
    # `sink`/`capture` pair above describes the primary alone, so a second target's own video (or
    # deviceLog/appTrace) would otherwise never start — its own lease records nothing, and a
    # multi-target report showing only the primary's footage would look like the other target was
    # never filmed rather than simply never asked to record. Each extra target's own `sid` is
    # namespaced under its name (`{sid}/{name}/…`, the same convention a multi-target `visual`
    # assertion's own evidence dir already uses) so its `scenario.mp4` cannot collide with the
    # primary's file of the same name.
    extra_runtimes = {
        name: rt for name, rt in (target_runtimes or {}).items() if name != primary_target
    }
    # Every driver whose read channel this scenario's record has to speak for.
    channel_drivers = [driver, *(rt.driver for rt in extra_runtimes.values())]
    # Once a second target exists, the primary's own scenario-wide recording nests under its own
    # name too, the same way every other declared target's already does — rather than staying bare
    # at `sid`, alongside `manifest.json` and the rest of the run-level files. `primary_target`
    # must itself be truthy, not just `extra_runtimes`: a caller passing `target_runtimes` without
    # `primary_target` (it defaults to `""`) would otherwise make every name in `target_runtimes`
    # count as "extra" (none of them equals the empty string), nesting the primary's own artifacts
    # under a bare trailing slash (`<sid>//scenario.mp4`) instead of leaving them at `sid`.
    # A roster tracking a later member counts as a second target too: that member is declared but
    # has no runtime until its `foreground`, and every other evidence path already nests (BE-0447).
    nests = bool(extra_runtimes) or (roster is not None and bool(roster.status))
    primary_sid = f"{sid}/{primary_target}" if primary_target and nests else sid
    with tracing.timed("evidence.start"):
        recordings = sink.start_scenario_intervals(
            primary_sid, requested_intervals(scenario, capture)
        )
        extra_recordings = {
            name: rt.sink.start_scenario_intervals(
                f"{sid}/{name}", _without_webcam(requested_intervals(scenario, rt.capture))
            )
            for name, rt in extra_runtimes.items()
        }
    wants_screen_changed = any(r.on.event == "screenChanged" for r in scenario.capture_policy)
    outcomes: list[StepOutcome] = _EmittingOutcomes(emitter=chain, phase="steps")
    before_outcomes: list[StepOutcome] = _EmittingOutcomes(emitter=chain, phase="setup")
    after_outcomes: list[StepOutcome] = _EmittingOutcomes(emitter=chain, phase="cleanup")
    after_verdict = ""
    # One counter for the whole `cleanup` phase: it runs one `run_phase` call per dispatched rule, and
    # a per-call counter would restart each rule at zero, colliding their evidence `step_id`s.
    after_counter = _StepCounter()
    expect_results: list[AssertionResult] = []
    expect_alerts: list[AlertEvent] = []
    # An alert that interrupted one of `expect`'s own queries and matched no `rules` entry — filled by
    # every drain this phase runs, and failing the phase outright once anything lands here (BE-0406
    # Unit 2b), unlike `expect_alerts` above which never fails anything on its own.
    expect_undeclared: list[UndeclaredInterruption] = []
    # The guard's expect-phase dismissing tap: the one actuation that happens outside the step loop, so
    # it is drained here rather than left in the driver's log with no step to carry it (see BE-0315's
    # `expect_alerts` beside it).
    expect_actuations: list[Actuation] = []
    # `RunResult.dropped_expect_actuations`' running total: the driver-side half of that field's
    # disclosure (the report loader's own half is a malformed record found on load, `load.py`'s
    # `_actuations`). Every drain into `expect_actuations` below folds its own `.dropped` in here
    # rather than discarding it, the same disclosure a step's own `drain_actuations` gets via
    # `outcome.dropped_actuations`.
    expect_dropped_actuations = 0
    # What the guard saw blocking the screen during the `expect` retry and could not clear (BE-0402).
    expect_block_note = ""
    # Dialogs and page errors seen after the last step drained, up to the end of `expect`.
    expect_warnings: list[str] = []
    failure: str | None = None
    artifacts: list[Artifact] = []
    # Whether the run got as far as `expect`, and what a failure there left on screen.
    in_expect = False
    expect_artifacts: list[Artifact] = []
    # Every other declared target's own video anchor (BE-0428), filled in the `finally` below once
    # its recording (if any) is finalized; absent for a target that recorded no video, the same
    # "empty means not applicable" convention `target_devices` already uses.
    target_video_anchors: dict[str, float] = {}
    # The anchor pair: a monotonic instant every in-run duration is measured from, and the wall-clock
    # instant it corresponds to. Read back to back so the two describe the same moment as closely as
    # the platform allows — `wall_offset_s` is their difference, and every recorded timestamp is
    # `t + wall_offset_s` for a monotonic instant `t` from this run (the step loop below and
    # `pipeline.py`'s network write both spell the conversion exactly that way).
    scenario_start = clock.now()
    scenario_wall_start = wall_clock()
    wall_offset_s = scenario_wall_start - scenario_start
    # The offset this interval's recording implies is resolved once it is finalized, in the `finally`
    # below — the exact answer is the finished file's own duration, which does not exist yet here.
    video_interval = next((r for r in recordings if r.kind == "video"), None)
    webcam_interval = next((r for r in recordings if r.kind == "webcam"), None)
    webcam_anchor_s = 0.0
    webcam_anchor_approximate = False
    webcam_skipped: list[SkippedCapture] = []
    extra_video_intervals = {
        name: next((r for r in recs if r.kind == "video"), None)
        for name, recs in extra_recordings.items()
    }
    # The tagged snapshot layer is read for the whole run when any selector in it names a `tag`
    # (BE-0577). Set explicitly each way, so a driver a pool reuses never carries the last
    # scenario's mode. A selector without `tag` never sees the layer, so one mode serves every step.
    tagged = _uses_tag_selector(scenario, target_runtimes, interrupts)
    for tagged_driver in (driver, *(rt.driver for rt in (target_runtimes or {}).values())):
        if isinstance(tagged_driver, base.TaggedReadProvider):
            tagged_driver.set_tagged_reads(tagged)
    # Mutable bindings: extract steps populate vars.* during the run; scenario-level
    # expect sees the accumulated values.
    live_bindings: dict[str, str] = dict(bindings or {})
    # Scenario-scoped, and shared across every phase for the same reason `live_bindings` is: what a
    # failing `relaunch` in `steps` latched must still suppress the probe for a `cleanup: on: failure`
    # rule dispatched afterward, which runs through its own freshly built `StepLoopState` (BE-0424).
    app_crash_latches = AppCrashLatches(unconfirmed_launch=app_launch_unconfirmed)
    # Shared across phases, so a `renderSettled` wait first in `steps` still sees what `setup` did.
    actuation_marks: dict[str, ActuationMark] | None = (
        {} if _uses_render_settled(scenario, target_runtimes, interrupts) else None
    )
    # Scenario-scoped for the same reason (BE-0472): a value `steps` derived from a secret stays
    # secret in `cleanup`. The runner passes one object across crash-recovery attempts, so a sink
    # this attempt leased starts out masking what an earlier attempt already derived.
    derived = derived_secrets if derived_secrets is not None else DerivedSecrets()
    for each_sink in (sink, *(rt.sink for rt in (target_runtimes or {}).values())):
        if derived.values:
            each_sink.add_secret_values(derived.values)
        derived.listeners.append(each_sink.add_secret_values)
    internal_error = InternalErrors(redactor or Redactor(None), derived, write_error_log)

    def run_phase(
        steps: list[Step],
        phase_outcomes: list[StepOutcome],
        phase: str,
        phase_cancelled: CancelSource,
        counter: _StepCounter | None = None,
    ) -> str | None:
        # Every phase shares `live_bindings`, so a `setup` step's `vars.*` reaches `steps` and a
        # `cleanup` step can address what `steps` captured; everything else is per-phase.
        return _run_steps(
            driver=driver,
            scenario=scenario,
            steps=steps,
            clock=clock,
            sink=sink,
            alert_guard=alert_guard,
            wants_screen_changed=wants_screen_changed,
            outcomes=phase_outcomes,
            wall_offset_s=wall_offset_s,
            sid=sid,
            network=network,
            relaunch=relaunch,
            bindings=live_bindings,
            control=control,
            progress=progress,
            mailbox=mailbox,
            ctx=ctx,
            webview_bridge=webview_bridge,
            transitions=transitions,
            interrupts=interrupts,
            locale=locale,
            capture=capture,
            cancelled=phase_cancelled,
            phase=phase,
            counter=counter,
            target_runtimes=target_runtimes,
            primary_target=primary_target,
            channel=channel,
            hide_markers=hide_markers,
            app_crash=app_crash_latches,
            capture_app_crash=capture_app_crash,
            roster=roster,
            step_gate=step_gate,
            derived=derived,
            render_settle=render_settle,
            actuation_marks=actuation_marks,
            cycle_settle=cycle_settle,
            on_device_timeout=on_device_timeout,
            reuse_before_screenshot=reuse_before_screenshot,
            mask_text=internal_error.mask,
        )

    try:
        try:
            try:
                if scenario.setup:
                    # A precondition for the scenario, not a step within it: its failure skips `steps`
                    # and `expect` outright, the way an unsatisfiable `preconditions` already fails a
                    # scenario before this function is reached at all.
                    reason = run_phase(list(scenario.setup), before_outcomes, "setup", cancelled)
                    if reason is not None:
                        failure = "setup: " + reason
                if failure is None:
                    failure = run_phase(scenario.steps, outcomes, "", cancelled)
                in_expect = failure is None and bool(scenario.expect)
                if failure is None and roster is not None:
                    # An entry naming a member that is not running would otherwise poll a retired
                    # build's replacement or another app's tree (BE-0447).
                    blocked = _expect_blocked(roster, scenario.expect)
                    failure = f"expect: {blocked}" if blocked is not None else None
                if failure is None and (
                    problem := _unbound_asserts(scenario.expect, live_bindings)
                ):
                    failure = f"expect: {problem}"
                if failure is None and scenario.expect:
                    expect = _interp_asserts(scenario.expect, live_bindings)
                    # The banner clear, visual capture, and clipboard read all run inside
                    # `_evaluate_expect` now, once per referenced target (BE-0428) — a banner
                    # nothing interacted with never reaches the step loop's own per-step sweep
                    # (BE-0416 Unit 8), so each target still needs its own clear before the capture
                    # its own `visual` assertions read.
                    expect_results, dropped = _evaluate_expect(
                        driver,
                        expect,
                        network,
                        clock,
                        ctx=ctx,
                        control=control,
                        channel=channel,
                        hide_markers=hide_markers,
                        cancelled=cancelled,
                        expect_actuations=expect_actuations,
                        wall_offset_s=wall_offset_s,
                        expect_alerts=expect_alerts,
                        scope=derived.scope(live_bindings),
                        target_runtimes=(
                            roster.live(target_runtimes) if roster is not None else target_runtimes
                        ),
                        # The primary in force after the last step: a `setPrimaryTarget` may have
                        # moved it (BE-0447).
                        primary_target=roster.primary if roster is not None else primary_target,
                    )
                    expect_dropped_actuations += dropped
                    # A prompt the backend answered or declined while it was interrupting one of
                    # `expect`'s own queries. Outside the failure branch below: an `expect` that passed
                    # *because* the interruption was answered still has a dismissal to report, and a
                    # declined one fails the phase outright regardless of what the assertions found. The
                    # step loop's own drain has already run and does not cover this phase's queries, and
                    # the next scenario's `setPolicy` clears the buffer outright, so this is the only
                    # chance to read what happened here.
                    expect_drained = drain_interruptions(driver)
                    expect_alerts.extend(expect_drained.alerts)
                    expect_alerts.extend(drain_banner_dismissals(driver))
                    expect_undeclared.extend(expect_drained.undeclared)
                    if not assertions.passed(expect_results) and alert_guard is not None:
                        cleared, expect_block_note = _recover_expect_from_alert(
                            driver, clock, transitions, cancelled
                        )
                        if cleared:
                            # Settled already: `_recover_expect_from_alert` settles after whatever
                            # it cleared, so the retry reads a screen that has stopped moving.
                            expect_results, dropped = _evaluate_expect(
                                driver,
                                expect,
                                network,
                                clock,
                                ctx=ctx,
                                control=control,
                                channel=channel,
                                hide_markers=hide_markers,
                                cancelled=cancelled,
                                expect_actuations=expect_actuations,
                                wall_offset_s=wall_offset_s,
                                expect_alerts=expect_alerts,
                                scope=derived.scope(live_bindings),
                                target_runtimes=(
                                    roster.live(target_runtimes)
                                    if roster is not None
                                    else target_runtimes
                                ),
                                primary_target=(
                                    roster.primary if roster is not None else primary_target
                                ),
                            )
                            expect_dropped_actuations += dropped
                        # The recovery read's records, and whatever interrupted the retry's queries,
                        # are this scenario's: nothing else drains this phase again afterwards, and the
                        # next scenario's policy push would discard them (BE-0406 Unit 2b, BE-0461).
                        # Outside the `if cleared` branch above so a read that cleared nothing is
                        # still covered.
                        retry_drained = drain_interruptions(driver)
                        expect_alerts.extend(retry_drained.alerts)
                        expect_alerts.extend(drain_banner_dismissals(driver))
                        expect_undeclared.extend(retry_drained.undeclared)
                    if not assertions.passed(expect_results):
                        failure = "expect: " + _fail_reason(expect_results)
                        if expect_block_note:
                            failure += f" \u2014 {expect_block_note}"
                    if expect_undeclared:
                        # Overrides whatever `failure` above holds, even None when `expect` otherwise
                        # passed: an interruption no rule named is evidence the scenario's assumptions
                        # were wrong regardless of what the assertions checked afterward (BE-0406 Unit
                        # 2b). Appended to an existing failure rather than replacing it, so the
                        # assertion mismatch's own detail is not lost alongside the alert that caused it.
                        note = undeclared_interruption_note(expect_undeclared)
                        failure = f"{failure} \u2014 {note}" if failure else "expect: " + note
            except ControlChannelError as exc:
                # A command that could not be shown to have taken effect fails the scenario rather than
                # letting it proceed on an app state bajutsu never established (BE-0365). It lands as an
                # ordinary failure, so the verdict stays machine-checkable and the cause is in the report.
                failure = f"control channel: {exc}"
            except SubstitutedValueError as exc:
                failure = f"expect: {exc}"
            except base.UnsupportedAction as exc:
                # A construct the backend refuses outside a step body (an `expect` entry, an `if`
                # condition, an interrupt check before an act) — normally refused by the preflight
                # before a lease (BE-0466). Failing this scenario keeps one bypassed check from
                # escaping `run_all` and discarding every other scenario's result.
                failure = f"unsupported: {exc}"
            except device_errors.DeviceError as exc:
                # A device fault outside a step body (an `expect` read); a step's own is already its
                # outcome. Failing this scenario keeps the results the run has earned.
                if isinstance(exc, device_errors.DeviceTimeout) and on_device_timeout is not None:
                    on_device_timeout()
                failure = f"device fault: {exc}"
            except RunCancelled:
                # A cancelled run is a failed run, not a silent gap: the scenario the cancel interrupted
                # (or one whose first boundary was already past it) fails with the one spelling
                # downstream reads, and the `finally` below still finalizes its intervals — so the
                # report and the manifest are written exactly as they are for any other failure
                # (BE-0370).
                failure = CANCELLED_FAILURE
            except base.BackendCrashError:
                raise  # the run pipeline's crash retry owns this
            except Exception as exc:  # noqa: BLE001  # one scenario's fault must not end the run
                failure = internal_error(exc)
            if in_expect and failure is not None and failure != CANCELLED_FAILURE:
                # Ahead of `cleanup`, which moves the screen on.
                expect_artifacts = _keep_expect_evidence(
                    driver,
                    sink,
                    scenario.expect,
                    sid,
                    target_runtimes=target_runtimes,
                    primary_target=primary_target,
                    roster=roster,
                    nests=nests,
                    derived=derived,
                    expect_alerts=expect_alerts,
                )
            if in_expect:
                # Ahead of `cleanup` too, whose first step would otherwise claim them.
                runtimes = (
                    roster.live(target_runtimes) if roster is not None else target_runtimes or {}
                )
                expect_warnings.extend(drain_page_events(driver))
                drained = {id(driver)}
                for name, rt in runtimes.items():
                    if id(rt.driver) in drained:
                        continue
                    drained.add(id(rt.driver))
                    # Named, so the one flat list still says which page raised each event.
                    expect_warnings.extend(
                        f"{name}: {event}" for event in drain_page_events(rt.driver)
                    )
            if chain is not None:
                # After `expect` settles, so a retry's earlier results are not chained, and before
                # `cleanup`, the order the manifest's chain walks the phases in.
                for verdict in expect_results:
                    chain.record("expect", asdict(verdict))
            if scenario.cleanup:
                # Reached on every path out of `steps`/`expect`, the cancelled one included — the same
                # reason the `finally` below finalizes unconditionally.

                def run_cleanup_entry(steps: list[Step], src: CancelSource) -> str | None:
                    try:
                        return run_phase(steps, after_outcomes, "cleanup", src, after_counter)
                    except (RunCancelled, base.BackendCrashError, device_errors.DeviceError):
                        raise  # `_dispatch_cleanup` and the pipeline own these
                    except Exception as exc:  # noqa: BLE001  # the remaining entries still run
                        return internal_error(exc)

                failure, after_verdict = _dispatch_cleanup(
                    list(scenario.cleanup),
                    failure,
                    run_cleanup_entry,
                    clock,
                    cancelled,
                )
        finally:
            with tracing.timed("evidence.stop"):
                artifacts = sink.finish_scenario_intervals(primary_sid, recordings)
            # After the finalize, not before it: stopping the recording is what lets its own duration
            # place its origin, which is a measurement rather than the start-confirmation proxy a
            # scenario-start resolution would have to settle for (the correction BE-0346 introduced).
            video_start_offset = _resolve_video_start_offset(video_interval, scenario_start)
            dropped_captures = _dropped_captures(sink)
            if webcam_interval is not None and any(a.kind == "webcam" for a in artifacts):
                # Its own origin, not the screen recording's: the two start at different moments.
                webcam_anchor_s = scenario_wall_start + _resolve_video_start_offset(
                    webcam_interval, scenario_start
                )
                webcam_anchor_approximate = (
                    webcam_interval.measured_start is None and webcam_interval.true_start is None
                )
            elif webcam_interval is not None and not any(
                c.kind == "webcam" for c in dropped_captures
            ):
                # Started, yet no clip came out of the finalize and the sink reported no drop
                # (ffmpeg wrote nothing): disclosed on the result, never a run failure. A clip the
                # sink dropped carries its own, more specific reason.
                webcam_skipped.append(
                    SkippedCapture("webcam", "the webcam recording could not be finalized")
                )
            # Every other declared target's own recording finalizes here too (BE-0428), tagged with
            # its own name so the report can tell two scenario-wide videos apart and each gets its
            # own anchor — a second target's video rarely starts at the same instant the primary's
            # does (a browser context opens on a different schedule than a Simulator boot), so one
            # shared anchor would seek it to the wrong frame.
            for name, rt in extra_runtimes.items():
                extra_artifacts = rt.sink.finish_scenario_intervals(
                    f"{sid}/{name}", extra_recordings[name]
                )
                artifacts += [replace(a, target=name) for a in extra_artifacts]
                dropped_captures += _dropped_captures(rt.sink)
                if any(a.kind == "video" for a in extra_artifacts):
                    target_video_anchors[name] = scenario_wall_start + _resolve_video_start_offset(
                        extra_video_intervals[name], scenario_start
                    )
    except base.BackendCrashError as crash:
        # The `finally` above already ran, so a recording that was in flight when the backend
        # died is already finalized on disk and named in `artifacts` — attach it to the crash
        # itself before it propagates. The pipeline's exhausted-retry `RunResult` never reaches
        # the `return` below, so this is the only way a video that *was* captured on a doomed
        # attempt still reaches the report instead of a bare "video unavailable" disclosure.
        crash.partial_artifacts = artifacts
        raise

    _warn_unbound_interrupts(scenario, target_runtimes, interrupts, live_bindings)
    # An operator who actuated the app during a `--step` pause has made this a hand-driven run: it
    # fails whatever the assertions said, so it cannot be mistaken for evidence the scenario passes.
    manual_action = step_gate.manual_action if step_gate is not None else None
    if manual_action and failure is None:
        failure = f"interactive: {manual_action}"
    return RunResult(
        scenario=scenario.name,
        ok=failure is None,
        steps=list(outcomes),
        expect_results=expect_results,
        failure=failure,
        artifacts=artifacts + expect_artifacts,
        backend=getattr(driver, "name", ""),
        duration_s=max(0.0, clock.now() - scenario_start),
        video_anchor_s=scenario_wall_start + video_start_offset,
        target_video_anchors=target_video_anchors,
        webcam_anchor_s=webcam_anchor_s,
        webcam_anchor_approximate=webcam_anchor_approximate,
        skipped_captures=webcam_skipped + dropped_captures,
        device_notes=(
            [STALLED_WEBCAM_NOTE]
            if failure is not None
            and webcam_interval is not None
            and webcam_interval.start_confirmed is False
            else []
        ),
        wall_offset_s=wall_offset_s,
        expect_alerts=expect_alerts,
        expect_actuations=expect_actuations,
        dropped_expect_actuations=expect_dropped_actuations,
        expect_warnings=expect_warnings,
        channel_notes=[note for d in channel_drivers for note in drain_channel_notes(d)],
        channel_degraded="; ".join(filter(None, map(channel_degraded, channel_drivers))),
        before_outcomes=list(before_outcomes),
        after_outcomes=list(after_outcomes),
        after_verdict=after_verdict,
        interactive=manual_action or "",
        derived_secrets=list(derived.values),
    )


def _keep_expect_evidence(
    driver: base.Driver,
    sink: EvidenceSink,
    expect: list[Assertion],
    sid: str,
    *,
    target_runtimes: Mapping[str, TargetRuntime] | None,
    primary_target: str,
    roster: TargetRoster | None,
    nests: bool,
    derived: DerivedSecrets,
    expect_alerts: list[AlertEvent],
) -> list[Artifact]:
    """A screenshot and tree per target a failed `expect` block involved, under `<sid>/expect/`."""
    runtimes = roster.live(target_runtimes) if roster is not None else target_runtimes or {}
    primary = roster.primary if roster is not None else primary_target
    names = dict.fromkeys(
        # A member that is not running has no screen of its own: the primary's stands for it.
        primary
        if roster is not None
        and a.target
        and roster.status_of(a.target) is not MemberStatus.RUNNING
        else a.target or primary
        for a in expect
    )
    out: list[Artifact] = []
    for name in names:
        rt = runtimes.get(name)
        group_driver = driver if rt is None else rt.driver
        group_sink = sink if rt is None else rt.sink
        # A member brought up mid-run has a sink the derived values never reached.
        if derived.values:
            group_sink.add_secret_values(derived.values)
        step_id = f"{sid}/expect/{name}" if nests and name else f"{sid}/expect"
        taken: list[Artifact] = []
        if (
            keep_failure_evidence(group_sink, group_driver, group_driver, step_id, taken)
            is not None
        ):
            # The next phase must not drain what interrupted this read as its own.
            try:
                expect_alerts.extend(drain_interruptions(group_driver).alerts)
            except Exception as exc:  # noqa: BLE001  # evidence never becomes a second failure
                _logger.warning("draining after failure evidence failed (%s)", type(exc).__name__)
        out.extend(replace(a, target=name if nests else "") for a in taken)
    return out


def _dismiss_blocking_tip(driver: base.Driver, scenario: Scenario) -> bool:
    """Clear a TipKit tip blocking the screen, when this scenario opted in; True if one was cleared.

    Deliberately narrow: it fires only after a step already failed, so a passing run never pays a
    query for it, and a scenario that did not ask keeps today's behavior exactly. The driver decides
    what identifies a tip, so no backend-specific selector reaches this layer.
    """
    if not scenario.dismisses_tips:
        return False
    if base.Capability.HANDLE_TIPKIT_TIP not in driver.capabilities():
        return False
    return driver.dismiss_blocking_tip()


def _tip_poll_hook(
    driver: base.Driver,
    scenario: Scenario,
    interrupt_poll: Callable[[list[base.Element]], bool] | None,
) -> Callable[[list[base.Element]], bool] | None:
    """Compose the mid-wait TipKit dismiss onto a step's interrupt-poll hook, or return it unchanged.

    Dismissing while the wait is still blocked is what keeps most runs off the post-failure retry
    path: the tip goes as soon as a poll sees it, and the wait's remaining budget is spent on the
    target rather than on a screen nothing can reach. The dismiss never ends the wait — `True` is
    reserved for "a recovery failed", so reporting one here would abort a wait that is now free to
    succeed. The poll's tree is passed down so the overwhelmingly common "no tip" answer needs no
    query of its own; only an actual tip costs the driver a fresh snapshot to mint a handle from.
    """
    if not scenario.dismisses_tips:
        return interrupt_poll
    if base.Capability.HANDLE_TIPKIT_TIP not in driver.capabilities():
        return interrupt_poll

    dismissed = 0

    def poll(elements: list[base.Element]) -> bool:
        nonlocal dismissed
        # The poll's own tree is handed to the driver, so ruling a tip out — the case on nearly every
        # tick — costs no query and a guarded wait polls at its usual rate.
        if dismissed < _TIP_MAX_DISMISSES and driver.dismiss_blocking_tip(elements):
            dismissed += 1
        return interrupt_poll(elements) if interrupt_poll is not None else False

    return poll


# How long a swipe's clearance is re-checked before the shutter proceeds regardless, so a banner
# still mid-animation when the swipe lands does not reach the screenshot this sweep exists to
# protect (BE-0416). The same kind of wait `NotificationBannerDismisser.swift` re-observes a
# banner's absence by, though not the same budget: the runner's monitor waits longer, because
# declining there can stop the runner (#2156), while proceeding here costs at most a banner in one
# screenshot. A condition wait against the injected `clock`, not a fixed sleep or a real-time
# deadline: each tick is a real presence query, and a fake clock in tests never pays the real 2s.
_BANNER_CLEARANCE_TIMEOUT = 2.0
_BANNER_CLEARANCE_POLL = 0.1


def _clear_notification_banner(driver: base.Driver, clock: Clock) -> AlertEvent | None:
    """Swipe away a foreground notification banner if one is showing right now (BE-0416 Unit 8).

    A single unconditional check, no rate limit: for the `expect`-phase visual capture and a
    step-level `visual` assert's own capture, both of which call this directly and each of which
    pays it once per capture — the `expect` one at most once or twice a scenario, a step-level one
    once per step (or per `forEach` iteration) that carries a `visual` entry, regardless of the
    scenario's total step count. `_sweep_notification_banner` below is the rate-limited wrapper the
    per-step call site needs instead, since that one runs unconditionally on every step.

    The swipe's clearance is re-confirmed by a bounded poll before returning, mirroring the
    interruption monitor's own discipline (Unit 4's Swift path never claims a dismissal it has not
    observed) — otherwise a banner still mid-dismissal-animation when the swipe lands would still
    reach the very screenshot this sweep exists to protect. A confirmed-gone banner returns at
    once; an unconfirmed one is logged, since a corrupted `after.png` or a failed `visual` diff
    with nothing pointing at the banner reproduces, in miniature, the invisibility this whole
    mechanism exists to end — the same reasoning the Swift path's own decline log carries.

    A degenerate frame (a banner caught mid-appearance or mid-dismissal, not yet settled) is left
    alone rather than swiped: `notification_banner_swipe_points` returns `None` whenever the
    resulting gesture would travel too little to act as a dismissal — including, at the extreme,
    a downward or zero-length drag, which SpringBoard would read as its own notification-shade
    gesture instead. The next poll (this call, or the per-step sweep's own next tick) reads the
    frame again once it has settled.

    The swipe's distances are scaled by the backend's own units per point
    (`base.DisplayScaleProvider`), since they were measured in iOS points and an Android backend
    addresses raw pixels (BE-0496 Unit 4); a backend without the protocol works in points already.

    Returns:
        A `notificationBanner` record when the swipe is confirmed, for the caller to keep with its
        own alerts (BE-0496 Unit 5), so a banner this sweep clears reaches the report rather than
        only an unexplained swipe in the actuation log. Its label is empty: the sweep reads only a
        frame, never the notification's text, which is also what tells it apart from a dismissal a
        driver or the interruption monitor made. None when nothing was swiped or the banner outlived
        the wait.
    """
    if base.Capability.HANDLE_NOTIFICATION_BANNER not in driver.capabilities():
        return None
    frame = driver.notification_banner_frame()
    if frame is None:
        return None
    scale = driver.display_scale() if isinstance(driver, base.DisplayScaleProvider) else 1.0
    points = base.notification_banner_swipe_points(frame, scale)
    if points is None:
        return None
    # Re-checked immediately before the gesture, mirroring `NotificationBannerDismisser.swift`'s own
    # `banner.exists` guard: the banner can lose the race with its own auto-dismissal between the
    # frame read above and this swipe, and a flick delivered at its former position would land on
    # whatever the app under test draws there — a gesture the scenario never asked for, recorded as
    # its own actuation.
    if driver.notification_banner_frame() is None:
        return None
    frm, to = points
    try:
        driver.swipe(frm, to)
    except (base.NotificationBannerBlocking, base.TouchNotDelivered) as exc:
        # A backend that guards its own gestures (BE-0496) can refuse this flick if the banner moved
        # between the reads. The sweep protects a screenshot, so it logs and leaves the banner rather
        # than unwinding the whole run.
        _logger.warning("notification banner sweep could not swipe: %s", exc)
        return None
    deadline = clock.now() + _BANNER_CLEARANCE_TIMEOUT
    while True:
        if driver.notification_banner_frame() is None:
            # A read channel that degraded since the swipe may have gone blind to banners, so an
            # absence it reports confirms nothing; claiming a dismissal on it would misreport.
            if isinstance(driver, base.ChannelHealthReporter) and driver.channel_degraded():
                return None
            return AlertEvent(kind="notificationBanner")
        if clock.now() >= deadline:
            _logger.warning(
                "notification banner still on screen %.0fs after the swipe; the capture that "
                "follows may carry it (BE-0416)",
                _BANNER_CLEARANCE_TIMEOUT,
            )
            return None
        clock.sleep(_BANNER_CLEARANCE_POLL)


def _clear_notification_banner_before_visual_capture(
    ctx: EvalContext,
    driver: base.Driver,
    clock: Clock,
    expect_actuations: list[Actuation],
    wall_offset_s: float,
    expect_alerts: list[AlertEvent] | None = None,
) -> int:
    """`_clear_notification_banner`, gated on an actual `visual` assertion being present.

    Mirrors the gate `_capture_visual_actual` itself applies (`ctx.visual is None`), so a scenario
    with no `visual` in `expect` pays no extra query at either of that function's two call sites.

    Drains the swipe into `expect_actuations` at once: left in the driver's own log, it would
    otherwise strand until some later drain (the next scenario's first step, since a lease's
    driver outlives one scenario) picks it up as a phantom actuation nobody performed there.

    `expect_alerts` receives the sweep's `notificationBanner` record, beside the phase's other
    dismissals (`RunResult.expect_alerts`).

    Returns:
        How many records that drain had to discard — the caller's own share of
        `RunResult.dropped_expect_actuations`, since this function has no `StepOutcome` of its
        own to carry the disclosure the way a step's `drain_actuations` call does.
    """
    if ctx.visual is None:
        return 0
    swept = _clear_notification_banner(driver, clock)
    if swept is not None and expect_alerts is not None:
        expect_alerts.append(swept)
    return _drain_into_expect_actuations(driver, expect_actuations, wall_offset_s)


def _drain_into_expect_actuations(
    driver: base.Driver, expect_actuations: list[Actuation], wall_offset_s: float
) -> int:
    """Drain `driver`'s actuation log into `expect_actuations`, returning its own `dropped` count.

    The one place this phase's two drain sites (the guard's dismissing tap, the banner sweep above)
    share the disclosure `RunResult.dropped_expect_actuations` needs — neither has a `StepOutcome`
    of its own to carry a truncated drain the way `outcome.dropped_actuations` does.
    """
    drained = drain_actuations(driver, wall_offset_s)
    expect_actuations.extend(drained.records)
    return drained.dropped


def _sweep_notification_banner(
    driver: base.Driver, clock: Clock, alert_guard: AlertGuardConfig | None, state: StepLoopState
) -> AlertEvent | None:
    """Clear a foreground notification banner sitting on screen, before it corrupts a screenshot.

    Unlike the interruption-monitor path (BE-0416 Unit 4), a banner nothing is interacting with
    never reaches XCUITest's interruption monitor at all — a plain query never invokes it, so the
    banner stays up through every non-interactive read. Called unconditionally, once per step,
    right before that step's own `after.png` shutter starts, which is the corrupted capture this
    unit exists to reach; the rate limit below is what keeps the added SpringBoard query cheap
    rather than paid on every step.

    No scenario/CLI toggle (BE-0416 Unit 8): a scenario cannot observe a banner, so none can be
    broken by clearing it — the same "no known use for a toggle" the interruption path's own
    design already established (Unit 4). The interval reuses whatever `pollInterval` the guard
    resolved for this scenario when the guard is configured, so the two SpringBoard polls (this
    one and `_AlertGuardGate`'s own) share one cadence; a scenario with the guard off still gets
    BE-0315's plain default, since nothing here is the guard's to turn off.

    Returns:
        `_clear_notification_banner`'s dismissal record, for the step's own alerts; None on a tick
        the rate limit skipped or one that cleared nothing.
    """
    interval = alert_guard.poll_interval if alert_guard is not None else DEFAULT_ALERT_POLL_INTERVAL
    now = clock.now()
    last = state.last_notification_banner_poll_at
    if last is not None and now - last < interval:
        return None
    state.last_notification_banner_poll_at = now
    return _clear_notification_banner(driver, clock)


def _condition_holds(
    driver: base.Driver,
    condition: Assertion,
    network: NetworkSource,
    bindings: dict[str, str],
    scope: VarScope | None,
    label: str,
) -> tuple[bool | None, str]:
    """One fresh read of the screen against *condition*: (holds, "") or (None, why it cannot run).

    The single read `if` and `while` share (BE-0566). An ambiguous selector in a value or label
    condition does not raise here: it evaluates to false, so a `while` ends the way an `if` takes
    its `else`. A read that cannot run at all (an invalid `css` string, a member whose app is not
    in front) is the second shape, never a false condition.
    """
    if problem := _unbound_asserts([condition], bindings):
        return None, f"{label}: {problem}"
    try:
        interp_condition = _interp_asserts([condition], bindings)[0]
    except SubstitutedValueError as e:
        return None, f"{label}: {e}"
    # Every read belongs inside, not `raise_on_invalid_css` alone. `query()` raises `AppNotInFront`
    # on a device-group member whose app is behind another, and the attribute and `css` reads
    # `_with_attributes` makes stay in so a `SelectorError` from either fails the step the same
    # way. No layer above catches it for a control-flow step, and an escaping exception would
    # discard every scenario's result in the run.
    try:
        elements = driver.query()
        ctx = _with_attributes(EvalContext(vars=scope), driver, [interp_condition])
        raise_on_invalid_css(ctx)
    except base.SelectorError as e:
        return None, f"{label}: {e}"
    results = assertions.evaluate(elements, [interp_condition], network(), ctx=ctx)
    return assertions.passed(results), ""


def _run_if(
    driver: base.Driver,
    if_block: If,
    network: NetworkSource,
    bindings: dict[str, str],
    exec_steps: _ExecSteps,
    scope: VarScope | None = None,
) -> tuple[bool, str]:
    """Evaluate the condition (with interpolation) and run the matching branch."""
    holds, error = _condition_holds(
        driver, if_block.condition, network, bindings, scope, "if condition"
    )
    if holds is None:
        return False, error
    branch = if_block.then if holds else (if_block.else_ or [])
    if not branch:
        return True, ""
    failure = exec_steps(branch, driver)
    return (True, "") if failure is None else (False, failure)


def _run_while(
    driver: base.Driver,
    loop: While,
    network: NetworkSource,
    bindings: dict[str, str],
    exec_steps: _ExecSteps,
    scope: VarScope | None,
    checks: list[bool],
) -> tuple[bool, str, int]:
    """Repeat the body while the condition holds, at most `maxIterations` times (BE-0566).

    The condition is read before every run and once more after the last allowed one, so a loop
    that is still true at the bound fails instead of passing. *checks* receives every read's
    result in order, so the manifest records what each check saw. Returns (ok, reason, body runs).
    """
    runs = 0
    while True:
        holds, error = _condition_holds(
            driver, loop.condition, network, bindings, scope, "while condition"
        )
        if holds is None:
            return False, error, runs
        checks.append(holds)
        if not holds:
            return True, "", runs
        if runs >= loop.max_iterations:
            shown = json.dumps(loop.condition.model_dump(by_alias=True, exclude_none=True))
            return (
                False,
                f"while: condition {shown} still held after {runs} runs "
                f"(maxIterations: {loop.max_iterations})",
                runs,
            )
        runs += 1
        failure = exec_steps(loop.steps, driver)
        if failure is not None:
            return False, failure, runs


def _run_for_each(
    driver: base.Driver,
    loop: ForEach,
    bindings: dict[str, str],
    exec_steps: _ExecSteps,
) -> tuple[bool, str]:
    """Iterate over elements matching the (interpolated) selector."""
    authored_sel = loop.sel.model_dump(by_alias=True)
    if problem := _unbound_problem(authored_sel, bindings):
        return False, f"forEach: {problem}"
    sel_dict = interp.interpolate(authored_sel, bindings)
    try:
        sel = validate_substituted(ElementSelector, sel_dict).as_selector()
    except SubstitutedValueError as e:
        return False, f"forEach: {e}"
    # Resolved once, before the first iteration (BE-0542): a `css` match comes from the page, and a
    # body that re-renders must not change which elements the loop visits.
    # A failed read fails the step, as in `_condition_holds`: `css_matches` raises on a string the
    # browser rejects, and `query()` on a member whose app is not in front.
    try:
        matched = (
            css_matches(driver, sel["css"]) if "css" in sel else base.find_all(driver.query(), sel)
        )
    except base.SelectorError as e:
        return False, f"forEach: {e}"
    for el in matched:
        ident = el.get("identifier")
        if not ident:
            return False, f"forEach: matched element has no identifier (label={el.get('label')!r})"
        bindings[f"vars.{loop.as_}"] = ident
        failure = exec_steps(loop.steps, driver)
        if failure is not None:
            return False, failure
    return True, ""


def _expect_blocked(roster: TargetRoster, expect: list[Assertion]) -> str | None:
    """Why a top-level `expect` entry cannot run against the member it resolves to, or None."""
    for a in expect:
        problem = roster.unavailable(a.target or roster.primary, "assert")
        if problem is not None:
            return problem
    return None


def _config_for(cfg: _LoopConfig, rt: TargetRuntime) -> _LoopConfig:
    """*cfg* with every field one target's own runtime owns replaced (BE-0428).

    Everything not replaced here — the scenario, the clock, the anchor offset, the evidence sid,
    the phase label, the cancel source, ``hide_markers`` — describes the *run*, not a target, so a
    per-target runner inherits the primary's unchanged (``hide_markers`` is a property of the whole
    visual-capture group, not of one target — see `TargetRuntime`'s own docstring). The rest are
    each bound to one lease, and handing a step the wrong one would read another target's screen or
    write into another target's evidence.
    """
    return replace(
        cfg,
        driver=rt.driver,
        sink=rt.sink,
        alert_guard=rt.alert_guard,
        network=rt.network,
        relaunch=rt.relaunch,
        control=rt.control,
        ctx=rt.ctx,
        mailbox=rt.mailbox,
        webview_bridge=rt.webview_bridge,
        transitions=rt.transitions,
        reuse_before_screenshot=rt.reuse_before_screenshot,
        render_settle=rt.render_settle,
        cycle_settle=rt.cycle_settle,
        interrupts=rt.interrupts,
        locale=rt.locale,
        capture=rt.capture,
        channel=cast("Collector | None", rt.channel),
    )


def _run_steps(
    driver: base.Driver,
    scenario: Scenario,
    steps: list[Step],
    clock: Clock,
    sink: EvidenceSink,
    alert_guard: AlertGuardConfig | None,
    wants_screen_changed: bool,
    outcomes: list[StepOutcome],
    wall_offset_s: float,
    sid: str,
    network: NetworkSource,
    relaunch: RelaunchFn | None = None,
    bindings: dict[str, str] | None = None,
    control: DeviceControl | None = None,
    progress: ProgressFn | None = None,
    mailbox: MailboxReader | None = None,
    ctx: EvalContext | None = None,
    webview_bridge: DomSource | None = None,
    transitions: TransitionSource = _no_transitions,
    interrupts: list[Interrupt] | None = None,
    locale: str | None = None,
    capture: list[str] | None = None,
    cancelled: CancelSource = not_cancelled,
    phase: str = "",
    counter: _StepCounter | None = None,
    target_runtimes: Mapping[str, TargetRuntime] | None = None,
    primary_target: str = "",
    channel: Collector | None = None,
    hide_markers: bool = False,
    app_crash: AppCrashLatches | None = None,
    capture_app_crash: Callable[[], list[tuple[str, bytes]]] | None = None,
    roster: TargetRoster | None = None,
    step_gate: StepGate | None = None,
    derived: DerivedSecrets | None = None,
    render_settle: RenderSettle | None = None,
    actuation_marks: dict[str, ActuationMark] | None = None,
    cycle_settle: CycleSettle | None = None,
    on_device_timeout: Callable[[], None] | None = None,
    reuse_before_screenshot: bool = True,
    mask_text: Callable[[str], str] = str,
) -> str | None:
    """Run one phase's step loop, appending outcomes; return the failure string or None.

    ``steps`` is the list to run — the scenario's own, or a `setup` / `cleanup` hook's (BE-0392).
    Each phase gets its own `StepLoopState`, so its steps are numbered from zero and reported as
    their own block, while ``bindings`` stays the one dict every phase shares.

    ``counter`` continues an already-started phase's numbering. The `cleanup` phase runs one call per
    dispatched rule, so without it every rule would restart at zero — two rules' first steps would
    then claim the same evidence `step_id` and overwrite each other's screenshots.

    ``bindings`` is a mutable dict (guaranteed by ``run_scenario``) — extract
    steps add ``vars.*`` entries so that subsequent steps and scenario-level
    ``expect`` can reference them.

    ``target_runtimes`` (BE-0428) is one live bundle per target the scenario declares; a step naming
    one is dispatched to a runner built over *that* target's driver and evidence. Every such runner
    shares this call's single ``StepLoopState``, so one numbering, one outcome list, and one
    ``bindings`` dict span every target — which is what lets a value one target's ``extract``
    captured reach an assertion against another.

    ``channel``/``hide_markers`` back a step-level ``visual`` assert's own capture, the same two
    inputs ``_capture_visual_actual`` already takes at ``expect``."""
    assert bindings is not None
    state = StepLoopState(
        counter=counter or _StepCounter(),
        outcomes=outcomes,
        bindings=bindings,
        # Scenario-scoped like `bindings`: a caller that builds no shared object (a test driving one
        # phase directly) gets a fresh one, which simply starts every latch cleared.
        app_crash=app_crash if app_crash is not None else AppCrashLatches(),
        roster=roster,
        derived=derived if derived is not None else DerivedSecrets(),
        actuation_marks=actuation_marks,
    )
    cfg = _LoopConfig(
        driver=driver,
        scenario=scenario,
        clock=clock,
        sink=sink,
        alert_guard=alert_guard,
        wants_screen_changed=wants_screen_changed,
        wall_offset_s=wall_offset_s,
        sid=sid,
        network=network,
        relaunch=relaunch,
        control=control,
        progress=progress,
        mailbox=mailbox,
        ctx=ctx,
        webview_bridge=webview_bridge,
        transitions=transitions,
        interrupts=interrupts,
        locale=locale,
        capture=capture,
        capture_app_crash=capture_app_crash,
        phase=phase,
        cancelled=cancelled,
        step_gate=step_gate,
        channel=channel,
        hide_markers=hide_markers,
        render_settle=render_settle or RenderSettle(),
        cycle_settle=cycle_settle or CycleSettle(),
        on_device_timeout=on_device_timeout,
        reuse_before_screenshot=reuse_before_screenshot,
        mask_text=mask_text,
    )
    # Imported in the body, not at module load: `_StepRunner` calls six helpers from this module,
    # so rule 5 breaks the cycle the split creates on the single edge back into it.
    from ._step_runner import _StepRunner

    primary = _StepRunner(state, cfg, primary_target)
    if roster is not None:
        target_runtimes = roster.live(target_runtimes)
    if target_runtimes:
        by_target = {
            name: (
                primary
                if name == primary_target
                else _StepRunner(state, _config_for(cfg, rt), name)
            )
            for name, rt in target_runtimes.items()
        }
        for runner in by_target.values():
            runner.by_target = by_target
    result = primary.exec_steps(steps, driver, declared=not phase)
    _logger.debug("%s: %d runner-issued screen reads (BE-0234)", sid, state.total_reads)
    # No end-of-run safety capture here: every step that acts shoots its own `after.png` in
    # `_handle_action`, so the net only reached the step that returns before acting at all, where it
    # paired post-run pixels with a pre-action tree (BE-0341, "Later revision").
    return result


def _recover_expect_from_alert(
    driver: base.Driver,
    clock: Clock,
    transitions: TransitionSource,
    cancelled: CancelSource,
) -> tuple[bool, str]:
    """Clear what may be blocking a failed `expect`, once: whether a retry is worth it, and the note
    naming what still blocks the screen (BE-0461 Unit 5).

    One forced resolving read, on a backend answering alerts inside its own reads; every other
    backend has nothing here to clear. The assertions keep reading through `Driver.query`, so a read
    never changes the screen in the middle of the check itself. The screen settles after an answer,
    or after a showing the pacing memo withheld, before the caller evaluates again.
    """
    if base.Capability.RESOLVE_ALERTS not in driver.capabilities() or not isinstance(
        driver, base.AlertResolvingTarget
    ):
        return False, ""
    recovery = driver.query_resolving("true", force_check=True)
    cleared = bool(recovery.drained.tapped) or recovery.withheld
    if cleared:
        settle_after_alert_dismiss(driver, clock, transitions=transitions, cancelled=cancelled)
    return cleared, records_note(recovery.drained)
