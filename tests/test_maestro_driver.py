"""`MaestroDriver` over a fake transport: resolution, one flow per gesture, and the three outcomes."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from bajutsu.common.backend_cli import adb
from bajutsu.common.drivers import base
from bajutsu.common.drivers.adb import AdbDriver
from bajutsu.common.drivers.maestro import MaestroDriver, factory
from bajutsu.common.drivers.maestro.environment import MaestroEnvironment
from bajutsu.common.drivers.maestro.errors import (
    MaestroActUncertain,
    MaestroFlowFailed,
    MaestroTransportError,
    MaestroUnavailable,
)
from bajutsu.common.drivers.maestro.shell import ShellChannel
from bajutsu.common.platform_lifecycle.environments.android import AndroidEnvironment
from bajutsu.common.platform_lifecycle.factories import environment_for

if TYPE_CHECKING:
    from bajutsu.common.config import Effective

SERIAL = "emulator-5554"
APP = "com.bajutsu.showcase.android.compose"
FIXTURES = Path(__file__).parent / "fixtures" / "maestro"
HIERARCHY = (FIXTURES / "hierarchy.json").read_text(encoding="utf-8")


class _Transport:
    """Serves the step 0 hierarchy and records each flow; scripted failures pop off a queue."""

    def __init__(self, hierarchy: str = HIERARCHY) -> None:
        self.text = hierarchy
        self.flows: list[str] = []
        self.failures: list[Exception] = []
        self.read_failures: list[Exception] = []
        self.closes = 0

    def hierarchy(self) -> str:
        if self.read_failures:
            raise self.read_failures.pop(0)
        return self.text

    def run_flow(self, yaml_text: str, timeout: float) -> None:
        assert timeout > 0
        if self.failures:
            raise self.failures.pop(0)
        self.flows.append(yaml_text)

    def describe(self) -> str:
        return "2.13.0"

    def close(self) -> None:
        self.closes += 1


class _Shell(ShellChannel):
    def __init__(self, replies: dict[str, str] | None = None) -> None:
        self.calls: list[list[str]] = []
        self._replies = replies or {}
        super().__init__(SERIAL, run=self._run)

    def _run(self, argv: list[str]) -> str:
        self.calls.append(argv)
        line = " ".join(argv)
        return next((out for key, out in self._replies.items() if key in line), "")


def _driver(
    transport: _Transport | None = None, shell: _Shell | None = None
) -> tuple[MaestroDriver, _Transport, _Shell]:
    t = transport or _Transport()
    s = shell or _Shell()
    return MaestroDriver(SERIAL, t, s, package=APP), t, s


def _command(flow: str) -> object:
    header, _, body = flow.partition("\n---\n")
    assert yaml.safe_load(header) == {"appId": APP}
    (command,) = yaml.safe_load(body)
    return command


def test_query_maps_the_hierarchy() -> None:
    driver, _, _ = _driver()
    assert base.find_all(driver.query(), {"id": "log.count"})


def test_tap_resolves_in_the_base_layer_and_sends_one_flow_at_the_center() -> None:
    driver, transport, _ = _driver()
    driver.tap({"id": "log.count"})
    (flow,) = transport.flows
    # log.count's frame is (215, 652, 192, 126): its center is (311, 715).
    assert _command(flow) == {"tapOn": {"point": "311,715", "retryTapIfNoChange": False}}
    (record,) = driver.drain_actuations().records
    assert (record.gesture, record.target) == ("tap", "log.count")


def test_an_ambiguous_selector_fails_before_any_flow() -> None:
    driver, transport, _ = _driver()
    with pytest.raises(base.AmbiguousSelector):
        driver.tap({"label": "Log"})
    assert transport.flows == []


def test_a_missing_element_fails_before_any_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    driver, transport, _ = _driver()
    monkeypatch.setattr("time.sleep", lambda _s: None)
    with pytest.raises(base.ElementNotFound):
        driver._resolve({"id": "nope"}, timeout=0)
    assert transport.flows == []


def test_gestures_map_to_their_commands() -> None:
    driver, transport, _ = _driver()
    driver.double_tap({"id": "log.doubletap"})
    driver.long_press({"id": "log.longpress"}, 2.0)
    driver.tap_point((5, 6))
    driver.swipe((1, 2), (3, 4))
    driver.scroll((500, 1500), (500, 500))
    driver.back()
    driver.type_text("こんにちは")
    driver.delete_text(4)
    names = [next(iter(c)) if isinstance(c, dict) else c for c in map(_command, transport.flows)]
    assert names == [
        "doubleTapOn",
        "longPressOn",
        "tapOn",
        "swipe",
        "swipe",
        "back",
        "inputText",
        "eraseText",
    ]
    scroll = _command(transport.flows[4])
    assert isinstance(scroll, dict)
    # 1000 px at the adb pan speed of 550 px/s, so the pan leaves no fling behind (BE-0326).
    assert scroll["swipe"]["duration"] == 1818


def test_a_request_that_never_left_is_retried_once_on_a_fresh_transport() -> None:
    driver, transport, _ = _driver()
    transport.failures.append(MaestroTransportError("spawn failed"))
    driver.tap_point((1, 1))
    assert len(transport.flows) == 1
    assert transport.closes == 1


def test_a_second_transport_failure_is_a_device_error() -> None:
    driver, transport, _ = _driver()
    transport.failures += [MaestroTransportError("a"), MaestroTransportError("b")]
    with pytest.raises(adb.DeviceError, match="failed twice"):
        driver.tap_point((1, 1))


def test_an_uncertain_request_is_logged_and_never_resent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    driver, transport, _ = _driver()
    transport.failures.append(MaestroActUncertain("no reply"))
    with caplog.at_level(logging.WARNING, logger="bajutsu.common.drivers.maestro"):
        driver.tap_point((1, 1))
    assert transport.flows == []
    assert "treating it as landed" in caplog.text


def test_a_failed_flow_fails_the_step() -> None:
    driver, transport, _ = _driver()
    transport.failures.append(MaestroFlowFailed("maestro flow failed: x"))
    with pytest.raises(base.SelectorError, match="flow failed"):
        driver.tap_point((1, 1))


def test_a_read_retries_once_and_an_unreadable_one_is_empty() -> None:
    driver, transport, _ = _driver()
    transport.read_failures.append(MaestroTransportError("eof"))
    assert driver.query()
    assert transport.closes == 1
    driver2, _, _ = _driver(_Transport("garbage"))
    assert driver2._describe() == []


def test_keys_and_chords_go_through_the_side_channel() -> None:
    driver, transport, shell = _driver()
    driver.press_key("Enter", 3)
    driver.select_all({"id": "log.note"})
    driver.copy_selection({"id": "log.note"})
    driver.paste({"id": "log.note"})
    lines = [" ".join(c[3:]) for c in shell.calls]
    assert lines == [
        "shell input keyevent 66 66 66",
        "shell input keycombination 113 29",
        "shell input keycombination 113 31",
        "shell input keycombination 113 50",
    ]
    assert len(transport.flows) == 2  # the focusing taps of select_all and paste


def test_an_unknown_key_is_unsupported() -> None:
    driver, _, _ = _driver()
    with pytest.raises(base.UnsupportedAction):
        driver.press_key("F13", 1)


def test_open_url_and_app_switching_use_am_start() -> None:
    shell = _Shell(
        {
            "am start -W --activity-single-top": "Status: ok\n",
            "resolve-activity": "com.other/.Main\n",
            "dumpsys activity": (
                "  topResumedActivity=ActivityRecord{1 u0 com.other/.Main t1}\n"
                f"  ResumedActivity: ActivityRecord{{2 u0 {APP}/.Main t2}}\n"
            ),
        }
    )
    driver, transport, _ = _driver(shell=shell)
    driver.open_url("https://example.com/a?b=1")
    driver.enter_app("com.other")
    assert driver.app_id == "com.other"
    driver.tap_point((1, 1))
    assert yaml.safe_load(transport.flows[0].partition("\n---\n")[0]) == {"appId": "com.other"}
    driver.leave_app()
    assert driver.app_id == APP
    with pytest.raises(base.UnsupportedAction):
        driver.leave_app()


def test_open_url_reports_androids_refusal() -> None:
    shell = _Shell({"am start -W": "Error: Activity not started, unable to resolve Intent\n"})
    driver, _, _ = _driver(shell=shell)
    with pytest.raises(base.SelectorError, match="did not receive"):
        driver.open_url("weird://x")


def test_entering_an_app_without_a_launcher_fails() -> None:
    driver, _, _ = _driver()
    with pytest.raises(base.ElementNotFound, match="no launcher"):
        driver.enter_app("com.absent")


def test_an_app_that_never_comes_forward_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    import bajutsu.common.drivers.maestro.maestro_driver as module

    monkeypatch.setattr(module, "_APP_FRONT_TIMEOUT_S", 0.05)
    shell = _Shell({"resolve-activity": "com.other/.Main\n", "dumpsys activity": "nothing"})
    driver, _, _ = _driver(shell=shell)
    with pytest.raises(base.ElementNotFound, match="foreground"):
        driver.enter_app("com.other")


def test_viewport_comes_from_wm_size() -> None:
    driver, _, shell = _driver(shell=_Shell({"wm size": "Physical size: 1080x2400\n"}))
    assert driver.viewport() == (1080.0, 2400.0)
    driver.viewport()
    assert len(shell.calls) == 1


def test_is_tappable_reads_the_tree() -> None:
    driver, _, _ = _driver()
    assert driver.is_tappable({"id": "log.count"})
    assert not driver.is_tappable({"id": "absent"})
    assert driver.wait_for({"id": "log.count"})


@pytest.mark.parametrize(
    "call",
    [
        lambda d: d.goto("/x"),
        lambda d: d.set_viewport(1, 2, 1.0),
        lambda d: d.pinch({"id": "x"}, 2.0),
        lambda d: d.rotate({"id": "x"}, 1.0),
        lambda d: d.select_option({"id": "x"}, "a"),
        lambda d: d.read_attributes([]),
        lambda d: d.query_css([]),
        lambda d: d.set_picker_value({"id": "x"}, "a"),
        lambda d: d.select_photos([0], timeout=1.0),
        lambda d: d.handle_system_alert({"label": "OK"}, 1.0),
    ],
)
def test_actions_without_a_route_are_unsupported(call: object) -> None:
    driver, transport, _ = _driver()
    with pytest.raises(base.UnsupportedAction):
        call(driver)  # type: ignore[operator]
    assert transport.flows == []


def test_the_opportunistic_reads_are_inert() -> None:
    driver, _, _ = _driver()
    assert driver.system_alert_labels() == []
    assert driver.dismiss_blocking_tip() is False
    assert driver.notification_banner_frame() is None


def test_capabilities_equal_the_declared_constant_and_drop_the_unrouted_tokens() -> None:
    driver, _, _ = _driver()
    assert driver.capabilities() == set(MaestroDriver.CAPABILITIES)
    # The adb set minus the unrouted tokens, exactly: pinned so a capability added to `adb`
    # cannot skip `maestro` while this constant's comment and the docs still claim the relation.
    assert (
        frozenset(
            {
                base.Capability.PICKER_WHEEL,
                base.Capability.RENDER_GRID,
                base.Capability.MULTI_TOUCH,
                base.Capability.SELECT_PHOTOS,
                base.Capability.DEVICE_GROUP,
                base.Capability.HANDLE_NOTIFICATION_BANNER,
                base.Capability.APP_TRACE,
            }
        )
        == AdbDriver.CAPABILITIES - MaestroDriver.CAPABILITIES
    )
    assert not MaestroDriver.CAPABILITIES - AdbDriver.CAPABILITIES
    assert base.PRESS_KEY_CAPABILITIES <= MaestroDriver.CAPABILITIES


def _environment_with(driver: MaestroDriver) -> MaestroEnvironment:
    env = environment_for("maestro", SERIAL)
    assert isinstance(env, MaestroEnvironment)
    env._drivers = {APP: driver}
    env._primary_driver = driver
    return env


def test_teardown_closes_each_maestro_driver_once_then_runs_the_parent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    driver, transport, _ = _driver()
    env = _environment_with(driver)
    parent: list[base.Driver] = []
    monkeypatch.setattr(AndroidEnvironment, "teardown", lambda _self, d, _eff: parent.append(d))
    env.teardown(driver, cast("Effective", None))
    assert transport.closes == 1
    assert parent == [driver]


def test_teardown_runs_the_parent_even_when_close_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Failing(_Transport):
        def close(self) -> None:
            super().close()
            raise RuntimeError("transport gone")

    driver, transport, _ = _driver(_Failing())
    env = _environment_with(driver)
    parent: list[base.Driver] = []
    monkeypatch.setattr(AndroidEnvironment, "teardown", lambda _self, d, _eff: parent.append(d))
    with pytest.raises(RuntimeError, match="transport gone"):
        env.teardown(driver, cast("Effective", None))
    assert transport.closes == 1
    assert parent == [driver]


def test_version_close_and_screenshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    driver, transport, _ = _driver()
    assert driver.maestro_version() == "2.13.0"
    driver.close()
    assert transport.closes == 1
    shots: list[str] = []
    monkeypatch.setattr(ShellChannel, "screenshot", lambda self, path: shots.append(path))
    driver.screenshot(str(tmp_path / "s.png"))
    assert shots == [str(tmp_path / "s.png")]


def test_driver_intervals_record_over_adb(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from bajutsu.common.evidence import intervals

    started: list[str] = []
    monkeypatch.setattr(intervals, "start_screenrecord", lambda *a, **k: started.append("video"))
    monkeypatch.setattr(intervals, "start_logcat", lambda *a, **k: started.append("log"))
    driver, _, _ = _driver()
    driver.driver_interval("video", tmp_path / "v.mp4")
    driver.driver_interval("deviceLog", tmp_path / "l.txt")
    assert driver.driver_interval("appTrace", tmp_path / "t.txt") is None
    assert started == ["video", "log"]


def test_the_transport_variable_picks_mcp_by_default() -> None:
    assert factory.transport_kind({}) == "mcp"
    assert factory.transport_kind({"BAJUTSU_MAESTRO_TRANSPORT": " CLI "}) == "cli"
    with pytest.raises(MaestroUnavailable, match="BAJUTSU_MAESTRO_TRANSPORT"):
        factory.transport_kind({"BAJUTSU_MAESTRO_TRANSPORT": "grpc"})


@pytest.mark.parametrize(("kind", "cls"), [("mcp", "McpTransport"), ("cli", "CliTransport")])
def test_the_factory_builds_the_selected_transport(
    monkeypatch: pytest.MonkeyPatch, kind: str, cls: str
) -> None:
    monkeypatch.setenv("BAJUTSU_MAESTRO_TRANSPORT", kind)
    monkeypatch.setattr(factory, "require_ready", lambda serial: "/bin/maestro")
    driver = factory.make_maestro_driver(SERIAL, package=APP)
    assert type(driver._transport).__name__ == cls
    assert driver.app_id == APP
