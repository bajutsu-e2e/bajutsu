"""The two post-launch readiness waits the environments share, over one deadline skeleton (BE-0256).

`await_ready` (the device/web families) and `await_boot` (Android) are both condition waits — no
fixed up-front sleep — built on `base.deadline_ticks`, the same monotonic-deadline/exponential-backoff
loop `base.wait_until` runs (BE-0118). Each keeps its own poll body and return type; only the loop
skeleton is shared, so there is no second hand-rolled deadline implementation to drift.
"""

from __future__ import annotations

import logging
import subprocess
import time
from typing import Literal

from bajutsu.common.backend_cli import adb
from bajutsu.common.doctor import namespace_of
from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import TransitionSource, _no_transitions
from bajutsu.common.platform_lifecycle.protocols import ReadinessResult

_logger = logging.getLogger(__name__)

# A startWhen selector is a usable readiness signal only if it carries a per-element condition;
# positional-only fields (`index`, `within`) match every element via find_all, so they fall back to
# the element-count heuristic rather than declaring the app ready on the first element.
_READY_MATCH_KEYS = ("id", "idMatches", "label", "labelMatches", "traits", "value", "css", "tag")

# How many extra polls the settle confirmation may spend after a readiness signal fires. A screen
# transition settles well inside this; a screen that never holds still (a clock, a spinner, a looping
# animation) would otherwise hold every launch to the full readiness deadline, so the budget is small
# and the gate proceeds on the signal alone once it is spent. Bounded, so this stays a condition wait
# with a ceiling rather than a wait for something that may never happen.
_SETTLE_POLLS = 3


def _tree_signature(elements: list[base.Element]) -> tuple[object, ...]:
    """What "the screen stopped moving" compares: each element's identity and where it sits.

    Frames are the half that moves during a transition, and identifier/label are what distinguishes
    one screen's content from the next, so a tuple of the three separates a settled screen from one
    still animating. Value is deliberately out: a field mirroring a live counter would keep the tree
    "moving" forever on a screen that is otherwise still.
    """
    return tuple((el["identifier"], el["label"], el["frame"]) for el in base.page_layer(elements))


def await_boot(env: adb.Env, timeout: float = 60.0, poll: float = 0.5) -> None:
    """Wait until the device reports `sys.boot_completed`, polling to a bounded deadline (a condition wait at `poll` intervals, not a fixed up-front sleep).

    The Android peer of `simctl bootstatus`: `getprop sys.boot_completed` is polled to a bounded
    deadline. `boot_completed` treats a device adb can't yet see as "not booted" and retries it (no
    unbounded `adb wait-for-device` block), but lets a missing `adb` binary propagate so `start`
    fails fast with a clean error instead of spinning here. An already-booted device returns on the
    first poll.

    Raises:
        adb.DeviceError: The deadline passed without `sys.boot_completed` reading `1`, whether adb
            cannot see the device or sees it still booting. Raising here, naming the serial and the
            wait, keeps a slow cold boot from surfacing later as an install or launch error that never
            mentions boot.
    """
    for _ in base.deadline_ticks(timeout, poll):
        if env.boot_completed():
            return
    raise adb.DeviceError(
        f"device {env.serial} did not finish booting within {timeout:g}s "
        "(sys.boot_completed never reported 1); check `adb devices` lists it as `device`, then "
        "wait for it to finish booting, or start it"
    )


def await_ready(
    driver: base.Driver,
    timeout: float = 10.0,
    poll_init: float = 0.1,
    poll_max: float = 0.5,
    *,
    ready_sel: base.Selector | None = None,
    id_namespaces: list[str] | None = None,
    transitions: TransitionSource = _no_transitions,
) -> ReadinessResult:
    """Poll until the launched app has rendered its first screen.

    Readiness is decided by the strongest signal available, in order:

    - `ready_sel` (a target's `startWhen`): wait for that element to appear — the signal for an app
      whose first interactive screen is a modal over always-present chrome, where a count heuristic
      would return before the modal presents. This is an explicit author declaration of the exact
      element to wait for, so it outranks even the `transitions` signal below (BE-0310): for a
      `startWhen` target that also links `BajutsuKit`, an earlier *base-screen* transition must not
      preempt the modal `startWhen` is there to wait for — that would reintroduce the very race
      `startWhen` exists to close.
    - `transitions` (BE-0310): an app linking `BajutsuKit`'s screen-transition observer (a
      `UIViewController.viewDidAppear` hook) that has reported a completed appearance since this wait
      started — a positive signal from the transition itself, needing no heuristic, so it outranks the
      namespace/count heuristics below. Consulted only when no `startWhen` match selector is set (see
      above). A target that doesn't link the SDK (or whose cold-launch first screen reports nothing)
      reports none, and falls through
      unchanged to the rungs below.
    - `id_namespaces` (a target's `idNamespaces`): wait for any element whose id belongs to a declared
      namespace. On a slow cold boot the device query can return SpringBoard (the Home screen's app
      icons) before the app foregrounds — 2+ *off-namespace* elements that a bare count would wrongly
      accept, letting the first scenario step race the real launch and time out. Requiring an
      in-namespace element proves the app itself is on screen.
    - neither: fall back to "more than the app root element" (any 2+ elements).

    Whichever signal fires, the gate then waits for the screen to **stop moving**: it returns once
    two consecutive queries report the same `_tree_signature`. Every signal above answers "the app's
    first content is on screen", which a screen mid-transition satisfies — and a touch synthesized
    into a moving screen is the one the Simulator drops, leaving the actuation reported as delivered
    and the failure to surface at some later step's wait timeout. The confirmation costs one extra
    poll in the common case (the second sample matches the first) and is capped at `_SETTLE_POLLS`,
    after which the gate returns ready with `settled=False` rather than holding a screen that never
    holds still. It never turns a ready app into a timeout: the settle only delays the return.

    Uses exponential backoff via `base.deadline_ticks`: the first poll is short (the app is often
    ready quickly) and subsequent intervals double up to `poll_max`, reducing wasted subprocess calls
    when the app takes longer to start.

    Returns:
        Whether the app became ready, which signal decided it (`screenChanged` / `readyWhen`, the
        signal a `subject.startWhen` selector sets / `namespace` / `count`, or `timeout` when the
        deadline passed first), the elapsed time —
        recorded on a first-wait timeout so the failure is diagnosable from artifacts (BE-0231) —
        and whether the tree settled before the gate returned.
        Callers that only need the side effect (the relaunch paths) may ignore the return.
    """
    start = time.monotonic()
    # Use the selector only when it has a per-element condition; otherwise (None, empty, or
    # positional-only like `index`) fall back to the namespace/count heuristics — an all-matching
    # selector would return on a single element, weaker than "in-namespace" or "2+".
    match_sel = ready_sel if ready_sel and any(k in ready_sel for k in _READY_MATCH_KEYS) else None
    declared = set(id_namespaces or ())
    signal: Literal["readyWhen", "namespace", "count"] = (
        "readyWhen" if match_sel is not None else "namespace" if declared else "count"
    )
    # A `tag` startWhen reads the tagged layer for this wait alone (BE-0577); the scenario's own
    # mode, set after the launch, is restored on the way out, since a relaunch re-enters here.
    with base.tagged_reads(driver, match_sel is not None and base.selector_has_tag(match_sel)):
        for _ in base.deadline_ticks(timeout, poll_init, poll_max):
            # A `startWhen` match selector keeps its guarantee: the transition shortcut applies only when
            # none is set, so an earlier base-screen transition can't preempt the modal `startWhen` waits
            # for. The signal still outranks the namespace/count heuristics below. Only a transition
            # received since this wait started counts — one left over from a prior launch (a mid-scenario
            # relaunch reuses the same collector) must not satisfy readiness for a launch it predates. A
            # collector only ever appends in receive order, so the most recent transition is always its
            # last element: if that one doesn't clear `start`, none do.
            reported = transitions()
            if match_sel is None and reported and reported[-1][1] >= start:
                # Diagnostic only (BE-0310 Unit 5): confirms the signal actually decided readiness on a
                # real device, so on-device verification needs no extra instrumentation to observe it.
                _logger.debug("readiness satisfied by the screenChanged signal")
                settled = _await_settled(driver, timeout, poll_init, poll_max, start)
                return ReadinessResult(True, "screenChanged", time.monotonic() - start, settled)
            try:
                elements = driver.query()
                # The heuristics judge the app's own screen; a tagged run's extra records would let
                # a lone page element pass the count check.
                page = base.page_layer(elements)
                if match_sel is not None:
                    ready = (
                        _css_ready(driver, match_sel["css"])
                        if "css" in match_sel
                        else len(base.find_all(elements, match_sel)) >= 1
                    )
                elif declared:
                    ready = any(
                        el["identifier"] is not None and namespace_of(el["identifier"]) in declared
                        for el in page
                    )
                else:
                    ready = len(page) >= 2
                if ready:
                    # The signal fired against `elements`, so that sample is the settle's own first one —
                    # re-querying for it would compare two post-signal screens and miss a transition that
                    # started between them.
                    settled = _await_settled(
                        driver, timeout, poll_init, poll_max, start, first=_tree_signature(elements)
                    )
                    return ReadinessResult(True, signal, time.monotonic() - start, settled)
            except (OSError, subprocess.CalledProcessError, ValueError, base.AppNotInFront):
                # The app is still coming up: a query before the UI exists can fail (no device
                # yet / empty tree / CLI hiccup), and a device-group member's read shows another app
                # until this one reaches the front (BE-0447). These are expected transient startup
                # errors — swallow them and keep polling until the deadline.
                pass
        # Explicit rather than the field's `True` default: a gate that never became ready observed no
        # settled screen either, and `launch_driver` carries this result through to the first-wait
        # diagnostic — where `ready: false, settled: true` would read as reassurance in exactly the case
        # the preceding actuation is most suspect.
        return ReadinessResult(False, "timeout", time.monotonic() - start, settled=False)


def _css_ready(driver: base.Driver, css: str) -> bool:
    """Whether a visible element matches the `startWhen` `css` selector right now (BE-0542).

    An invalid string raises, naming it, instead of polling to the deadline: no later tick can make
    a syntax error valid, and a silent timeout would hide the typo behind "the app never became ready".

    Raises:
        SelectorError: The browser rejected the string as a CSS selector.
    """
    (matches,) = driver.query_css([css])
    if isinstance(matches, base.SelectorError):
        raise base.SelectorError(
            f"subject.startWhen css {css!r} is not a valid selector: {matches}"
        )
    return bool(matches)


def _await_settled(
    driver: base.Driver,
    timeout: float,
    poll_init: float,
    poll_max: float,
    start: float,
    *,
    first: tuple[object, ...] | None = None,
) -> bool:
    """Sample until two consecutive queries agree on the tree, or the settle budget runs out.

    The second half of the readiness gate: the signal says the app's content is on screen, this says
    the screen has stopped moving, so the first actuation is not synthesized into a transition. A
    query that raises — or returns nothing — is "couldn't observe", never "unchanged": it drops the
    pair being built rather than confirming one, the same rule `GestureRetry`'s `nil` sample follows
    on the runner side.

    Shares the caller's readiness deadline as a ceiling, so a settle can never push the gate past the
    timeout its caller asked for; `_SETTLE_POLLS` bounds it well below that in the normal case.

    Returns:
        Whether two consecutive samples matched within the budget.
    """
    remaining = timeout - (time.monotonic() - start)
    if remaining <= 0:
        return False
    previous = first
    for samples, _ in enumerate(base.deadline_ticks(remaining, poll_init, poll_max), start=1):
        try:
            current = _tree_signature(driver.query())
        except (OSError, subprocess.CalledProcessError, ValueError):
            previous = None
        else:
            # An empty tree is the same "couldn't observe" the readiness loop above swallows (no
            # device yet / empty tree / CLI hiccup), not a screen holding still — and two empty
            # signatures compare equal, so without this a launch that never rendered anything would
            # confirm a settle. It drops the pair rather than confirming one, like a raising query.
            if not current:
                previous = None
            elif previous is not None and current == previous:
                return True
            else:
                previous = current
        if samples >= _SETTLE_POLLS:
            break
    _logger.debug("readiness returned before the tree settled; the first actuation may race it")
    return False
