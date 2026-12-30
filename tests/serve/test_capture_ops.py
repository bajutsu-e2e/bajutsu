"""Tests for the capture operations layer (BE-0012, PR 2).

Operations-level tests with a FakeDriver injected — no HTTP, no Simulator.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _shared import project

from bajutsu.common.config import Effective, IosConfig
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.scenario import Redact
from bajutsu.serve import operations as ops
from bajutsu.serve.state import ServeState


def _screen() -> list[base.Element]:
    """A small fake screen with distinct elements for testing."""
    return [
        {
            "identifier": None,
            "label": None,
            "traits": ["window"],
            "value": None,
            "frame": (0.0, 0.0, 320.0, 568.0),
            "nativeZ": None,
        },
        {
            "identifier": "auth.email",
            "label": "Email",
            "traits": ["textField"],
            "value": None,
            "frame": (20.0, 100.0, 280.0, 30.0),
            "nativeZ": None,
        },
        {
            "identifier": "auth.password",
            "label": "Password",
            "traits": ["textField"],
            "value": None,
            "frame": (20.0, 150.0, 280.0, 30.0),
            "nativeZ": None,
        },
        {
            "identifier": "auth.submit",
            "label": "Login",
            "traits": ["button"],
            "value": None,
            "frame": (100.0, 220.0, 120.0, 44.0),
            "nativeZ": None,
        },
    ]


def _state_with_config(tmp_path: Path) -> ServeState:
    """Build a ServeState with a bound config (needed for capture operations)."""
    scn_dir, cfg, runs = project(tmp_path)
    return ServeState(runs_dir=runs, config=cfg, scenarios_dir=scn_dir, cwd=tmp_path)


# ---------------------------------------------------------------------------
# start_capture
# ---------------------------------------------------------------------------


def test_start_capture_opens_session(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    screen = _screen()
    driver = FakeDriver(screen)

    payload, status = ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )
    assert status == 200
    assert payload["ok"] is True
    assert state.capture is not None
    assert state.capture.target == "demo"
    assert len(state.capture.elements) == len(screen)


def test_start_capture_rejects_second_session(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())

    ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )
    payload, status = ops.start_capture(
        state,
        {"target": "demo"},
        driver_factory=lambda _e, _b, _u: (FakeDriver(_screen()), lambda: None),
    )
    assert status == 409
    assert "already active" in payload["error"]


def test_start_capture_rejects_a_start_racing_the_bring_up(tmp_path: Path) -> None:
    """A second start arriving while the first driver is still coming up gets 409 (issue 3051).

    Without the reservation both starts pass the `capture is None` check, both bring up a driver,
    and the overwritten session's teardown never runs.
    """
    state = _state_with_config(tmp_path)
    first_driver = FakeDriver(_screen())
    in_bring_up = threading.Event()
    release = threading.Event()
    second_factory_calls: list[None] = []
    results: list[tuple[Any, int]] = []

    def slow_factory(
        _e: Effective, _b: list[str], _u: str | None
    ) -> tuple[base.Driver, Callable[[], None]]:
        in_bring_up.set()
        assert release.wait(timeout=10)
        return first_driver, lambda: None

    def second_factory(
        _e: Effective, _b: list[str], _u: str | None
    ) -> tuple[base.Driver, Callable[[], None]]:
        second_factory_calls.append(None)
        return FakeDriver(_screen()), lambda: None

    first = threading.Thread(
        target=lambda: results.append(
            ops.start_capture(state, {"target": "demo"}, driver_factory=slow_factory)
        )
    )
    first.start()
    try:
        assert in_bring_up.wait(timeout=10)
        payload, status = ops.start_capture(
            state, {"target": "demo"}, driver_factory=second_factory
        )
    finally:
        release.set()
        first.join(timeout=10)

    assert status == 409
    assert "already active" in payload["error"]
    assert second_factory_calls == []
    assert results[0][1] == 200
    assert state.capture is not None
    assert state.capture.driver is first_driver


def test_start_capture_failed_bring_up_frees_the_slot(tmp_path: Path) -> None:
    """A start whose bring-up raises must not leave the slot reserved (issue 3051)."""
    state = _state_with_config(tmp_path)

    def failing_factory(
        _e: Effective, _b: list[str], _u: str | None
    ) -> tuple[base.Driver, Callable[[], None]]:
        raise RuntimeError("runner did not start")

    with pytest.raises(RuntimeError, match="runner did not start"):
        ops.start_capture(state, {"target": "demo"}, driver_factory=failing_factory)

    _payload, status = ops.start_capture(
        state,
        {"target": "demo"},
        driver_factory=lambda _e, _b, _u: (FakeDriver(_screen()), lambda: None),
    )
    assert status == 200


def test_start_capture_requires_config(tmp_path: Path) -> None:
    state = ServeState(runs_dir=tmp_path / "runs", config=None)
    payload, status = ops.start_capture(state, {"target": "demo"})
    assert status == 400
    assert "config" in payload["error"]


def _ios_state(tmp_path: Path) -> ServeState:
    """A ServeState whose `ios` target declares `backend: [ios]` (BE-0267)."""
    scn_dir = tmp_path / "scenarios"
    scn_dir.mkdir()
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  ios:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.ios}}\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
            "  xcuitest_only:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.x}}\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
        ),
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    return ServeState(runs_dir=runs, config=cfg, scenarios_dir=scn_dir, cwd=tmp_path)


def _tuple_factory(seen: list[str]) -> object:
    """A recording factory that resolves the backends list the way the default factory does."""
    from bajutsu.common import backends

    def factory(_eff: object, backends_list: list[str], _udid: str) -> tuple[FakeDriver, object]:
        seen.append(backends.select_actuator_cost_first(backends_list, available=lambda a: True))
        return FakeDriver(_screen()), (lambda: None)

    return factory


def test_start_capture_ios_target_resolves_to_xcuitest(tmp_path: Path) -> None:
    # A `[ios]` target selects XCUITest — the sole iOS actuator (BE-0290).
    seen: list[str] = []
    state = _ios_state(tmp_path)
    _payload, status = ops.start_capture(
        state, {"target": "ios"}, driver_factory=_tuple_factory(seen)
    )
    assert status == 200
    assert seen == ["xcuitest"]


def test_start_capture_single_actuator_target_unchanged(tmp_path: Path) -> None:
    # A target names one platform (BE-0452), so the factory receives that platform as its backend.
    seen: list[list[str]] = []

    def factory(_eff: object, backends_list: list[str], _udid: str) -> tuple[FakeDriver, object]:
        seen.append(backends_list)
        return FakeDriver(_screen()), (lambda: None)

    state = _ios_state(tmp_path)
    _payload, status = ops.start_capture(state, {"target": "xcuitest_only"}, driver_factory=factory)
    assert status == 200
    assert seen == [["ios"]]


def test_start_capture_explicit_body_backend_wins(tmp_path: Path) -> None:
    # An explicit `backend` in the request body is passed through as a single-element list,
    # overriding the target's own `[ios]` config — the `[backend] if backend else ...` TRUE
    # branch (BE-0267) that target-driven tests never reach.
    seen: list[list[str]] = []

    def factory(_eff: object, backends_list: list[str], _udid: str) -> tuple[FakeDriver, object]:
        seen.append(backends_list)
        return FakeDriver(_screen()), (lambda: None)

    state = _ios_state(tmp_path)
    _payload, status = ops.start_capture(
        state, {"target": "ios", "backend": "xcuitest"}, driver_factory=factory
    )
    assert status == 200
    assert seen == [["xcuitest"]]


def test_start_capture_explicit_alias_backend_resolves(tmp_path: Path) -> None:
    # An explicit alias like `backend: "ios"` still goes through the selector, not a raw passthrough:
    # the override branch hands the factory `["ios"]`, which resolves to XCUITest (BE-0267, BE-0290).
    seen: list[str] = []
    state = _ios_state(tmp_path)
    _payload, status = ops.start_capture(
        state, {"target": "xcuitest_only", "backend": "ios"}, driver_factory=_tuple_factory(seen)
    )
    assert status == 200
    assert seen == ["xcuitest"]


def test_start_capture_rebases_app_path_against_state_cwd(tmp_path: Path) -> None:
    # A relative `appPath` is copied verbatim by `resolve()`; start_capture must rebase it against
    # `state.binding.cwd` (an uploaded bundle's root, a Git checkout root, or a local config's own directory,
    # BE-0063/BE-0073/BE-0242) before handing the Effective to the driver factory — otherwise an
    # uploaded config's `appPath` resolves against wherever `bajutsu serve` happens to be running from
    # instead of the bundle, and iOS bring-up fails with "subject.path not found".
    bundle = tmp_path / "bundle"
    scn_dir = bundle / "scenarios"
    scn_dir.mkdir(parents=True)
    app_dir = bundle / "app" / "MyApp.app"
    app_dir.mkdir(parents=True)
    cfg = bundle / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.demo, path: app/MyApp.app}}\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
        ),
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    state = ServeState(runs_dir=runs, config=cfg, cwd=bundle)

    seen: list[Effective] = []

    def factory(eff: Effective, _b: list[str], _u: str) -> tuple[FakeDriver, object]:
        seen.append(eff)
        return FakeDriver(_screen()), (lambda: None)

    _payload, status = ops.start_capture(state, {"target": "demo"}, driver_factory=factory)
    assert status == 200
    ios = seen[0].platform_config
    assert isinstance(ios, IosConfig)
    assert ios.app_path == str(app_dir)


def test_start_capture_tears_down_runner_when_bring_up_fails(tmp_path: Path) -> None:
    # BE-0290: if the driver's query/screenshot raises before the session is stored (a real failure
    # mode for a freshly-launched XCUITest runner), teardown must still run so the runner subprocess
    # is not leaked — the session never took ownership. Mirrors enrich.py's try/finally guard.
    state = _state_with_config(tmp_path)
    torn: list[bool] = []

    class _BoomDriver:
        def query(self) -> list[base.Element]:
            raise RuntimeError("runner boom")

    def factory(_eff: object, _b: list[str], _u: str) -> tuple[object, object]:
        return _BoomDriver(), (lambda: torn.append(True))

    with pytest.raises(RuntimeError, match="runner boom"):
        ops.start_capture(state, {"target": "demo"}, driver_factory=factory)
    assert torn == [True]  # the runner was torn down
    assert state.capture is None  # no session left behind


# ---------------------------------------------------------------------------
# mark_capture — tap
# ---------------------------------------------------------------------------


def test_mark_tap_resolves_and_actuates(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    screen = _screen()
    driver = FakeDriver(screen)
    ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )

    payload, status = ops.mark_capture(
        state,
        {
            "kind": "tap",
            "point": [0.5, 0.41],  # inside auth.submit (100-220, 220-264 on 320x568)
        },
    )
    assert status == 200
    assert payload.get("refused") is None
    assert payload["selector"]["id"] == "auth.submit"
    assert payload["rung"] == "id"
    assert state.capture is not None
    assert len(state.capture.steps) == 1
    assert ("tap", {"id": "auth.submit"}) in driver.actions


def test_mark_tap_ambiguous_returns_feedback(tmp_path: Path) -> None:
    dup_screen: list[base.Element] = [
        {
            "identifier": "dup",
            "label": "A",
            "traits": ["button"],
            "value": None,
            "frame": (10.0, 10.0, 80.0, 44.0),
            "nativeZ": None,
        },
        {
            "identifier": "dup",
            "label": "B",
            "traits": ["button"],
            "value": None,
            "frame": (10.0, 60.0, 80.0, 44.0),
            "nativeZ": None,
        },
    ]
    state = _state_with_config(tmp_path)
    driver = FakeDriver(dup_screen)
    ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )

    payload, status = ops.mark_capture(state, {"kind": "tap", "point": [0.5, 0.3]})
    assert status == 200
    assert payload.get("ambiguity") is not None
    assert state.capture is not None
    assert len(state.capture.steps) == 0


def test_mark_tap_not_tappable_returns_a_clean_error_not_a_crash(tmp_path: Path) -> None:
    # A resolved-but-covered point (a toast, an animating sheet, appearing between the click and
    # the real device/browser tap) now raises `ElementNotTappable` from the driver — this must
    # surface as a clean, structured error response, not an uncaught exception the route's generic
    # handler would otherwise turn into an opaque 500.
    class _CoveredDriver(FakeDriver):
        def tap(
            self,
            sel: base.Selector,
            *,
            timeout: float | None = None,
        ) -> None:
            raise base.ElementNotTappable(
                f"element resolved but covered by another element: {sel!r}"
            )

    state = _state_with_config(tmp_path)
    driver = _CoveredDriver(_screen())
    ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )

    payload, status = ops.mark_capture(
        state,
        {"kind": "tap", "point": [0.5, 0.41]},  # inside auth.submit
    )
    assert status == 409
    assert "covered by another element" in payload["error"]
    assert state.capture is not None
    assert len(state.capture.steps) == 0  # never recorded as a captured step


def test_mark_capture_no_session(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    payload, status = ops.mark_capture(state, {"kind": "tap", "point": [0.5, 0.5]})
    assert status == 400
    assert "no active" in payload["error"]


# ---------------------------------------------------------------------------
# mark_capture — type with redaction
# ---------------------------------------------------------------------------


def test_mark_type_with_redaction(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    screen = _screen()
    driver = FakeDriver(screen)
    ops.start_capture(
        state,
        {"target": "demo"},
        driver_factory=lambda _e, _b, _u: (driver, lambda: None),
        redactor=Redactor(Redact(fields=["password"]), values=["s3cret"]),
    )

    _payload, status = ops.mark_capture(
        state,
        {
            "kind": "type",
            "point": [0.5, 0.29],  # inside auth.password (20-300, 150-180 on 320x568)
            "text": "s3cret",
        },
    )
    assert status == 200
    assert state.capture is not None
    assert len(state.capture.steps) >= 1
    type_step = state.capture.steps[-1]
    assert type_step.type is not None
    assert type_step.type.text == "[REDACTED]"


# ---------------------------------------------------------------------------
# finish_capture
# ---------------------------------------------------------------------------


def test_finish_saves_yaml(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    screen = _screen()
    driver = FakeDriver(screen)
    ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )

    # Mark two taps
    ops.mark_capture(state, {"kind": "tap", "point": [0.3, 0.2]})  # auth.email
    ops.mark_capture(state, {"kind": "tap", "point": [0.5, 0.41]})  # auth.submit

    payload, status = ops.finish_capture(state, {"target": "demo"})
    assert status == 200
    assert payload["ok"] is True
    assert payload.get("path") is not None
    assert state.capture is None  # session cleared


def test_finish_capture_tears_down_runner_when_save_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BE-0290: finish_capture serializes + saves the scenario (disk / object-storage I/O that can
    # raise) before dropping the session. A save failure must still stop the runner and clear
    # state.capture — otherwise the runner leaks and the orphaned session blocks the next capture.
    state = _state_with_config(tmp_path)
    torn: list[bool] = []
    ops.start_capture(
        state,
        {"target": "demo"},
        driver_factory=lambda _e, _b, _u: (FakeDriver(_screen()), lambda: torn.append(True)),
    )

    assert ops.mark_capture(state, {"kind": "tap", "point": [0.5, 0.41]})[1] == 200

    def boom(_scenarios: object) -> str:
        raise OSError("disk full")

    monkeypatch.setattr("bajutsu.common.scenario.serialize.dump_scenario_file", boom)
    with pytest.raises(OSError, match="disk full"):
        ops.finish_capture(state, {"target": "demo"})
    assert torn == [True]  # runner torn down despite the save failure
    assert state.capture is None  # session not left orphaned


def test_finish_capture_with_no_steps_saves_nothing(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    torn: list[bool] = []
    ops.start_capture(
        state,
        {"target": "demo"},
        driver_factory=lambda _e, _b, _u: (FakeDriver(_screen()), lambda: torn.append(True)),
    )
    payload, status = ops.finish_capture(state, {"target": "demo"})
    assert status == 400 and "no steps were captured" in payload["error"]
    assert torn == [True] and state.capture is None
    assert not list(tmp_path.rglob("captured*.yaml"))


def test_finish_capture_no_session(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    payload, status = ops.finish_capture(state, {})
    assert status == 400
    assert "no active" in payload["error"]


def test_finish_capture_rejects_another_users_session(tmp_path: Path) -> None:
    # Finishing ends the session and saves its steps, so it is the owner's alone, like mark and
    # close: a refused caller leaves the session, its runner, and its steps untouched.
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())
    torn_down: list[bool] = []
    ops.start_capture(
        state,
        {"target": "demo"},
        actor="alice",
        driver_factory=lambda _e, _b, _u: (driver, lambda: torn_down.append(True)),
    )
    ops.mark_capture(state, {"point": [0.5, 0.41], "kind": "tap"}, actor="alice")
    session = state.capture
    assert session is not None
    steps_before = list(session.steps)
    assert steps_before

    payload, status = ops.finish_capture(state, {}, actor="bob")
    assert status == 403
    assert "another user" in payload["error"]
    assert state.capture is session
    assert session.steps == steps_before
    assert torn_down == []

    payload, status = ops.finish_capture(state, {}, actor="alice")
    assert status == 200
    assert torn_down == [True]
    assert state.capture is None


# ---------------------------------------------------------------------------
# resolve_capture_pick — live step-picking for the Edit editor (BE-0262)
# ---------------------------------------------------------------------------


def test_resolve_pick_returns_selector_without_side_effects(tmp_path: Path) -> None:
    # The Edit picker resolves a screen click against the live tree, mirroring mark's resolution —
    # but it is pure: it neither actuates the driver nor appends a step (the human Applies the
    # returned selector to the YAML). This is what keeps the live path off the verdict path.
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())
    ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )
    before = list(driver.actions)  # start already took the initial screenshot

    payload, status = ops.resolve_capture_pick(
        state,
        {"point": [0.5, 0.41]},  # inside auth.submit
    )
    assert status == 200
    assert payload["selector"]["id"] == "auth.submit"
    assert payload["rung"] == "id"
    assert state.capture is not None
    assert state.capture.steps == []  # no step appended
    assert driver.actions == before  # resolve drove nothing — no tap, no re-screenshot


def test_resolve_pick_ambiguous_returns_feedback(tmp_path: Path) -> None:
    dup_screen: list[base.Element] = [
        {
            "identifier": "dup",
            "label": "A",
            "traits": ["button"],
            "value": None,
            "frame": (10.0, 10.0, 80.0, 44.0),
            "nativeZ": None,
        },
        {
            "identifier": "dup",
            "label": "B",
            "traits": ["button"],
            "value": None,
            "frame": (10.0, 60.0, 80.0, 44.0),
            "nativeZ": None,
        },
    ]
    state = _state_with_config(tmp_path)
    driver = FakeDriver(dup_screen)
    ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )

    payload, status = ops.resolve_capture_pick(state, {"point": [0.5, 0.3]})
    assert status == 200
    assert payload.get("ambiguity") is not None
    assert state.capture is not None
    assert state.capture.steps == []


def test_resolve_pick_no_session(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    payload, status = ops.resolve_capture_pick(state, {"point": [0.5, 0.5]})
    assert status == 400
    assert "no active" in payload["error"]


def test_resolve_pick_rejects_another_users_session(tmp_path: Path) -> None:
    # Per-actor ownership (BE-0012) reused for the live Edit session (BE-0262 Unit 4): one user's
    # live session cannot be driven by another.
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())
    ops.start_capture(
        state,
        {"target": "demo"},
        actor="alice",
        driver_factory=lambda _e, _b, _u: (driver, lambda: None),
    )
    payload, status = ops.resolve_capture_pick(state, {"point": [0.5, 0.41]}, actor="bob")
    assert status == 403
    assert "another user" in payload["error"]


# ---------------------------------------------------------------------------
# close_capture — end a live session without saving a scenario (BE-0262)
# ---------------------------------------------------------------------------


def test_close_capture_tears_down_without_saving(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())
    ops.start_capture(
        state, {"target": "demo"}, driver_factory=lambda _e, _b, _u: (driver, lambda: None)
    )

    payload, status = ops.close_capture(state, {})
    assert status == 200
    assert payload["ok"] is True
    assert state.capture is None


def test_close_capture_no_session(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    payload, status = ops.close_capture(state, {})
    assert status == 400
    assert "no active" in payload["error"]


def test_close_capture_rejects_another_users_session(tmp_path: Path) -> None:
    state = _state_with_config(tmp_path)
    driver = FakeDriver(_screen())
    ops.start_capture(
        state,
        {"target": "demo"},
        actor="alice",
        driver_factory=lambda _e, _b, _u: (driver, lambda: None),
    )
    payload, status = ops.close_capture(state, {}, actor="bob")
    assert status == 403
    assert "another user" in payload["error"]
    assert state.capture is not None  # ownership check keeps the other user's session intact
