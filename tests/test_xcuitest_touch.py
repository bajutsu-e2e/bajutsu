"""The dropped-touch monitor and the driver's re-issue (BE-0462).

The log lines below are the shape `log stream --style ndjson` prints on a Simulator, reduced to the
fields the parser reads, with the `backboardd` messages as the CI recordings captured them.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from _fakes.touch_monitor import FakeTouchMonitor, stub_touch_monitor

from bajutsu.analysis.trace import _actuation_summary
from bajutsu.common.backend_cli import simctl
from bajutsu.common.drivers import base
from bajutsu.common.drivers.actuation import Actuation, ActuationLog
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.xcuitest import (
    TouchMonitor,
    TouchMonitorError,
    XcuitestChannelError,
    XcuitestDriver,
    _decode,
    _parse_drain_fold,
    _Reply,
)
from bajutsu.common.drivers.xcuitest.touch_log import TouchLog, TouchVerdict
from bajutsu.common.drivers.xcuitest.touch_monitor import stream_command
from bajutsu.common.orchestrator.types import AlertEvent, drain_interruptions
from bajutsu.common.orchestrator.waits import wait_for_system_alert
from bajutsu.common.orchestrator.waits._functions import _policy_answered_alert
from bajutsu.common.platform_lifecycle.environments.xcuitest import xcuitest_environment
from bajutsu.common.report.rows import _actuation_rows

SKIPPING = "didn't see a previous touch down or range-in event for pathIndex:2; skipping event"


def _line(second: float, message: str, *, process: str = "BajutsuRunnerUITests-Runner") -> str:
    return json.dumps(
        {
            "timestamp": f"2026-12-07 10:00:{second:09.6f}+0000",
            "processImagePath": f"/some/where/{process}",
            "subsystem": "" if process == "backboardd" else "bajutsu.runner",
            "eventMessage": message,
        }
    )


def _marker(second: float, kind: str, key: str = "ab12/1") -> str:
    return _line(second, f"bajutsu.synthesis {kind} {key}")


def _backboardd(second: float, message: str) -> str:
    return _line(second, message, process="backboardd")


def _log(*lines: str) -> TouchLog:
    log = TouchLog()
    for line in lines:
        log.feed(line)
    return log


def test_a_skipped_event_inside_the_window_is_a_drop() -> None:
    log = _log(
        _marker(1, "begin"),
        _backboardd(1.2, "*** unknown digitizer <BKIOHIDService>"),
        _backboardd(1.3, SKIPPING),
        _marker(2, "end"),
        _marker(2.1, "fence"),
    )
    assert log.verdict("ab12/1") == "dropped"


@pytest.mark.parametrize(
    "message",
    [
        "*** unknown digitizer <BKIOHIDService>",
        "ignoring digitizer event for display <main> from unsupported service: (<BKIOHIDService>)",
    ],
)
def test_a_neighbouring_message_without_a_skipped_event_is_delivered(message: str) -> None:
    # One CI touch logged `unknown digitizer` and still reached the app in full.
    log = _log(
        _marker(1, "begin"), _backboardd(1.2, message), _marker(2, "end"), _marker(2.1, "fence")
    )
    assert log.verdict("ab12/1") == "delivered"


def test_a_drop_outside_the_window_is_not_this_touch() -> None:
    log = _log(
        _backboardd(0.5, SKIPPING),
        _marker(1, "begin"),
        _marker(2, "end"),
        _marker(2.1, "fence"),
        _backboardd(2.5, SKIPPING),
    )
    assert log.verdict("ab12/1") == "delivered"


def test_a_drop_belongs_to_the_innermost_window() -> None:
    log = _log(
        _marker(1, "begin"),
        _marker(2, "begin", "ab12/2"),
        _backboardd(2.5, SKIPPING),
        _marker(3, "end", "ab12/2"),
        _marker(3.1, "fence", "ab12/2"),
        _marker(4, "end"),
        _marker(4.1, "fence"),
    )
    assert log.verdict("ab12/2") == "dropped"
    assert log.verdict("ab12/1") == "delivered"


def test_a_window_without_its_fence_is_unverified() -> None:
    log = _log(_marker(1, "begin"), _marker(2, "end"))
    assert not log.wait_settled("ab12/1", 0)
    assert log.verdict("ab12/1") == "unverified"
    assert log.verdict("ab12/9") == "unverified"


def test_an_aborted_window_settles_at_once() -> None:
    log = _log(_marker(1, "begin"), _marker(2, "abort"))
    assert log.wait_settled("ab12/1", 0)
    assert log.verdict("ab12/1") == "unverified"


def test_lines_that_are_not_events_are_ignored() -> None:
    log = _log("not json", json.dumps({"finished": 1}), json.dumps([1]))
    assert not log.wait_serving(0)


# Spawning a Python child can be slow on a loaded host, so attaching gets a generous bound of its
# own while each test keeps the short verdict bound it exercises.
_ATTACH = 60.0


def _stream(*lines: str) -> list[str]:
    """A stand-in `log stream`: the preamble, then *lines*, then it idles."""
    script = [
        "import sys, time",
        "print('Filtering the log data using ...', flush=True)",
        *(f"print({line!r}, flush=True)" for line in lines),
        "time.sleep(30)",
    ]
    return [sys.executable, "-c", "\n".join(script)]


def test_the_monitor_judges_a_touch_from_its_stream() -> None:
    monitor = TouchMonitor(
        _stream(
            _line(0, "bajutsu.synthesis serving ab12"),
            _marker(1, "begin"),
            _backboardd(1.5, SKIPPING),
            _marker(2, "end"),
            _marker(2.1, "fence"),
        ),
        bound=10,
        attach_bound=_ATTACH,
    )
    monitor.start()
    try:
        monitor.await_serving()
        assert monitor.verdict("ab12/1") == "dropped"
        assert monitor.alive
    finally:
        monitor.stop()
    assert not monitor.alive


def test_the_journal_keeps_what_the_stream_delivered_and_the_verdict(tmp_path: Path) -> None:
    journal = tmp_path / "touch.log"
    lost = "log: Messages dropped during live streaming"
    monitor = TouchMonitor(
        _stream(
            _marker(1, "begin"),
            _backboardd(1.2, "init: an ordinary touch line"),
            _backboardd(1.5, SKIPPING),
            lost,
            _marker(2, "end"),
            _marker(2.1, "fence"),
        ),
        bound=10,
        attach_bound=_ATTACH,
        journal=journal,
    )
    monitor.start()
    try:
        assert monitor.verdict("ab12/1") == "dropped"
    finally:
        monitor.stop()
    kept = journal.read_text()
    assert "skipping event" in kept and lost in kept
    assert "ordinary touch line" not in kept
    assert "verdict ab12/1 dropped after 6 lines" in kept


def test_a_journal_that_cannot_be_opened_keeps_the_verdicts(tmp_path: Path) -> None:
    monitor = TouchMonitor(
        _stream(), bound=1, attach_bound=_ATTACH, journal=tmp_path / "missing" / "touch.log"
    )
    monitor.start()
    try:
        assert monitor.verdict("ab12/1") == "unverified"
    finally:
        monitor.stop()


def test_a_stalled_stream_reads_as_unverified() -> None:
    monitor = TouchMonitor(_stream(), bound=1, attach_bound=_ATTACH)
    monitor.start()
    try:
        assert monitor.verdict("ab12/1") == "unverified"
    finally:
        monitor.stop()


def test_a_stream_that_never_shows_the_runner_fails_by_name() -> None:
    monitor = TouchMonitor(_stream(), bound=1, attach_bound=_ATTACH)
    monitor.start()
    try:
        with pytest.raises(TouchMonitorError, match="startup marker"):
            monitor.await_serving()
    finally:
        monitor.stop()


def test_a_stream_that_died_fails_the_verdict() -> None:
    monitor = TouchMonitor(_stream(), bound=10, attach_bound=_ATTACH)
    monitor.start()
    try:
        # Ended from here, after `start` returned, so the death cannot race the attach itself.
        process, reader = monitor._process, monitor._reader
        assert process is not None and reader is not None
        process.terminate()
        process.wait(timeout=_ATTACH)
        reader.join(timeout=_ATTACH)
        assert not monitor.alive
        with pytest.raises(TouchMonitorError, match="ended before"):
            monitor.verdict("ab12/1")
    finally:
        monitor.stop()


@pytest.mark.parametrize("command", [["/no/such/log"], [sys.executable, "-c", "pass"]])
def test_a_stream_that_cannot_attach_fails_to_start(command: list[str]) -> None:
    with pytest.raises(TouchMonitorError):
        TouchMonitor(command, bound=10, attach_bound=_ATTACH).start()


def test_the_stream_command_selects_the_markers_and_touch_events() -> None:
    command = stream_command("booted")
    assert command[:6] == ["xcrun", "simctl", "spawn", "booted", "log", "stream"]
    assert 'category == "TouchEvents"' in command[-1]


def test_a_reply_carries_its_synthesis_id() -> None:
    body = json.dumps({"status": "ok", "synthesisId": "ab12/1"}).encode()
    assert _decode("/tap", 200, body).synthesis_id == "ab12/1"


class _Runner:
    """A fake runner answering each touch with the next synthesis id, `n/1`, `n/2`, …"""

    def __init__(self) -> None:
        self.posts: list[str] = []

    def __call__(self, method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if method == "GET":
            return _Reply(
                status="ok",
                elements=[
                    {
                        "handle": "h1",
                        "identifier": "go",
                        "label": "Go",
                        "value": None,
                        "traits": ["button"],
                        "frame": [0, 0, 10, 10],
                    }
                ],
            )
        if path == "/systemAlert/query":
            return _Reply(
                status="ok",
                elements=[
                    {"handle": "a1", "label": "Allow", "traits": ["button"], "frame": [0, 0, 1, 1]}
                ],
            )
        self.posts.append(path)
        return _Reply(status="ok", synthesis_id=f"n/{len(self.posts)}")


def _driver(runner: _Runner, **verdicts: str) -> XcuitestDriver:
    monitor = FakeTouchMonitor()
    monitor.verdicts = verdicts
    return XcuitestDriver(transport=runner, touch_monitor=monitor)


def test_a_dropped_tap_is_sent_again_and_recorded() -> None:
    runner = _Runner()
    driver = _driver(runner, **{"n/1": "dropped"})
    driver.tap({"id": "go"})
    assert runner.posts == ["/tap", "/tap"]
    assert [a.delivery for a in driver.drain_actuations().records] == ["dropped", "delivered"]


def test_a_tap_dropped_three_times_fails_naming_the_simulator() -> None:
    runner = _Runner()
    driver = _driver(runner, **{"n/1": "dropped", "n/2": "dropped", "n/3": "dropped"})
    with pytest.raises(base.TouchNotDelivered, match="Simulator dropped"):
        driver.tap({"id": "go"})
    assert runner.posts == ["/tap"] * 3


def test_an_unverified_tap_is_not_sent_again() -> None:
    runner = _Runner()
    driver = _driver(runner, **{"n/1": "unverified"})
    driver.tap_point((1, 2))
    assert runner.posts == ["/tap"]
    assert driver.drain_actuations().records[0].delivery == "unverified"


def test_a_dropped_system_alert_tap_is_sent_again() -> None:
    runner = _Runner()
    driver = _driver(runner, **{"n/1": "dropped"})
    driver.handle_system_alert({"label": "Allow"}, 0)
    assert runner.posts == ["/systemAlert/tap"] * 2


@pytest.mark.parametrize(
    "gesture",
    [
        lambda d: d.swipe((0, 0), (0, 5)),
        lambda d: d.scroll((0, 0), (0, 5)),
        lambda d: d.pinch({"id": "go"}, 2.0),
        lambda d: d.set_picker_value({"id": "go"}, "7"),
    ],
)
def test_a_dropped_continuous_gesture_fails_without_a_second_send(gesture: Any) -> None:
    runner = _Runner()
    driver = _driver(runner, **{"n/1": "dropped"})
    with pytest.raises(base.TouchNotDelivered, match="not sent twice"):
        gesture(driver)
    assert len(runner.posts) == 1


def test_a_dropped_double_tap_fails_without_a_second_send() -> None:
    # The verdict covers both taps' window, so one of them may already have reached the app.
    runner = _Runner()
    driver = _driver(runner, **{"n/1": "dropped"})
    with pytest.raises(base.TouchNotDelivered, match="double tap is not sent twice"):
        driver.double_tap({"id": "go"})
    assert runner.posts == ["/tap"]


def test_a_dropped_long_press_fails_without_a_second_send() -> None:
    runner = _Runner()
    driver = _driver(runner, **{"n/1": "dropped"})
    with pytest.raises(base.TouchNotDelivered, match="long press is not sent twice"):
        driver.long_press({"id": "go"}, 1.0)
    assert runner.posts == ["/tap"]


def test_a_driver_without_a_monitor_asks_nothing() -> None:
    runner = _Runner()
    driver = XcuitestDriver(transport=runner)
    driver.tap({"id": "go"})
    assert driver.drain_actuations().records[0].delivery is None


@pytest.mark.parametrize(
    ("verdicts", "unconfirmed"),
    [
        ({"m/1": "dropped", "m/2": "dropped"}, True),
        ({"m/1": "dropped"}, False),
    ],
)
def test_an_answer_is_unconfirmed_only_when_every_touch_dropped(
    verdicts: dict[str, str], unconfirmed: bool
) -> None:
    raw = json.dumps(
        {
            "labels": ["Allow"],
            "unmatched": [],
            "banners": ["Hello"],
            "tappedSynthesisIds": [["m/1", "m/2"]],
            "bannerSynthesisIds": [[]],
        }
    ).encode()

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", raw=raw)

    monitor = FakeTouchMonitor()
    monitor.verdicts = verdicts
    driver = XcuitestDriver(transport=transport, touch_monitor=monitor)
    alert, banner = drain_interruptions(driver).alerts
    assert alert.unconfirmed is unconfirmed
    # A banner the runner never swiped names no touch, so there is nothing to disbelieve.
    assert banner.unconfirmed is False


@pytest.mark.parametrize("from_carry", [True, False])
def test_a_drain_the_monitor_cannot_judge_keeps_its_records(from_carry: bool) -> None:
    held = base.DrainedInterruptions(
        tapped=["Allow"], declined=[], banners=[], tapped_synthesis_ids=[["n/1"]]
    )
    raw = json.dumps({"labels": ["Allow"], "tappedSynthesisIds": [["n/1"]]}).encode()

    class _Dead(FakeTouchMonitor):
        dead = True

        def verdict(self, synthesis_id: str) -> TouchVerdict:
            if self.dead:
                raise TouchMonitorError("the log stream ended")
            return super().verdict(synthesis_id)

    # The runner forgets what it has drained, so only the first wire read carries the records.
    replies = iter([raw])

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        return _Reply(status="ok", raw=next(replies, b"{}"))

    monitor = _Dead()
    driver = XcuitestDriver(transport=transport, touch_monitor=monitor)
    if from_carry:
        driver._drain_carry.drained, driver._drain_carry.is_current = held, True
    with pytest.raises(TouchMonitorError):
        driver.drain_interruptions()
    monitor.dead = False
    assert driver.drain_interruptions().tapped == ["Allow"]


def test_merging_drains_keeps_each_record_with_its_touches() -> None:
    first = _parse_drain_fold(json.dumps({"labels": ["A"]}).encode())
    second = _parse_drain_fold(
        json.dumps({"labels": ["B"], "tappedSynthesisIds": [["m/1"]]}).encode()
    )
    merged = first.merged_with(second)
    assert merged.tapped_ids_of(0) == []
    assert merged.tapped_ids_of(1) == ["m/1"]


def _environment() -> xcuitest_environment.XcuitestEnvironment:
    return xcuitest_environment.XcuitestEnvironment("xcuitest", "booted", lambda *a, **k: "")


def test_a_simulator_runner_gets_a_monitor_and_a_discard_stops_it() -> None:
    env = _environment()
    env._start_touch_monitor("simulator")
    monitor = env._touch_monitor
    assert monitor is not None and monitor.alive
    env._await_touch_monitor()
    env._discard_runner()
    assert env._touch_monitor is None
    assert monitor.stopped  # type: ignore[attr-defined]


def test_a_real_device_gets_no_monitor() -> None:
    env = _environment()
    env._start_touch_monitor("device")
    assert env._touch_monitor is None
    env._await_touch_monitor()


@pytest.mark.parametrize("method", ["start", "await_serving"])
def test_a_monitor_that_never_worked_fails_the_lease(
    monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    def broken(self: object) -> None:
        raise TouchMonitorError("touch monitor: nope")

    monkeypatch.setattr(FakeTouchMonitor, method, broken)
    env = _environment()

    def bring_up() -> None:
        env._start_touch_monitor("simulator")
        env._await_touch_monitor()

    with pytest.raises(simctl.DeviceError, match="touch monitor"):
        bring_up()
    assert env._touch_monitor is None


class _DrainOnly:
    def __init__(self, drained: base.DrainedInterruptions) -> None:
        self._drained = drained

    def drain_interruptions(self) -> base.DrainedInterruptions:
        return self._drained


def test_a_handle_system_alert_step_never_takes_a_dropped_press_as_its_answer() -> None:
    driver = _DrainOnly(
        base.DrainedInterruptions(
            tapped=["Allow"], declined=[], banners=[], unconfirmed_taps=frozenset({0})
        )
    )
    alerts: list[AlertEvent] = []
    tapped: list[str] = []
    verdict = _policy_answered_alert(driver, {"label": "Allow"}, alerts, tapped)  # type: ignore[arg-type]
    assert verdict is None
    assert tapped == []
    assert alerts == [AlertEvent(label="Allow", unconfirmed=True)]


class _LogicalClock:
    def __init__(self) -> None:
        self._t = 0.0

    def now(self) -> float:
        return self._t

    def sleep(self, seconds: float) -> None:
        self._t += seconds


class _DroppedOwnPress(FakeDriver):
    """The monitor pressed the step's own alert and the press dropped; then each read in turn."""

    def __init__(self, *reads: list[str] | Exception) -> None:
        super().__init__([])
        self._reads = list(reads)
        self._drained = False

    def system_alert_labels(self) -> list[str]:
        read = self._reads.pop(0) if len(self._reads) > 1 else self._reads[0]
        if isinstance(read, Exception):
            raise read
        return list(read)

    def drain_interruptions(self) -> base.DrainedInterruptions:
        if self._drained:
            return base.DrainedInterruptions.empty()
        self._drained = True
        return base.DrainedInterruptions(
            tapped=["Allow"], declined=[], banners=[], unconfirmed_taps=frozenset({0})
        )


def test_a_dropped_own_press_passes_once_a_later_read_finds_the_alert_gone() -> None:
    # XCUITest's monitor pressed the alert again on a later query, and nothing recorded it.
    driver = _DroppedOwnPress([], [])
    alerts: list[AlertEvent] = []
    tapped: list[str] = []
    ok, reason = wait_for_system_alert(
        driver, {"label": "Allow"}, 5.0, _LogicalClock(), alerts=alerts, tapped=tapped
    )
    assert ok, reason
    assert tapped == ["Allow"]
    assert alerts == [AlertEvent(label="Allow", unconfirmed=True)]
    assert not [a for a in driver.actions if a[0] == "handle_system_alert"]
    # A caller that keeps no tapped list gets the same verdict.
    ok, reason = wait_for_system_alert(
        _DroppedOwnPress([], []), {"label": "Allow"}, 5.0, _LogicalClock()
    )
    assert ok, reason


def test_a_dropped_own_press_does_not_pass_while_the_alert_is_still_up() -> None:
    # The labels stay up while the step's own tap keeps missing the button.
    driver = _DroppedOwnPress([], ["Allow", "Don’t Allow"])
    tapped: list[str] = []
    ok, _ = wait_for_system_alert(driver, {"label": "Allow"}, 2.0, _LogicalClock(), tapped=tapped)
    assert not ok
    assert tapped == []


def test_a_failed_read_after_a_dropped_own_press_is_not_taken_for_no_alert() -> None:
    driver = _DroppedOwnPress([], XcuitestChannelError("read failed"))
    with pytest.raises(XcuitestChannelError):
        wait_for_system_alert(driver, {"label": "Allow"}, 5.0, _LogicalClock())


def test_the_report_names_a_dropped_and_an_unverified_touch() -> None:
    records = [
        Actuation(gesture="tap", via="handle", unit="point", delivery=delivery)
        for delivery in ("dropped", "unverified", "delivered", None)
    ]
    assert [row["delivery"] for row in _actuation_rows(records)] == [
        "dropped",
        "unverified",
        "",
        "",
    ]
    summary = _actuation_summary({"actuations": [{"gesture": "tap", "delivery": "dropped"}]})
    assert "✗dropped" in summary


def test_judging_an_empty_log_changes_nothing() -> None:
    log = ActuationLog()
    log.judge("dropped")
    assert log.drain().records == []


def test_a_runner_whose_stream_died_is_not_reused_warm() -> None:
    env = _environment()
    env._start_touch_monitor("simulator")
    assert env._touch_monitor is not None
    env._touch_monitor.stop()
    env._runner_proc = SimpleNamespace(poll=lambda: None)  # type: ignore[assignment]
    assert env._healthy_resident_driver() is None


@pytest.mark.parametrize(("marker", "stubbed"), [("ondevice", False), (None, True)])
def test_only_an_off_device_test_gets_the_stub_monitor(
    monkeypatch: pytest.MonkeyPatch, marker: str | None, stubbed: bool
) -> None:
    monkeypatch.setattr(xcuitest_environment, "TouchMonitor", TouchMonitor)
    node = SimpleNamespace(get_closest_marker=lambda name: marker if name == marker else None)

    stub_touch_monitor(node, monkeypatch)  # type: ignore[arg-type]

    assert vars(xcuitest_environment)["TouchMonitor"] is (
        FakeTouchMonitor if stubbed else TouchMonitor
    )
