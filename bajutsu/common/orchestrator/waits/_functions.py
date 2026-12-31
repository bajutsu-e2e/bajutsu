"""Wait on a condition rather than a clock — never a fixed sleep (prime directive 2)."""

from __future__ import annotations

import operator
import os
from collections.abc import Callable, Sequence

from bajutsu.common import assertions
from bajutsu.common.cancellation import CancelSource, RunCancelled, not_cancelled
from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import TransitionSource, _no_transitions
from bajutsu.common.orchestrator.types import (
    AlertEvent,
    AlertGuardConfig,
    AlertTitleCheck,
    Clock,
    NetworkSource,
    UndeclaredInterruption,
    _no_network,
    observed_alert_labels,
    selector_names_button,
    undeclared_interruption_note,
)
from bajutsu.common.scenario import (
    CycleSettle,
    Gone,
    RenderSettle,
    SystemAlertRole,
    Wait,
    WaitRequest,
)
from bajutsu.common.scenario.system_alerts import TITLE_MARKER

from ._alert_guard_gate import _AlertGuardGate
from ._heartbeat import _Heartbeat
from ._shared import WaitTick, _logger
from .recurrence import RecurrenceTracker
from .render_settle import ActuationMark, wait_render_settled
from .resolving_reads import ResolvingReads
from .wait_trace import WaitTrace

_POLL = 0.05
_SETTLE_POLLS = 2  # consecutive unchanged polls that count as "settled" (tree-diff fallback)
# Quiescence window for the signal-based settle path (BE-0310): once no further screen-transition
# has been reported for this long, the last transition is taken as finished. Short by design —
# `viewDidAppear` already fires *after* the appearance transition completes, so this only smooths
# over a chained transition posting more than one report in quick succession, not a whole
# animation's duration.
_TRANSITION_QUIESCENCE = 0.3


# A lane may raise the floor under a wait's ceiling: a condition wait returns the instant it is
# satisfied, so a larger ceiling never slows a fast backend — it only gives a slow environment
# (e.g. the CI x86_64 software-rendered emulator) time to draw before the step is failed. Set by
# the Android e2e lane so the shared scenarios' `timeout: 5` need not be retuned per backend.
_FLOOR_ENV = "BAJUTSU_MIN_WAIT_TIMEOUT"


# The `handleSystemAlert` step's own read of the alert's buttons, on its own wall clock (BE-0406).
# The cadence the XCUITest driver's polling loop paid before that wait moved here, so the step
# notices its target prompt no slower than it did — and deliberately independent of the guard's
# `poll_interval`, which paces a cross-process probe a scenario may widen on purpose
# (`pollInterval: 5`, to keep stacked prompts up across one probe). Coupling the two would put that
# widened gap between the step and its own prompt.
_SYSTEM_ALERT_POLL = 0.2

# What the step's own tap passes the driver: query once and tap if the button is there, else fail
# fast. The waiting is this loop's job, not the driver's.
_STEP_TAP_TIMEOUT = 0.0


# How long a post-dismiss settle may spend before its caller proceeds anyway. Its own budget, not an
# alias of `_TREE_RETAP_DELAY` above: the two happen to agree on the horizon at which any real
# dismiss animation is over, but they pace different things, and tuning the in-tree re-tap cadence
# must not silently shorten this. It is a cap, not a cost — the common case returns after two
# unchanged polls (~0.1s). Two screens spend it in full: one that never holds still, and one
# carrying no identifiers at all, which `_wait_settled`'s tree-diff branch can never call stable
# (an unlabelled build, a page with no test ids). There it degrades to a bounded delay that buys
# only the animation window, which is still the right outcome for the retry that follows.
_DISMISS_SETTLE_TIMEOUT = 1.0


def describe_wait(w: Wait) -> str:
    """A human-readable description of what a wait is blocked on, for live progress.

    Renders the condition as `key=value` — `for id='home.title'`, `until gone id='spinner'`,
    `until request GET /login`, `until settled` / `until screenChanged` — reusing the assertion
    report's `sel_str` so a pending line and an assertion detail render a selector the same way.
    (`_wait`'s timeout reason prints the raw selector dict, so it is not byte-identical to this.)
    """
    if w.for_ is not None:
        return f"for {assertions.sel_str(w.for_)}"
    if isinstance(w.until, Gone):
        return f"until gone {assertions.sel_str(w.until.gone)}"
    if isinstance(w.until, WaitRequest):
        return f"until request {assertions.request_label(w.until.request)}"
    return f"until {w.until}"  # "settled" | "renderSettled" | "screenChanged"


def _timeout_floor() -> float:
    raw = os.environ.get(_FLOOR_ENV)
    if not raw:
        return 0.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        raise ValueError(f"{_FLOOR_ENV}={raw!r} is not a valid float") from None


def _effective_timeout(w: Wait) -> float:
    return max(w.timeout, _timeout_floor())


def _css_exists(driver: base.Driver, target: base.Selector) -> bool:
    """Whether a visible element matches the `css` selector right now, read from the page (BE-0542).

    An invalid string raises, so the wait fails at once with the browser's reason instead of polling
    until its timeout: no later tick can make a syntax error valid.
    """
    (matches,) = driver.query_css([target["css"]])
    if isinstance(matches, base.SelectorError):
        raise matches
    return bool(matches)


def _exists(elements: list[base.Element], sel: base.Selector) -> bool:
    """Whether the selector matches now; an `index` needs that nth candidate to exist, as an action would."""
    if "index" in sel:
        try:
            base.resolve_unique(elements, sel)
        except base.ElementNotFound:
            return False
        return True
    return len(base.find_all(elements, sel)) >= 1


def _index_candidates_note(elements: list[base.Element], sel: base.Selector) -> str:
    """Why an `index` selector's wait timed out, from the resolution that decided it.

    `resolve_unique` filters duplicates and `other` ties before indexing, so its own count is the
    one that explains the miss; a raw `find_all` count could contradict it.
    """
    if "index" not in sel or "css" in sel:
        return ""
    try:
        base.resolve_unique(elements, sel)
    except base.ElementNotFound as exc:
        return f" \u2014 {exc}"
    return ""


def _stuck_reason(what: str, start: float, clock: Clock, gate: _AlertGuardGate) -> str:
    """A `for` or `screenChanged` wait's reason for stopping before its deadline on `stuck_note`.

    Both wait for the app's tree to change in a way the frozen screen never will. The other guarded
    waits do not stop early: `gone` already holds on an empty tree, `settled` already holds on an
    unchanging one, and a `handleSystemAlert` step waits on SpringBoard, which can still raise the
    prompt it names however long the app's tree stays empty.
    """
    return f"wait stopped: {what} after {clock.now() - start:.1f}s \u2014 {gate.stuck_note}"


def _with_block_note(reason: str, gate: _AlertGuardGate | None) -> str:
    """The wait's timeout reason, plus what the guard last saw blocking the screen (BE-0402).

    Read only at the moment a timeout is reported, and only from the gate's latest observation, so a
    prompt that appeared and resolved mid-wait leaves nothing behind. Without it a `wait` stuck
    behind a prompt no rule identifies reports only the element that never appeared.
    """
    if gate is None or not gate.blocked_note:
        return reason
    return f"{reason} \u2014 {gate.blocked_note}"


def _adaptive_sleep(clock: Clock, before: float) -> None:
    """Sleep only the remainder of _POLL after subtracting time already spent (e.g. in query).

    When `driver.query()` is backed by a subprocess (a device-tree dump ≈ 100-300ms or more), the call
    itself already provides sufficient delay and an additional fixed sleep is wasteful."""
    elapsed = clock.now() - before
    remaining = _POLL - elapsed
    if remaining > 0:
        clock.sleep(remaining)


def wait_for_system_alert(  # noqa: C901  # the step's one wait state machine (BE-0386)
    driver: base.Driver,
    target: base.Selector | SystemAlertRole,
    timeout: float,
    clock: Clock,
    *,
    alert_guard: AlertGuardConfig | None = None,
    alerts: list[AlertEvent] | None = None,
    tapped: list[str] | None = None,
    title_check: AlertTitleCheck | None = None,
    cancelled: CancelSource = not_cancelled,
    resolving: ResolvingReads | None = None,
) -> tuple[bool, str]:
    """Wait for the system alert `sel` names and tap it, clearing declared interruptions meanwhile.

    The `handleSystemAlert` step's wait, which BE-0406 moved out of the XCUITest driver so the
    reactive guard can act while it runs. Before, the driver polled SpringBoard to its own deadline
    and nothing else could intervene inside that call, so a prompt the scenario had already declared
    — iOS's save-password alert, raised into the app's own process and invisible to this query —
    held the screen for the step's whole timeout, and the step failed naming the permission prompt
    it never saw rather than the alert that was actually up.

    Each poll reads the step's own target first and only then reads the tree. That order is what
    keeps the step and the guard from answering the same prompt when a scenario holds a `rules`
    entry for it with the opposite choice. On a backend answering alerts inside its reads, the
    step's tree reads resolve in-tree only, so its own SpringBoard alert stays its own, and an alert
    it judges not its own is answered through `resolve_system_alert` (BE-0461 Unit 3).

    Args:
        target: The button to tap — a selector, or a position rule (BE-0445) that each read turns
            into a label selector for the button it names on the alert then on screen. A rule names
            nothing on an alert offering a different number of buttons, so the step keeps waiting
            rather than tapping by position on an alert the rule was never measured against.
        timeout: The step's own deadline. Zero reads once and gives up, so a caller that already
            knows a prompt is up pays no poll.
        alert_guard: The scenario's reactive guard, when the run has one. Without it this is a plain
            condition wait — the shape `record`'s replay gets.
        alerts: The step's outcome list, which receives what the policy answered meanwhile.
        tapped: Receives the label of the button the step itself tapped, for the report.
        title_check: The step's `prompt_title_check`, when it names a prompt. A read whose title
            rules out that prompt is not tapped, even when it offers the step's button: Local
            Network and notifications share theirs. The gate then stays free to answer it.
        cancelled: Consulted once per poll, right where the deadline is, so a cancelled run is
            noticed within one tick instead of actuating the device for the rest of the timeout
            (BE-0370). It raises rather than returning a verdict: the prompt neither appeared nor
            timed out, and the scenario is over either way.
        resolving: The step's resolving reads, on a backend that answers alerts inside its own
            reads (BE-0461 Unit 3). The guard's per-poll tree read then resolves in-tree only, so
            the step's own SpringBoard alert stays the step's, and an alert the step reads and
            judges not its own is answered through `resolve_system_alert`, at most once per
            `poll_interval`, with the labels the step saw.

    Raises:
        base.UnsupportedAction: the backend does not advertise `HANDLE_SYSTEM_ALERT`.
        RunCancelled: the run was cancelled while this step was waiting.

    Returns:
        `(ok, reason)`. The reason names what the step actually saw: no alert at all, an alert whose
        buttons `sel` did not name, one offering `sel`'s label twice, or — through the guard's own
        note — a prompt that held the screen and nothing could clear.
    """
    # A rule's label is unknown until an alert is read, so the capability refusal gets the position
    # alone. A rule also runs without the guard's gate: it is used only under a language the label
    # table does not cover, where no guard rule can exist (one fails before any device work), so the
    # gate has nothing to answer — while its per-poll app query is one more read that could meet the
    # step's own prompt first and hand it to the interruption monitor, which has no reservation for a
    # label nobody knows yet (BE-0445).
    role: SystemAlertRole | None
    declared: base.Selector
    if isinstance(target, SystemAlertRole):
        role = target
        declared = {"index": target.ordinal}
    else:
        role = None
        declared = target
    # Narrowed to None once a poll reads no label the role can name; `declared` is what the step began with.
    sel: base.Selector | None = declared
    _require_system_alert_capability(driver, declared)
    wanted = role.describe() if role is not None else repr(sel)
    deadline = clock.now() + timeout
    gate: _AlertGuardGate | None = None
    # The tree the gate reads each poll: in-tree resolution only on a resolving backend, so the step's
    # own SpringBoard alert stays the step's.
    tree_driver = driver
    if alert_guard is not None and role is None:
        gate = _AlertGuardGate(clock=clock, guard=alert_guard, reads=resolving)
        if resolving is not None:
            tree_driver = resolving.view(driver, "inTree")
    last_read: float | None = None
    # When this step last asked the backend to answer an alert it judged not its own, so it asks at
    # the guard's own cadence: each call queries SpringBoard (BE-0315).
    last_resolve: float | None = None
    # The buttons the step's *latest* read saw, for the timeout to name — reassigned on every read,
    # including an empty one. Keeping the last non-empty list instead would report an alert the
    # guard has since cleared as still on screen, turning "no alert appeared at all" into "an alert
    # was up that your selector missed": the very distinction this reason exists to draw.
    seen: list[str] = []
    # Whether the latest read found `sel`'s label on the alert more than once. Reported separately
    # because it is a different fault from a selector that matched nothing — the author named a
    # button the alert really offers, twice — and because the wait polls on rather than failing at
    # once, so nothing else would ever say so (determinism first: never tap whichever matched first).
    ambiguous = False
    # Whether the latest read offered `sel`'s button under another prompt's title (`title_check`).
    other_prompt = False
    # The step's own presses the monitor made and the Simulator dropped, from an earlier drain
    # (BE-0462). XCUITest's monitor presses the still-showing alert again on a later query, and the
    # runner records no new entry for a showing already drained, so no drain will ever report the
    # answer: the alert going away is the only evidence it landed.
    dropped_own: list[str] = []
    while True:
        t0 = clock.now()
        if last_read is None or t0 - last_read >= _SYSTEM_ALERT_POLL:
            last_read = t0
            observed = (
                observed_alert_labels(driver)
                if title_check is not None
                else driver.system_alert_labels()
            )
            # Only a read taken in this poll, after the drain that recorded the dropped press, counts:
            # a throttled poll reads nothing, and a failed read raises out of the wait rather than
            # answering an empty list. While the alert is still up, the step answers it as before.
            if _dropped_press_landed(dropped_own, observed, tapped):
                return True, ""
            seen = [label for label in observed if not label.startswith(TITLE_MARKER)]
            ambiguous = False
            picked: str | None = None
            if role is not None:
                picked = role.pick(seen)
                sel = _role_selector(picked, role, seen) if picked is not None else None
            # Decided from the labels already in hand: `handle_system_alert` issues its own
            # cross-process query, so tapping speculatively would double this step's query rate for
            # the whole time an interruption the step is not waiting for holds the screen.
            named = sel is not None and selector_names_button(sel, seen)
            # The button is there, but the title says the alert is another prompt sharing it.
            other_prompt = named and title_check is not None and not title_check(observed)
            if gate is not None:
                gate.note_step_read(seen, own=named and not other_prompt)
            if sel is not None and named and not other_prompt:
                try:
                    driver.handle_system_alert(sel, _STEP_TAP_TIMEOUT)
                except base.ElementNotFound:
                    # The alert closed itself between this read and the tap. Not the step's verdict:
                    # keep polling to the deadline, so a benign race costs one poll rather than the
                    # step.
                    pass
                except base.AmbiguousSelector:
                    # The other half of that race: the alert is still up and now offers `sel`'s
                    # label twice. Declines rather than tapping whichever matched first, and polls
                    # on — a duplicate that a redraw resolves costs one poll, and one that does not
                    # is named in the timeout below.
                    ambiguous = True
                else:
                    label = picked if picked is not None else _tapped_label(sel, seen)
                    if tapped is not None and label:
                        tapped.append(label)
                    return True, ""
            elif isinstance(driver, base.InterruptionPolicyTarget):
                # `sel`'s alert is not the one this read just saw — but a governing policy's
                # monitor may have already answered it between two polls, or even before this
                # wait's first one: XCUITest can resolve an out-of-process alert on any query,
                # including `gate.observe` below and this step's own pre-act reads, and
                # `_reserve_declared_alert` pushes a rule for this exact selector so the monitor
                # recognizes it (BE-0406 Unit 2b review finding). Without this check, `seen` empty
                # here reads as "no alert ever appeared" when the alert was in fact answered
                # correctly, just not by this loop's own tap — the very silence Unit 2b exists to
                # end, reintroduced by the mechanism meant to close it. A backend without the
                # opt-in, or one nothing has pushed a policy to, drains nothing and falls through
                # unchanged.
                if (
                    gate is not None
                    and resolving is not None
                    and alert_guard is not None
                    and seen
                    and (last_resolve is None or t0 - last_resolve >= alert_guard.poll_interval)
                ):
                    # Not the step's alert, so the policy answers it — but only while it still
                    # offers what the step just read, so the step's own alert arriving in its place
                    # is never answered by policy. The answer itself is reported by the drain below.
                    last_resolve = t0
                    resolution = resolving.target.resolve_system_alert(seen)
                    gate.note_records(resolution.drained)
                answered = _policy_answered_alert(
                    driver, sel, alerts, tapped, title_check, dropped_own
                )
                if answered is not None:
                    return answered
        if gate is not None:
            gate.observe(tree_driver.query())
        if cancelled():
            raise RunCancelled
        if clock.now() >= deadline:
            return False, _with_block_note(
                _alert_timeout_reason(
                    wanted, timeout, seen, ambiguous, role=role, other_prompt=other_prompt
                ),
                gate,
            )
        _adaptive_sleep(clock, t0)


def _dropped_press_landed(
    dropped_own: Sequence[str], observed: Sequence[str], tapped: list[str] | None
) -> bool:
    """Whether a dropped press of the step's own button was answered by a later, unrecorded press."""
    if not dropped_own or observed:
        return False
    if tapped is not None:
        tapped.append(dropped_own[0])
    return True


def _require_system_alert_capability(driver: base.Driver, sel: base.Selector) -> None:
    """Refuse `handleSystemAlert` at once on a backend that cannot see system alerts (BE-0386 split)."""
    if base.Capability.HANDLE_SYSTEM_ALERT not in driver.capabilities():
        # Preflight rejects the step before any device work; this is the mid-run backstop, and it
        # has to stay immediate. Polling a backend that can never see a system alert would spend
        # the step's whole timeout to arrive at the same refusal. The driver's own message names
        # the backend, so ask it first and only fall back to a generic refusal — a driver that
        # returns here would otherwise pass a step nothing answered.
        driver.handle_system_alert(sel, _STEP_TAP_TIMEOUT)
        raise base.UnsupportedAction(
            f"handleSystemAlert needs a backend advertising HANDLE_SYSTEM_ALERT: {sel!r}"
        )


def _policy_answered_alert(
    driver: base.InterruptionPolicyTarget,
    sel: base.Selector | None,
    alerts: list[AlertEvent] | None,
    tapped: list[str] | None = None,
    title_check: AlertTitleCheck | None = None,
    dropped_own: list[str] | None = None,
) -> tuple[bool, str] | None:
    """Drain what a governing policy's monitor answered between polls; the verdict it settles, if any.

    Split out of `wait_for_system_alert` (BE-0386); the reasoning for draining here at all lives at
    its one call site. A tap counts as the step's own only when it pressed `sel`'s button on an
    alert `title_check` accepts: a rule answering a look-alike prompt with the same button (Local
    Network under a notifications step) is that rule's dismissal, not the step's verdict. A tap whose
    alert the runner did not report keeps the label-only match an older runner allows. `dropped_own`
    receives the label of each press that would have been the step's own but was dropped.
    """
    drained = driver.drain_interruptions()

    def is_own(index: int, label: str) -> bool:
        # A position rule with no alert read yet names no label, and nothing reserved one for the
        # monitor either, so no label it tapped can be the step's own.
        if sel is None or not selector_names_button(sel, [label]):
            return False
        # An application-owned button sharing the step's label is never the step's SpringBoard
        # alert (BE-0461 Unit 3).
        if drained.surface_of(index) != "native":
            return False
        alert = drained.alert_of(index)
        return title_check is None or not alert or title_check(alert)

    def event(index: int, label: str) -> AlertEvent:
        return AlertEvent(label=label, unconfirmed=index in drained.unconfirmed_taps)

    own = [is_own(index, label) for index, label in enumerate(drained.tapped)]
    # A press the Simulator dropped answered nothing, so it is never the step's own verdict: the
    # alert is still up, and the next poll presses it. XCUITest's monitor may press it again first,
    # on any later query, and the runner records no new entry for a showing already drained, so the
    # caller keeps the label and passes once a later read finds the alert gone (BE-0462).
    if dropped_own is not None:
        dropped_own.extend(
            label
            for i, label in enumerate(drained.tapped)
            if own[i] and i in drained.unconfirmed_taps
        )
    matched = [
        (i, label)
        for i, (label, mine) in enumerate(zip(drained.tapped, own, strict=True))
        if mine and i not in drained.unconfirmed_taps
    ]
    if alerts is not None:
        # A tapped label that is not `sel`'s own is some other declared rule's alert,
        # resolved by the monitor while this step happened to be polling — draining it
        # here consumes it from the store, so it must be recorded now or the report
        # loses it entirely (the end-of-step drain will find nothing left to read). A
        # notification banner swiped away during the same poll is drained here too, for
        # the identical reason: it can never be `sel`'s own alert (BE-0416), so it always
        # belongs in `unrelated`'s company rather than the matched-alert branch below.
        alerts.extend(
            event(i, label)
            for i, label in enumerate(drained.tapped)
            if not own[i] or i in drained.unconfirmed_taps
        )
        alerts.extend(
            AlertEvent(
                label=text, kind="notificationBanner", unconfirmed=i in drained.unconfirmed_banners
            )
            for i, text in enumerate(drained.banners)
        )
    if matched:
        if alerts is not None:
            alerts.append(event(*matched[0]))
        if tapped is not None:
            tapped.append(matched[0][1])
        return True, ""
    if drained.declined:
        # Some other alert interrupted a query during this same wait and nothing
        # declared it — not this step's own prompt, but still a fact the run must not
        # swallow (BE-0406 Unit 2b): the step fails naming it, the same way any other
        # drain site does.
        return False, undeclared_interruption_note(
            [UndeclaredInterruption(buttons=buttons) for buttons in drained.declined]
        )
    return None


def _alert_timeout_reason(
    wanted: str,
    timeout: float,
    seen: Sequence[str],
    ambiguous: bool,
    *,
    role: SystemAlertRole | None = None,
    other_prompt: bool = False,
) -> str:
    """What the `handleSystemAlert` step saw, for the timeout it is about to report (BE-0406).

    `seen` is the step's latest read of the alert's buttons, so an empty one means no alert was up
    at the deadline rather than that none ever was — the guard's own note, appended by the caller,
    is what names a prompt that came and went or one nothing could clear. A position rule (BE-0445)
    gets its own wording, since its author can add no `index` and the way out is naming the label.
    """
    if not seen:
        return f"no system alert appeared within {timeout}s: {wanted}"
    offered = ", ".join(seen)
    if role is not None and len(seen) != role.count:
        return (
            f"position rule {wanted} names no button on an alert offering {len(seen)} "
            f"({offered}) within {timeout}s; this run's language is outside the label table, so "
            "name the button with sel.label instead"
        )
    if other_prompt:
        return (
            f"a system alert offering {wanted} stayed up for {timeout}s, but its title is not the "
            f"step's prompt (the alert on screen offered: {offered}); declare a rule for that prompt"
        )
    if ambiguous:
        fix = " — add index to pick one" if role is None else ""
        return (
            f"system alert button {wanted} is ambiguous and stayed ambiguous for {timeout}s "
            f"(the alert on screen offered: {offered}){fix}"
        )
    return (
        f"no system alert button matching {wanted} appeared within {timeout}s "
        f"(the alert on screen offered: {offered})"
    )


def _role_selector(picked: str, role: SystemAlertRole, seen: Sequence[str]) -> base.Selector:
    """The selector that taps the button a position rule picked, on the alert it was picked from.

    The tap resolves on the driver's own fresh query, so the rule is carried as a label; the index
    keeps it on its own button when both buttons carry that label. Between this read and that query
    the alert could be replaced by one offering the same label, which the label alone cannot tell
    apart — the same window every label-named tap has.
    """
    duplicates_before = seen[: role.ordinal].count(picked)
    if seen.count(picked) > 1:
        return {"label": picked, "index": duplicates_before}
    return {"label": picked}


def _tapped_label(sel: base.Selector, seen: Sequence[str]) -> str:
    """The label of the button a successful tap landed on, read from the alert the tap resolved on."""
    named = [label for label in seen if selector_names_button(sel, [label])]
    index = sel.get("index", 0)
    return named[index] if -len(named) <= index < len(named) else ""


# Genuinely long: the wait state machine on the deterministic run path. Splitting it carries real
# behavioral risk, so it waits for a refactor of its own rather than riding a lint ceiling
# (BE-0386).
def _not_gone(
    driver: base.Driver, elements: list[base.Element], target: base.Selector
) -> str | None:
    """None once `target` is shown gone, else what a timeout appends about why it is not."""
    if _css_exists(driver, target) if "css" in target else _exists(elements, target):
        return ""
    # `css` reads the main document alone, so an unread iframe cannot hide its match.
    if isinstance(elements, base.IncompleteElements) and "css" not in target:
        return f": {base.INCOMPLETE_REASON}"
    return None


def _wait(  # noqa: C901, PLR0911, PLR0912, PLR0915
    driver: base.Driver,
    w: Wait,
    clock: Clock,
    network: NetworkSource = _no_network,
    *,
    trace: WaitTrace | None = None,
    alert_guard: AlertGuardConfig | None = None,
    on_tick: WaitTick | None = None,
    transitions: TransitionSource = _no_transitions,
    on_interrupt_poll: Callable[[list[base.Element]], bool] | None = None,
    cancelled: CancelSource = not_cancelled,
    resolving: ResolvingReads | None = None,
    render_settle: RenderSettle | None = None,
    actuation_mark: ActuationMark | None = None,
    cycle_settle: CycleSettle | None = None,
) -> tuple[bool, str, list[base.Element] | None]:
    """Condition wait. Polls query() (or the observed network) until satisfied instead
    of a fixed sleep.

    When `trace` is given (a `for` wait only), each poll is recorded into it so a timeout can be
    diagnosed from artifacts (BE-0231 Unit 1); it never changes the wait's outcome.

    When `alert_guard` is given, every screen-reading branch (`for`, `gone`, `settled`,
    `screenChanged`) hands each poll's tree to the guard's gate, which keeps the note a timeout
    appends (BE-0402) and never acts. On a backend answering alerts inside its own reads, the polls
    themselves clear what the policy names (`resolving`, below); elsewhere the gate watches the tree
    for the collapsed signature of a blocking prompt (BE-0269). The condition check alone decides
    pass/fail. `gone` is guarded too: a prompt drawn *inside* the app's own process (iOS's "Save
    Password" alert) collapses nothing and instead adds its buttons to the tree, so a `gone` wait on
    one of them would otherwise sit unsatisfied for its whole timeout. `request` polls the network,
    not the screen, so it is not guarded.

    When `on_interrupt_poll` is given, it is called with each poll's already-fetched tree — after
    the wait's own condition is checked, so it fires only while the wait is still blocked — so a
    scenario's `interrupts` handlers can clear an interstitial screen mid-wait (BE-0314). Like the
    alert guard, it rides on the poll the wait already performs (zero extra query) and resumes
    against the *same* `deadline`; the `gone`/`request` branches are not hooked (a collapsed tree
    already satisfies `gone`, and `request` polls the network, not the screen). A `True` return ends
    the wait immediately (skipping the `deadline` check) rather than burning the rest of the
    timeout: an interrupt's own recovery `steps` can fail, and that failure is already decided by
    the first poll that hits it, so polling on would only turn a fast, loud failure into a slow one.
    The caller (the run loop) knows the real reason and overrides the placeholder this returns.

    When `on_tick` is given, a throttled "still waiting …" line is emitted while the wait is pending:
    once on entry — so even an instantly-satisfied wait surfaces its condition — then every
    `_TICK_INTERVAL` until it resolves. It is display only and never affects the outcome.

    `transitions` (BE-0310) is the `settled` branch's read-only screen-transition signal; the
    default reports none, so `settled` keeps its unchanged tree-diff behavior unless a caller passes
    a real source.

    `resolving` (BE-0461 Unit 4) is the step's resolving reads, on a backend that answers alerts
    inside its own reads. Every poll then reads through it, and the gate reads the records each read
    returned. It applies with or without `alert_guard`: a retry's re-run keeps resolving, with no
    gate to read the records.

    `cancelled` (BE-0370) is consulted once per poll, right where the deadline is, so a wait blocked
    on a condition notices a cancelled run within one polling tick instead of burning the rest of
    its timeout. It raises `RunCancelled` rather than returning a verdict: the condition is neither
    satisfied nor timed out, and the scenario is over either way. The condition check comes first, so
    a wait already satisfied on that poll still passes.

    `render_settle` and `actuation_mark` (BE-0547) are the `renderSettled` branch's thresholds
    (the target's `renderSettle`; None reads the schema defaults) and the moment the last actuating
    step returned. That branch reads no tree.

    `cycle_settle` (BE-0562) is the target's `cycleSettle` for the `settled` and `renderSettled`
    branches; None reads the schema defaults.

    Returns `(ok, reason, tree)` where `tree` is the last screen the wait queried — the settled
    device state, since nothing actuates in a wait. The caller reuses it as the step's `after`
    snapshot instead of re-querying (BE-0259). It is `None` for the `request` variant, which polls
    the observed network rather than the tree, so there is no screen read to hand back.
    """
    timeout = _effective_timeout(w)
    start = clock.now()
    deadline = start + timeout
    hb = _Heartbeat(on_tick, deadline) if on_tick is not None else None
    if hb is not None:
        # Fire once up front so the awaited condition is shown even for a wait that resolves on its
        # first poll (the common fast case), before any per-loop tick has had a chance to run.
        hb.tick(start)
    if w.until == "renderSettled":
        # Before the gate: this branch captures pixels through the unwrapped driver and never reads a
        # tree, so there is nothing for the alert guard or a resolving read to watch.
        ok, reason = wait_render_settled(
            driver,
            render_settle or RenderSettle(),
            timeout,
            clock,
            mark=actuation_mark,
            transitions=transitions,
            cancelled=cancelled,
            hb=hb,
            trace=trace,
            cycle=cycle_settle or CycleSettle(),
        )
        return ok, reason, None
    driver, gate = _wait_gate(driver, clock, alert_guard, resolving)
    if w.for_ is not None:
        target = w.for_.as_selector()
        if trace is not None:
            trace.target = str(target)
            trace.timeout_s = timeout
        while True:
            t0 = clock.now()
            elements = driver.query()
            if trace is not None:
                trace.polls += 1
                if elements and trace.first_nonempty_s is None:
                    trace.first_nonempty_s = t0 - start
            if _css_exists(driver, target) if "css" in target else _exists(elements, target):
                return True, "", elements
            if gate is not None:
                gate.observe(elements)
                if gate.stuck_note:
                    return False, _stuck_reason(f"for {target}", start, clock, gate), elements
            if on_interrupt_poll is not None and on_interrupt_poll(elements):
                return False, "interrupt recovery failed", elements
            if cancelled():
                raise RunCancelled
            if clock.now() >= deadline:
                if trace is not None:
                    trace.elements_at_timeout = len(elements)
                return (
                    False,
                    _with_block_note(
                        f"wait timeout: for {target} ({timeout}s)"
                        + _index_candidates_note(elements, target),
                        gate,
                    ),
                    elements,
                )
            if hb is not None:
                hb.tick(clock.now())
            _adaptive_sleep(clock, t0)
    if isinstance(w.until, Gone):
        target = w.until.gone.as_selector()
        while True:
            t0 = clock.now()
            elements = driver.query()
            blocked = _not_gone(driver, elements, target)
            if blocked is None:
                return True, "", elements
            # Guarded like `for` (see the docstring): a prompt the app draws in its own process does
            # not collapse the tree, it adds to it, so "gone" stays false until something clears the
            # prompt — and only the guard will. Observed after the condition, so a wait already
            # satisfied never actuates.
            if gate is not None:
                gate.observe(elements)
            if cancelled():
                raise RunCancelled
            if clock.now() >= deadline:
                return (
                    False,
                    _with_block_note(f"wait timeout: gone {target} ({timeout}s){blocked}", gate),
                    elements,
                )
            if hb is not None:
                hb.tick(clock.now())
            _adaptive_sleep(clock, t0)
    if isinstance(w.until, WaitRequest):
        req = w.until.request
        need = req.count if req.count is not None else 1
        while True:
            t0 = clock.now()
            if assertions.count_matching(network(), req) >= need:
                return True, "", None
            if cancelled():
                raise RunCancelled
            if clock.now() >= deadline:
                label = assertions.request_label(req)
                return False, f"wait timeout: request {label} ({timeout}s)", None
            if hb is not None:
                hb.tick(clock.now())
            _adaptive_sleep(clock, t0)
    if w.until == "settled":
        return _wait_settled(
            driver,
            deadline,
            clock,
            gate,
            hb,
            transitions,
            on_interrupt_poll,
            start,
            cancelled,
            cycle=cycle_settle or CycleSettle(),
            trace=trace,
        )
    # until == "screenChanged"
    before = driver.query()
    if gate is not None:
        gate.observe(before)
    while True:
        t0 = clock.now()
        current = driver.query()
        if base.page_layer(current) != base.page_layer(before):
            return True, "", current
        if gate is not None:
            gate.observe(current)
            if gate.stuck_note:
                return False, _stuck_reason("screenChanged", start, clock, gate), current
        if on_interrupt_poll is not None and on_interrupt_poll(current):
            return False, "interrupt recovery failed", current
        if cancelled():
            raise RunCancelled
        if clock.now() >= deadline:
            return (
                False,
                _with_block_note(f"wait timeout: screenChanged ({timeout}s)", gate),
                current,
            )
        if hb is not None:
            hb.tick(clock.now())
        _adaptive_sleep(clock, t0)


def _wait_gate(
    driver: base.Driver,
    clock: Clock,
    alert_guard: AlertGuardConfig | None,
    resolving: ResolvingReads | None,
) -> tuple[base.Driver, _AlertGuardGate | None]:
    """The driver a wait polls through, and the gate that reads each poll (see `_wait`)."""
    if resolving is not None:
        # With no gate to take them, the reads need not be kept: a re-run's wait can poll for its
        # whole timeout.
        driver = resolving.view(driver, "true", keep=alert_guard is not None)
    if alert_guard is None:
        return driver, None
    return driver, _AlertGuardGate(clock=clock, guard=alert_guard, reads=resolving)


class _TreeCycle:
    """The recurrence rule of one `settled` wait over the trees it reads (BE-0562)."""

    def __init__(
        self,
        params: CycleSettle | None,
        clock: Clock,
        trace: WaitTrace | None,
        *,
        timeout: float,
    ) -> None:
        self._clock = clock
        self._trace = trace
        self._timeout = timeout
        self._polls = 0
        self._tracker: RecurrenceTracker[list[base.Element]] | None = (
            RecurrenceTracker(params, operator.eq) if params and params.enabled else None
        )

    def observe(self, tree: list[base.Element]) -> bool:
        """Feed one read to the tracker; True once the screen's set of states has closed."""
        self._polls += 1
        # Only an identified tree counts, as for the unchanged-polls rule, and only such a read can
        # close the set: a screen that has since collapsed must not pass on what it showed before.
        if self._tracker is None or not any(el["identifier"] for el in tree):
            return False
        at_ms = int(self._clock.now() * 1000)
        self._tracker.observe(base.page_layer(tree), at_ms)
        return self._tracker.holds(at_ms)

    def record(self, closed_by: str | None) -> None:
        if self._trace is None or self._tracker is None:
            return
        self._trace.settle = True
        self._trace.timeout_s = self._timeout
        self._trace.polls = self._polls
        self._trace.closed_by = closed_by
        self._trace.record_cycle(self._tracker.summary())


def _wait_settled(
    driver: base.Driver,
    deadline: float,
    clock: Clock,
    gate: _AlertGuardGate | None = None,
    hb: _Heartbeat | None = None,
    transitions: TransitionSource = _no_transitions,
    on_interrupt_poll: Callable[[list[base.Element]], bool] | None = None,
    start: float = 0.0,
    cancelled: CancelSource = not_cancelled,
    cycle: CycleSettle | None = None,
    trace: WaitTrace | None = None,
) -> tuple[bool, str, list[base.Element]]:
    """Wait until a non-empty screen stops changing (transition/animation finished).

    When `transitions` has reported a screen-transition event *since this wait began*
    (`events[-1][1] >= start`), settled is a positive signal — no further transition reported for
    `_TRANSITION_QUIESCENCE` — rather than an inference from tree reads; see
    `_wait_settled_by_signal`. This is re-checked on every poll, not only at entry: `viewDidAppear`'s
    report is POSTed fire-and-forget *after* the appearance animation, so for the canonical
    tap → navigate → `settled` step it lands a few hundred ms into the wait, not before it — the wait
    switches onto the signal path the instant that report arrives, mirroring the readiness gate's
    per-tick re-read. The since-start guard mirrors the one the readiness gate applies to the same
    signal (BE-0310): a transition left over from a *prior* step (the collector is scenario-scoped,
    not per-wait) predates `start`, so it is ignored rather than settling this wait instantly and
    missing the current step's own transition. Until a since-start transition is observed (the app
    doesn't link the observer, or its report is still in flight), this runs the original tree-diff
    behavior, which waits the animation out: a blank/collapsed tree (e.g. a screen mid-render, or one
    covered by a system alert) is never treated as settled, and settled is two consecutive unchanged
    polls with an identified element. Both paths are best-effort: timing out
    just proceeds with the current screen — a settle is a stabilization hint, not a correctness
    assertion, so it never fails the step. When `gate` is given, a screen that stays collapsed (a
    system alert) is cleared mid-settle rather than burning the whole timeout (BE-0269). When `hb` is
    given, it emits the throttled "still waiting …" progress line while settling. Returns the last
    queried tree so the caller can reuse it as the step's `after` snapshot (BE-0259).

    A `True` from `on_interrupt_poll` ends the settle immediately (BE-0314) — a failed interrupt
    recovery is a decided outcome the caller (the run loop) fails the step on, so polling toward
    settled would only delay a failure that best-effort settling would otherwise mask. `cancelled`
    raises `RunCancelled` out of the settle the same way it does out of every other wait branch
    (BE-0370): settling is best-effort, but a cancelled run has nothing left to settle *for*.

    `cycle` (BE-0562) adds a second way for the tree-diff path to settle: a screen that keeps
    repeating the same trees returns once no new one has arrived for its window. None keeps the
    unchanged-polls rule alone. `trace` records what the tracker saw.
    """
    seen = _TreeCycle(cycle, clock, trace, timeout=deadline - start)
    previous = driver.query()
    if gate is not None:
        gate.observe(previous)
    seen.observe(previous)
    stable = 0
    while stable < _SETTLE_POLLS:
        # A qualifying transition can land mid-wait, not only before it: `viewDidAppear`'s
        # fire-and-forget report arrives *after* the appearance animation, so for the canonical
        # tap → navigate → `settled` step it lands a few hundred ms into this wait rather than at
        # entry. Re-consult every poll — like the readiness gate — and switch to the signal path the
        # instant a since-start transition appears; until then the tree-diff loop below waits the
        # animation out. A left-over transition from a prior step predates `start`, so it is ignored.
        events = transitions()
        if events and events[-1][1] >= start:
            return _wait_settled_by_signal(
                driver,
                deadline,
                clock,
                gate,
                hb,
                transitions,
                events[-1][1],
                on_interrupt_poll,
                cancelled,
            )
        if clock.now() >= deadline:
            seen.record(None)
            return True, "", previous
        # After the deadline return, not before it: a settle never fails a step, so that return is a
        # *pass*, and checking first would turn a settle that had already finished into a cancelled
        # failure — the retroactive verdict change every other branch's ordering rules out.
        if cancelled():
            raise RunCancelled
        t0 = clock.now()
        current = driver.query()
        if gate is not None:
            gate.observe(current)
        if on_interrupt_poll is not None and on_interrupt_poll(current):
            return False, "interrupt recovery failed", current
        if seen.observe(current):
            seen.record("cycle")
            return True, "", current
        if base.page_layer(current) == base.page_layer(previous) and any(
            el["identifier"] for el in current
        ):
            stable += 1
        else:
            stable, previous = 0, current
        if hb is not None:
            hb.tick(clock.now())
        _adaptive_sleep(clock, t0)
    seen.record("quiet")
    return True, "", previous


def _wait_settled_by_signal(
    driver: base.Driver,
    deadline: float,
    clock: Clock,
    gate: _AlertGuardGate | None,
    hb: _Heartbeat | None,
    transitions: TransitionSource,
    last: float,
    on_interrupt_poll: Callable[[list[base.Element]], bool] | None = None,
    cancelled: CancelSource = not_cancelled,
) -> tuple[bool, str, list[base.Element]]:
    """The signal-based settle path (BE-0310): quiescence since the last observed transition.

    "No further screen-change transition reported for `_TRANSITION_QUIESCENCE`" is a positive "the
    last transition has finished and no new one started," not "two reads happened to match" — the
    window restarts each time a fresh transition is observed. `last` is the most recent transition's
    receive time, already fetched by the caller (`_wait_settled`) to confirm at least one had been
    reported. A collector only ever appends in receive order, so it stays non-empty and its final
    element is always the newest — later reads take `transitions()[-1][1]` rather than scanning for
    a max.

    A `True` from `on_interrupt_poll` ends the settle immediately (BE-0314), same as the tree-diff
    fallback above — the signal path is still a settle loop over `driver.query()`, so a scenario's
    `interrupts` handlers apply here too, not only when no transition signal is available.

    With neither a `gate` nor an `on_interrupt_poll` registered, nothing consumes a mid-window read
    (BE-0407 Unit 5): the window is a positive "no new transition," decided from `transitions()`
    alone, so this skips the device round trip on every tick and queries exactly once, right when a
    caller finally needs the settled tree — at quiescence, or at the deadline.
    """
    # Diagnostic only (BE-0310 Unit 5): confirms the signal path actually decided settled on a real
    # device, so on-device verification needs no extra instrumentation to observe it.
    _logger.debug(
        "settled via the screen-transition signal (quiescence=%ss)", _TRANSITION_QUIESCENCE
    )
    watched = gate is not None or on_interrupt_poll is not None
    current: list[base.Element] | None = None

    def observed() -> list[base.Element]:
        """One poll: read the tree and let the alert gate see it."""
        tree = driver.query()
        if gate is not None:
            gate.observe(tree)
        return tree

    def settled_tree() -> list[base.Element]:
        return current if current is not None else driver.query()

    if watched:
        current = observed()
    while clock.now() - last < _TRANSITION_QUIESCENCE:
        if clock.now() >= deadline:
            return True, "", settled_tree()
        # Below the deadline return for the same reason as the tree-diff path above: that return is a
        # pass, and a settle already finished must not become a cancelled failure.
        if cancelled():
            raise RunCancelled
        if current is not None and on_interrupt_poll is not None and on_interrupt_poll(current):
            return False, "interrupt recovery failed", current
        t0 = clock.now()
        last = transitions()[-1][1]
        if watched:
            current = observed()
        if hb is not None:
            hb.tick(clock.now())
        _adaptive_sleep(clock, t0)
    return True, "", settled_tree()


def settle_after_alert_dismiss(
    driver: base.Driver,
    clock: Clock,
    *,
    transitions: TransitionSource = _no_transitions,
    cancelled: CancelSource = not_cancelled,
) -> None:
    """Let the screen the guard just uncovered stop moving before the caller acts on it.

    The narrowed retry's call sites — the end-of-step recovery and the `expect` recovery (BE-0461)
    — re-run the step body (or re-evaluate the assertions) once a resolving read answered a prompt,
    and a prompt that has been *tapped* is not yet a prompt that is *gone*: iOS is still animating
    the sheet away, and the screen it covered is still rendering. The retry then reads a tree in
    motion and can fail for that reason alone, which reads as the step failing on its own merits.

    Best-effort throughout, so it never turns into a verdict of its own: it is a condition wait on
    the tree holding still (never a fixed sleep), and reaching `_DISMISS_SETTLE_TIMEOUT` simply
    returns, leaving the retry to decide. Cancellation still propagates, as it does out of every
    other wait (BE-0370) — a cancelled run has nothing left to settle for.
    """
    start = clock.now()
    _wait_settled(
        driver,
        start + _DISMISS_SETTLE_TIMEOUT,
        clock,
        transitions=transitions,
        start=start,
        cancelled=cancelled,
    )
