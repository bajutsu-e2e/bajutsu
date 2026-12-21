"""Tests for the live-route WebDriver transport (BE-0238, live route Slice A).

The batch route packages an app for AWS Device Farm; the *live* route drives a reserved iOS device
that a self-hosted Appium grid exposes over a W3C WebDriver endpoint. Unit 4 shipped the `appium`
`DeviceProvider` (the seam that hands a run that endpoint as its udid spec) but not the transport that
drives it. This slice adds that transport: a minimal in-house W3C WebDriver client, a live driver that
keeps element resolution Python-side (determinism first), and the `environment_for` routing that
recognizes an `http(s)://` udid spec and opens a WebDriver session instead of running simctl /
`xcodebuild`. The WebDriver wire is the sanctioned fake point — no grid, no device on the gate.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

import pytest

from bajutsu.common.config import ResolvedPreconditions, load_config, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest_live import (
    BACKSPACE_KEY,
    ELEMENT_KEY,
    WebDriverClient,
    WebDriverError,
    XcuitestLiveDriver,
    xcuitest_live_driver,
)
from bajutsu.common.platform_lifecycle.environments.xcuitest import XcuitestEnvironment
from bajutsu.common.platform_lifecycle.environments.xcuitest_live import (
    XcuitestLiveEnvironment,
    is_webdriver_endpoint,
)
from bajutsu.common.platform_lifecycle.factories import environment_for
from bajutsu.common.scenario import Relaunch
from bajutsu.common.scenario.models.scenario import Scenario

_ENDPOINT = "http://grid.local:4723"


class _FakeGrid:
    """A fake W3C WebDriver server: one open session over a fixed element table.

    Stands in for an Appium grid at the network boundary — the transport the client and driver drive
    against, so their request/response mapping is exercised with no real grid. Each element is a plain
    dict of the attributes Appium's XCUITest driver exposes (`name` / `label` / `value` / `type` /
    `enabled` / `selected` / `rect`); the fake serves them from the same table it lists.
    """

    def __init__(self, elements: list[dict[str, Any]], *, ready: bool = True) -> None:
        self._elements = elements
        self._ready = ready
        self._active_id = elements[0]["id"] if elements else "active-el"
        self.session: str | None = None
        self.deleted = False
        self.clicked: list[str] = []
        self.calls: list[tuple[str, str]] = []
        # Slice B records: each execute/sync gesture as (script, args), each send-keys as (id, text).
        self.executed: list[tuple[str, Any]] = []
        self.typed: list[tuple[str, str]] = []

    def __call__(self, method: str, path: str, body: Mapping[str, Any] | None) -> tuple[int, Any]:
        self.calls.append((method, path))
        # The body-carrying Slice B endpoints are handled here (where the body is in scope); every
        # other route stays in `_route`, whose signature the readiness-failure fake below overrides.
        if method == "POST" and path == "/session/sess-1/execute/sync":
            assert body is not None
            self.executed.append((body["script"], body["args"]))
            return 200, {"value": None}
        if method == "GET" and path == "/session/sess-1/element/active":
            return 200, {"value": {ELEMENT_KEY: self._active_id}}
        if method == "POST" and (m := re.fullmatch(r"/session/sess-1/element/(.+)/value", path)):
            assert body is not None
            self.typed.append((m.group(1), body["text"]))
            return 200, {"value": None}
        return self._route(method, path)

    def _by_id(self, elid: str) -> dict[str, Any]:
        for el in self._elements:
            if el["id"] == elid:
                return el
        raise AssertionError(f"unknown element id: {elid}")

    def _route(self, method: str, path: str) -> tuple[int, Any]:
        if method == "POST" and path == "/session":
            self.session = "sess-1"
            return 200, {"value": {"sessionId": "sess-1", "capabilities": {}}}
        if method == "DELETE" and path == "/session/sess-1":
            self.deleted = True
            return 200, {"value": None}
        if method == "GET" and path == "/status":
            return 200, {"value": {"ready": self._ready}}
        if method == "POST" and path == "/session/sess-1/elements":
            return 200, {"value": [{ELEMENT_KEY: el["id"]} for el in self._elements]}
        if m := re.fullmatch(r"/session/sess-1/element/(.+)/attribute/(.+)", path):
            return 200, {"value": self._by_id(m.group(1)).get(m.group(2))}
        if m := re.fullmatch(r"/session/sess-1/element/(.+)/rect", path):
            return 200, {"value": self._by_id(m.group(1))["rect"]}
        if m := re.fullmatch(r"/session/sess-1/element/(.+)/click", path):
            self.clicked.append(m.group(1))
            return 200, {"value": None}
        if method == "GET" and path == "/session/sess-1/screenshot":
            return 200, {"value": base64.b64encode(b"PNGDATA").decode()}
        if method == "GET" and path == "/session/sess-1/window/rect":
            return 200, {"value": {"x": 0, "y": 0, "width": 390, "height": 844}}
        raise AssertionError(f"unexpected {method} {path}")


def _rect(x: float = 0, y: float = 0, w: float = 0, h: float = 0) -> dict[str, float]:
    return {"x": x, "y": y, "width": w, "height": h}


# --- the in-house W3C WebDriver client --- #


def test_client_new_session_returns_the_session_id() -> None:
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    assert client.new_session({"platformName": "iOS"}) == "sess-1"
    # The capabilities are sent under the W3C `alwaysMatch` envelope.
    assert ("POST", "/session") in grid.calls


def test_client_delete_session_closes_the_open_session() -> None:
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({"platformName": "iOS"})
    client.delete_session()
    assert grid.deleted is True


def test_client_delete_session_without_one_is_a_no_op() -> None:
    grid = _FakeGrid([])
    WebDriverClient(grid).delete_session()  # never opened a session
    assert grid.deleted is False


def test_client_raises_on_a_malformed_response() -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> tuple[int, Any]:
        return 500, {"error": "boom"}  # no `value` envelope

    with pytest.raises(WebDriverError):
        WebDriverClient(transport).new_session({})


# --- the live driver: query keeps resolution Python-side --- #


def test_query_builds_elements_from_the_grid() -> None:
    grid = _FakeGrid(
        [
            {
                "id": "e1",
                "name": "stable.submit",
                "label": "Submit",
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(1, 2, 3, 4),
            }
        ]
    )
    client = WebDriverClient(grid)
    client.new_session({})
    driver = XcuitestLiveDriver(client)

    (el,) = driver.query()
    assert el["identifier"] == "stable.submit"
    assert el["label"] == "Submit"
    assert el["value"] is None
    assert "button" in el["traits"]  # XCUIElementType prefix stripped, first letter lowered
    assert el["frame"] == (1.0, 2.0, 3.0, 4.0)


def test_query_normalizes_disabled_and_selected_traits() -> None:
    grid = _FakeGrid(
        [
            {
                "id": "e1",
                "name": None,
                "label": "Toggle",
                "value": None,
                "type": "XCUIElementTypeSwitch",
                "enabled": "false",
                "selected": "true",
                "rect": _rect(),
            }
        ]
    )
    client = WebDriverClient(grid)
    client.new_session({})
    (el,) = XcuitestLiveDriver(client, sleep=lambda _s: None).query()
    assert base.Trait.NOT_ENABLED in el["traits"]
    assert base.Trait.SELECTED in el["traits"]


def test_tap_resolves_python_side_then_clicks_the_resolved_handle() -> None:
    grid = _FakeGrid(
        [
            {
                "id": "e1",
                "name": "stable.cancel",
                "label": "Cancel",
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(),
            },
            {
                "id": "e2",
                "name": "stable.ok",
                "label": "OK",
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(),
            },
        ]
    )
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).tap({"id": "stable.ok"})
    assert grid.clicked == ["e2"]  # the element the selector resolved to, by its WebDriver handle


def test_tap_raises_element_not_tappable_when_covered() -> None:
    # `target` is listed first (earlier in document order) and `cover` after it, wider than it and
    # not a subset of its frame — read as a genuine covering element, matching the same
    # document-order proxy the adb backend uses (`topmost_at_point`).
    grid = _FakeGrid(
        [
            {
                "id": "e1",
                "name": "target",
                "label": None,
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(0, 0, 100, 20),
            },
            {
                "id": "e2",
                "name": "cover",
                "label": None,
                "value": None,
                "type": "XCUIElementTypeOther",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(0, 0, 300, 30),
            },
        ]
    )
    client = WebDriverClient(grid)
    client.new_session({})
    with pytest.raises(base.ElementNotTappable, match="covered by another element"):
        XcuitestLiveDriver(client).tap({"id": "target"})
    assert grid.clicked == []  # never clicked through the obstruction


def test_back_taps_the_nav_bar_button_even_when_a_full_screen_sibling_would_read_as_covering_it() -> (
    None
):
    # A full-screen scroll view/content sibling emitted after the nav bar in the page source is
    # exactly the shape that makes `topmost_at_point` misjudge the back button as covered — this
    # route has no native `isHittable`, only that document-order proxy. `back()` must not route
    # through `tap`'s occlusion check the way an author's own `tap` step does: there is no recovery
    # wrapper above `driver.back()` (`_do_back` calls it directly), so a false positive here would
    # fail the step outright rather than costing a few scroll steps.
    grid = _FakeGrid(
        [
            {
                "id": "e1",
                "name": base.OS_BACK_BUTTON,
                "label": None,
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(0, 0, 60, 30),
            },
            {
                "id": "e2",
                "name": "content",
                "label": None,
                "value": None,
                "type": "XCUIElementTypeOther",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(0, 0, 400, 800),
            },
        ]
    )
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).back()
    assert grid.clicked == [
        "e1"
    ]  # the nav bar button itself, not blocked by the "covering" sibling


def test_is_tappable_reflects_document_order_occlusion() -> None:
    grid = _FakeGrid(
        [
            {
                "id": "e1",
                "name": "target",
                "label": None,
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(0, 0, 100, 20),
            },
            {
                "id": "e2",
                "name": "cover",
                "label": None,
                "value": None,
                "type": "XCUIElementTypeOther",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(0, 0, 300, 30),
            },
        ]
    )
    client = WebDriverClient(grid)
    client.new_session({})
    driver = XcuitestLiveDriver(client)
    assert driver.is_tappable({"id": "target"}) is False
    assert driver.is_tappable({"id": "cover"}) is True


def test_tap_on_an_ambiguous_selector_fails_before_any_click() -> None:
    grid = _FakeGrid(
        [
            {
                "id": "e1",
                "name": "dup",
                "label": "A",
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(),
            },
            {
                "id": "e2",
                "name": "dup",
                "label": "B",
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": _rect(),
            },
        ]
    )
    client = WebDriverClient(grid)
    client.new_session({})
    with pytest.raises(base.AmbiguousSelector):
        XcuitestLiveDriver(client).tap({"id": "dup"})
    assert grid.clicked == []  # an ambiguous selector never actuates (determinism first)


def test_tap_on_a_missing_selector_raises_element_not_found() -> None:
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({})
    with pytest.raises(base.ElementNotFound):
        XcuitestLiveDriver(client).tap({"id": "nope"})


def test_screenshot_decodes_the_base64_png(tmp_path: Any) -> None:
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({})
    out = tmp_path / "shot.png"
    XcuitestLiveDriver(client).screenshot(str(out))
    assert out.read_bytes() == b"PNGDATA"


def test_await_ready_returns_once_the_grid_reports_ready() -> None:
    grid = _FakeGrid([], ready=True)
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).await_ready(timeout=1.0, poll=0.01)  # returns without raising


def test_await_ready_times_out_when_the_grid_never_readies() -> None:
    grid = _FakeGrid([], ready=False)
    client = WebDriverClient(grid)
    client.new_session({})
    with pytest.raises(WebDriverError):
        XcuitestLiveDriver(client).await_ready(timeout=0.05, poll=0.01)


def _button(elid: str, name: str) -> dict[str, Any]:
    return {
        "id": elid,
        "name": name,
        "label": name,
        "value": None,
        "type": "XCUIElementTypeButton",
        "enabled": "true",
        "selected": "false",
        "rect": _rect(),
    }


def test_tap_point_issues_a_coordinate_mobile_tap() -> None:
    # The one gesture with no element/handle (system alerts): a raw coordinate tap.
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).tap_point((10.0, 20.0))
    assert grid.executed == [("mobile: tap", [{"x": 10.0, "y": 20.0}])]


def test_double_tap_resolves_python_side_then_taps_the_handle() -> None:
    grid = _FakeGrid([_button("e1", "stable.ok")])
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).double_tap({"id": "stable.ok"})
    assert grid.executed == [("mobile: doubleTap", [{"elementId": "e1"}])]


def test_long_press_passes_the_duration() -> None:
    grid = _FakeGrid([_button("e1", "stable.ok")])
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).long_press({"id": "stable.ok"}, 1.5)
    assert grid.executed == [("mobile: touchAndHold", [{"elementId": "e1", "duration": 1.5}])]


def test_swipe_issues_a_drag_from_to() -> None:
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).swipe((5.0, 10.0), (5.0, 200.0))
    (script, (arg,)) = grid.executed[0]
    assert script == "mobile: dragFromToForDuration"
    assert (arg["fromX"], arg["fromY"], arg["toX"], arg["toY"]) == (5.0, 10.0, 5.0, 200.0)
    assert arg["duration"] > 0  # a real XCUITest drag needs a duration


def test_viewport_reads_the_window_rect_not_the_tree_extent() -> None:
    # The `scroll` viewport is the WebDriver window rect (BE-0326), not `screen_size_from_elements`
    # (a lazy list buffers off-screen rows into the tree, overshooting the screen). Cached per session.
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({})
    driver = XcuitestLiveDriver(client)
    assert driver.viewport() == (390.0, 844.0)
    assert driver.viewport() == (390.0, 844.0)  # cached
    assert sum(1 for m, p in grid.calls if p.endswith("/window/rect")) == 1


def test_scroll_is_a_non_inertial_drag_over_a_longer_duration() -> None:
    # A directional scroll is a `mobile: dragFromToForDuration` like a swipe, but over a longer
    # duration so the scroll view settles where the gesture ends rather than flinging (BE-0326).
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({})
    driver = XcuitestLiveDriver(client)
    driver.swipe((5.0, 200.0), (5.0, 10.0))
    driver.scroll((5.0, 200.0), (5.0, 10.0))
    (_, (swipe_arg,)) = grid.executed[0]
    (scroll_script, (scroll_arg,)) = grid.executed[1]
    assert scroll_script == "mobile: dragFromToForDuration"
    assert (scroll_arg["fromX"], scroll_arg["fromY"], scroll_arg["toX"], scroll_arg["toY"]) == (
        5.0,
        200.0,
        5.0,
        10.0,
    )
    assert scroll_arg["duration"] > swipe_arg["duration"]


def test_pinch_velocity_sign_follows_the_scale() -> None:
    # Appium's `mobile: pinch` requires velocity > 0 to zoom in (scale > 1) and < 0 to zoom out.
    grid = _FakeGrid([_button("e1", "map")])
    client = WebDriverClient(grid)
    client.new_session({})
    driver = XcuitestLiveDriver(client)
    driver.pinch({"id": "map"}, 2.0)
    driver.pinch({"id": "map"}, 0.5)
    (_, (zoom_in,)) = grid.executed[0]
    (_, (zoom_out,)) = grid.executed[1]
    assert grid.executed[0][0] == "mobile: pinch"
    assert zoom_in["scale"] == 2.0 and zoom_in["velocity"] > 0
    assert zoom_out["scale"] == 0.5 and zoom_out["velocity"] < 0


def test_rotate_passes_rotation_and_keeps_velocity_positive() -> None:
    # `XCUIElement.rotate(_:withVelocity:)` — which `mobile: rotateElement` wraps — takes `rotation`
    # as a signed direction and `velocity` as a rate/magnitude (always positive, like codegen's fixed
    # `withVelocity: 1.0`). Unlike `pinch`, the direction is carried by `rotation`, not `velocity`.
    grid = _FakeGrid([_button("e1", "dial")])
    client = WebDriverClient(grid)
    client.new_session({})
    driver = XcuitestLiveDriver(client)
    driver.rotate({"id": "dial"}, 1.57)
    driver.rotate({"id": "dial"}, -1.57)
    (_, (clockwise,)) = grid.executed[0]
    (_, (counter,)) = grid.executed[1]
    assert clockwise["rotation"] == 1.57 and clockwise["velocity"] > 0
    assert (
        counter["rotation"] == -1.57 and counter["velocity"] > 0
    )  # direction via rotation, not sign


def test_type_text_sends_keys_to_the_active_element() -> None:
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).type_text("hello")
    assert grid.typed == [("active-el", "hello")]  # typed into the focused field


def test_delete_text_sends_backspaces_to_the_active_element() -> None:
    grid = _FakeGrid([])
    client = WebDriverClient(grid)
    client.new_session({})
    XcuitestLiveDriver(client).delete_text(3)
    assert grid.typed == [("active-el", BACKSPACE_KEY * 3)]  # the W3C backspace, once per count


def test_select_all_and_copy_are_unsupported_on_the_live_route() -> None:
    # Neither has a first-class Appium XCUITest command; the local runner does them natively. On the
    # live route they fail loudly (determinism first) rather than silently no-op'ing.
    driver = XcuitestLiveDriver(WebDriverClient(_FakeGrid([])))
    with pytest.raises(base.UnsupportedAction):
        driver.select_all({"id": "f"})
    with pytest.raises(base.UnsupportedAction):
        driver.copy_selection({"id": "f"})
    with pytest.raises(base.UnsupportedAction):
        driver.paste({"id": "f"})


def test_enter_app_and_leave_app_are_unsupported_on_the_live_route() -> None:
    # app: is scoped to the resident runner's own app stack for its first slice; the
    # live Appium / WebDriver grid has no equivalent, so both fail loudly rather than no-op'ing.
    driver = XcuitestLiveDriver(WebDriverClient(_FakeGrid([])))
    with pytest.raises(base.UnsupportedAction):
        driver.enter_app("com.example")
    with pytest.raises(base.UnsupportedAction):
        driver.leave_app()


def test_select_photos_is_unsupported_on_the_live_route() -> None:
    # The resident runner's own actuation for `selectPhotos` is not implemented on this transport,
    # not ruled out by it — same reasoning as `set_picker_value`'s own refusal.
    driver = XcuitestLiveDriver(WebDriverClient(_FakeGrid([])))
    with pytest.raises(base.UnsupportedAction):
        driver.select_photos([0], timeout=10)


def test_a_gesture_on_an_ambiguous_selector_fails_before_actuation() -> None:
    # Distinct rects: two genuinely different buttons sharing a name, not a content-identical
    # duplicate (which resolve_unique now collapses rather than flags ambiguous).
    button_a, button_b = _button("e1", "dup"), _button("e2", "dup")
    button_b["rect"] = _rect(0, 20, 0, 0)
    grid = _FakeGrid([button_a, button_b])
    client = WebDriverClient(grid)
    client.new_session({})
    with pytest.raises(base.AmbiguousSelector):
        XcuitestLiveDriver(client).double_tap({"id": "dup"})
    assert grid.executed == []  # resolution fails before any WebDriver actuation


def test_capabilities_include_multitouch_but_exclude_simctl_backed() -> None:
    # Slice B wires the two-finger pinch / rotate, so the live driver now advertises MULTI_TOUCH; the
    # simctl device-control family still never applies to a real cloud device.
    caps = XcuitestLiveDriver(WebDriverClient(_FakeGrid([]))).capabilities()
    assert base.Capability.SEMANTIC_TAP in caps
    assert base.Capability.MULTI_TOUCH in caps
    assert not (caps & base.DEVICE_CONTROL_ALL)


def test_notification_banner_frame_is_none() -> None:
    # The resident-runner SpringBoard query channel is not exposed on the live grid (BE-0416).
    driver = XcuitestLiveDriver(WebDriverClient(_FakeGrid([])))
    assert base.Capability.HANDLE_NOTIFICATION_BANNER not in driver.capabilities()
    assert driver.notification_banner_frame() is None


# --- routing: an http(s) endpoint takes the live path --- #


def test_is_webdriver_endpoint_recognizes_urls() -> None:
    assert is_webdriver_endpoint("http://grid.local:4723") is True
    assert is_webdriver_endpoint("https://grid.local/wd/hub") is True
    assert is_webdriver_endpoint("00008030-000A1B2C3D4E") is False
    assert is_webdriver_endpoint("booted") is False


def test_environment_for_routes_an_endpoint_to_the_live_environment() -> None:
    env = environment_for("xcuitest", _ENDPOINT)
    assert isinstance(env, XcuitestLiveEnvironment)


def test_environment_for_keeps_a_udid_on_the_simulator_path() -> None:
    env = environment_for("xcuitest", "00008030-000A1B2C3D4E")
    assert isinstance(env, XcuitestEnvironment)


# --- the live environment: open a session, skip simctl / xcodebuild --- #


def _live_eff() -> Any:
    return resolve(
        load_config(
            "targets:\n  s:\n    platform: ios\n    subject: {id: com.x}\n    runsOn: {ios: {kind: device}}\n"
        ),
        "s",
    )


def _live_eff_with(**kwargs: str) -> Any:
    """Return a live Effective with target-level launchArgs / launchEnv set."""
    extra = ""
    if "launch_args" in kwargs:
        extra += f'    launchArgs: ["{kwargs["launch_args"]}"]\n'
    if "launch_env" in kwargs:
        launch_env = kwargs["launch_env"]
        assert isinstance(launch_env, dict)
        k, v = next(iter(launch_env.items()))
        extra += f"    launchEnv:\n      {k}: {v}\n"
    return resolve(
        load_config(
            "targets:\n"
            "  s:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.x}}\n"
            f"    runsOn: {{ios: {{kind: device}}}}\n"
            f"{extra}    deviceProvider: {{kind: appium, endpoint: 'http://grid.local:4723'}}\n"
        ),
        "s",
    )


def test_live_environment_start_opens_a_session_and_returns_a_live_driver() -> None:
    grid = _FakeGrid([])
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _endpoint: grid)
    driver = env.start(_live_eff(), ResolvedPreconditions())
    assert isinstance(driver, XcuitestLiveDriver)
    assert grid.session == "sess-1"  # a WebDriver session was opened, no simctl / xcodebuild
    env.teardown(driver, _live_eff())
    assert grid.deleted is True  # the session is closed on teardown


def test_live_environment_teardown_suppresses_a_session_delete_failure() -> None:
    """BE-0342: a grid that already expired the session, or a connection reset while the run winds
    down, surfaces as `WebDriverError` — not `OSError` — so the pool's guarded-teardown pair
    (CalledProcessError/OSError) doesn't cover it. Unsuppressed, every lease's end on a live grid
    would stash it as a wiring defect and fail the run after the report was already written."""
    grid = _FakeGrid([])

    def flaky_transport(method: str, path: str, body: Mapping[str, Any] | None) -> tuple[int, Any]:
        if method == "DELETE":
            raise WebDriverError("connection reset")
        return grid(method, path, body)

    env = XcuitestLiveEnvironment(
        "xcuitest", _ENDPOINT, transport_factory=lambda _endpoint: flaky_transport
    )
    driver = env.start(_live_eff(), ResolvedPreconditions())
    env.teardown(driver, _live_eff())  # must not raise despite delete_session() failing
    env.teardown(driver, _live_eff())  # a second call is a no-op, not a retry of the same failure


def test_live_environment_passes_the_bundle_id_in_the_session_capabilities() -> None:
    captured: dict[str, Any] = {}

    class _CapturingGrid(_FakeGrid):
        def __call__(
            self, method: str, path: str, body: Mapping[str, Any] | None
        ) -> tuple[int, Any]:
            if method == "POST" and path == "/session":
                captured["body"] = body
            return super().__call__(method, path, body)

    cap_grid = _CapturingGrid([])
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: cap_grid)
    env.start(_live_eff(), ResolvedPreconditions())
    always = captured["body"]["capabilities"]["alwaysMatch"]
    assert always["appium:bundleId"] == "com.x"


def test_live_environment_start_raises_on_erase() -> None:
    # `erase` is a simctl operation; the live route has no simctl, so it fails loudly rather than
    # silently no-op'ing (determinism first — the scenario author must know erase had no effect).
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(_live_eff(), ResolvedPreconditions(reinstall="erase"))


def test_live_environment_start_raises_on_permissions() -> None:
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(_live_eff(), ResolvedPreconditions(), permissions={"photos": "allow"})


def test_live_environment_runs_without_an_ignored_erase() -> None:
    # BE-0467: the target accepts that the live route cannot erase, so the session opens anyway.
    eff = _live_eff()
    eff = replace(eff, run_defaults=replace(eff.run_defaults, ignored_settings={"erase": "x"}))
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    assert env.start(eff, ResolvedPreconditions(reinstall="erase")) is not None


def test_live_environment_start_raises_on_a_target_locale() -> None:
    # A target-level value reaches the table too, not only the scenario's own.
    eff = replace(_live_eff(), locale="ja_JP")
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction, match=r"runsOn\.ios\.locale"):
        env.start(eff, ResolvedPreconditions())


def test_live_environment_start_raises_on_extra_env() -> None:
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(_live_eff(), ResolvedPreconditions(), extra_env={"FOO": "bar"})


def test_live_environment_crawl_reset_raises_unsupported_action() -> None:
    # `crawl_reset` would otherwise fall through to the base, which builds `simctl.Env(endpoint)`
    # — the URL is rejected there with a confusing DeviceError. The override raises clearly instead.
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    reset = env.crawl_reset(_live_eff())
    driver = XcuitestLiveDriver(WebDriverClient(_FakeGrid([])))
    with pytest.raises(base.UnsupportedAction):
        reset(driver)


def test_live_environment_relauncher_raises_unsupported_action() -> None:
    # `relauncher()` must not reach simctl (which rejects the URL endpoint). Mirrors the test for
    # `crawl_reset`, which has the same shape and the same reason for the override.
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    eff = _live_eff()
    driver = XcuitestLiveDriver(WebDriverClient(_FakeGrid([])))
    relaunch = env.relauncher(eff, Scenario(name="t", steps=[]), driver)
    with pytest.raises(base.UnsupportedAction):
        relaunch(Relaunch())


def test_find_elements_raises_on_non_list_response() -> None:
    # If the WebDriver server returns a non-list `value` for `findElements`, we should get a clear
    # WebDriverError rather than a bare TypeError/KeyError from indexing.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> tuple[int, Any]:
        if method == "POST" and path == "/session":
            return 200, {"value": {"sessionId": "s1", "capabilities": {}}}
        if method == "POST" and path == "/session/s1/elements":
            return 200, {"value": "not-a-list"}  # malformed
        raise AssertionError(f"unexpected {method} {path}")

    client = WebDriverClient(transport)
    client.new_session({})
    with pytest.raises(WebDriverError, match="not a list"):
        client.find_elements("xpath", "//*")


def test_find_elements_raises_on_item_missing_element_key() -> None:
    # A list reply where an item lacks the W3C element-reference key raises WebDriverError, not
    # a raw KeyError — every malformed reply from this client is a WebDriverError.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> tuple[int, Any]:
        if method == "POST" and path == "/session":
            return 200, {"value": {"sessionId": "s1", "capabilities": {}}}
        if method == "POST" and path == "/session/s1/elements":
            return 200, {"value": [{"wrong-key": "e1"}]}  # missing ELEMENT_KEY
        raise AssertionError(f"unexpected {method} {path}")

    client = WebDriverClient(transport)
    client.new_session({})
    with pytest.raises(WebDriverError, match="missing"):
        client.find_elements("xpath", "//*")


def test_active_element_raises_when_the_reply_lacks_the_element_key() -> None:
    # A malformed active-element reply is an endpoint failure, surfaced as WebDriverError rather than
    # a bare KeyError — consistent with every other malformed reply from this client.
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> tuple[int, Any]:
        if method == "POST" and path == "/session":
            return 200, {"value": {"sessionId": "s1", "capabilities": {}}}
        if method == "GET" and path == "/session/s1/element/active":
            return 200, {"value": {"wrong-key": "e1"}}  # missing ELEMENT_KEY
        raise AssertionError(f"unexpected {method} {path}")

    client = WebDriverClient(transport)
    client.new_session({})
    with pytest.raises(WebDriverError, match="missing"):
        client.active_element()


def test_driver_interval_returns_none_for_all_capture_kinds(tmp_path: Any) -> None:
    # `XcuitestLiveDriver` exposes `driver_interval` so the evidence `FileSink` routes through the
    # driver path rather than the simctl path (which would call `simctl.validated_udid(endpoint)`
    # and crash on the URL). Each kind returns None — no in-driver recording in Slice A (BE-0238).
    driver = XcuitestLiveDriver(WebDriverClient(_FakeGrid([])))
    assert driver.driver_interval("video", tmp_path / "out.mp4") is None
    assert driver.driver_interval("deviceLog", tmp_path / "out.log") is None


def test_live_environment_start_raises_on_deeplink() -> None:
    # `deeplink` is not wired on the live route; the run must fail loudly rather than silently no-op.
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(_live_eff(), ResolvedPreconditions(deeplink="myapp://home"))


def test_live_environment_start_raises_on_launch_args() -> None:
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(_live_eff(), ResolvedPreconditions(launch_args=["--reset"]))


def test_live_environment_start_raises_on_launch_env() -> None:
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(_live_eff(), ResolvedPreconditions(launch_env={"MODE": "test"}))


def test_live_environment_start_raises_on_eff_launch_args() -> None:
    # Target-level `launchArgs` in the effective config is silently dropped unless guarded — the same
    # loud-fail rule that pre.launch_args already applies, extended to the target-level counterpart.
    eff = resolve(
        load_config(
            "targets:\n"
            "  s:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.x\n"
            "      launch:\n"
            "        args: [--test-mode]\n"
            "    runsOn: {ios: {kind: device}}\n"
        ),
        "s",
    )
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(eff, ResolvedPreconditions())


def test_live_environment_start_raises_on_eff_launch_env() -> None:
    eff = resolve(
        load_config(
            "targets:\n"
            "  s:\n"
            "    platform: ios\n"
            "    subject:\n"
            "      id: com.x\n"
            "      launch:\n"
            "        env: {MODE: test}\n"
            "    runsOn: {ios: {kind: device}}\n"
        ),
        "s",
    )
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(eff, ResolvedPreconditions())


def test_live_environment_start_raises_on_locale() -> None:
    # `locale` is passed to simctl on the local route; the live route has no simctl, so it fails
    # loudly rather than silently no-op'ing (determinism first — the same guard as erase/deeplink/etc.)
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(_live_eff(), ResolvedPreconditions(locale="ja_JP"))


def test_live_environment_start_closes_session_on_await_ready_failure(
    virtual_time: Callable[..., object],
) -> None:
    # The grid below never readies, so `await_ready` polls to its ten-second deadline.
    virtual_time(xcuitest_live_driver)

    # If `await_ready()` raises, the already-open WebDriver session must be closed — `launch_driver`
    # has no try/finally, and `pool.py` only wires teardown after `start()` succeeds, so a readiness
    # failure leaks the reserved cloud device's session without the fix.
    class _FailReadyGrid(_FakeGrid):
        def _route(self, method: str, path: str) -> tuple[int, Any]:
            if method == "GET" and path == "/status":
                return 200, {
                    "error": "not ready"
                }  # missing "value" key → WebDriverError immediately
            return super()._route(method, path)

    grid = _FailReadyGrid([])
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: grid)
    with pytest.raises(WebDriverError):
        env.start(_live_eff(), ResolvedPreconditions())
    assert grid.deleted is True  # session must be released even on await_ready failure


def test_live_environment_captures_video_is_false() -> None:
    # The live route has no simctl interval; `XcuitestLiveDriver.driver_interval` returns `None` for
    # every kind including "video". Inheriting `_DeviceEnvironment.captures_video() -> True` would
    # have `record` tag a scenario with `capture: [video]` that silently records nothing on replay.
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    assert env.captures_video() is False


def test_query_raises_webdriver_error_on_null_rect_coordinate() -> None:
    # If a grid returns `null` for a rect coordinate, `float(None)` in `_snapshot` would raise a
    # bare TypeError; the driver should surface it as WebDriverError (an infra failure, not a test
    # outcome), consistent with every other malformed-reply case in this module.
    grid = _FakeGrid(
        [
            {
                "id": "e1",
                "name": "btn",
                "label": "OK",
                "value": None,
                "type": "XCUIElementTypeButton",
                "enabled": "true",
                "selected": "false",
                "rect": {"x": None, "y": 0, "width": 10, "height": 10},
            }
        ]
    )
    client = WebDriverClient(grid)
    client.new_session({})
    with pytest.raises(WebDriverError):
        XcuitestLiveDriver(client, sleep=lambda _s: None).query()


def test_live_environment_has_no_device_catalog_and_no_device_control() -> None:
    # A remote grid has no simctl catalog to read and no simctl device control to hand the runner.
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    assert env.device_catalog() == {}
    assert env.controller(_live_eff()) is None


def test_live_environment_still_refuses_bajutsus_own_launch_keys() -> None:
    # `BAJUTSU_MOCKS` is not a setting, but the live route cannot pass it to the app, so the mocks a
    # scenario relies on must not be dropped silently.
    env = XcuitestLiveEnvironment("xcuitest", _ENDPOINT, transport_factory=lambda _e: _FakeGrid([]))
    with pytest.raises(base.UnsupportedAction):
        env.start(_live_eff(), ResolvedPreconditions(launch_env={"BAJUTSU_MOCKS": "[]"}))


class _StaleGrid(_FakeGrid):
    """A grid whose element `e1` answers 404 with *code* for its first *stale_reads* reads."""

    def __init__(self, elements: list[dict[str, Any]], *, stale_reads: int, code: str) -> None:
        super().__init__(elements)
        self._stale_reads = stale_reads
        self._code = code

    def _route(self, method: str, path: str) -> tuple[int, Any]:
        if "/element/e1/attribute/type" in path and self._stale_reads > 0:
            self._stale_reads -= 1
            return 404, {"value": {"error": self._code, "message": "gone"}}
        return super()._route(method, path)


_STALE_EL = {
    "id": "e1",
    "name": "btn",
    "label": "OK",
    "value": None,
    "type": "XCUIElementTypeButton",
    "enabled": "true",
    "selected": "false",
    "rect": _rect(0, 0, 10, 10),
}


@pytest.mark.parametrize("code", ["stale element reference", "no such element"])
def test_query_rereads_the_snapshot_when_an_element_goes_stale(code: str) -> None:
    client = WebDriverClient(_StaleGrid([_STALE_EL], stale_reads=2, code=code))
    client.new_session({})
    (el,) = XcuitestLiveDriver(client, sleep=lambda _s: None).query()
    assert el["identifier"] == "btn"


def test_query_stale_retry_is_bounded() -> None:
    client = WebDriverClient(
        _StaleGrid([_STALE_EL], stale_reads=99, code="stale element reference")
    )
    client.new_session({})
    with pytest.raises(WebDriverError, match="status=404"):
        XcuitestLiveDriver(client, sleep=lambda _s: None).query()


def test_query_does_not_retry_a_non_stale_error() -> None:
    grid = _StaleGrid([_STALE_EL], stale_reads=1, code="invalid session id")
    client = WebDriverClient(grid)
    client.new_session({})
    with pytest.raises(WebDriverError):
        XcuitestLiveDriver(client, sleep=lambda _s: None).query()


def test_query_stale_retry_backs_off_between_attempts() -> None:
    client = WebDriverClient(_StaleGrid([_STALE_EL], stale_reads=2, code="stale element reference"))
    client.new_session({})
    slept: list[float] = []
    XcuitestLiveDriver(client, sleep=slept.append).query()
    assert slept == [0.5]  # the first re-read is immediate; backoff starts at the second


def test_query_stale_retry_replaces_the_whole_snapshot() -> None:
    # The second element goes stale after the first was already read: the re-read must not keep the
    # first attempt's partial result, or `query()` would return `first` twice.
    first = {**_STALE_EL, "id": "e0", "name": "first"}
    second = {**_STALE_EL, "id": "e1", "name": "second"}
    client = WebDriverClient(_StaleGrid([first, second], stale_reads=1, code="no such element"))
    client.new_session({})
    els = XcuitestLiveDriver(client, sleep=lambda _s: None).query()
    assert [e["identifier"] for e in els] == ["first", "second"]
