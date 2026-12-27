"""Tests for the XCUITest backend's Python channel client (BE-0019 Slice 2).

The driver actuates over a loopback HTTP channel to a resident XCTest runner. The runner itself is a
later, on-device slice; here the request/response logic is exercised against an injected fake
transport (mirroring how the adb driver injects a fake `run`), so nothing on the gate needs a
Simulator. Resolution stays Python-side, so the key property is that the driver acts on **exactly**
the element it resolved, addressed by that element's per-snapshot handle.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import time
import weakref
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.devices import errors as device_errors
from bajutsu.common.devices.runner_protocol import IOS_RUNNER_PROTOCOL
from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest import (
    _ACTUATION_TIMEOUT_SECONDS,
    _APP_SWITCH_TIMEOUT_SECONDS,
    _KEEPALIVE_IDLE_RECONNECT_SECONDS,
    _MAX_ATTEMPTS,
    _RECOVERY_TIMEOUT_SECONDS,
    _SOCKET_TIMEOUT_SECONDS,
    _STALE_MAX_ATTEMPTS,
    TransportFn,
    XcuitestChannelError,
    XcuitestDriver,
    XcuitestRunnerCrashError,
    XcuitestUnauthorizedError,
    _await_health,
    _decode,
    _HealthWait,
    _is_retry_eligible,
    _is_stale,
    _raw_http_transport,
    _Reply,
    _timeout_for,
    _TransportFailure,
    _with_crash_recovery,
    _with_retry,
)
from bajutsu.common.drivers.xcuitest import xcuitest_driver as xcuitest_driver_module
from bajutsu.common.orchestrator.actions.handlers.scroll import (
    _MIN_STEP_FRACTION,
    scroll_to_target,
)


def _el_wire(
    handle: str,
    identifier: str | None = None,
    label: str | None = None,
    value: str | None = None,
    traits: list[str] | None = None,
    frame: tuple[float, float, float, float] = (0.0, 0.0, 10.0, 10.0),
) -> dict[str, Any]:
    return {
        "identifier": identifier,
        "label": label,
        "value": value,
        "traits": traits or [],
        "frame": list(frame),
        "handle": handle,
    }


def _elements(*els: dict[str, Any]) -> _Reply:
    return _Reply(status="ok", elements=list(els))


# An iPhone 17 Pro's screen, in points: what a fake runner reports for GET /screen unless the test's
# own transport answers it.
_SCREEN = (402.0, 874.0)


def _driver(transport: TransportFn) -> XcuitestDriver:
    # A refused tap asks for the screen size to tell an off-screen target from a covered one, so a
    # transport written before that question gets a real screen rather than a channel error.
    def with_screen(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        reply = transport(method, path, body)
        if path == "/screen" and reply.size is None:
            return _Reply(status="ok", size=_SCREEN)
        return reply

    # No-op sleep so the BE-0289 stale re-resolution backoff adds no wall time on the gate.
    return XcuitestDriver(transport=with_screen, sleep=lambda _s: None)


def test_driver_satisfies_the_protocol() -> None:
    assert isinstance(_driver(lambda m, p, b: _Reply(status="ok")), base.Driver)


def test_query_parses_elements_and_does_not_leak_the_handle() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        assert (method, path) == ("GET", "/elements")
        return _elements(
            _el_wire("h-title", "home.title", "Home"),
            _el_wire("h-ok", "ok", "OK", traits=["button"]),
        )

    els = _driver(transport).query()
    assert els == [
        {
            "identifier": "home.title",
            "label": "Home",
            "value": None,
            "traits": [],
            "frame": (0.0, 0.0, 10.0, 10.0),
            "nativeZ": None,
        },
        {
            "identifier": "ok",
            "label": "OK",
            "value": None,
            "traits": ["button"],
            "frame": (0.0, 0.0, 10.0, 10.0),
            "nativeZ": None,
        },
    ]
    assert all("handle" not in el for el in els)  # the handle is not a selector/Element field


def test_last_raw_source_is_none_before_the_first_query() -> None:
    assert _driver(lambda m, p, b: _Reply(status="ok")).last_raw_source() is None


def test_query_records_the_raw_elements_body() -> None:
    body = json.dumps({"status": "ok", "elements": [_el_wire("h-ok", "ok", "OK")]}).encode()

    def transport(method: str, path: str, b: Mapping[str, Any] | None) -> _Reply:
        return _decode(path, 200, body)

    driver = _driver(transport)
    driver.query()
    raw = driver.last_raw_source()
    assert raw is not None
    assert raw.text == body.decode("utf-8")
    assert raw.parsed_input is None  # nothing narrows the runner's own reply
    assert raw.suffix == ".json"  # undecoded GET /elements body, not adb's XML dump


def test_tap_resolves_unique_then_sends_that_elements_snapshot_handle() -> None:
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                _el_wire("h-title", "home.title", "Home"),
                _el_wire("h-ok", "ok", "OK", traits=["button"]),
            )
        sent.append((method, path, body))
        return _Reply(status="ok")

    _driver(transport).tap({"id": "ok"})
    assert sent == [
        ("POST", "/tap", {"handle": "h-ok"})
    ]  # the resolved element's handle, not coords


def test_the_actuation_record_states_the_handle_and_no_coordinate() -> None:
    # This backend never computes a touch point: the runner picks it on the far side of the handle. So
    # the record names the element it resolved and leaves `points` empty rather than writing the frame's
    # centre, which would present a guess as a measurement.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK", traits=["button"], frame=(4, 8, 20, 12)))
        return _Reply(status="ok")

    driver = _driver(transport)
    driver.long_press({"id": "ok"}, 0.7)
    (record,) = driver.drain_actuations().records
    assert (record.gesture, record.via, record.unit) == ("longPress", "handle", "point")
    assert record.points == ()
    assert (record.frame, record.target, record.duration_s) == ((4.0, 8.0, 20.0, 12.0), "ok", 0.7)


def test_a_stale_retry_records_both_attempts_and_ends_on_the_actuated_element() -> None:
    # A `stale` reply re-resolves and re-actuates (BE-0289). Both attempts really went out, so both are
    # recorded — and the last record names the element the successful attempt resolved, which is the one
    # that was actuated.
    frames = [(0.0, 0.0, 10.0, 10.0), (0.0, 40.0, 10.0, 10.0)]  # the row moved between snapshots
    replies = ["stale", "ok"]
    snapshots = 0

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        nonlocal snapshots
        if path == "/elements":
            frame = frames[min(snapshots, len(frames) - 1)]
            snapshots += 1
            return _elements(_el_wire("h-ok", "ok", "OK", frame=frame))
        return _Reply(status=replies.pop(0))

    driver = _driver(transport)
    driver.tap({"id": "ok"})
    first, second = driver.drain_actuations().records
    assert first.frame == (0.0, 0.0, 10.0, 10.0)
    assert second.frame == (0.0, 40.0, 10.0, 10.0)
    # Without the accepted stamp the two would be indistinguishable and the report would show one tap
    # as two — the refused attempt has to say it was refused.
    assert (first.accepted, second.accepted) == (False, True)


def test_the_first_stale_retry_re_queries_at_once_but_the_second_still_backs_off() -> None:
    # BE-0407 Unit 12: the re-query is itself a wait, so a fixed sleep before the *first* retry only
    # adds wall time on a screen that may already have settled. A second stale in a row means that
    # re-query just failed to catch up once already, so backoff still applies from there on.
    sleeps: list[float] = []
    replies = ["stale", "stale", "ok"]

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        return _Reply(status=replies.pop(0))

    driver = XcuitestDriver(transport=transport, sleep=sleeps.append)
    driver.tap({"id": "ok"})
    assert sleeps == [1.0]  # only the second retry's backoff, none before the first


def test_a_coordinate_primitive_records_the_points_it_sent() -> None:
    # `swipe` / `scroll` / `tap_point` bypass the handle channel and send raw coordinates, so unlike
    # every other primitive here they do state a point — the one that crossed to the runner.
    driver = _driver(lambda m, p, b: _Reply(status="ok"))
    driver.swipe((10.0, 200.0), (10.0, 40.0))
    (record,) = driver.drain_actuations().records
    assert (record.gesture, record.via) == ("swipe", "coordinate")
    assert record.points == ((10.0, 200.0), (10.0, 40.0))


def test_tap_resolves_through_a_content_identical_duplicate_registration() -> None:
    # A standard UIAlertController button sometimes registers twice on XCUITest — same identifier,
    # label, traits, value, and frame, on both entries. Without `resolve_unique`'s collapsing this
    # selector would raise AmbiguousSelector and force an `index` guess; with it, `tap` resolves
    # and actuates without one.
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                _el_wire("h-ok-1", "alert.ok", "OK", traits=["button"]),
                _el_wire("h-ok-2", "alert.ok", "OK", traits=["button"]),
            )
        sent.append((method, path, body))
        return _Reply(status="ok")

    _driver(transport).tap({"id": "alert.ok"})
    assert sent == [("POST", "/tap", {"handle": "h-ok-1"})]  # the first duplicate's own handle


def test_back_taps_the_os_back_button() -> None:
    # iOS has no hardware back: `back` resolves and taps the OS navigation back button
    # (identifier "BackButton") — BE-0210.
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-back", "BackButton", "Back", traits=["button"]))
        sent.append((method, path, body))
        return _Reply(status="ok")

    _driver(transport).back()
    assert sent == [("POST", "/tap", {"handle": "h-back"})]


def test_scroll_posts_to_the_non_inertial_scroll_route() -> None:
    # A directional scroll on iOS is non-inertial (BE-0326): it posts to the resident runner's
    # dedicated `/scroll`, which holds the drag at its end before lifting so the scroll view settles
    # where the gesture left it — distinct from `/swipe`, whose drag lifts with residual velocity.
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((method, path, body))
        return _Reply(status="ok")

    _driver(transport).scroll((10.0, 20.0), (30.0, 40.0))
    assert sent == [("POST", "/scroll", {"from": [10.0, 20.0], "to": [30.0, 40.0]})]


def test_viewport_reads_the_screen_route_and_caches() -> None:
    # The `scroll` viewport is the runner's real screen size (BE-0326), fetched once via GET /screen —
    # the flattened tree excludes the app window and buffers off-screen ScrollView children, so it
    # can't supply the viewport.
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((method, path, body))
        return _Reply(status="ok", size=(390.0, 844.0))

    driver = _driver(transport)
    assert driver.viewport() == (390.0, 844.0)
    assert driver.viewport() == (390.0, 844.0)  # cached
    assert sent == [("GET", "/screen", None)]


def test_decode_parses_screen_size() -> None:
    # The wire decoder lifts width/height into `_Reply.size` for GET /screen, None elsewhere (BE-0326).
    assert _decode("/screen", 200, b'{"status":"ok","width":390,"height":844}').size == (
        390.0,
        844.0,
    )
    assert _decode("/elements", 200, b'{"status":"ok","elements":[]}').size is None


def test_pinch_and_rotate_emit_gesture_requests_with_the_handle() -> None:
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-img", "photo", "Photo"))
        sent.append((path, body))
        return _Reply(status="ok")

    d = _driver(transport)
    d.pinch({"id": "photo"}, 2.0)
    d.rotate({"id": "photo"}, 1.57)
    assert sent == [
        ("/gesture", {"handle": "h-img", "kind": "pinch", "scale": 2.0}),
        ("/gesture", {"handle": "h-img", "kind": "rotate", "radians": 1.57}),
    ]


def test_delete_text_carries_the_count() -> None:
    # The runner types the native delete key on the focused field (BE-0265).
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((method, path, body))
        return _Reply(status="ok")

    _driver(transport).delete_text(3)
    assert sent == [("POST", "/deleteText", {"count": 3})]


def test_delete_text_raises_on_a_non_ok_reply() -> None:
    # A failed actuation is loud, never a silent no-op (determinism first).
    with pytest.raises(XcuitestChannelError):
        _driver(lambda m, p, b: _Reply(status="error")).delete_text(1)


def test_press_key_posts_the_key_and_count() -> None:
    # The runner types the key's XCUIKeyboardKey `count` times on the app (BE-0527).
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((method, path, body))
        return _Reply(status="ok")

    driver = _driver(transport)
    driver.press_key("Enter", 2)
    assert sent == [("POST", "/pressKey", {"key": "Enter", "count": 2})]
    (record,) = driver.drain_actuations().records
    assert (record.gesture, record.via, record.key, record.count) == ("pressKey", "key", "Enter", 2)


def test_press_key_raises_on_a_non_ok_reply() -> None:
    with pytest.raises(XcuitestChannelError):
        _driver(lambda m, p, b: _Reply(status="error")).press_key("Space", 1)


def test_ios_declares_only_the_measured_press_keys() -> None:
    # BE-0527's Simulator measurement: only Enter, Space, and Backspace reached the app.
    declared = {c for c in XcuitestDriver.CAPABILITIES if c.startswith("pressKey.")}
    assert declared == {base.press_key_capability(k) for k in ("Enter", "Space", "Backspace")}


def test_select_option_unsupported() -> None:
    # <select> is a web control with no iOS-native counterpart, so the backend refuses (BE-0191).
    d = _driver(lambda m, p, b: _Reply(status="ok"))
    with pytest.raises(base.UnsupportedAction):
        d.select_option({"id": "nav.theme-picker"}, "midnight")


def test_capabilities_add_semantic_tap_condition_wait_multi_touch_but_not_network() -> None:
    caps = _driver(lambda m, p, b: _Reply(status="ok")).capabilities()
    assert base.Capability.SEMANTIC_TAP in caps
    assert base.Capability.CONDITION_WAIT in caps
    assert base.Capability.MULTI_TOUCH in caps  # two-finger gestures
    assert base.Capability.TEXT_SELECTION in caps  # select/copy actuate (BE-0280)
    # Network evidence rides on the app-side collector, not the actuator (proposal: BE-0020 boundary).
    assert base.Capability.NETWORK not in caps


# --- BE-0289: a stale handle re-resolves before failing ---------------------------------------------
# A `stale` reply means the screen re-snapshotted between resolve and actuate, so the handle went
# stale while the element is still present. The driver re-queries and re-actuates while the selector
# still resolves uniquely, and fails loudly the moment it does not — tolerating a snapshot race
# without ever absorbing a real disappearance. The fake transport is scripted per call so each of the
# four cases pins one half of that honest gate; `_driver` injects a no-op sleep, so the backoff is free.


def test_stale_handle_re_resolves_and_recovers_when_the_selector_still_resolves() -> None:
    # `stale` once, then `ok`: the button is present the whole time (a launch-time snapshot race), so
    # the re-resolved unique match re-actuates and the tap succeeds.
    actuations: list[Mapping[str, Any] | None] = []
    replies = iter(["stale", "ok"])

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK", traits=["button"]))
        actuations.append(body)
        return _Reply(status=next(replies))

    _driver(transport).tap({"id": "ok"})
    assert actuations == [{"handle": "h-ok"}, {"handle": "h-ok"}]  # re-actuated after re-resolving


def test_persistent_stale_exhausts_the_bound_then_fails_loudly() -> None:
    # The selector keeps resolving uniquely but every actuation is `stale`: the bound is spent and the
    # driver fails with the vanished-element error rather than retrying forever.
    actuations = 0

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        nonlocal actuations
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        actuations += 1
        return _Reply(status="stale")

    with pytest.raises(base.ElementNotFound, match="stale handle"):
        _driver(transport).tap({"id": "ok"})
    assert actuations == _STALE_MAX_ATTEMPTS  # bounded, not unbounded


def test_stale_then_gone_fails_immediately_as_element_not_found() -> None:
    # A `stale` whose re-query no longer resolves the selector is a genuine disappearance: fail at once
    # as ElementNotFound, spending no further actuation attempt (never absorb a real vanish, BE-0049).
    actuations = 0
    present = iter([True, False])  # resolves once (the first actuate), gone on the re-query

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        nonlocal actuations
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK")) if next(present) else _elements()
        actuations += 1
        return _Reply(status="stale")

    with pytest.raises(base.ElementNotFound):
        _driver(transport).tap({"id": "ok"})
    assert actuations == 1  # the re-query found nothing, so no second actuation was issued


def test_stale_then_ambiguous_fails_immediately_and_never_re_actuates() -> None:
    # A `stale` whose re-query resolves to many elements fails as AmbiguousSelector — the gate never
    # taps whatever happens to match (determinism first).
    actuations = 0
    first = iter([True, False])  # unique on the first resolve, ambiguous on the re-query

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        nonlocal actuations
        if path == "/elements":
            if next(first):
                return _elements(_el_wire("h1", "dup", "A", traits=["button"]))
            return _elements(
                _el_wire("h1", "dup", "A", traits=["button"]),
                _el_wire("h2", "dup", "B", traits=["button"]),
            )
        actuations += 1
        return _Reply(status="stale")

    with pytest.raises(base.AmbiguousSelector):
        _driver(transport).tap({"id": "dup"})
    assert actuations == 1  # ambiguity is loud; no second actuation was issued


def test_ambiguous_selector_fails_before_any_actuation_request() -> None:
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        if path == "/elements":
            return _elements(
                _el_wire("h1", "dup", "A", traits=["button"]),
                _el_wire("h2", "dup", "B", traits=["button"]),
            )
        return _Reply(status="ok")

    with pytest.raises(base.AmbiguousSelector):
        _driver(transport).tap({"id": "dup"})
    assert calls == ["/elements"]  # selection is Python-side; no /tap was ever sent


def test_missing_selector_fails_before_any_actuation_request() -> None:
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        return _elements(_el_wire("h-ok", "ok", "OK"))

    with pytest.raises(base.ElementNotFound):
        _driver(transport).tap({"id": "absent"})
    assert calls == ["/elements"]


def test_tap_raises_element_not_tappable_when_runner_reports_not_hittable() -> None:
    # Distinct from `stale`: the element resolved and the runner's own `isHittable` refused it
    # (covered by another element). No retry inside the driver — that is the orchestrator's job.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK", traits=["button"]))
        return _Reply(status="not-hittable")

    with pytest.raises(base.ElementNotTappable, match="not hittable"):
        _driver(transport).tap({"id": "ok"})


def test_a_not_hittable_taps_fold_survives_its_own_internal_redirect_lookup() -> None:
    # `tap`'s own not-hittable path re-queries `/elements` internally (`_tap_sole_reachable_descendant`)
    # before re-raising — a second driver call *inside the same `tap()` call* that must not cost the
    # not-hittable `/tap` reply's own carried fold (BE-0407 Unit 6): it is real data the runner will
    # never hand back again once its store is drained, so it is merged into the eventual drain rather
    # than lost to the redirect lookup clearing "is this still current".
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK", traits=["button"]))
        if path == "/tap":
            return _Reply(
                status="not-hittable",
                raw=json.dumps({"labels": ["Not Now"], "unmatched": []}).encode(),
            )
        if path == "/screen":
            return _Reply(status="ok", size=_SCREEN)
        assert path == "/interruptionPolicy/drain"
        return _Reply(status="ok", raw=json.dumps({"labels": [], "unmatched": []}).encode())

    driver = _driver(transport)
    with pytest.raises(base.ElementNotTappable):
        driver.tap({"id": "ok"})
    assert driver.drain_interruptions().tapped == ["Not Now"]


# The measured iOS 18.6 shape around the showcase Stepper: the container's accessibility element is
# inflated to the whole form row and XCTest refuses it, while both of its named children are
# reachable. `log.count.label` sits *before* the container, so it is an ancestor/sibling, not an offer.
_STEPPER_ROW = (16.0, 268.0, 358.0, 44.0)


def _stepper_tree(*, decrement: str, increment: str) -> list[dict[str, Any]]:
    return [
        _el_wire("h-cell", None, None, frame=_STEPPER_ROW),
        _el_wire("h-label", "log.count.label", "Count: 1", frame=(32.0, 279.8, 62.7, 20.3)),
        _el_wire("h-count", "log.count", "Count: 1", traits=["other"], frame=_STEPPER_ROW),
        _el_wire("h-img", None, None, frame=(264.0, 274.0, 46.5, 32.0)),
        _el_wire(
            "h-dec", decrement, "Decrement", traits=["button"], frame=(264.0, 274.0, 46.5, 32.0)
        ),
        _el_wire(
            "h-inc", increment, "Increment", traits=["button"], frame=(311.5, 274.0, 46.5, 32.0)
        ),
    ]


def _stepper_transport(
    hittable: dict[str, str], sent: list[tuple[str, Mapping[str, Any] | None]]
) -> TransportFn:
    """A runner that refuses the container and answers `hittable` for each probed child handle."""

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                *_stepper_tree(decrement="log.count-Decrement", increment="log.count-Increment")
            )
        sent.append((path, body))
        handle = (body or {}).get("handle")
        if path == "/isHittable":
            return _Reply(status=hittable.get(str(handle), "not-hittable"))
        return _Reply(status="ok" if handle != "h-count" else "not-hittable")

    return transport


def test_a_refused_tap_goes_to_the_one_reachable_named_descendant() -> None:
    # The container is refused but exactly one child is reachable, so there is no choice to make.
    sent: list[tuple[str, Mapping[str, Any] | None]] = []
    driver = _driver(_stepper_transport({"h-inc": "ok"}, sent))

    driver.tap({"id": "log.count"})

    assert ("/tap", {"handle": "h-inc"}) in sent
    [record] = [a for a in driver.drain_actuations().records if a.target == "log.count-Increment"]
    assert record.substitution == "soleHittableDescendant"


def test_a_refused_tap_with_two_reachable_descendants_names_both_instead_of_choosing() -> None:
    # The real Stepper: both children are reachable, so `tap: {id: log.count}` has no single meaning.
    # Picking one would be the guess prime directive 2 forbids, so the failure names the pair.
    sent: list[tuple[str, Mapping[str, Any] | None]] = []
    driver = _driver(_stepper_transport({"h-inc": "ok", "h-dec": "ok"}, sent))

    with pytest.raises(base.ElementNotTappable) as exc:
        driver.tap({"id": "log.count"})

    assert "log.count-Increment" in str(exc.value) and "log.count-Decrement" in str(exc.value)
    assert not any(path == "/tap" and (b or {}).get("handle") != "h-count" for path, b in sent)


def test_a_refused_tap_with_no_reachable_descendant_keeps_the_original_failure() -> None:
    sent: list[tuple[str, Mapping[str, Any] | None]] = []
    driver = _driver(_stepper_transport({}, sent))

    with pytest.raises(base.ElementNotTappable, match="not hittable"):
        driver.tap({"id": "log.count"})


def test_a_refused_tap_past_the_screen_edge_skips_the_descendant_redirect() -> None:
    # A row straddling the fold: its center is below the 874-pt screen, but one named child sits in
    # the strip still visible above the edge and is reachable. A scroll fixes this shape, so the
    # refusal goes to the orchestrator's recovery instead of tapping the child the selector never named.
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                _el_wire("h-row", "row", "Row", traits=["other"], frame=(16.0, 840.0, 370.0, 80.0)),
                _el_wire(
                    "h-child",
                    "row.info",
                    "Info",
                    traits=["button"],
                    frame=(300.0, 845.0, 40.0, 20.0),
                ),
            )
        sent.append((path, body))
        if path == "/isHittable":
            return _Reply(status="ok")
        return _Reply(status="not-hittable")

    driver = _driver(transport)
    with pytest.raises(base.ElementNotTappable, match=r"^element resolved but not hittable"):
        driver.tap({"id": "row"})

    assert [path for path, _ in sent if path != "/screen"] == ["/tap"]
    assert not any(a.substitution for a in driver.drain_actuations().records)


def test_a_refused_tap_on_a_container_with_no_named_descendant_re_raises_unchanged() -> None:
    # Nothing to offer, so the original message stands rather than growing a clause about candidates.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                _el_wire("h-box", "box", "Box", traits=["other"], frame=(0.0, 0.0, 20.0, 20.0)),
                _el_wire("h-icon", None, None, frame=(5.0, 5.0, 5.0, 5.0)),
            )
        return _Reply(status="not-hittable")

    with pytest.raises(base.ElementNotTappable, match=r"^element resolved but not hittable"):
        _driver(transport).tap({"id": "box"})


def test_a_refused_tap_spends_no_probe_on_a_crowded_container() -> None:
    # Above the cap the container is a layout region, not a control with one actuatable child, and
    # each probe is a round trip — so it refuses without asking the runner about any of them.
    row = (0.0, 0.0, 100.0, 100.0)
    sent: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            kids = [
                _el_wire(
                    f"h-{i}",
                    f"kid.{i}",
                    f"K{i}",
                    traits=["button"],
                    frame=(float(i), 0.0, 5.0, 5.0),
                )
                for i in range(base.MAX_REDIRECT_CANDIDATES + 1)
            ]
            return _elements(_el_wire("h-box", "box", "Box", traits=["other"], frame=row), *kids)
        sent.append(path)
        return _Reply(status="not-hittable")

    with pytest.raises(base.ElementNotTappable):
        _driver(transport).tap({"id": "box"})

    assert "/isHittable" not in sent


def test_a_long_press_on_a_refused_container_is_not_redirected() -> None:
    # A long-press reaching a child is a different intent, not the same intent reaching its target.
    sent: list[tuple[str, Mapping[str, Any] | None]] = []
    driver = _driver(_stepper_transport({"h-inc": "ok"}, sent))

    with pytest.raises(base.ElementNotTappable, match=r"^element resolved but not hittable"):
        driver.long_press({"id": "log.count"}, 0.5)

    assert not any(path == "/isHittable" for path, _b in sent)


def test_is_tappable_returns_true_when_the_runner_reports_ok() -> None:
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK", traits=["button"]))
        sent.append((method, path, body))
        return _Reply(status="ok")

    assert _driver(transport).is_tappable({"id": "ok"}) is True
    assert sent == [("POST", "/isHittable", {"handle": "h-ok"})]


def test_is_tappable_returns_false_when_the_runner_reports_not_hittable() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK", traits=["button"]))
        return _Reply(status="not-hittable")

    assert _driver(transport).is_tappable({"id": "ok"}) is False


def test_is_tappable_returns_false_when_the_selector_does_not_resolve() -> None:
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        return _elements(_el_wire("h-ok", "ok", "OK"))

    assert _driver(transport).is_tappable({"id": "absent"}) is False
    assert calls == ["/elements"]  # never reached /isHittable for an unresolved selector


def test_is_tappable_propagates_ambiguous_selector_rather_than_swallowing_it() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                _el_wire("h1", "dup", "A", traits=["button"]),
                _el_wire("h2", "dup", "B", traits=["button"]),
            )
        return _Reply(status="ok")

    with pytest.raises(base.AmbiguousSelector):
        _driver(transport).is_tappable({"id": "dup"})


def test_is_tappable_never_actuates() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK", traits=["button"]))
        assert method == "POST" and path == "/isHittable"  # never /tap
        return _Reply(status="ok")

    driver = _driver(transport)
    driver.is_tappable({"id": "ok"})
    assert driver.drain_actuations().records == []


def test_screenshot_writes_the_returned_png_bytes(tmp_path: Any) -> None:
    png = b"\x89PNG\r\n\x1a\nfake-bytes"
    out = tmp_path / "shot.png"
    _driver(lambda m, p, b: _Reply(status="ok", png=png)).screenshot(str(out))
    assert out.read_bytes() == png


def test_wait_until_polls_xcuitest_until_a_match_appears() -> None:
    # BE-0118: wait_for is single-shot; the shared wait_until owns the poll. It must keep
    # polling xcuitest past the empty snapshot until the element renders.
    snapshots = [[], [_el_wire("h-ok", "ok", "OK")]]  # first empty, then the element renders

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", elements=snapshots.pop(0) if snapshots else [])

    assert base.wait_until(_driver(transport), {"id": "ok"}, timeout=1.0, poll=0) is True


def test_wait_for_is_single_shot() -> None:
    present = _driver(lambda m, p, b: _Reply(status="ok", elements=[_el_wire("h-ok", "ok", "OK")]))
    assert present.wait_for({"id": "ok"}) is True
    absent = _driver(lambda m, p, b: _Reply(status="ok", elements=[]))
    assert absent.wait_for({"id": "never"}) is False


def test_await_ready_returns_once_the_runner_health_is_ready() -> None:
    _driver(lambda m, p, b: _Reply(status="ready", protocol=IOS_RUNNER_PROTOCOL)).await_ready(
        timeout=1.0, poll=0.001
    )


def test_await_ready_times_out_loudly_when_the_runner_never_comes_up() -> None:
    with pytest.raises(XcuitestChannelError, match="did not come up"):
        _driver(lambda m, p, b: _Reply(status="starting")).await_ready(timeout=0.02, poll=0.001)


def test_health_ready_is_a_single_shot_probe_true_when_ready() -> None:
    # BE-0319 unit 3: one non-blocking probe (unlike await_ready's loop), so the cold-spawn liveness
    # wait owns the timing between probes.
    assert (
        _driver(lambda m, p, b: _Reply(status="ready", protocol=IOS_RUNNER_PROTOCOL)).health_ready()
        is True
    )


def test_health_ready_is_false_before_the_runner_is_up() -> None:
    assert _driver(lambda m, p, b: _Reply(status="starting")).health_ready() is False


def test_health_ready_swallows_a_transport_failure_as_not_ready() -> None:
    # A runner not yet accepting connections raises a transport failure; the single-shot probe reads
    # that as not-ready (never an error), so the caller keeps polling rather than aborting.
    def _refuse(m: str, p: str, b: Any) -> _Reply:
        raise _TransportFailure("refused", delivered=False)

    assert _driver(_refuse).health_ready() is False


def test_health_ready_probes_the_raw_transport_not_the_retried_one() -> None:
    # A regression this PR's own review caught: health_ready() must reuse the single-attempt probe
    # transport (`_probe_transport`, the same one the BE-0287 crash-recovery health poll uses), never
    # the BE-0207-retried `_transport` — routing a "single-shot" probe through the retry would silently
    # turn one call into up to _MAX_ATTEMPTS attempts with backoff (over a second) instead of one.
    driver = XcuitestDriver(host="127.0.0.1", port=1)  # a real transport, no injected fake
    assert driver._probe_transport is not driver._transport


def test_health_ready_returns_promptly_on_a_refused_connection() -> None:
    # The timing signature of the regression above: through the retried transport, a down runner
    # costs _BACKOFF_BASE_SECONDS * (1 + 2) = 1.5s of sleep before health_ready() returns; through the
    # raw single-attempt transport it returns as soon as the connection is refused. A generous bound
    # well under 1.5s catches a reintroduction of the bug without being timing-flaky.
    start = time.monotonic()
    # Port 1 is a privileged port nothing listens on locally — refused immediately, no hang.
    ready = XcuitestDriver(host="127.0.0.1", port=1).health_ready()
    elapsed = time.monotonic() - start
    assert ready is False
    assert elapsed < 1.0


def test_a_runner_crash_mid_action_fails_loudly_not_as_not_found() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        raise XcuitestChannelError("connection refused")  # runner exited mid-run

    with pytest.raises(XcuitestChannelError):
        _driver(transport).tap({"id": "ok"})


# --- the wire decode (pure; the only socket I/O, _http_transport, is the thin untested edge) --- #


def test_decode_elements_response_keeps_status_and_handles() -> None:
    body = json.dumps(
        {"status": "ok", "elements": [{"identifier": "ok", "handle": "h-ok"}]}
    ).encode()
    reply = _decode("/elements", 200, body)
    assert reply.status == "ok"
    assert reply.elements is not None and reply.elements[0]["handle"] == "h-ok"


def test_decode_keeps_the_undecoded_body_alongside_the_parsed_fields() -> None:
    body = json.dumps({"status": "ok", "elements": []}).encode()
    assert _decode("/elements", 200, body).raw == body


def test_decode_screenshot_returns_raw_png_bytes() -> None:
    reply = _decode("/screenshot", 200, b"\x89PNGraw")
    assert reply.png == b"\x89PNGraw"


def test_decode_names_a_refused_token_rather_than_an_ordinary_outcome() -> None:
    # A 401 is not a step outcome and not a runner that is still coming up: no retry or wait makes
    # a runner accept a token it was never given, so it must not be an `XcuitestChannelError`
    # (which the readiness waits and the warm-reuse probe swallow).
    body = b'{"status":"error","message":"unauthorized"}'
    for path in ("/elements", "/tap", "/screenshot"):
        with pytest.raises(
            XcuitestUnauthorizedError, match="does not accept this run's token"
        ) as e:
            _decode(path, 401, body)
        assert not isinstance(e.value, XcuitestChannelError)
        assert isinstance(e.value, device_errors.DeviceError)


def test_raw_transport_presents_the_runner_token_on_every_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The runner drives the whole device and its loopback port is reachable by any co-resident
    # process, so reads and writes alike carry the per-spawn secret.
    _not_stale(monkeypatch)
    sent: list[tuple[str, dict[str, str]]] = []

    class _FakeResponse:
        status = 200

        def read(self) -> bytes:
            return b'{"status":"ok"}'

        def getheader(self, name: str) -> str | None:
            return None

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            sent.append((path, dict(headers)))

        def getresponse(self) -> _FakeResponse:
            return _FakeResponse()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234, "s3cret")
    transport("GET", "/health", None)
    transport("GET", "/elements", None)
    transport("POST", "/tap", {"handle": "h"})
    assert [headers.get("Authorization") for _, headers in sent] == ["Bearer s3cret"] * 3
    assert sent[2][1]["Content-Type"] == "application/json"


def test_decode_non_200_carries_the_servers_status() -> None:
    reply = _decode("/tap", 404, json.dumps({"status": "not-found"}).encode())
    assert reply.status == "not-found"


def test_an_element_without_a_handle_is_a_loud_channel_error() -> None:
    # A malformed /elements item (no handle) must fail loudly, not be coerced to "" and sent back.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", elements=[{"identifier": "ok", "frame": [0, 0, 1, 1]}])

    with pytest.raises(XcuitestChannelError, match="without a handle"):
        _driver(transport).query()


def test_a_runner_error_status_is_an_infra_failure_not_element_not_found() -> None:
    # A non-outcome status (e.g. an "error" decoded from a 500 / malformed response) is a runner
    # failure — it must surface as XcuitestChannelError, never be masked as element-not-found.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        return _Reply(status="error")

    with pytest.raises(XcuitestChannelError):
        _driver(transport).tap({"id": "ok"})


def test_a_runner_not_found_status_is_a_test_outcome() -> None:
    # `not-found` from the runner is a test outcome (the element could not be actuated), so it maps
    # to the shared ElementNotFound, distinct from an infrastructure error.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        return _Reply(status="not-found")

    with pytest.raises(base.ElementNotFound):
        _driver(transport).tap({"id": "ok"})


def test_screenshot_fails_loudly_on_a_runner_error(tmp_path: Any) -> None:
    out = tmp_path / "never.png"
    with pytest.raises(XcuitestChannelError):
        _driver(lambda m, p, b: _Reply(status="error", png=None)).screenshot(str(out))
    assert not out.exists()  # no bogus artifact written


def test_socket_timeout_is_bounded_after_the_single_snapshot_query() -> None:
    # BE-0105 replaced the ~10s+ per-attribute /elements walk with one app.snapshot(), so the
    # generous 60s stopgap is no longer needed: the timeout must stay bounded to a reasonable window
    # (it still covers a cold first snapshot) so a wedged runner fails loudly rather than hanging.
    assert 0 < _SOCKET_TIMEOUT_SECONDS <= 30


def test_actuation_write_gets_a_longer_bounded_timeout_than_reads() -> None:
    # A multi-touch gesture on a loaded CI host can take longer than a read, and BE-0207 must not
    # re-issue a write after delivery (double-actuation risk) — so a write gets ONE longer window
    # rather than the retry a read leans on. Reads stay tight; the write window stays bounded so a
    # genuinely wedged runner still fails loudly.
    assert _timeout_for("GET") == _SOCKET_TIMEOUT_SECONDS
    assert _timeout_for("POST") == _ACTUATION_TIMEOUT_SECONDS
    assert _ACTUATION_TIMEOUT_SECONDS > _SOCKET_TIMEOUT_SECONDS
    assert _ACTUATION_TIMEOUT_SECONDS <= 60  # still bounded


def test_a_resolving_read_gets_the_actuation_window() -> None:
    # A resolving `/elements` may press a button, so it gives up the retry a read leans on and gets a
    # write's single longer window instead (BE-0461 Unit 2); a plain or explicitly non-resolving read
    # keeps the tight one.
    assert _timeout_for("GET", "/elements?resolveAlerts=true") == _ACTUATION_TIMEOUT_SECONDS
    assert _timeout_for("GET", "/elements?resolveAlerts=inTree") == _ACTUATION_TIMEOUT_SECONDS
    assert _timeout_for("GET", "/elements?resolveAlerts=false") == _SOCKET_TIMEOUT_SECONDS
    assert _timeout_for("GET", "/elements") == _SOCKET_TIMEOUT_SECONDS


def test_an_app_switch_gets_a_window_that_outlasts_a_cold_launch() -> None:
    # XCTest's `activate()` waits for the other app to launch and idle. On a loaded CI Simulator that
    # outlived the 30-second write window, and the host respawned the runner mid-launch, so the two
    # switch routes get their own longer, still bounded window. Other writes keep theirs.
    assert _timeout_for("POST", "/app/enter") == _APP_SWITCH_TIMEOUT_SECONDS
    assert _timeout_for("POST", "/app/leave") == _APP_SWITCH_TIMEOUT_SECONDS
    assert _timeout_for("POST", "/tap") == _ACTUATION_TIMEOUT_SECONDS
    assert _timeout_for("POST", "/app/target") == _ACTUATION_TIMEOUT_SECONDS
    assert _ACTUATION_TIMEOUT_SECONDS < _APP_SWITCH_TIMEOUT_SECONDS <= 180  # still bounded


class _FakeSocket:
    """A `.sock`-shaped stand-in `_is_stale` never actually inspects in these tests.

    `select.select` and `MSG_PEEK` are patched out instead of given a real socket to satisfy, so this
    only needs to exist as an object `assert conn.sock is not None` and `.settimeout` can address.
    """

    def __init__(self) -> None:
        self.timeouts: list[float | None] = []

    def settimeout(self, timeout: float | None) -> None:
        self.timeouts.append(timeout)


def _not_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_is_stale` always reports a reused connection alive — the common case every reuse test but
    the staleness ones themselves wants, so `select.select` need not simulate a real socket."""
    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.select.select", lambda *a, **k: ([], [], [])
    )


def test_is_stale_reports_a_connection_with_no_socket_as_stale() -> None:
    class _Conn:
        sock = None

    assert _is_stale(_Conn()) is True  # type: ignore[arg-type]


def test_is_stale_reports_a_freshly_connected_socket_as_alive() -> None:
    # A real connected pair, not a fake told what to say: this is what proves the
    # `select` + non-consuming peek combination `_is_stale` relies on genuinely reads OS socket
    # state, not just that a mock returns whatever it was configured to.
    a, b = socket.socketpair()
    try:

        class _Conn:
            sock = a

        assert _is_stale(_Conn()) is False  # type: ignore[arg-type]
    finally:
        a.close()
        b.close()


def test_is_stale_reports_a_peer_closed_socket_as_stale() -> None:
    a, b = socket.socketpair()
    try:
        b.close()  # the peer end closes — `a` now sees a clean EOF on any read

        class _Conn:
            sock = a

        assert _is_stale(_Conn()) is True  # type: ignore[arg-type]
    finally:
        a.close()


def test_raw_transport_applies_the_per_method_socket_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The single-attempt transport must bound each call with the timeout for that method's
    # idempotency class: reads tight, actuation writes longer. The connection itself is now kept
    # open and reused (BE-0407 Unit 11), so only the *first* call constructs one (with its own
    # timeout); a later call reusing it must reset the timeout via `sock.settimeout` instead. Faked
    # at the http.client boundary (allowed: it is a real network call) so the wiring is verified
    # without a Simulator.
    _not_stale(monkeypatch)
    constructed: list[float | None] = []

    class _FakeResponse:
        status = 200

        def read(self) -> bytes:
            return b'{"status":"ok"}'

        def getheader(self, name: str) -> str | None:
            return None

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            constructed.append(timeout)
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> _FakeResponse:
            return _FakeResponse()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)
    transport("GET", "/elements", None)
    transport("POST", "/gesture", {"kind": "pinch"})
    # One connection, built with the first call's timeout — the second's own timeout, applied to the
    # reused connection instead of a fresh construction, is pinned by the dedicated test below.
    assert constructed == [_SOCKET_TIMEOUT_SECONDS]


def test_raw_transport_resets_the_timeout_on_a_reused_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _not_stale(monkeypatch)
    sockets: list[_FakeSocket] = []

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()
            sockets.append(self.sock)

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            class _R:
                status = 200

                def read(self) -> bytes:
                    return b'{"status":"ok"}'

                def getheader(self, name: str) -> str | None:
                    return None

            return _R()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)
    transport("GET", "/elements", None)
    transport("POST", "/gesture", {"kind": "pinch"})
    assert len(sockets) == 1  # one connection, reused for the second call
    assert sockets[0].timeouts == [_ACTUATION_TIMEOUT_SECONDS]  # the reuse's own timeout, reset


def test_raw_transport_splits_delivery_on_connect_versus_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The `delivered` flag drives whether a failed write may be re-issued, so it must flip exactly at
    # the socket opening: a connect failure never reached the runner (re-issuable), but any failure
    # once the socket is open may have (a POST is then not re-issued — a double-actuation risk).
    class _Conn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            self.connected = False

        def connect(self) -> None:
            if fail_at == "connect":
                raise OSError("connection refused")
            self.connected = True

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            raise OSError("broken pipe mid-send")

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _Conn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)

    fail_at = "connect"
    with pytest.raises(_TransportFailure) as connect_exc:
        transport("POST", "/gesture", {"kind": "pinch"})
    assert connect_exc.value.delivered is False  # never reached the runner → safe to re-issue

    fail_at = "send"
    with pytest.raises(_TransportFailure) as send_exc:
        transport("POST", "/gesture", {"kind": "pinch"})
    assert (
        send_exc.value.delivered is True
    )  # bytes may have started reaching the runner → do not re-issue


def test_raw_transport_reuses_one_connection_across_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    # BE-0407 Unit 11: only the first call pays a TCP handshake; later calls reuse the same
    # connection object rather than opening a fresh one each time.
    _not_stale(monkeypatch)
    constructed = 0

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            nonlocal constructed
            constructed += 1
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            class _R:
                status = 200

                def read(self) -> bytes:
                    return b'{"status":"ok"}'

                def getheader(self, name: str) -> str | None:
                    return None

            return _R()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)
    for _ in range(3):
        transport("GET", "/elements", None)
    assert constructed == 1


def test_raw_transport_reconnects_when_the_reused_connection_is_already_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The runner's own idle timeout (HTTPServer.swift) can close a kept-alive connection between
    # calls. `_is_stale` must catch this *before* the next call ever tries to send anything, so the
    # reconnect is a clean, ordinary one rather than an ambiguous send/receive failure to sort out
    # after the fact (BE-0407 Unit 11).
    constructed = 0

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            nonlocal constructed
            constructed += 1
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            class _R:
                status = 200

                def read(self) -> bytes:
                    return b'{"status":"ok"}'

                def getheader(self, name: str) -> str | None:
                    return None

            return _R()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    # `_is_stale` itself is exercised directly in its own unit tests below; here it only needs to
    # report the reused connection dead, without simulating a real socket's `fileno()`. It is never
    # consulted on the very first call (there is nothing yet to reuse), so unconditionally `True` is
    # unambiguous: only the second call below can possibly see it.
    monkeypatch.setattr("bajutsu.common.drivers.xcuitest._functions._is_stale", lambda _conn: True)
    transport = _raw_http_transport("127.0.0.1", 1234)
    transport("GET", "/elements", None)
    transport("GET", "/elements", None)
    assert constructed == 2  # the second call found the first connection dead and reconnected


def test_raw_transport_forces_a_reconnect_after_a_long_idle_gap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The residual race `_is_stale`'s docstring names: a connection can look alive to the peek and
    # still be old enough that the runner's own 10s `SO_RCVTIMEO` could plausibly have fired since
    # the last call. `_raw_http_transport` must not lean on the peek alone once the gap has grown
    # past `_KEEPALIVE_IDLE_RECONNECT_SECONDS` — it reconnects on elapsed time, even though `_is_stale`
    # (patched here to always report "alive") would have said the old connection is still fine.
    monkeypatch.setattr("bajutsu.common.drivers.xcuitest._functions._is_stale", lambda _conn: False)
    constructed = 0
    clock = [1000.0]
    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.time.monotonic", lambda: clock[0]
    )

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            nonlocal constructed
            constructed += 1
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            class _R:
                status = 200

                def read(self) -> bytes:
                    return b'{"status":"ok"}'

                def getheader(self, name: str) -> str | None:
                    return None

            return _R()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)
    transport("GET", "/elements", None)
    assert constructed == 1
    # Idle gap past the threshold: forced to reconnect despite `_is_stale` saying "still alive".
    clock[0] += _KEEPALIVE_IDLE_RECONNECT_SECONDS + 0.1
    transport("GET", "/elements", None)
    assert constructed == 2


def test_raw_transport_reuses_a_connection_within_the_idle_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The other half of the same behavior: a call spaced well under the threshold must still reuse
    # the existing connection — the whole point of BE-0407 Unit 11 — rather than paying a fresh
    # handshake defensively on every call.
    _not_stale(monkeypatch)
    constructed = 0
    clock = [1000.0]
    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.time.monotonic", lambda: clock[0]
    )

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            nonlocal constructed
            constructed += 1
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            class _R:
                status = 200

                def read(self) -> bytes:
                    return b'{"status":"ok"}'

                def getheader(self, name: str) -> str | None:
                    return None

            return _R()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)
    transport("GET", "/elements", None)
    clock[0] += _KEEPALIVE_IDLE_RECONNECT_SECONDS - 0.1
    transport("GET", "/elements", None)
    assert constructed == 1  # still within the threshold — the same connection is reused


# `_KEEPALIVE_IDLE_RECONNECT_SECONDS`'s own comment derives it as half of `HTTPServer.swift`'s
# `defaultReceiveTimeout` — a relationship only prose enforces across the two languages. Reading the
# Swift source's literal here, the way `tests/test_touch_markers.py` reads `BajutsuTouch.swift`,
# catches a future edit to either side that quietly breaks the margin this whole mechanism depends
# on, in the fast Python gate rather than only on-device.
_HTTP_SERVER_SWIFT = (
    Path(__file__).resolve().parent.parent / "BajutsuKit/Sources/BajutsuRunner/HTTPServer.swift"
)


def test_keepalive_idle_reconnect_threshold_stays_a_safe_margin_below_the_servers_own_timeout() -> (
    None
):
    source = _HTTP_SERVER_SWIFT.read_text(encoding="utf-8")
    match = re.search(r"defaultReceiveTimeout:\s*TimeInterval\s*=\s*([\d.]+)", source)
    assert match, "HTTPServer.swift's defaultReceiveTimeout literal must still be findable"
    server_receive_timeout = float(match.group(1))
    assert server_receive_timeout >= _KEEPALIVE_IDLE_RECONNECT_SECONDS * 2, (
        "the driver must reconnect well before the runner's own idle timeout could fire, or the "
        "residual _is_stale race this constant closes reopens"
    )


def test_raw_transport_discards_a_connection_a_non_os_error_failure_touched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `_decode` raising on a malformed body is not an `OSError`, so it never reaches the
    # `except OSError` branch — but the connection it happened on must still never be reused
    # (BE-0407 Unit 11), or the next call inherits a connection already mid-desync.
    _not_stale(monkeypatch)
    constructed = 0

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            nonlocal constructed
            constructed += 1
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            class _R:
                status = 200

                def __init__(self, ok: bool) -> None:
                    self._ok = ok

                def read(self) -> bytes:
                    return b'{"status":"ok"}' if self._ok else b"not json"

                def getheader(self, name: str) -> str | None:
                    return None

            # Only the very first response is malformed — a fake that always failed could not tell
            # "discarded and reconnected" apart from "still failing regardless of the connection".
            return _R(constructed > 1)

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)
    with pytest.raises(XcuitestChannelError):
        transport("GET", "/elements", None)
    transport("GET", "/elements", None)
    assert constructed == 2  # the poisoned connection was discarded, not handed to the next call


def test_raw_transport_treats_a_reused_connections_timeout_as_delivered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A live-but-slow reused connection is a different failure from a dead one: `_is_stale` found it
    # alive, so the wait genuinely ran on an open connection — the same ambiguity a fresh
    # connection's post-connect timeout carries, never safe to re-issue a write over.
    _not_stale(monkeypatch)
    calls = {"n": 0}

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            calls["n"] += 1
            if calls["n"] == 2:
                raise TimeoutError("timed out")

            class _R:
                status = 200

                def read(self) -> bytes:
                    return b'{"status":"ok"}'

                def getheader(self, name: str) -> str | None:
                    return None

            return _R()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)
    transport("GET", "/elements", None)  # establishes the connection later calls reuse
    with pytest.raises(_TransportFailure) as exc:
        transport("POST", "/tap", {"handle": "h1"})
    assert exc.value.delivered is True  # not safe to re-issue: it may have reached the runner


# --- transient-transport retry policy (BE-0207) --- #
#
# The retry lives behind the `TransportFn` seam: `_with_retry` wraps a single-attempt transport and
# re-issues only *transport* failures (`_TransportFailure`), never a decoded outcome. It is exercised
# here with a fake inner transport (no Simulator), passing a no-op `sleep` so backoff adds no wall time.


def _counting(replies: list[_Reply | Exception]) -> tuple[TransportFn, list[int]]:
    """A fake inner transport that yields *replies* in order; each item is either a `_Reply` to return
    or an `Exception` (e.g. `_TransportFailure`, `XcuitestRunnerCrashError`) to raise. `calls[0]` counts
    how many times it was invoked."""
    calls = [0]

    def inner(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls[0] += 1
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return inner, calls


def test_is_retry_eligible_splits_on_delivery_and_idempotency() -> None:
    # Not delivered → the runner never acted, safe to re-issue any method.
    assert _is_retry_eligible("POST", delivered=False) is True
    assert _is_retry_eligible("GET", delivered=False) is True
    # Delivered → only idempotent reads may be re-issued; a write could double-apply.
    assert _is_retry_eligible("GET", delivered=True) is True
    assert _is_retry_eligible("POST", delivered=True) is False


def test_a_delivered_resolving_read_is_not_retry_eligible() -> None:
    # It may already have pressed an alert button; re-sending it could press a second one.
    path = "/elements?resolveAlerts=true&forceCheck=true"
    assert _is_retry_eligible("GET", delivered=True, path=path) is False
    assert _is_retry_eligible("GET", delivered=False, path=path) is True
    assert _is_retry_eligible("GET", delivered=True, path="/elements?resolveAlerts=false") is True


def test_a_resolving_read_that_times_out_after_delivery_is_not_re_sent() -> None:
    inner, calls = _counting([_TransportFailure("timed out", delivered=True), _Reply(status="ok")])
    with pytest.raises(XcuitestChannelError, match="GET /elements"):
        _with_retry(inner, sleep=lambda _s: None)("GET", "/elements?resolveAlerts=true", None)
    assert calls[0] == 1


def test_transient_read_failure_retries_then_succeeds() -> None:
    inner, calls = _counting([_TransportFailure("timed out", delivered=True), _Reply(status="ok")])
    reply = _with_retry(inner, sleep=lambda _s: None)("GET", "/elements", None)
    assert reply.status == "ok"
    assert calls[0] == 2  # first attempt failed, second succeeded


def test_write_that_times_out_after_delivery_is_not_re_sent() -> None:
    # A POST whose response timed out *after* the request was delivered must not be re-issued — that
    # could double-apply the gesture. It fails loudly on the first attempt instead.
    inner, calls = _counting([_TransportFailure("timed out", delivered=True), _Reply(status="ok")])
    with pytest.raises(XcuitestChannelError, match="POST /gesture"):
        _with_retry(inner, sleep=lambda _s: None)("POST", "/gesture", {"kind": "pinch"})
    assert calls[0] == 1  # no retry: the second (success) reply was never reached


def test_write_that_never_reached_the_runner_is_retried() -> None:
    # A connect/send failure means the runner never acted, so even a POST is safe to re-issue.
    inner, calls = _counting([_TransportFailure("refused", delivered=False), _Reply(status="ok")])
    reply = _with_retry(inner, sleep=lambda _s: None)("POST", "/gesture", {"kind": "pinch"})
    assert reply.status == "ok"
    assert calls[0] == 2


def test_persistent_failure_exhausts_attempts_and_fails_loudly() -> None:
    inner, calls = _counting([_TransportFailure("refused", delivered=False)] * (_MAX_ATTEMPTS + 2))
    with pytest.raises(XcuitestChannelError, match="GET /elements failed: refused"):
        _with_retry(inner, sleep=lambda _s: None)("GET", "/elements", None)
    assert calls[0] == _MAX_ATTEMPTS  # exactly the bounded number of attempts, no more


def test_a_decoded_outcome_reply_is_never_retried() -> None:
    # `stale` / `not-found` are decoded outcomes (a `_Reply`, not a `_TransportFailure`), so the
    # retry seam returns them untouched — retrying an outcome is exactly the absorption BE-0049 rejects.
    inner, calls = _counting([_Reply(status="not-found")])
    reply = _with_retry(inner, sleep=lambda _s: None)("POST", "/tap", {"handle": "h"})
    assert reply.status == "not-found"
    assert calls[0] == 1


def test_each_retry_emits_a_diagnostic(caplog: Any) -> None:
    inner, _calls = _counting([_TransportFailure("timed out", delivered=True), _Reply(status="ok")])
    with caplog.at_level("WARNING"):
        _with_retry(inner, sleep=lambda _s: None)("GET", "/elements", None)
    assert any("GET /elements" in r.message and "1/" in r.message for r in caplog.records)


def test_retry_knobs_are_bounded() -> None:
    # A small fixed attempt count, per BE-0207: enough to ride out a brief stall, not so many that a
    # wedged runner is retried for an unbounded stretch.
    assert 1 < _MAX_ATTEMPTS <= 5


# --- mid-run crash recovery (BE-0287) --- #
#
# A crash outlives the BE-0207 transient budget: `_with_retry` exhausts and raises
# `XcuitestRunnerCrashError`, and `_with_crash_recovery` decides — by the same `delivered` split — to
# wait out the crash and re-issue an idempotent call, or to fail loudly on a write it must not re-send.
# Health-polling is faked (`health=lambda _t: ...`) so no wall time is spent waiting for a recovery.


def _crash(method: str, *, delivered: bool) -> XcuitestRunnerCrashError:
    return XcuitestRunnerCrashError(
        f"runner channel {method} /x failed: refused", method=method, delivered=delivered
    )


def test_exhausted_transient_retries_raise_a_crash_error_carrying_delivery_info() -> None:
    # The BE-0207 seam now signals exhaustion with the crash error, tagged so the recovery layer can
    # tell a safe-to-re-issue read from a write that must not be re-applied.
    inner, _calls = _counting([_TransportFailure("refused", delivered=False)] * _MAX_ATTEMPTS)
    with pytest.raises(XcuitestRunnerCrashError) as exc:
        _with_retry(inner, sleep=lambda _s: None)("GET", "/elements", None)
    assert exc.value.method == "GET"
    assert exc.value.delivered is False
    # It is still an XcuitestChannelError, so callers that catch the broader type are unaffected.
    assert isinstance(exc.value, XcuitestChannelError)


def test_a_read_crash_waits_for_the_runner_then_re_issues() -> None:
    # A read is idempotent, so once the runner is back it is safe to re-issue and continue the run.
    inner, calls = _counting([_crash("GET", delivered=True), _Reply(status="ok")])
    reply = _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)(
        "GET", "/elements", None
    )
    assert reply.status == "ok"
    assert calls[0] == 2  # crashed, then re-issued after the runner recovered


def test_an_undelivered_write_crash_re_issues_after_recovery() -> None:
    # A write that never reached the runner never applied, so re-issuing it after recovery is safe.
    inner, calls = _counting([_crash("POST", delivered=False), _Reply(status="ok")])
    reply = _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)(
        "POST", "/gesture", {"kind": "pinch"}
    )
    assert reply.status == "ok"
    assert calls[0] == 2


def test_a_delivered_write_crash_is_never_re_issued_and_fails_distinctly() -> None:
    # A delivered write may already have applied; re-sending could double-actuate. Even with the runner
    # recovered (health True), it must fail with a distinct crash diagnostic rather than re-issue.
    inner, calls = _counting([_crash("POST", delivered=True), _Reply(status="ok")])
    with pytest.raises(XcuitestRunnerCrashError, match="POST /gesture"):
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)(
            "POST", "/gesture", {"kind": "pinch"}
        )
    assert calls[0] == 1  # never re-issued


def test_a_delivered_resolving_read_crash_is_never_re_issued() -> None:
    # BE-0287's re-issue rides the same predicate as the BE-0207 retry, so one rule covers both.
    inner, calls = _counting([_crash("GET", delivered=True), _Reply(status="ok")])
    with pytest.raises(XcuitestRunnerCrashError):
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)(
            "GET", "/elements?resolveAlerts=inTree", None
        )
    assert calls[0] == 1


def test_a_declared_crash_offers_the_diagnostics_hook_the_moment_it_happens() -> None:
    # BE-0361 unit 2: the capture fires on the crash *declaration*, before recovery decides anything,
    # because that is while the Simulator state explaining the crash still exists. Once per crash —
    # the per-run cap lives in the capture, not here.
    seen: list[bool] = []
    inner, _calls = _counting(
        [_crash("GET", delivered=True), _crash("GET", delivered=True), _Reply(status="ok")]
    )
    reply = _with_crash_recovery(
        inner, health=lambda _t: _HealthWait.READY, on_stall=lambda: seen.append(True)
    )("GET", "/elements", None)
    assert reply.status == "ok"
    # Once per crash, so a flapping runner's second and third stalls are offered too — the per-run cap
    # lives in the capture, not here.
    assert seen == [True, True]


def test_a_broken_diagnostics_hook_never_changes_the_crash_verdict() -> None:
    # The hook is an observer on a failure path. If it raises, the run must still fail with the crash
    # diagnostic the caller acts on — never with the diagnostics' own error standing in for it.
    def _explode() -> None:
        raise RuntimeError("the probe itself broke")

    inner, calls = _counting([_crash("GET", delivered=False)])
    with pytest.raises(XcuitestRunnerCrashError, match="did not recover"):
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.TIMED_OUT, on_stall=_explode)(
            "GET", "/elements", None
        )
    assert calls[0] == 1


def test_a_read_crash_that_never_recovers_fails_loudly() -> None:
    inner, calls = _counting([_crash("GET", delivered=False)])
    with pytest.raises(XcuitestRunnerCrashError, match="did not recover"):
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.TIMED_OUT)(
            "GET", "/elements", None
        )
    assert calls[0] == 1  # health never came back, so the read was not re-issued


def test_a_reissue_that_crashes_again_is_recovered_within_budget() -> None:
    # BE-0287: the observed flake crashes on back-to-back /screenshot calls — the runner comes back,
    # the re-issue crashes again, it comes back once more, then succeeds. The recovery must ride out
    # more than one consecutive crash (single-shot recovery would fail the run on the second crash).
    inner, calls = _counting(
        [_crash("GET", delivered=True), _crash("GET", delivered=True), _Reply(status="ok")]
    )
    reply = _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)(
        "GET", "/screenshot", None
    )
    assert reply.status == "ok"
    assert calls[0] == 3  # crashed, recovered+re-issued, crashed again, recovered, then succeeded


def test_a_runner_that_never_stabilizes_fails_past_the_recovery_budget() -> None:
    # A runner that crashes on every re-issue is not a single flake; after `max_recoveries` consecutive
    # crashes the run fails loudly (distinct from the health-never-came-back "did not recover" path),
    # rather than looping forever.
    inner, calls = _counting([_crash("GET", delivered=False)] * 3)
    with pytest.raises(XcuitestRunnerCrashError, match="past the 2-recovery budget"):
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY, max_recoveries=2)(
            "GET", "/elements", None
        )
    assert calls[0] == 3  # the initial call plus max_recoveries re-issues, all crashing


# A *wedged automation session* (BE-0354): the runner's HTTP server answers /health while the same
# read keeps reaching it and never being answered. No re-issue can clear that, so the channel raises
# at once and lets the pipeline's device-level retry take over. A connection-level crash — refused, or
# reset mid-response — is the genuinely crashing runner the loop above was built for and keeps riding.


def _hang(method: str) -> XcuitestRunnerCrashError:
    return XcuitestRunnerCrashError(
        f"runner channel {method} /x failed: timed out", method=method, delivered=True, hung=True
    )


def test_a_read_that_keeps_hanging_after_recovery_is_diagnosed_as_a_wedged_session() -> None:
    # The measured signature: /health answers every time, and the re-issued read times out again. The
    # third hang is where a single long-running operation holding the runner's lock is ruled out — its
    # own call would have failed its own retry ladder first — so the session is wedged.
    inner, calls = _counting([_hang("GET")] * 4)
    with pytest.raises(XcuitestRunnerCrashError, match="wedged automation session") as exc:
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)("GET", "/screenshot", None)
    assert calls[0] == 3  # the original call plus two re-issues, then the hand-over
    assert exc.value.hung is True


def test_a_hang_that_clears_on_re_issue_is_still_ridden_out() -> None:
    # One hang is not a wedge: the runner answered the very next call, which is exactly the transient
    # the recovery loop exists for.
    inner, calls = _counting([_hang("GET"), _Reply(status="ok")])
    reply = _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)(
        "GET", "/screenshot", None
    )
    assert reply.status == "ok"
    assert calls[0] == 2


def test_hangs_broken_by_a_connection_crash_never_accrue_to_a_wedge() -> None:
    # The count is over *consecutive* hangs: a runner that hangs, then goes away, then hangs again is
    # flapping, not wedged, so it keeps riding out recoveries to the ordinary budget.
    inner, calls = _counting(
        [_hang("GET"), _crash("GET", delivered=False), _hang("GET"), _Reply(status="ok")]
    )
    reply = _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)(
        "GET", "/screenshot", None
    )
    assert reply.status == "ok"
    assert calls[0] == 4


def test_a_connection_level_crash_never_reads_as_a_wedged_session() -> None:
    # `delivered` alone cannot select the wedge: BE-0207 tags a mid-response reset delivered too, and
    # only a call that hung says the runner accepted the work and never finished it.
    inner, _calls = _counting([_crash("GET", delivered=True)] * 4)
    with pytest.raises(XcuitestRunnerCrashError, match="past the 3-recovery budget"):
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)("GET", "/screenshot", None)


def test_the_retry_seam_tags_a_hung_call_apart_from_a_refused_one() -> None:
    # The tag has to survive the BE-0207 seam, since that is where a transport failure becomes the
    # crash error the recovery layer classifies.
    inner, _calls = _counting([_TransportFailure("timed out", delivered=True, hung=True)] * 3)
    with pytest.raises(XcuitestRunnerCrashError) as hung:
        _with_retry(inner, sleep=lambda _s: None)("GET", "/screenshot", None)
    assert hung.value.hung is True

    inner, _calls = _counting([_TransportFailure("refused", delivered=False)] * 3)
    with pytest.raises(XcuitestRunnerCrashError) as refused:
        _with_retry(inner, sleep=lambda _s: None)("GET", "/screenshot", None)
    assert refused.value.hung is False


def test_a_normal_reply_passes_through_without_probing_health() -> None:
    def _boom(_t: float) -> _HealthWait:  # health must not be consulted on the happy path
        raise AssertionError("health probed on a non-crash call")

    inner, calls = _counting([_Reply(status="ok")])
    reply = _with_crash_recovery(inner, health=_boom)("GET", "/elements", None)
    assert reply.status == "ok"
    assert calls[0] == 1


# Crash-recovery splits on the runner *process*. A process that has exited will never answer /health
# again on its port, so recovery fails fast rather than polling the dead port for the whole window; a
# process still alive stays BE-0287's recoverable case and waits out `health`.


def test_a_crash_with_a_dead_runner_process_fails_fast_without_polling_health() -> None:
    # The runner's `xcodebuild` process has exited (runner_alive False): nothing respawns it on this
    # port mid-recovery, so recovery must fail fast with a distinct diagnostic — never consulting
    # `health`, which would only wait out an inevitable failure (the readiness-time crash this fixes).
    def _health_must_not_run(_t: float) -> _HealthWait:
        raise AssertionError("health polled despite the runner process having exited")

    inner, calls = _counting([_crash("GET", delivered=False)])
    with pytest.raises(XcuitestRunnerCrashError, match="process exited"):
        _with_crash_recovery(inner, health=_health_must_not_run, runner_alive=lambda: False)(
            "GET", "/elements", None
        )
    assert calls[0] == 1  # crashed once, then failed fast — never re-issued


def test_a_crash_with_a_live_runner_process_still_waits_out_health() -> None:
    # The process is alive but momentarily unreachable (runner_alive True): this is BE-0287's
    # recoverable case, unchanged — recovery waits out `health` and re-issues the idempotent read.
    inner, calls = _counting([_crash("GET", delivered=True), _Reply(status="ok")])
    reply = _with_crash_recovery(
        inner, health=lambda _t: _HealthWait.READY, runner_alive=lambda: True
    )("GET", "/elements", None)
    assert reply.status == "ok"
    assert calls[0] == 2  # waited out health, then re-issued — the alive-process path is unchanged


def test_absent_runner_alive_keeps_the_be0287_recovery_unchanged() -> None:
    # With no liveness predicate (a test fake, or a caller that supplies none), the fast path is off:
    # a crash that never recovers waits out `health` and fails with the BE-0287 "did not recover"
    # diagnostic exactly as before — the default is byte-for-byte the prior behavior.
    inner, calls = _counting([_crash("GET", delivered=False)])
    with pytest.raises(XcuitestRunnerCrashError, match="did not recover"):
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.TIMED_OUT)(
            "GET", "/elements", None
        )
    assert calls[0] == 1


def test_a_recovery_logs_the_crash_as_visibly_as_a_retried_blip(caplog: Any) -> None:
    # BE-0287 Unit 4: a crashed-and-recovered run must never be indistinguishable from one that never
    # crashed — both the crash and the recovery are logged.
    inner, _calls = _counting([_crash("GET", delivered=True), _Reply(status="ok")])
    with caplog.at_level("WARNING"):
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.READY)("GET", "/elements", None)
    joined = " ".join(r.message for r in caplog.records).lower()
    assert "crash" in joined
    assert "recovered" in joined


def test_health_is_the_recovery_probe_so_it_never_recurses_into_recovery() -> None:
    # `/health` is how the layer detects recovery, so a crashed health probe must pass straight through
    # rather than trigger a nested recovery (which would block for the whole recovery timeout).
    def _boom(_t: float) -> _HealthWait:
        raise AssertionError("health probe triggered a nested recovery")

    inner, calls = _counting([_crash("GET", delivered=False)])
    with pytest.raises(XcuitestRunnerCrashError):
        _with_crash_recovery(inner, health=_boom)("GET", "/health", None)
    assert calls[0] == 1


def test_recovery_timeout_is_bounded() -> None:
    # Long enough to outlast the ~30s outage the flake showed, short enough to fail loudly rather than
    # wait forever on a runner that is truly gone.
    assert 30 <= _RECOVERY_TIMEOUT_SECONDS <= 300


def test_await_health_reports_ready_once_the_runner_is_ready() -> None:
    outcome = _await_health(
        lambda m, p, b: _Reply(status="ready", protocol=IOS_RUNNER_PROTOCOL),
        timeout=1.0,
        sleep=lambda _s: None,
    )
    assert outcome is _HealthWait.READY


def test_await_health_reports_timed_out_when_the_runner_never_becomes_ready() -> None:
    ticks = iter([0.0, 0.0, 0.5, 1.0, 1.0])  # deadline = 0.0 + 0.3; the third read is past it
    outcome = _await_health(
        lambda m, p, b: _Reply(status="starting"),
        timeout=0.3,
        poll=0.0,
        sleep=lambda _s: None,
        clock=lambda: next(ticks),
    )
    assert outcome is _HealthWait.TIMED_OUT


def test_await_health_treats_a_transport_failure_as_not_ready_then_recovers() -> None:
    inner, _calls = _counting(
        [
            _TransportFailure("refused", delivered=False),
            _Reply(status="ready", protocol=IOS_RUNNER_PROTOCOL),
        ]
    )
    assert _await_health(inner, timeout=1.0, poll=0.0, sleep=lambda _s: None) is _HealthWait.READY


# The wait re-asks the runner's liveness while it runs (BE-0360). A crashing runner's death becomes
# observable *during* the window — its `xcodebuild` exit and its suite's result line both follow the
# crash — so a verdict sampled only before the wait waits out the very failure the fast-fail exists
# for.


def test_await_health_ends_early_once_the_runner_is_found_gone_mid_wait() -> None:
    # The liveness verdict flips partway through the window: the wait must end there rather than at
    # the deadline, and say which end it reached so the caller can diagnose it as a dead runner.
    ticks = iter([0.0, 1.0, 2.0])  # deadline = 0.0 + 60.0; both reads are far short of it
    alive = iter([True, False])
    outcome = _await_health(
        lambda m, p, b: _Reply(status="starting"),
        timeout=60.0,
        poll=0.0,
        runner_alive=lambda: next(alive),
        liveness_poll=1.0,
        sleep=lambda _s: None,
        clock=lambda: next(ticks),
    )
    assert outcome is _HealthWait.GONE


def test_await_health_asks_the_liveness_verdict_once_a_second_not_once_a_poll() -> None:
    # The `/health` probe runs every 100ms while the liveness check reads the runner's capture from a
    # private offset, so asking it at the probe interval would cost hundreds of file reads per window
    # to learn of the death barely sooner. Ten polls across one second must ask it once.
    ticks = iter([n / 10 for n in range(12)])  # 0.0, 0.1, … — the poll grain, one read per pass
    asked = [0]

    def _alive() -> bool:
        asked[0] += 1
        return True

    outcome = _await_health(
        lambda m, p, b: _Reply(status="starting"),
        timeout=1.0,
        poll=0.0,
        runner_alive=_alive,
        liveness_poll=1.0,
        sleep=lambda _s: None,
        clock=lambda: next(ticks),
    )
    assert outcome is _HealthWait.TIMED_OUT
    assert asked[0] == 1


def test_await_health_prefers_a_ready_runner_over_a_negative_liveness_verdict() -> None:
    # The verdict is asked *after* the probe, so a runner that answers `ready` on the very poll where
    # its capture first shows the run-ended marker still counts as recovered: a runner that is serving
    # is serving, whatever its log says.
    def _alive() -> bool:
        raise AssertionError("liveness asked despite the runner answering ready")

    outcome = _await_health(
        lambda m, p, b: _Reply(status="ready", protocol=IOS_RUNNER_PROTOCOL),
        timeout=60.0,
        poll=0.0,
        runner_alive=_alive,
        liveness_poll=0.0,  # due on the first pass, so only the probe-first ordering keeps it unasked
        sleep=lambda _s: None,
    )
    assert outcome is _HealthWait.READY


def test_await_health_without_a_liveness_check_never_reports_gone() -> None:
    # The startup caller passes none — its spawn retry owns its own liveness check — so the wait is
    # exactly what it was: it ends on `ready` or on the deadline, and nothing else.
    ticks = iter([0.0, 0.0, 0.5, 1.0, 1.0])
    outcome = _await_health(
        lambda m, p, b: _Reply(status="starting"),
        timeout=0.3,
        poll=0.0,
        sleep=lambda _s: None,
        clock=lambda: next(ticks),
    )
    assert outcome is _HealthWait.TIMED_OUT


def test_a_runner_found_gone_during_the_wait_gets_the_gone_diagnostic() -> None:
    # Unit 3: the same fact observed a moment later than the pre-wait check reads it, so it earns the
    # same diagnosis — a runner that will not come back, not a window that was waited out. The
    # misdirection this replaces is the point: "did not recover within 60s" describes a runner that
    # was given a fair chance.
    inner, calls = _counting([_crash("GET", delivered=False)])
    with pytest.raises(XcuitestRunnerCrashError, match="is gone mid-run") as exc:
        _with_crash_recovery(inner, health=lambda _t: _HealthWait.GONE, runner_alive=lambda: True)(
            "GET", "/elements", None
        )
    assert "did not recover" not in str(exc.value)
    assert calls[0] == 1  # never re-issued: nothing will answer on this port again


def test_a_wait_that_reaches_its_deadline_keeps_the_did_not_recover_diagnostic() -> None:
    # The other end of the wait is unchanged: a runner still plausibly alive that never came back is
    # the case the 60-second window exists for, and its diagnosis stays BE-0287's.
    inner, _calls = _counting([_crash("GET", delivered=False)])
    with pytest.raises(XcuitestRunnerCrashError, match="did not recover") as exc:
        _with_crash_recovery(
            inner, health=lambda _t: _HealthWait.TIMED_OUT, runner_alive=lambda: True
        )("GET", "/elements", None)
    assert "is gone mid-run" not in str(exc.value)


# --- handle_system_alert (BE-0316) ---------------------------------------------------------------
# The SpringBoard permission-prompt tap. Resolution stays Python-side over the buttons the runner
# returns from `/systemAlert/query`, so the same zero / ambiguous / index discipline every selector
# follows decides which button is tapped — proven here against a fake transport, no Simulator.


def _alert_transport(
    *button_batches: list[dict[str, Any]],
) -> tuple[TransportFn, list[tuple[str, str, Mapping[str, Any] | None]]]:
    """A transport whose `/systemAlert/query` yields each batch in turn (last repeats), recording taps.

    Successive batches let a test model the prompt appearing only on a later poll; a single batch
    (the common case) just answers every query with it.
    """
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []
    batches = iter(button_batches)
    current = next(batches, [])

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        nonlocal current
        if path == "/systemAlert/query":
            batch = current
            current = next(batches, current)  # advance; the last batch repeats
            return _elements(*batch)
        sent.append((method, path, body))
        return _Reply(status="ok")

    return transport, sent


def test_handle_system_alert_resolves_the_labelled_button_and_taps_its_handle() -> None:
    transport, sent = _alert_transport(
        [
            _el_wire("h-allow", label="Allow", traits=["button"]),
            _el_wire("h-deny", label="Don't Allow", traits=["button"]),
        ]
    )
    _driver(transport).handle_system_alert({"label": "Allow"}, timeout=5.0)
    assert sent == [("POST", "/systemAlert/tap", {"handle": "h-allow"})]


def test_handle_system_alert_ambiguous_label_fails_without_index() -> None:
    # Distinct frames: two genuinely different buttons sharing a label, not a content-identical
    # duplicate registration — the latter no longer counts as ambiguous (resolve_unique collapses it).
    transport, sent = _alert_transport(
        [
            _el_wire("h-a", label="OK", traits=["button"], frame=(0.0, 0.0, 10.0, 10.0)),
            _el_wire("h-b", label="OK", traits=["button"], frame=(20.0, 0.0, 10.0, 10.0)),
        ]
    )
    with pytest.raises(base.AmbiguousSelector):
        _driver(transport).handle_system_alert({"label": "OK"}, timeout=5.0)
    assert sent == []  # no tap on an ambiguous match


def test_handle_system_alert_index_disambiguates_multiple_matches() -> None:
    transport, sent = _alert_transport(
        [
            _el_wire("h-a", label="OK", traits=["button"], frame=(0.0, 0.0, 10.0, 10.0)),
            _el_wire("h-b", label="OK", traits=["button"], frame=(20.0, 0.0, 10.0, 10.0)),
        ]
    )
    _driver(transport).handle_system_alert({"label": "OK", "index": 1}, timeout=5.0)
    assert sent == [("POST", "/systemAlert/tap", {"handle": "h-b"})]


def test_handle_system_alert_with_no_alert_showing_fails() -> None:
    transport, sent = _alert_transport([])  # nothing is up
    with pytest.raises(base.ElementNotFound, match="no system alert is showing"):
        _driver(transport).handle_system_alert({"label": "Allow"}, timeout=0.0)
    assert sent == []


def test_handle_system_alert_does_not_wait_for_a_prompt_that_appears_later() -> None:
    # Empty first, then the prompt. The driver stops at the first read and fails (BE-0406): waiting
    # the prompt in belongs to the orchestrator, where the reactive guard can act between reads.
    transport, sent = _alert_transport([], [_el_wire("h-allow", label="Allow", traits=["button"])])
    with pytest.raises(base.ElementNotFound, match="no system alert is showing"):
        _driver(transport).handle_system_alert({"label": "Allow"}, timeout=5.0)
    assert sent == []


def test_handle_system_alert_present_but_no_label_match_fails() -> None:
    transport, sent = _alert_transport([_el_wire("h-deny", label="Don't Allow", traits=["button"])])
    with pytest.raises(base.ElementNotFound):
        _driver(transport).handle_system_alert({"label": "Allow"}, timeout=0.0)
    assert sent == []


def test_handle_system_alert_reports_a_vanished_button_as_not_found() -> None:
    # The alert dismissed itself between query and tap: the tap reply is not "ok".
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/systemAlert/query":
            return _elements(_el_wire("h-allow", label="Allow", traits=["button"]))
        return _Reply(status="stale")

    with pytest.raises(base.ElementNotFound, match="vanished"):
        _driver(transport).handle_system_alert({"label": "Allow"}, timeout=5.0)


# --- system_alert_labels (BE-0315): the reactive guard's non-blocking presence read ----------------


def test_system_alert_labels_reads_button_labels_from_the_query() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        assert (method, path) == ("POST", "/systemAlert/query")
        return _elements(
            _el_wire("h-deny", label="Don't Allow", traits=["button"]),
            _el_wire("h-allow", label="Allow", traits=["button"]),
        )

    assert _driver(transport).system_alert_labels() == ["Don't Allow", "Allow"]


def test_system_alert_labels_returns_empty_when_no_alert_is_up() -> None:
    # An empty `/systemAlert/query` (no alert, or a caught proxy-in-flux query) reads as no labels,
    # which the reactive guard treats as "no alert this poll" and re-checks next interval (BE-0315).
    assert _driver(lambda m, p, b: _elements()).system_alert_labels() == []


def test_the_alert_title_is_kept_out_of_the_buttons_and_read_from_the_same_reply() -> None:
    # The runner adds one titled entry per alert; it must never count as a button (a position rule
    # counts buttons), and the title is served from that reply with no second query.
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        return _elements(
            _el_wire("h-deny", label="Don’t Allow", traits=["button"]),
            _el_wire("h-allow", label="Allow", traits=["button"]),
            _el_wire(
                "h-title",
                "bajutsu.systemAlert.title",
                label="Allow “Showcase” to find devices on local networks?",
            ),
        )

    driver = _driver(transport)
    assert driver.system_alert_labels() == ["Don’t Allow", "Allow"]
    assert driver.system_alert_titles() == ["Allow “Showcase” to find devices on local networks?"]
    assert calls == ["/systemAlert/query"]


# --- notification_banner_frame (BE-0416): the proactive guard's non-blocking presence read --------


def test_notification_banner_frame_reads_the_frame_from_its_own_query() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        assert (method, path) == ("POST", "/notificationBanner/query")
        return _elements(
            _el_wire(
                "h-banner",
                "NotificationShortLookView",
                label="Test message",
                frame=(8.0, 58.7, 386.0, 78.7),
            )
        )

    assert _driver(transport).notification_banner_frame() == (8.0, 58.7, 386.0, 78.7)


def test_notification_banner_frame_returns_none_when_no_banner_is_up() -> None:
    # A different route than `/systemAlert/query`, so an alert being up never reads as a banner.
    assert _driver(lambda m, p, b: _elements()).notification_banner_frame() is None


# --- the interruption policy: which button the runner presses on an interrupting alert -----------


def test_set_interruption_policy_sends_the_rules_and_governs() -> None:
    # The runner's monitor answers an alert that interrupts one of its own interactions. The labels
    # are resolved here, not there, so this is the whole of what the runner is told. A rule's
    # identifying labels go out sorted: the set is order-free, and a stable body keeps a replayed
    # request comparable. `governs` travels alongside the rules rather than being inferred from them,
    # since a real declaration can filter down to an empty rule list (BE-0406 Unit 2b).
    sent: list[tuple[str, str, Any]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((method, path, body))
        return _Reply(status="ok")

    _driver(transport).set_interruption_policy(
        [
            (frozenset({"Allow", "Don't Allow"}), "Don't Allow", frozenset()),
            (frozenset({"Allow", "Don't Allow"}), "Allow", frozenset({"title: B", "title: A"})),
        ],
        True,
    )
    assert sent == [
        (
            "POST",
            "/interruptionPolicy",
            {
                # An exclusion set travels sorted, and a rule without one carries no key at all, so
                # an older runner's body is unchanged for every rule that needs none.
                "rules": [
                    {
                        "identify": ["Allow", "Don't Allow"],
                        "tap": "Don't Allow",
                        "surface": "native",
                    },
                    {
                        "identify": ["Allow", "Don't Allow"],
                        "tap": "Allow",
                        "exclude": ["title: A", "title: B"],
                        "surface": "native",
                    },
                ],
                "governs": True,
            },
        )
    ]


def test_set_interruption_policy_appends_in_tree_rules_and_sends_pacing_and_the_start_mark() -> (
    None
):
    # The in-tree rules follow the native ones, each carrying its surface: the runner matches each
    # surface's rules in arrival order, so appending keeps both orders (BE-0461 Unit 2).
    sent: list[tuple[str, str, Any]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((method, path, body))
        return _Reply(status="ok")

    _driver(transport).set_interruption_policy(
        [(frozenset({"Allow", "Don't Allow"}), "Don't Allow", frozenset())],
        True,
        in_tree_rules=[(frozenset({"Save Password", "Not Now"}), "Not Now", frozenset({"Never"}))],
        pacing=base.AlertPacing(poll_interval=5.0, retap_delay=1.0, max_taps=3, give_up=10.0),
        scenario_start=True,
    )
    assert sent == [
        (
            "POST",
            "/interruptionPolicy",
            {
                "rules": [
                    {
                        "identify": ["Allow", "Don't Allow"],
                        "tap": "Don't Allow",
                        "surface": "native",
                    },
                    {
                        "identify": ["Not Now", "Save Password"],
                        "tap": "Not Now",
                        "exclude": ["Never"],
                        "surface": "inTree",
                    },
                ],
                "governs": True,
                "pollIntervalSeconds": 5.0,
                "retapDelaySeconds": 1.0,
                "maxTapsPerShowing": 3,
                "giveUpSeconds": 10.0,
                "scenarioStart": True,
            },
        )
    ]


def test_drain_interruptions_reads_surfaces_unidentified_and_given_up_records() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(
            status="ok",
            raw=json.dumps(
                {
                    "labels": ["Don’t Allow", "Not Now"],
                    "unmatched": [],
                    "tappedSurfaces": ["native", "inTree"],
                    "unidentified": [["Save", "Cancel"]],
                    "gaveUp": [
                        {"identify": ["Not Now", "Save"], "surface": "inTree", "tap": "Not Now"}
                    ],
                }
            ).encode(),
        )

    drained = _driver(transport).drain_interruptions()
    assert drained.tapped_surfaces == ["native", "inTree"]
    assert drained.unidentified == [["Save", "Cancel"]]
    assert drained.gave_up == [
        base.GaveUpAlert(identify=["Not Now", "Save"], surface="inTree", tap="Not Now")
    ]


def test_a_drain_from_a_runner_predating_surfaces_reads_every_tap_as_native() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", raw=json.dumps({"labels": ["Allow"], "unmatched": []}).encode())

    drained = _driver(transport).drain_interruptions()
    assert drained.surface_of(0) == "native"
    assert drained.unidentified == []
    assert drained.gave_up == []


def test_drain_interruptions_reads_the_labels_the_monitor_tapped_and_declined() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        assert (method, path) == ("POST", "/interruptionPolicy/drain")
        return _Reply(
            status="ok",
            raw=json.dumps(
                {"labels": ["Don't Allow"], "unmatched": [["Save", "Not Now"]]}
            ).encode(),
        )

    drained = _driver(transport).drain_interruptions()
    assert drained.tapped == ["Don't Allow"]
    assert drained.declined == [["Save", "Not Now"]]


def test_drain_interruptions_reads_the_banners_the_monitor_swiped_away() -> None:
    # A banner comes back in its own field, never folded into `tapped`: nothing was pressed, so the
    # text below is the notification's own rather than a button's (BE-0416).
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(
            status="ok",
            raw=json.dumps(
                {"labels": [], "unmatched": [], "banners": ["Ready for Apple Intelligence"]}
            ).encode(),
        )

    drained = _driver(transport).drain_interruptions()
    assert drained.banners == ["Ready for Apple Intelligence"]
    assert drained.tapped == []
    assert drained.declined == []


def test_drain_interruptions_reads_the_alert_each_tap_answered() -> None:
    # The label alone cannot say which prompt was answered; the matched alert travels beside it.
    alert = ["Don’t Allow", "Allow", "title: Allow “%@” to find devices on local networks?"]

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(
            status="ok",
            raw=json.dumps(
                {"labels": ["Allow", "Not Now"], "unmatched": [], "tappedAlerts": [alert]}
            ).encode(),
        )

    drained = _driver(transport).drain_interruptions()
    assert drained.tapped == ["Allow", "Not Now"]
    assert (drained.alert_of(0), drained.alert_of(1)) == (alert, [])  # short list: unknown


def test_merged_drains_keep_each_tap_with_its_own_alert() -> None:
    # A first drain from a runner that omitted the alerts must not shift the second's onto it.
    first = base.DrainedInterruptions(tapped=["Not Now"], declined=[], banners=[])
    later = base.DrainedInterruptions(
        tapped=["Allow"], declined=[], banners=[], tapped_alerts=[["Allow", "title: x"]]
    )
    merged = first.merged_with(later)
    assert (merged.alert_of(0), merged.alert_of(1)) == ([], ["Allow", "title: x"])


def test_a_resolving_reply_without_its_records_is_a_channel_error() -> None:
    # A runner predating BE-0461 ignores the parameter and returns a plain tree, having pressed
    # nothing; reading that as "no alert" would let the caller proceed as if one had been resolved.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", raw=json.dumps({"status": "ok", "elements": []}).encode())

    with pytest.raises(XcuitestChannelError, match="resolving request"):
        _driver(transport)._transport("GET", "/elements?resolveAlerts=true", None)


_RECORDS: dict[str, Any] = {
    "status": "ok",
    "elements": [],
    "labels": ["Not Now"],
    "unmatched": [],
    "banners": [],
    "tappedAlerts": [["Save Password", "Not Now"]],
    "tappedSurfaces": ["inTree"],
    "unidentified": [],
    "gaveUp": [],
}


@pytest.mark.parametrize(
    "broken",
    [
        {"tappedSurfaces": []},  # shorter than `labels`
        {"tappedSurfaces": ["intree"]},  # an unknown surface
        {"unidentified": None},
        {"gaveUp": [{"identify": ["Not Now"], "surface": "inTree"}]},  # no `tap`
        {"gaveUp": ["Not Now"]},  # not an object
        {"tappedAlerts": []},  # shorter than `labels`: the tap's alert would read as unknown
        {"banners": None},  # a swiped banner would be lost
        {"unmatched": [[1]]},  # not strings
        {"labels": ["Not Now", 2]},
    ],
)
def test_a_resolving_reply_with_malformed_records_is_a_channel_error(
    broken: dict[str, Any],
) -> None:
    # A runner that understood the parameter sends every record well formed; reading a broken one
    # leniently could attribute an in-tree press to SpringBoard or lose a give-up.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", raw=json.dumps(_RECORDS | broken).encode())

    with pytest.raises(XcuitestChannelError, match="malformed records"):
        _driver(transport)._transport("GET", "/elements?resolveAlerts=true", None)


def test_a_resolving_reply_that_fails_to_parse_leaves_the_carry_non_current() -> None:
    # A tap left the carry current; the broken resolving reply lost its records, so the next drain
    # must ask the wire instead of returning that stale carry.
    paths: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        paths.append(path)
        if path == "/tap":
            return _Reply(status="ok", raw=json.dumps({"labels": [], "unmatched": []}).encode())
        if path.startswith("/elements"):
            return _Reply(status="ok", raw=json.dumps({"status": "ok", "elements": []}).encode())
        return _Reply(status="ok", raw=json.dumps({"labels": [], "unmatched": []}).encode())

    driver = _driver(transport)
    driver._transport("POST", "/tap", {"handle": "h"})
    with pytest.raises(XcuitestChannelError):
        driver._transport("GET", "/elements?resolveAlerts=true", None)
    driver.drain_interruptions()
    assert paths[-1] == "/interruptionPolicy/drain"


def test_a_resolving_reply_that_is_not_json_is_a_channel_error() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", raw=b"<html>")

    with pytest.raises(XcuitestChannelError, match="no JSON"):
        _driver(transport)._transport("GET", "/elements?resolveAlerts=inTree", None)


def test_a_resolving_reply_s_records_make_the_carry_current() -> None:
    # It drained the runner's whole store, so the next drain needs no round trip of its own.
    sent: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append(path)
        return _Reply(
            status="ok",
            raw=json.dumps(
                {
                    "status": "ok",
                    "elements": [],
                    "labels": ["Not Now"],
                    "unmatched": [],
                    "banners": [],
                    "tappedAlerts": [["Save Password", "Not Now"]],
                    "tappedSurfaces": ["inTree"],
                    "unidentified": [],
                    "gaveUp": [],
                }
            ).encode(),
        )

    driver = _driver(transport)
    driver._transport("GET", "/elements?resolveAlerts=true", None)
    drained = driver.drain_interruptions()
    assert drained.tapped == ["Not Now"]
    assert drained.tapped_surfaces == ["inTree"]
    assert sent == ["/elements?resolveAlerts=true"]


def test_query_resolving_sends_the_mode_and_returns_the_reply_s_records_and_facts() -> None:
    sent: list[str] = []
    payload = _RECORDS | {"springboardChecked": True, "withheld": False}

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append(path)
        if path == "/interruptionPolicy/drain":
            return _Reply(status="ok", raw=json.dumps({"labels": [], "unmatched": []}).encode())
        return _Reply(status="ok", elements=[], raw=json.dumps(payload).encode())

    driver = _driver(transport)
    read = driver.query_resolving("true", force_check=True)
    assert read.drained.tapped == ["Not Now"]
    assert read.drained.tapped_surfaces == ["inTree"]
    assert (read.springboard_checked, read.withheld) == (True, False)
    # The same records also sit in the carry, so the drain that consumes them reports them once.
    assert driver.drain_interruptions().tapped == ["Not Now"]
    assert sent == ["/elements?resolveAlerts=true&forceCheck=true"]
    assert driver.drain_interruptions().tapped == []


def test_query_resolving_in_tree_omits_the_force_flag_and_reads_withheld() -> None:
    sent: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append(path)
        return _Reply(
            status="ok", elements=[], raw=json.dumps(_RECORDS | {"withheld": True}).encode()
        )

    read = _driver(transport).query_resolving("inTree")
    assert sent == ["/elements?resolveAlerts=inTree"]
    assert (read.springboard_checked, read.withheld) == (False, True)


def test_resolve_system_alert_posts_the_labels_and_folds_the_records_into_the_carry() -> None:
    sent: list[tuple[str, Any]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((path, body))
        records = _RECORDS | {
            "status": "answered",
            "labels": ["Allow"],
            "tappedSurfaces": ["native"],
        }
        return _Reply(status="answered", raw=json.dumps(records).encode())

    driver = _driver(transport)
    resolution = driver.resolve_system_alert(["Allow", "Don\u2019t Allow"])
    assert resolution.status == "answered"
    assert resolution.drained.tapped == ["Allow"]
    assert sent == [("/systemAlert/resolve", {"labels": ["Allow", "Don\u2019t Allow"]})]
    assert driver.drain_interruptions().tapped == ["Allow"]
    assert len(sent) == 1


@pytest.mark.parametrize("status", ["changed", "absent", "unidentified", "pending"])
def test_resolve_system_alert_reads_every_status_the_runner_answers(status: str) -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        records = _RECORDS | {
            "status": status,
            "labels": [],
            "tappedAlerts": [],
            "tappedSurfaces": [],
        }
        return _Reply(status=status, raw=json.dumps(records).encode())

    assert _driver(transport).resolve_system_alert(["Allow"]).status == status


def test_a_resolve_reply_without_its_records_is_a_channel_error() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="pending", raw=json.dumps({"status": "pending"}).encode())

    with pytest.raises(XcuitestChannelError, match="without its records"):
        _driver(transport).resolve_system_alert(["Allow"])


def test_resolve_system_alert_on_a_runner_without_the_route_is_a_channel_error() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="error", raw=json.dumps({"status": "error"}).encode())

    with pytest.raises(XcuitestChannelError, match="rebuild the runner"):
        _driver(transport).resolve_system_alert(["Allow"])


def test_the_xcuitest_driver_advertises_resolve_alerts() -> None:
    assert base.Capability.RESOLVE_ALERTS in XcuitestDriver.CAPABILITIES
    assert isinstance(_driver(lambda *_: _Reply(status="ok")), base.AlertResolvingTarget)


def test_merged_drains_keep_each_tap_with_its_own_surface_and_append_the_new_records() -> None:
    first = base.DrainedInterruptions(
        tapped=["Allow"], declined=[], banners=[], unidentified=[["Save", "Cancel"]]
    )
    later = base.DrainedInterruptions(
        tapped=["Not Now"],
        declined=[],
        banners=[],
        tapped_surfaces=["inTree"],
        gave_up=[base.GaveUpAlert(identify=["Not Now"], surface="inTree", tap="Not Now")],
    )
    merged = first.merged_with(later)
    assert merged.tapped_surfaces == ["native", "inTree"]
    assert merged.unidentified == [["Save", "Cancel"]]
    assert merged.gave_up == later.gave_up


def test_drain_interruptions_reads_no_banners_from_a_runner_that_predates_them() -> None:
    # A pinned older `testRunner` build omits `banners` entirely. It never swiped one away either,
    # so an absent field and an empty one are the same answer here — unlike the `/tap` fold, where
    # absence carries its own meaning.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(
            status="ok", raw=json.dumps({"labels": ["Not Now"], "unmatched": []}).encode()
        )

    drained = _driver(transport).drain_interruptions()
    assert drained.banners == []
    assert drained.tapped == ["Not Now"]


def test_a_tap_fold_without_banners_is_still_a_fold() -> None:
    # A runner between BE-0407 Unit 6 and BE-0416 folds `labels`/`unmatched` into every `/tap` but
    # carries no `banners`. Reading that as "no fold at all" would send the driver back to the wire
    # for a drain the tap reply already answered.
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        if path == "/tap":
            return _Reply(
                status="ok",
                raw=json.dumps({"status": "ok", "labels": [], "unmatched": []}).encode(),
            )
        return _Reply(status="ok", raw=json.dumps({"labels": [], "unmatched": []}).encode())

    driver = _driver(transport)
    driver.tap_point((10.0, 20.0))
    drained = driver.drain_interruptions()
    assert calls == ["/tap"], "the tap's own fold answered; the wire must not be asked again"
    assert drained.banners == []


def test_drain_interruptions_is_empty_when_the_runner_answered_nothing() -> None:
    # The common case by far — nothing interrupted this step — so it must cost the caller no special
    # handling and never fabricate an event.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", raw=json.dumps({"labels": [], "unmatched": []}).encode())

    drained = _driver(transport).drain_interruptions()
    assert drained.tapped == []
    assert drained.declined == []


def test_drain_interruptions_is_empty_when_the_reply_carried_no_body() -> None:
    # A body-less reply is what a caught proxy-in-flux request decodes to. Reporting nothing tapped
    # or declined is the safe reading: inventing one would put an `AlertEvent` or an
    # `UndeclaredInterruption` in the report for a prompt nobody answered, and the next drain picks
    # up anything that really happened.
    drained = _driver(lambda m, p, b: _Reply(status="ok")).drain_interruptions()
    assert drained.tapped == []
    assert drained.declined == []


def test_the_drain_fold_tracker_does_not_keep_the_driver_alive_via_a_reference_cycle() -> None:
    # BE-0407 Unit 6's tracking transport must capture `_drain_carry`, not `self` — closing over
    # `self` would make the driver keep a closure that in turn references the driver back, a cycle
    # only the cyclic collector breaks. That would defer a superseded driver's cleanup — and, with
    # Unit 11's kept-alive connection behind it, its open socket — to whenever that collector next
    # runs rather than to the moment its last reference drops. Plain reference counting collecting
    # the driver immediately, with no `gc.collect()` needed, is what proves there is no such cycle.
    driver = _driver(lambda m, p, b: _Reply(status="ok"))
    weak = weakref.ref(driver)
    del driver
    assert weak() is None


def test_drain_interruptions_uses_the_immediately_preceding_taps_own_fold_with_no_extra_call() -> (
    None
):
    # BE-0407 Unit 6: the runner already folded its drain into `/tap`'s own reply, so a drain right
    # after a tap must answer from that fold rather than costing a second round trip.
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        assert path == "/tap"
        return _Reply(
            status="ok", raw=json.dumps({"labels": ["Not Now"], "unmatched": []}).encode()
        )

    driver = _driver(transport)
    driver.tap({"id": "ok"})
    drained = driver.drain_interruptions()
    assert drained.tapped == ["Not Now"]
    assert "/interruptionPolicy/drain" not in calls  # answered from the tap's own fold


def test_drain_interruptions_merges_the_carried_fold_with_the_wire_after_something_else_happened() -> (
    None
):
    # A query in between (a wait's poll, an assertion) means the runner may have drained *again* by
    # the time this call is made, so the wire must still be asked — but what the earlier tap already
    # carried is real and must not be dropped for it: the two are merged (BE-0407 Unit 6).
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        if path == "/tap":
            return _Reply(
                status="ok", raw=json.dumps({"labels": ["Not Now"], "unmatched": []}).encode()
            )
        assert path == "/interruptionPolicy/drain"
        return _Reply(status="ok", raw=json.dumps({"labels": ["Allow"], "unmatched": []}).encode())

    driver = _driver(transport)
    driver.tap({"id": "ok"})
    driver.query()  # something else happened — the carry alone can no longer be trusted complete
    drained = driver.drain_interruptions()  # must hit the wire AND keep the earlier tap's carry
    assert drained.tapped == ["Not Now", "Allow"]


def test_drain_interruptions_merges_banners_across_the_same_two_sources() -> None:
    # The `tapped`/`declined` merge above has its own test; `banners` concatenates through the exact
    # same two call sites (the fold accumulator and the carry-plus-wire merge), so a typo that turned
    # either concatenation into an overwrite would silently drop a banner swiped during an earlier
    # tap the moment a query intervened before the next drain — and neither existing banner test
    # would catch it, since each seeds only one source at a time.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        if path == "/tap":
            return _Reply(
                status="ok",
                raw=json.dumps({"labels": [], "unmatched": [], "banners": ["first"]}).encode(),
            )
        assert path == "/interruptionPolicy/drain"
        return _Reply(
            status="ok",
            raw=json.dumps({"labels": [], "unmatched": [], "banners": ["second"]}).encode(),
        )

    driver = _driver(transport)
    driver.tap({"id": "ok"})
    driver.query()  # something else happened — the carry alone can no longer be trusted complete
    drained = driver.drain_interruptions()  # must hit the wire AND keep the earlier tap's carry
    assert drained.banners == ["first", "second"]


def test_two_taps_own_folds_accumulate_banners_before_any_drain() -> None:
    # `_tracking_transport` folds each `/tap` reply's own drain into the carry as it accumulates
    # (`carry.drained.banners + fold.banners`) — a second tap's banner must join the first's rather
    # than replace it, the same as `tapped`/`declined` already do.
    replies = iter(
        [
            json.dumps({"labels": [], "unmatched": [], "banners": ["first"]}).encode(),
            json.dumps({"labels": [], "unmatched": [], "banners": ["second"]}).encode(),
        ]
    )

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        assert path == "/tap"
        return _Reply(status="ok", raw=next(replies))

    driver = _driver(transport)
    driver.tap({"id": "ok"})
    driver.tap({"id": "ok"})  # no drain, no query in between — the carry alone must hold both
    assert driver.drain_interruptions().banners == ["first", "second"]


def test_drain_interruptions_keeps_the_carry_when_the_wire_drain_fails() -> None:
    # The carry must be cleared only after the wire call succeeds: a transient failure on the POST
    # must leave whatever an earlier tap's fold already carried recoverable, not silently dropped
    # (the docstring's own "never dropped, only ever reported and cleared here").
    fail_drain = True

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        if path == "/tap":
            return _Reply(
                status="ok", raw=json.dumps({"labels": ["Not Now"], "unmatched": []}).encode()
            )
        assert path == "/interruptionPolicy/drain"
        if fail_drain:
            raise XcuitestChannelError("transient runner blip")
        return _Reply(status="ok", raw=json.dumps({"labels": [], "unmatched": []}).encode())

    driver = _driver(transport)
    driver.tap({"id": "ok"})
    driver.query()  # marks the carry no-longer-current, so the next drain must hit the (failing) wire
    with pytest.raises(XcuitestChannelError):
        driver.drain_interruptions()
    # The failed call above must not have dropped "Not Now" from the carry: once the wire recovers,
    # a later drain still reports it.
    fail_drain = False
    assert driver.drain_interruptions().tapped == ["Not Now"]
    # And cleared it: a drain that forgot to would re-report "Not Now" forever.
    assert driver.drain_interruptions().tapped == []


def test_drain_interruptions_uses_an_uneventful_taps_present_but_empty_fold() -> None:
    # A tap the runner drained and found nothing for still carries `labels`/`unmatched` — present,
    # just empty (BE-0407 Unit 6) — which is what lets this be trusted as the complete, current
    # answer without asking the wire at all.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        assert path == "/tap"
        return _Reply(status="ok", raw=json.dumps({"labels": [], "unmatched": []}).encode())

    calls: list[str] = []

    def counting(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        return transport(method, path, body)

    driver = _driver(counting)
    driver.tap({"id": "ok"})
    drained = driver.drain_interruptions()
    assert (drained.tapped, drained.declined) == ([], [])
    assert "/interruptionPolicy/drain" not in calls


def test_drain_interruptions_falls_back_when_the_runner_predates_the_tap_fold() -> None:
    # BE-0407 Unit 6 is optional: a `/tap` reply carrying neither `labels` nor `unmatched` at all —
    # as a runner predating it always does (e.g. a pinned older `testRunner` build) — must not be
    # mistaken for "drained and found nothing"; that would silently lose whatever such a runner's
    # monitor actually tapped or declined, with nothing left to recover it from.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        if path == "/tap":
            return _Reply(status="ok")  # no labels/unmatched at all
        assert path == "/interruptionPolicy/drain"
        return _Reply(
            status="ok", raw=json.dumps({"labels": ["Not Now"], "unmatched": []}).encode()
        )

    driver = _driver(transport)
    driver.tap({"id": "ok"})
    drained = driver.drain_interruptions()  # must still ask the wire
    assert drained.tapped == ["Not Now"]


def test_drain_interruptions_falls_back_after_a_failed_tap_status_too() -> None:
    # `withDrain` folds the drain into every `/tap` status, not only `ok` — a stale or not-hittable
    # tap still ran it, since an interruption can land mid-actuation regardless of the outcome.
    # `long_press` raises straight out of `_actuate` on `not-hittable` with no further transport
    # call, unlike `tap`'s own not-hittable path (which re-queries for a reachable descendant) — the
    # clean case for pinning that even a failed `/tap` reply's fold is used.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-ok", "ok", "OK"))
        assert path == "/tap"
        return _Reply(
            status="not-hittable",
            raw=json.dumps({"labels": ["Not Now"], "unmatched": []}).encode(),
        )

    driver = _driver(transport)
    with pytest.raises(base.ElementNotTappable):
        driver.long_press({"id": "ok"}, 0.7)
    assert driver.drain_interruptions().tapped == ["Not Now"]


# --- dismiss_blocking_tip: the TipKit guard's driver half ---
# The TipKit-internal identifier lives only in this driver, so these tests are what pin it: the
# orchestrator's guards see a boolean and never name a node.


def _tip_wire(handle: str, identifier: str) -> dict[str, Any]:
    # The tip's dismiss scrim covers the whole screen, which is how it blocks the tap underneath.
    return _el_wire(handle, identifier, frame=(0.0, 0.0, 402.0, 874.0))


def _tip_container_wire(handle: str = "h-tipview") -> dict[str, Any]:
    # The tip's own container, anchored to its element rather than full-screen. The guard requires it
    # alongside the scrim, so every tree standing for a showing tip carries both — a scrim on its own
    # is what an app's `confirmationDialog` looks like, and must be left alone.
    return _el_wire(handle, "TipView", frame=(72.0, 101.0, 320.0, 95.0))


def _tip_element(identifier: str, frame: tuple[float, float, float, float]) -> base.Element:
    # A caller's-tree node: the mid-wait gate hands the guard a tree it already holds, so these
    # stand in for what a poll tick saw rather than for a wire reply.
    return base.Element(
        identifier=identifier,
        label=None,
        value=None,
        traits=["other"],
        frame=frame,
        nativeZ=None,
    )


def test_dismiss_blocking_tip_taps_the_dismiss_region_and_reports_it() -> None:
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                _tip_wire("h-scrim", "PopoverDismissRegion"),
                _tip_container_wire(),
                _el_wire("h-refresh", "stable.refresh", "Refresh", traits=["button"]),
            )
        sent.append((path, body))
        return _Reply(status="ok")

    assert _driver(transport).dismiss_blocking_tip() is True
    assert sent == [("/tap", {"handle": "h-scrim"})]


def test_dismiss_blocking_tip_reports_false_and_taps_nothing_when_no_tip_is_up() -> None:
    # The common case: both guards ask on every poll, so absence is a plain False, not an exception.
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-refresh", "stable.refresh", "Refresh", traits=["button"]))
        sent.append((path, body))
        return _Reply(status="ok")

    assert _driver(transport).dismiss_blocking_tip() is False
    assert sent == []


def test_dismiss_blocking_tip_reports_false_when_the_tip_closes_itself_mid_dismiss() -> None:
    # TipKit dismisses on its own rules, so the window between the snapshot that minted the handle and
    # the tap is a live race, not a defect. The runner answers `not-found` (or exhausts `stale`), which
    # `_actuate` raises as `ElementNotFound` — a `SelectorError`. Left to propagate it would surface
    # `PopoverDismissRegion`, an identifier no author wrote, as a wait's failure reason, and would
    # overwrite the real reason on the post-failure path. "The tip is gone" is what the caller asked
    # about, so it reads as no dismissal.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_tip_wire("h-scrim", "PopoverDismissRegion"), _tip_container_wire())
        return _Reply(status="not-found")  # the scrim went between the query and the tap

    assert _driver(transport).dismiss_blocking_tip() is False


def test_dismiss_blocking_tip_fails_loudly_on_two_dismiss_regions() -> None:
    # A shape TipKit should never produce. Distinct frames so `resolve_unique` cannot collapse them
    # as a content-identical duplicate: with a real choice to make, it must refuse to guess.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        assert path == "/elements", f"no actuation may be attempted, got {path}"
        return _elements(
            _el_wire("h-a", "PopoverDismissRegion", frame=(0.0, 0.0, 402.0, 874.0)),
            _el_wire("h-b", "PopoverDismissRegion", frame=(0.0, 0.0, 100.0, 100.0)),
            _tip_container_wire(),
        )

    with pytest.raises(base.AmbiguousSelector):
        _driver(transport).dismiss_blocking_tip()


def test_dismiss_blocking_tip_rules_a_tip_out_from_the_callers_tree_without_querying() -> None:
    # The mid-wait gate asks on every poll tick, so the common "no tip" answer must cost no query —
    # otherwise a guarded wait polls at half its usual rate and a tight timeout starts to flake.
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        return _elements()

    tree = [
        base.Element(
            identifier="stable.refresh",
            label="Refresh",
            value=None,
            traits=["button"],
            frame=(0.0, 0.0, 10.0, 10.0),
            nativeZ=None,
        )
    ]
    assert _driver(transport).dismiss_blocking_tip(tree) is False
    assert calls == []


def test_dismiss_blocking_tip_still_queries_when_the_hint_shows_a_tip() -> None:
    # A handle is only valid from the snapshot that minted it, so a tip seen in the caller's tree is
    # re-resolved against this driver's own fresh query before the tap.
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_tip_wire("h-scrim", "PopoverDismissRegion"), _tip_container_wire())
        sent.append((path, body))
        return _Reply(status="ok")

    hint = [
        _tip_element("PopoverDismissRegion", (0.0, 0.0, 402.0, 874.0)),
        _tip_element("TipView", (72.0, 101.0, 320.0, 95.0)),
    ]
    assert _driver(transport).dismiss_blocking_tip(hint) is True
    assert sent == [("/tap", {"handle": "h-scrim"})]


def test_dismiss_blocking_tip_leaves_an_app_popover_alone() -> None:
    # The scrim without the tip container is what a SwiftUI `confirmationDialog` looks like, measured
    # on-device: same identifier, same label, same full-screen frame. Tapping it would close the
    # app's own dialog, and the scenario would then fail on a missing button with no mention of the
    # guard, so the pair is what the guard requires before it acts.
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                _tip_wire("h-scrim", "PopoverDismissRegion"),
                _el_wire("h-delete", "log.dialog.delete", "Delete", traits=["button"]),
            )
        sent.append((path, body))
        return _Reply(status="ok")

    assert _driver(transport).dismiss_blocking_tip() is False
    assert sent == []


def test_dismiss_blocking_tip_rules_an_app_popover_out_from_the_callers_tree_without_querying() -> (
    None
):
    # The short-circuit applies the pair too, not only the scrim: a wait polling while the app's own
    # dialog is up must not pay a query per tick for a dismiss that will never fire.
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        return _elements()

    tree = [_tip_element("PopoverDismissRegion", (0.0, 0.0, 402.0, 874.0))]
    assert _driver(transport).dismiss_blocking_tip(tree) is False
    assert calls == []


def test_xcuitest_advertises_the_tipkit_capability() -> None:
    assert base.Capability.HANDLE_TIPKIT_TIP in XcuitestDriver.CAPABILITIES


# --- setPickerValue: the value-not-found status branch (BE-0356) ---


def test_set_picker_value_posts_the_handle_and_the_value() -> None:
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((path, body))
        if path == "/elements":
            return _elements(_el_wire("h-wheel", "form.school", None, "高校", ["pickerWheel"]))
        return _Reply(status="ok")

    _driver(transport).set_picker_value({"id": "form.school"}, "大学")
    assert ("/setPickerValue", {"handle": "h-wheel", "value": "大学"}) in sent


def test_set_picker_value_raises_element_not_found_naming_the_absent_value() -> None:
    # The runner resolved and adjusted a live wheel that never showed the value, so it answers with
    # its own status rather than `not-found` — whose "no actuatable element" message names the
    # selector and would misreport a perfectly resolved wheel. A SelectorError, so the run loop's
    # existing selector-failure handling covers it (the `select_option` precedent).
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-wheel", "form.school", None, "高校", ["pickerWheel"]))
        return _Reply(status="value-not-found")

    with pytest.raises(base.ElementNotFound, match="picker wheel has no value '大学院'"):
        _driver(transport).set_picker_value({"id": "form.school"}, "大学院")


def test_set_picker_value_reports_an_unknown_status_as_a_channel_error() -> None:
    # The catch-all still stands behind the new branch: an unrecognized status is a runner failure,
    # not a test outcome, so it must not be masked as a selector failure.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_el_wire("h-wheel", "form.school", None, "高校", ["pickerWheel"]))
        return _Reply(status="error")

    with pytest.raises(XcuitestChannelError):
        _driver(transport).set_picker_value({"id": "form.school"}, "大学")


def test_enter_app_posts_the_bundle_id() -> None:
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((path, body))
        return _Reply(status="ok")

    _driver(transport).enter_app("com.apple.mobilesafari")
    assert ("/app/enter", {"bundleId": "com.apple.mobilesafari"}) in sent


def test_enter_app_raises_element_not_found_when_never_foreground() -> None:
    # A `not-foreground` reply (a slow-to-launch installed app, most often) is a scenario mistake,
    # not a channel failure — the same reading `set_picker_value`'s value-not-found reply gets. A
    # bundle id that is not installed at all is not guaranteed to reach this reply rather than
    # leaving the runner unresponsive (a real backend limitation, not modeled by this fake).
    with pytest.raises(base.ElementNotFound, match=r"com\.example\.missing"):
        _driver(lambda m, p, b: _Reply(status="not-foreground")).enter_app("com.example.missing")


def test_enter_app_reports_an_unknown_status_as_a_channel_error() -> None:
    with pytest.raises(XcuitestChannelError):
        _driver(lambda m, p, b: _Reply(status="error")).enter_app("com.example")


def test_leave_app_posts_an_empty_body() -> None:
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        sent.append((path, body))
        return _Reply(status="ok")

    _driver(transport).leave_app()
    assert ("/app/leave", {}) in sent


def test_leave_app_raises_element_not_found_when_never_foreground() -> None:
    with pytest.raises(base.ElementNotFound):
        _driver(lambda m, p, b: _Reply(status="not-foreground")).leave_app()


def test_leave_app_reports_an_unknown_status_as_a_channel_error() -> None:
    with pytest.raises(XcuitestChannelError):
        _driver(lambda m, p, b: _Reply(status="error")).leave_app()


# --- selectPhotos: pick grid cells, then confirm by elimination (roadmap item) ---


def _grid_cell(handle: str, index: int) -> dict[str, Any]:
    # Every cell shares one identifier; only `index` disambiguates them (BE-0356's `resolve_unique`
    # precedent, reused rather than extended).
    return _el_wire(
        handle, "PXGGridLayout-Info", f"Photo {index}", None, ["image"],
        frame=(0.0, 200.0 + index * 100.0, 100.0, 100.0),
    )  # fmt: skip


def _nav_bar(handle: str = "h-bar") -> dict[str, Any]:
    return _el_wire(handle, None, None, None, ["navigationBar"], frame=(0.0, 0.0, 400.0, 100.0))


def _cancel(handle: str = "h-cancel") -> dict[str, Any]:
    return _el_wire(handle, "Cancel", "Cancel", None, ["button"], frame=(0.0, 0.0, 50.0, 44.0))


def _done(handle: str = "h-done") -> dict[str, Any]:
    # The confirm control carries no identifier — only a label, which changes with locale/iOS
    # version — so it is never named directly, only found by elimination.
    return _el_wire(handle, None, "Done", None, ["button"], frame=(350.0, 0.0, 50.0, 44.0))


def test_select_photos_taps_each_cell_then_the_confirm_control() -> None:
    # Each cell is tapped by coordinate at its resolved frame center, not by handle — measured
    # (roadmap item) to be the one path that actually registers a selection against this picker's
    # grid. The confirm control, static chrome rather than a recycled cell, is still tapped by
    # handle (`_confirm_photo_selection`, unchanged).
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(
                _grid_cell("h-0", 0), _grid_cell("h-1", 1), _nav_bar(), _cancel(), _done()
            )
        sent.append((path, body))
        return _Reply(status="ok")

    _driver(transport).select_photos([0, 1], timeout=10)
    assert sent == [
        ("/tap", {"point": [50.0, 250.0]}),
        ("/tap", {"point": [50.0, 350.0]}),
        ("/tap", {"handle": "h-done"}),
    ]


def test_select_photos_resolves_cells_by_ordinal_index() -> None:
    # `indices` picks by position among the identical-id candidates, in the order they were found —
    # not by any value on the cell itself.
    sent: list[list[float]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_grid_cell("h-0", 0), _grid_cell("h-1", 1), _grid_cell("h-2", 2))
        assert isinstance(body, dict)
        sent.append(list(body["point"]))
        return _Reply(status="ok")

    _driver(transport).select_photos([2, 0], timeout=10)
    assert sent == [
        [50.0, 450.0],
        [50.0, 250.0],
    ]  # no confirm control present -> no-op, not an error


def test_select_photos_raises_when_the_coordinate_tap_is_refused() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_grid_cell("h-0", 0))
        return _Reply(status="error")

    with pytest.raises(base.ElementNotFound, match="coordinate tap failed"):
        _driver(transport).select_photos([0], timeout=10)


def _other_el(handle: str) -> dict[str, Any]:
    # A collection-view cell that has not synced its identifier into the tree yet: untyped, no id.
    return _el_wire(handle, None, None, None, ["other"], frame=(0.0, 200.0, 100.0, 100.0))


def test_resolve_grid_cell_retries_past_a_transient_empty_snapshot() -> None:
    # Measured on-device: right after the picker presents, a `PXGGridLayout-Info` query can find
    # zero matches — every cell still reports as untyped `other` — even though the grid is already
    # visible. The next query catches up.
    query_count = 0

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        nonlocal query_count
        if path == "/elements":
            query_count += 1
            if query_count == 1:
                return _elements(_other_el("h-other"))
            return _elements(_grid_cell("h-0", 0))
        return _Reply(status="ok")

    el = _driver(transport)._resolve_grid_cell({"id": "PXGGridLayout-Info", "index": 0}, timeout=10)
    assert el["identifier"] == "PXGGridLayout-Info"
    assert query_count == 2


def test_resolve_grid_cell_raises_once_timeout_elapses() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_other_el("h-other"))
        return _Reply(status="ok")

    with pytest.raises(base.ElementNotFound):
        _driver(transport)._resolve_grid_cell(
            {"id": "PXGGridLayout-Info", "index": 0}, timeout=0.05
        )


def test_resolve_grid_cell_does_not_retry_an_ambiguous_match() -> None:
    # Two content-distinct candidates is a real, non-transient failure (prime directive 2) — must
    # not be treated the same as the zero-match transient case above.
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        if path == "/elements":
            return _elements(_grid_cell("h-0", 0), _grid_cell("h-1", 1))
        return _Reply(status="ok")

    with pytest.raises(base.AmbiguousSelector):
        _driver(transport)._resolve_grid_cell({"id": "PXGGridLayout-Info"}, timeout=10)
    assert calls == ["/elements"]  # one query only, no retry


def test_confirm_photo_selection_is_a_noop_when_the_picker_already_dismissed_itself() -> None:
    # A single-selection grid can auto-confirm on the one tap above; a navigation bar with no
    # non-Cancel control (here: none at all) means there is nothing left to tap.
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        if path == "/elements":
            return _elements()
        return _Reply(status="ok")

    _driver(transport)._confirm_photo_selection()
    assert calls == ["/elements"]  # queried once, tapped nothing


def test_confirm_photo_selection_is_a_noop_when_only_the_apps_own_bar_remains() -> None:
    # Found on-device (not by the mocked case above): a single-selection grid's auto-dismiss
    # leaves the picker's own Cancel-bearing bar gone, but the app's underlying screen can still
    # have its own `navigationBar`-trait element with its own non-Cancel content (a title). That
    # bar must not be mistaken for the picker's — elimination requires a Cancel control in the bar
    # first, so this stays a no-op instead of tapping the app's own UI.
    calls: list[str] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        calls.append(path)
        if path == "/elements":
            return _elements(_nav_bar(), _done())  # non-Cancel content, but no Cancel control
        return _Reply(status="ok")

    _driver(transport)._confirm_photo_selection()
    assert calls == ["/elements"]  # queried once, tapped nothing


def test_confirm_photo_selection_ignores_the_apps_own_bar_when_the_picker_bar_is_still_present() -> (
    None
):
    # `/elements` is one unsynchronized snapshot with no settle wait (BE-0087's settle is
    # idb-only), so a query fired right after a selectionLimit=1 auto-confirm's *animated* dismiss
    # can land mid-transition: the picker's own Cancel-bearing bar still in the tree alongside the
    # app's own bar underneath. Candidates must come only from the bar(s) that themselves hold
    # Cancel, so the app's own bar's content is never counted even while both are present at once.
    app_bar = _el_wire(
        "h-app-bar", None, None, None, ["navigationBar"], frame=(0.0, 200.0, 400.0, 100.0)
    )
    app_title = _el_wire(
        "h-app-title", None, "Permissions", None, [], frame=(150.0, 220.0, 100.0, 20.0)
    )
    sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_nav_bar(), _cancel(), _done(), app_bar, app_title)
        sent.append((path, body))
        return _Reply(status="ok")

    _driver(transport)._confirm_photo_selection()
    assert sent == [("/tap", {"handle": "h-done"})]  # the picker's Done, not the app's own title


def test_confirm_photo_selection_raises_on_an_ambiguous_bar() -> None:
    # Two non-Cancel candidates in the navigation bar: elimination cannot pick one, so this must
    # fail loudly rather than guess (prime directive 2).
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_nav_bar(), _cancel(), _done("h-done-1"), _done("h-done-2"))
        return _Reply(status="ok")

    with pytest.raises(base.ElementNotFound, match="2 non-Cancel candidate"):
        _driver(transport)._confirm_photo_selection()


def test_confirm_photo_selection_raises_when_the_control_vanishes_before_tap() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            return _elements(_nav_bar(), _cancel(), _done())
        return _Reply(status="stale")

    with pytest.raises(base.ElementNotFound, match="vanished before tap"):
        _driver(transport)._confirm_photo_selection()


def test_xcuitest_advertises_the_select_photos_capability() -> None:
    assert base.Capability.SELECT_PHOTOS in XcuitestDriver.CAPABILITIES


def test_set_interruption_policy_raises_when_the_runner_did_not_store_it() -> None:
    # `_decode` turns a non-200 into a `status="error"` reply rather than raising, so a runner build
    # without this route — a stale `runner-build`, a mixed-version device — would otherwise return
    # cleanly and leave the store empty. The monitor then declines, XCUITest's default handler taps
    # the alert's default button, and the permission is granted with no step failure and no
    # `AlertEvent`: the silent grant this whole mechanism exists to end, reintroduced with no signal.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="error")

    with pytest.raises(XcuitestChannelError, match="interruption policy"):
        _driver(transport).set_interruption_policy([], True)


_PASTE_ITEM = _el_wire("h-paste", None, "Paste", traits=["staticText"])
_FIELD_TAP = ("POST", "/tap", {"handle": "h-field"})
_FIELD_PRESS = ("POST", "/tap", {"handle": "h-field", "duration": 0.6})
# The driver waits for a menu item it raised to become hittable before tapping it (issue #2521), so
# every such tap is preceded by this probe.
_PASTE_PROBE = ("POST", "/isHittable", {"handle": "h-paste"})


def _paste_transport(
    menu: list[dict[str, Any]],
    *,
    raised_by: str = "press",
    app: list[dict[str, Any]] | None = None,
) -> tuple[TransportFn, list[tuple[str, str, Mapping[str, Any] | None]]]:
    """A runner whose screen gains `menu` once the coupon field is long-pressed (or tapped).

    `app` is content the screen shows throughout; `raised_by="tap"` models a field that already had
    focus, where the plain focusing tap raises the edit menu.
    """
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []
    state = {"menu": False}

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            field = _el_wire("h-field", "form.coupon", None, traits=["textField"])
            return _elements(field, *(app or []), *(menu if state["menu"] else []))
        sent.append((method, path, body))
        if path == "/tap" and body is not None and body.get("handle") == "h-field":
            pressed = "duration" in body
            state["menu"] = state["menu"] or pressed or raised_by == "tap"
        return _Reply(status="ok")

    return transport, sent


def _fast_paste(monkeypatch: pytest.MonkeyPatch) -> None:
    # One read per wait, so a menu that never comes costs no wall time on the gate.
    monkeypatch.setattr(xcuitest_driver_module, "_EDIT_MENU_AFTER_TAP", 0.0)
    monkeypatch.setattr(xcuitest_driver_module, "_EDIT_MENU_TIMEOUT", 0.0)


def test_paste_focuses_then_long_presses_to_raise_the_menu_then_taps_paste(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Cmd+V pastes nothing from another process's clipboard, so iOS pastes through the edit menu.
    _fast_paste(monkeypatch)
    transport, sent = _paste_transport([_PASTE_ITEM])
    _driver(transport).paste({"id": "form.coupon"})
    assert sent == [_FIELD_TAP, _FIELD_PRESS, _PASTE_PROBE, ("POST", "/tap", {"handle": "h-paste"})]


def test_paste_uses_the_menu_its_focusing_tap_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    # On a field that already had focus the tap raises the menu, and a long press would dismiss it.
    _fast_paste(monkeypatch)
    transport, sent = _paste_transport([_PASTE_ITEM], raised_by="tap")
    _driver(transport).paste({"id": "form.coupon"})
    assert sent == [_FIELD_TAP, _PASTE_PROBE, ("POST", "/tap", {"handle": "h-paste"})]


def test_paste_accepts_the_label_in_the_apps_own_localization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # UIKit renders the menu in the app's localization, so any language's label is accepted.
    _fast_paste(monkeypatch)
    transport, sent = _paste_transport(
        [_el_wire("h-paste", None, "ペースト", traits=["staticText"])]
    )
    _driver(transport).paste({"id": "form.coupon"})
    assert sent[-1] == ("POST", "/tap", {"handle": "h-paste"})


def test_paste_never_takes_app_content_for_the_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    # The app's own "Paste" text was on screen before any touch, so it is not the menu's item:
    # the driver still raises the menu rather than tapping the text and reporting success.
    _fast_paste(monkeypatch)
    app = [_el_wire("h-app", "app.paste", "Paste", traits=["staticText"], frame=(0, 500, 10, 10))]
    transport, sent = _paste_transport([], app=app)
    with pytest.raises(base.ElementNotFound):
        _driver(transport).paste({"id": "form.coupon"})
    assert ("POST", "/tap", {"handle": "h-app"}) not in sent


def test_paste_refuses_a_menu_item_that_shares_app_contents_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The menu added a "Paste" item, but the app also shows one: no single element to tap.
    _fast_paste(monkeypatch)
    app = [_el_wire("h-app", "app.paste", "Paste", traits=["staticText"], frame=(0, 500, 10, 10))]
    transport, sent = _paste_transport([_PASTE_ITEM], app=app)
    with pytest.raises(base.AmbiguousSelector):
        _driver(transport).paste({"id": "form.coupon"})
    assert ("POST", "/tap", {"handle": "h-app"}) not in sent


def test_paste_refuses_two_languages_paste_labels_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _fast_paste(monkeypatch)
    menu = [_PASTE_ITEM, _el_wire("h-colar", None, "Colar", traits=["staticText"])]
    transport, sent = _paste_transport(menu)
    with pytest.raises(base.AmbiguousSelector):
        _driver(transport).paste({"id": "form.coupon"})
    assert ("POST", "/tap", {"handle": "h-paste"}) not in sent


def test_paste_fails_loudly_when_the_menu_offers_no_paste(monkeypatch: pytest.MonkeyPatch) -> None:
    # An empty clipboard leaves Paste out of the menu; the step must fail, not pass having done nothing.
    _fast_paste(monkeypatch)
    transport, sent = _paste_transport([])
    with pytest.raises(base.ElementNotFound):
        _driver(transport).paste({"id": "form.coupon"})
    assert sent == [_FIELD_TAP, _FIELD_PRESS]


def test_paste_names_a_menu_already_up_before_the_step(monkeypatch: pytest.MonkeyPatch) -> None:
    # A menu an earlier step left up is counted before the gesture, so the one this raises adds
    # nothing: the failure must say so, not blame an empty clipboard.
    _fast_paste(monkeypatch)
    transport, _sent = _paste_transport([], app=[_PASTE_ITEM])
    with pytest.raises(base.ElementNotFound, match="already on screen"):
        _driver(transport).paste({"id": "form.coupon"})


def _menu_item(handle: str, label: str) -> dict[str, Any]:
    return _el_wire(handle, None, label, traits=["staticText"])


_SELECT_ALL_ITEM = _menu_item("h-select-all", "Select All")
_COPY_ITEM = _menu_item("h-copy", "Copy")
_SELECT_ALL_TAP = ("POST", "/tap", {"handle": "h-select-all"})
_COPY_TAP = ("POST", "/tap", {"handle": "h-copy"})
_SELECT_ALL_PROBE = ("POST", "/isHittable", {"handle": "h-select-all"})
_COPY_PROBE = ("POST", "/isHittable", {"handle": "h-copy"})


def _hittable_refusal(
    refuse_hittable: tuple[str, int] | None,
    refuse_tap: tuple[str, int] | None,
    refused: dict[str, int],
    path: str,
    handle: object,
) -> _Reply | None:
    """The runner's answer while an edit-menu item is still animating in; None once it has landed.

    Each hittability probe `refuse_hittable` counts advances the animation a frame. Until it lands
    the item is refused as a tap as well, which is what issue #2521 is: a driver that tapped on
    existence alone then fails the way the issue reports rather than on a mismatched call sequence.

    `refuse_tap` instead refuses only the tap, with probes answering `ok` throughout: the narrower
    window between a probe and the tap that follows it, which spans a whole `/elements` dump.
    """
    if (
        refuse_tap is not None
        and path == "/tap"
        and handle == refuse_tap[0]
        and refused["taps"] < refuse_tap[1]
    ):
        refused["taps"] += 1
        return _Reply(status="not-hittable")
    if refuse_hittable is None or handle != refuse_hittable[0]:
        return None
    if refused["n"] >= refuse_hittable[1]:
        return None
    if path == "/isHittable":
        refused["n"] += 1
    elif path != "/tap":
        return None
    return _Reply(status="not-hittable")


def _edit_menu_transport(
    *,
    raised_by: str = "press",
    menu: str | None = None,
    app: list[dict[str, Any]] | None = None,
    refuse_hittable: tuple[str, int] | None = None,
    refuse_tap: tuple[str, int] | None = None,
) -> tuple[TransportFn, list[tuple[str, str, Mapping[str, Any] | None]]]:
    """A runner that models the iOS 26.5 edit menu on the coupon field (BE-0493).

    With no selection the menu offers Select All and Paste; after Select All it offers Cut, Copy,
    and Paste. A tap on the field while a menu is up closes it and ends the selection; otherwise
    the menu rises on a long press, or on the tap itself when `raised_by="tap"`. Tapping a menu item
    closes the menu. `menu="selection"` starts with the menu a `select` step leaves up.

    `refuse_hittable=(handle, times)` models the menu still animating in: the item is in the tree,
    but XCTest refuses it — both a hittability probe and a tap — until that many probes have gone
    by. `refuse_tap=(handle, times)` refuses that many taps alone, the probe answering `ok`
    throughout (issue #2521). A refused call leaves the menu as it was, having not happened.
    """
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []
    state: dict[str, str | None] = {"menu": menu}
    refused = {"n": 0, "taps": 0}
    items = {
        "caret": [_SELECT_ALL_ITEM, _PASTE_ITEM],
        "selection": [_menu_item("h-cut", "Cut"), _COPY_ITEM, _PASTE_ITEM],
    }

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            field = _el_wire("h-field", "form.coupon", None, traits=["textField"])
            shown = items[state["menu"]] if state["menu"] else []
            return _elements(field, *(app or []), *shown)
        sent.append((method, path, body))
        fields = body or {}
        handle = fields.get("handle")
        refusal = _hittable_refusal(refuse_hittable, refuse_tap, refused, path, handle)
        if refusal is not None:
            return refusal
        if path == "/tap" and handle == "h-field":
            if "duration" in fields:
                state["menu"] = "caret"
            elif state["menu"]:
                state["menu"] = None
            elif raised_by == "tap":
                state["menu"] = "caret"
        elif path == "/tap" and handle == "h-select-all":
            state["menu"] = "selection"
        elif path == "/tap":
            state["menu"] = None
        return _Reply(status="ok")

    return transport, sent


def test_select_all_long_presses_for_the_menu_then_taps_select_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Cmd+A stops working once another process writes the pasteboard, so iOS selects through the
    # edit menu (BE-0493).
    _fast_paste(monkeypatch)
    transport, sent = _edit_menu_transport()
    _driver(transport).select_all({"id": "form.coupon"})
    assert sent == [_FIELD_TAP, _FIELD_PRESS, _SELECT_ALL_PROBE, _SELECT_ALL_TAP]


def test_select_all_uses_the_menu_its_focusing_tap_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    _fast_paste(monkeypatch)
    transport, sent = _edit_menu_transport(raised_by="tap")
    _driver(transport).select_all({"id": "form.coupon"})
    assert sent == [_FIELD_TAP, _SELECT_ALL_PROBE, _SELECT_ALL_TAP]


def test_select_all_accepts_the_label_in_the_apps_own_localization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fast_paste(monkeypatch)
    transport, sent = _paste_transport([_menu_item("h-sa", "すべてを選択")])
    _driver(transport).select_all({"id": "form.coupon"})
    assert sent[-1] == ("POST", "/tap", {"handle": "h-sa"})


def test_select_all_fails_loudly_when_the_menu_offers_no_select_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fast_paste(monkeypatch)
    transport, sent = _paste_transport([_PASTE_ITEM])
    with pytest.raises(base.ElementNotFound, match=r"^select: .*Select All"):
        _driver(transport).select_all({"id": "form.coupon"})
    assert sent == [_FIELD_TAP, _FIELD_PRESS]


def test_copy_names_its_own_step_when_the_reselection_finds_no_select_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `copy` re-selects through the shared Select All gesture; its failure must name `copy`, the step
    # the scenario wrote, not a `select` that already succeeded.
    _fast_paste(monkeypatch)
    transport, _sent = _paste_transport([_PASTE_ITEM])
    with pytest.raises(base.ElementNotFound, match=r"^copy: .*Select All"):
        _driver(transport).copy_selection({"id": "form.coupon"})


def test_select_all_never_takes_app_content_for_the_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    # The app's own "Select All" text was on screen before any touch and stays, so it is not the
    # menu's item.
    _fast_paste(monkeypatch)
    app = [
        _el_wire("h-app", "app.all", "Select All", traits=["staticText"], frame=(0, 500, 10, 10))
    ]
    transport, sent = _paste_transport([], app=app)
    with pytest.raises(base.ElementNotFound):
        _driver(transport).select_all({"id": "form.coupon"})
    assert ("POST", "/tap", {"handle": "h-app"}) not in sent


def test_copy_selects_again_then_taps_the_copy_item_that_replaced_select_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The menu `select` left up is dismissed by the gesture's own tap rather than reused: no later
    # step can reopen a menu for a selection that still exists (BE-0493).
    _fast_paste(monkeypatch)
    transport, sent = _edit_menu_transport(menu="selection")
    _driver(transport).copy_selection({"id": "form.coupon"})
    assert sent == [
        _FIELD_TAP,
        _FIELD_PRESS,
        _SELECT_ALL_PROBE,
        _SELECT_ALL_TAP,
        _COPY_PROBE,
        _COPY_TAP,
    ]


def test_select_all_waits_for_the_menu_item_to_become_hittable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The menu animates in, so Select All is in the accessibility tree a frame or two before
    # XCTest's own `isHittable` accepts it. The driver waits for hittability rather than tapping on
    # existence alone, which on a loaded host raised `ElementNotTappable` (issue #2521). Three reads
    # per wait, untimed: two refusals, then the tap.
    monkeypatch.setattr(base, "deadline_ticks", lambda *_a, **_k: iter([None, None, None]))
    transport, sent = _edit_menu_transport(refuse_hittable=("h-select-all", 2))
    _driver(transport).select_all({"id": "form.coupon"})
    assert sent == [
        _FIELD_TAP,
        _FIELD_PRESS,
        _SELECT_ALL_PROBE,
        _SELECT_ALL_PROBE,
        _SELECT_ALL_PROBE,
        _SELECT_ALL_TAP,
    ]


def test_select_all_retries_a_tap_the_menu_refused_after_the_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The probe and the tap are two round trips with a whole `/elements` dump between them, so the
    # menu can refuse in that window — the same race the probe absorbs, so the tap is retried to the
    # same deadline instead of surfacing as the failure #2521 reports. Two reads per wait, untimed.
    monkeypatch.setattr(base, "deadline_ticks", lambda *_a, **_k: iter([None, None]))
    transport, sent = _edit_menu_transport(refuse_tap=("h-select-all", 1))
    _driver(transport).select_all({"id": "form.coupon"})
    assert sent == [
        _FIELD_TAP,
        _FIELD_PRESS,
        _SELECT_ALL_PROBE,
        _SELECT_ALL_TAP,  # refused, so the menu stays up and the item stays on screen
        # `tap`'s own refusal path reads the screen size, once for the run, to rule out a target
        # past the screen edge before it looks for a redirect target; a menu item has none.
        ("GET", "/screen", None),
        _SELECT_ALL_PROBE,
        _SELECT_ALL_TAP,
    ]


def test_select_all_keeps_the_runners_own_refusal_as_the_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A tap the menu refuses on every attempt ends in the wait's own failure; the runner's wording
    # stays in the traceback as its cause rather than being dropped (issue #2521).
    monkeypatch.setattr(base, "deadline_ticks", lambda *_a, **_k: iter([None, None]))
    transport, _sent = _edit_menu_transport(refuse_tap=("h-select-all", 99))
    with pytest.raises(base.ElementNotTappable, match="never became hittable") as caught:
        _driver(transport).select_all({"id": "form.coupon"})
    assert isinstance(caught.value.__cause__, base.ElementNotTappable)
    assert "element resolved but not hittable" in str(caught.value.__cause__)


def test_select_all_fails_loudly_when_the_menu_item_never_becomes_hittable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An item that is there and stays unreachable points at a different cause than a menu that
    # showed no new item, so the failure names which one it is and never taps (issue #2521).
    monkeypatch.setattr(base, "deadline_ticks", lambda *_a, **_k: iter([None, None]))
    transport, sent = _edit_menu_transport(refuse_hittable=("h-select-all", 99))
    with pytest.raises(base.ElementNotTappable, match=r"^select: .*never became hittable"):
        _driver(transport).select_all({"id": "form.coupon"})
    assert _SELECT_ALL_TAP not in sent


def test_copy_names_its_own_step_when_the_copy_item_never_becomes_hittable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `copy` taps the Copy item outside the shared raise-the-menu helper, so it carries the same
    # wait, and its failure must name `copy` rather than the `select` that already landed (#2521).
    monkeypatch.setattr(base, "deadline_ticks", lambda *_a, **_k: iter([None, None]))
    transport, sent = _edit_menu_transport(menu="selection", refuse_hittable=("h-copy", 99))
    with pytest.raises(base.ElementNotTappable, match=r"^copy: .*Copy item.*never became hittable"):
        _driver(transport).copy_selection({"id": "form.coupon"})
    assert _COPY_TAP not in sent


def test_copy_twice_in_a_row_raises_the_menu_each_time(monkeypatch: pytest.MonkeyPatch) -> None:
    _fast_paste(monkeypatch)
    transport, sent = _edit_menu_transport(menu="selection")
    d = _driver(transport)
    d.copy_selection({"id": "form.coupon"})
    d.copy_selection({"id": "form.coupon"})
    assert sent.count(_COPY_TAP) == 2


def test_copy_refuses_a_menu_item_that_shares_app_contents_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fast_paste(monkeypatch)
    app = [_el_wire("h-app", "app.copy", "Copy", traits=["staticText"], frame=(0, 500, 10, 10))]
    transport, sent = _edit_menu_transport(app=app)
    with pytest.raises(base.AmbiguousSelector):
        _driver(transport).copy_selection({"id": "form.coupon"})
    assert ("POST", "/tap", {"handle": "h-app"}) not in sent


# An iPad keyboard's shortcut bar: buttons that share the edit menu's labels but are no menu item.
_KEYBOARD_COPY = _el_wire(
    "h-kb-copy", "assistantRedo", "Copy", traits=["button"], frame=(80, 876, 22, 49)
)
_KEYBOARD_PASTE = _el_wire(
    "h-kb-paste", "assistantPaste:forEvent:", "Paste", traits=["button"], frame=(126, 876, 22, 49)
)


def test_paste_taps_the_menus_paste_beside_the_keyboards_paste_button(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fast_paste(monkeypatch)
    transport, sent = _paste_transport([_PASTE_ITEM], app=[_KEYBOARD_PASTE])
    _driver(transport).paste({"id": "form.coupon"})
    assert sent == [_FIELD_TAP, _FIELD_PRESS, _PASTE_PROBE, ("POST", "/tap", {"handle": "h-paste"})]


def test_copy_taps_the_menus_copy_beside_the_keyboards_copy_button(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fast_paste(monkeypatch)
    transport, sent = _edit_menu_transport(app=[_KEYBOARD_COPY, _KEYBOARD_PASTE])
    _driver(transport).copy_selection({"id": "form.coupon"})
    assert sent[-2:] == [_COPY_PROBE, _COPY_TAP]
    assert not any(body and str(body.get("handle", "")).startswith("h-kb") for _m, _p, body in sent)


def test_copy_never_takes_the_keyboards_copy_button_for_the_menus_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The shortcut bar's Copy shows as soon as Select All selects the text, before the menu animates
    # in. Taken for the menu's item, it was tapped at once on a fast tap route, while the slower
    # public route saw both and failed as ambiguous: the menu's own item is the one waited for.
    _fast_paste(monkeypatch)
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []
    state = {"menu": False, "selected": False}

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            field = _el_wire("h-field", "form.coupon", None, traits=["textField"])
            shown = [_SELECT_ALL_ITEM] if state["menu"] else []
            keyboard = [_KEYBOARD_COPY] if state["selected"] else []
            return _elements(field, *shown, *keyboard)
        sent.append((method, path, body))
        handle = (body or {}).get("handle")
        if path == "/tap" and handle == "h-field":
            state["menu"] = "duration" in (body or {})
        elif path == "/tap" and handle == "h-select-all":
            state["menu"], state["selected"] = False, True
        return _Reply(status="ok")

    with pytest.raises(base.ElementNotFound, match="no new Copy item"):
        _driver(transport).copy_selection({"id": "form.coupon"})
    assert ("POST", "/tap", {"handle": "h-kb-copy"}) not in sent


def test_copy_fails_loudly_when_select_all_raises_no_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    _fast_paste(monkeypatch)
    transport, _sent = _paste_transport([_SELECT_ALL_ITEM])
    with pytest.raises(base.ElementNotFound, match="Copy"):
        _driver(transport).copy_selection({"id": "form.coupon"})


def test_paste_dismisses_the_menu_a_select_left_up(monkeypatch: pytest.MonkeyPatch) -> None:
    # The `select` menu holds a Paste item; the gesture's tap closes it, and the Paste the long
    # press raises is the one tapped (BE-0493).
    _fast_paste(monkeypatch)
    transport, sent = _edit_menu_transport(menu="selection")
    _driver(transport).paste({"id": "form.coupon"})
    assert sent == [_FIELD_TAP, _FIELD_PRESS, _PASTE_PROBE, ("POST", "/tap", {"handle": "h-paste"})]


def test_app_content_that_drops_out_after_the_long_press_is_never_a_new_menu_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The app's own "Select All" leaves the tree for one read after the long press, then returns,
    # while the menu never rises. Only the wait after the focusing tap may lower the baseline, so
    # its return is no new item: the step fails rather than tapping the app's text (BE-0493).
    # Two reads per wait, untimed: after the long press, the one the text is missing from, then its
    # return.
    monkeypatch.setattr(base, "deadline_ticks", lambda *_a, **_k: iter([None, None]))
    app = _el_wire("h-app", "app.all", "Select All", traits=["staticText"], frame=(0, 500, 10, 10))
    reads_after_press = {"n": 0}
    sent: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/elements":
            field = _el_wire("h-field", "form.coupon", None, traits=["textField"])
            if any("duration" in (b or {}) for _m, _p, b in sent):
                reads_after_press["n"] += 1
            hidden = reads_after_press["n"] == 1
            return _elements(field, *([] if hidden else [app]))
        sent.append((method, path, body))
        return _Reply(status="ok")

    with pytest.raises(base.ElementNotFound, match="labels on screen"):
        _driver(transport).select_all({"id": "form.coupon"})
    assert ("POST", "/tap", {"handle": "h-app"}) not in sent
    assert reads_after_press["n"] >= 2  # the return was read, not just the gap


@pytest.mark.parametrize(
    "exc",
    [http.client.IncompleteRead(b"x", 990), http.client.BadStatusLine("junk")],
)
def test_raw_transport_classifies_a_truncated_reply_as_a_delivered_failure(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    _not_stale(monkeypatch)

    class _FakeConn:
        def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
            self.sock: _FakeSocket | None = None

        def connect(self) -> None:
            self.sock = _FakeSocket()

        def request(self, method: str, path: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            raise exc

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "bajutsu.common.drivers.xcuitest._functions.http.client.HTTPConnection", _FakeConn
    )
    transport = _raw_http_transport("127.0.0.1", 1234)
    with pytest.raises(_TransportFailure) as info:
        transport("GET", "/elements", None)
    assert info.value.delivered is True
    assert info.value.hung is False
    assert type(exc).__name__ in str(info.value)


# The app rotating itself: no `/orientation` call, only a new tree and a swapped `GET /screen`.
_LANDSCAPE = (_SCREEN[1], _SCREEN[0])


class _SelfRotating:
    """A runner whose app can turn landscape on its own, with *after*'s tree once it has."""

    def __init__(self, before: list[dict[str, Any]], after: list[dict[str, Any]]) -> None:
        self.before, self.after = before, after
        self.rotated = False
        self.sent: list[tuple[str, Mapping[str, Any] | None]] = []

    def __call__(self, method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        self.sent.append((path, body))
        if path == "/elements":
            els = self.after if self.rotated else self.before
            return _Reply(status="ok", elements=els, raw=json.dumps(els).encode())
        if path == "/screen":
            return _Reply(status="ok", size=_LANDSCAPE if self.rotated else _SCREEN)
        if path == "/tap":
            return _Reply(status="not-hittable" if body == {"handle": "h-row"} else "ok")
        return _Reply(status="ok")

    def count(self, path: str) -> int:
        return sum(sent == path for sent, _ in self.sent)


def test_an_unchanged_tree_keeps_the_cached_screen_size() -> None:
    runner = _SelfRotating([_el_wire("h", "a", "A")], [])
    driver = _driver(runner)
    for _ in range(3):
        driver.query()
        assert driver.viewport() == _SCREEN
    assert runner.count("/screen") == 1


def test_scroll_judges_a_target_against_the_size_after_a_self_rotation() -> None:
    # Centred at x=620: past the portrait width, on screen in landscape.
    target = _el_wire("h", "target", "Target", frame=(600.0, 100.0, 40.0, 40.0))
    runner = _SelfRotating([_el_wire("h-0", "portrait", "P")], [target])
    driver = _driver(runner)
    driver.query()
    assert driver.viewport() == _SCREEN
    runner.rotated = True

    scroll_to_target(driver, {"id": "target"}, "down", None, max_scrolls=1)

    assert runner.count("/scroll") == 0


def test_scroll_notices_an_app_that_rotates_during_the_step() -> None:
    def target(x: float, y: float) -> list[dict[str, Any]]:
        return [_el_wire("h", "target", "Target", frame=(x, y, 40.0, 40.0))]

    runner = _SelfRotating(target(20.0, 1200.0), target(600.0, 100.0))

    def turning(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        reply = runner(method, path, body)
        runner.rotated = runner.rotated or path == "/scroll"
        return reply

    scroll_to_target(_driver(turning), {"id": "target"}, "down", None, max_scrolls=1)

    assert runner.count("/scroll") == 1


def test_scroll_judges_no_step_across_a_self_rotation() -> None:
    # The rows below y=402 leave the landscape screen, which must not read as a step that flung past.
    def rows(*ys: float) -> list[dict[str, Any]]:
        return [_el_wire(f"h-{y}", f"row.{y}", "Row", frame=(20.0, y, 300.0, 40.0)) for y in ys]

    target = _el_wire("h", "target", "Target", frame=(20.0, 100.0, 40.0, 40.0))
    trees = [rows(500.0, 600.0), [*rows(500.0, 600.0), *rows(100.0)], [target]]
    runner = _SelfRotating(trees[0], trees[0])

    def turning(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        reply = runner(method, path, body)
        if path == "/scroll":
            runner.rotated = True
            runner.after = trees[min(runner.count("/scroll"), 2)]
        return reply

    scroll_to_target(
        _driver(turning), {"id": "target"}, "down", None, max_scrolls=3, amount=_MIN_STEP_FRACTION
    )

    assert runner.count("/scroll") == 2


def test_scroll_reports_no_earlier_steps_blindness_after_a_self_rotation() -> None:
    # A screen-filling element reports no position, so the first step's motion goes unobserved. The
    # second turns the app, and the bound's message must not repeat that verdict for it.
    full = [_el_wire("h", "full", "Full", frame=(0.0, 0.0, *_SCREEN))]
    runner = _SelfRotating(full, full)

    def turning(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        reply = runner(method, path, body)
        runner.rotated = runner.count("/scroll") >= 2
        return reply

    with pytest.raises(base.ElementNotFound, match="not on-screen") as caught:
        scroll_to_target(_driver(turning), {"id": "absent"}, "down", None, max_scrolls=2)

    assert "could not be observed" not in str(caught.value)


@pytest.mark.parametrize("gesture", ["swipe", "scroll", "tap"])
def test_a_gesture_drops_the_screen_size_it_may_have_changed(gesture: str) -> None:
    runner = _SelfRotating([_el_wire("h", "a", "A")], [_el_wire("h", "a", "A")])
    driver = _driver(runner)
    assert driver.viewport() == _SCREEN
    runner.rotated = True

    if gesture == "tap":
        driver.tap({"id": "a"})
    else:
        getattr(driver, gesture)((10.0, 10.0), (20.0, 20.0))

    assert driver.viewport() == _LANDSCAPE


def test_a_refused_tap_after_a_self_rotation_is_judged_on_the_new_size() -> None:
    # Centred at x=620, so the portrait size would read the row as past the edge and skip the redirect.
    tree = [
        _el_wire("h-row", "row", "Row", traits=["other"], frame=(520.0, 100.0, 200.0, 60.0)),
        _el_wire("h-plus", "row.plus", "Plus", traits=["button"], frame=(660.0, 110.0, 40.0, 40.0)),
    ]
    runner = _SelfRotating([_el_wire("h-0", "portrait", "P")], tree)
    driver = _driver(runner)
    driver.query()
    assert driver.viewport() == _SCREEN
    runner.rotated = True

    driver.tap({"id": "row"})

    assert runner.sent[-1] == ("/tap", {"handle": "h-plus"})


def test_a_coordinate_tap_drops_the_screen_size_it_may_have_changed() -> None:
    runner = _SelfRotating([], [])
    driver = _driver(runner)
    assert driver.viewport() == _SCREEN
    runner.rotated = True

    driver.tap_point((10.0, 10.0))

    assert driver.viewport() == _LANDSCAPE
