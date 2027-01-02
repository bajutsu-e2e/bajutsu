"""Starting the iOS video and device log before the app launches, and stopping them together (BE-0586)."""

from __future__ import annotations

import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from _waits import wait_until

from bajutsu.common import stall_diagnostics
from bajutsu.common.backend_cli import simctl
from bajutsu.common.config import load_config, resolve
from bajutsu.common.evidence import intervals
from bajutsu.common.evidence.core import FileSink
from bajutsu.common.orchestrator.loop import _resolve_video_start_offset
from bajutsu.common.platform_lifecycle.prestart import Prestart, abandon_captures, start_captures


class _Proc:
    """A child stand-in that logs what is asked of it into a shared *log*."""

    def __init__(
        self,
        name: str,
        log: list[str],
        *,
        line_after: float | None = 0.0,
        writes: bool = True,
        fail_wait: bool = False,
    ) -> None:
        self.name = name
        self.log = log
        self._line_after = line_after
        self._writes = writes
        self._fail_wait = fail_wait

    def signal(self, sig: int) -> None:
        self.log.append(f"signal {self.name}")

    def wait(self, timeout: float) -> None:
        self.log.append(f"wait {self.name}")
        if self._fail_wait:
            raise OSError("gone")

    def await_stderr(self, needle: str, timeout: float) -> float | None:
        if self._line_after is None:
            return None
        time.sleep(self._line_after)
        return time.monotonic()

    def await_stdout(self, timeout: float) -> float | None:
        self.log.append(f"confirm {self.name}")
        return time.monotonic() if self._writes else None


def _spawn(proc: _Proc) -> Callable[[list[str], Path | None], _Proc]:
    def spawn(argv: list[str], stdout_path: Path | None) -> _Proc:
        proc.log.append(f"spawn {proc.name}")
        return proc

    return spawn


def _no_display(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(simctl, "lit_display", lambda udid, run: None)


def test_a_deferred_start_stamps_the_lines_arrival_not_the_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Stamping(_Proc):
        arrived = threading.Event()
        stamped = 0.0

        def await_stderr(self, needle: str, timeout: float) -> float | None:
            self.stamped = time.monotonic()
            self.arrived.set()
            return self.stamped

    _no_display(monkeypatch)
    proc = _Stamping("video", [])
    interval = intervals.start_video(
        "UDID",
        tmp_path / "v.mp4",
        spawn=_spawn(proc),
        confirm_started=True,
        defer_confirmation=True,
    )
    assert interval.start_confirmed is None  # returned from the spawn without waiting
    assert proc.arrived.wait(10.0)  # the line is read before anyone asks for it
    interval.confirm_start()
    assert interval.start_confirmed is True
    assert interval.true_start == proc.stamped


def test_a_recorder_that_exits_silent_ends_the_wait_and_captures_the_stall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[str] = []
    monkeypatch.setattr(
        stall_diagnostics, "capture", lambda reason, probes: captured.append(reason)
    )
    proc = intervals.spawn(["true"], None)
    try:
        started = time.monotonic()
        assert proc.await_stderr("Recording started", 30.0) is None
        assert time.monotonic() - started < 10
    finally:
        proc.wait(5.0)
    _no_display(monkeypatch)
    interval = intervals.start_video(
        "UDID",
        tmp_path / "v.mp4",
        spawn=_spawn(_Proc("video", [], line_after=None)),
        confirm_started=True,
        defer_confirmation=True,
    )
    interval.confirm_start()
    assert interval.start_confirmed is False
    assert captured == ["video-no-bytes"]


def test_stopping_before_the_confirmation_withdraws_the_stall_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[str] = []
    monkeypatch.setattr(
        stall_diagnostics, "capture", lambda reason, probes: captured.append(reason)
    )
    _no_display(monkeypatch)

    waited: list[bool] = []

    class _Silent(_Proc):
        signalled = False

        def signal(self, sig: int) -> None:
            self.signalled = True

        def await_stderr(self, needle: str, timeout: float) -> float | None:
            # Recorded, not asserted here: `stop()` swallows a capture's exception.
            waited.append(wait_until(lambda: self.signalled, 30))
            return None

    interval = intervals.start_video(
        "UDID",
        tmp_path / "v.mp4",
        spawn=_spawn(_Silent("video", [])),
        confirm_started=True,
        defer_confirmation=True,
    )
    interval.stop()
    assert waited == [True], "stop() waited on stderr before signalling"
    assert captured == []


def test_stop_together_signals_everything_before_waiting_and_checks_orphans_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log: list[str] = []
    lsof: list[list[str]] = []

    def run(argv: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
        log.append("lsof")
        lsof.append(argv)
        return subprocess.CompletedProcess(argv, 1, stdout="")

    monkeypatch.setattr(subprocess, "run", run)
    for name in ("d.log", "a.raw"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    device_log = intervals.start_device_log(
        "UDID", tmp_path / "d.log", spawn=_spawn(_Proc("log", log))
    )
    trace = intervals.start_app_trace(
        "UDID", tmp_path / "a.raw", tmp_path / "a.json", "com.x", spawn=_spawn(_Proc("trace", log))
    )
    video = intervals.Interval(
        kind="video",
        path=tmp_path / "v.mp4",
        _proc=_Proc("video", log, fail_wait=True),
        _stop_signal=signal.SIGINT,
    )
    log.clear()

    results = intervals.stop_together([video, device_log, trace])

    assert log == [
        "signal video",
        "signal log",
        "signal trace",
        "wait video",
        "wait log",
        "wait trace",
        "lsof",
    ]
    assert lsof[0][-2:] == [str(tmp_path / "d.log"), str(tmp_path / "a.raw")]
    assert [iv.kind for iv, _ in results] == ["video", "deviceLog", "appTrace"]
    assert isinstance(results[0][1], OSError)  # that capture alone is lost
    assert results[1][1] == tmp_path / "d.log"
    assert results[2][1] == tmp_path / "a.json"


def test_an_adopted_capture_with_no_other_answer_anchors_at_its_spawn(tmp_path: Path) -> None:
    prestarted = intervals.Interval(kind="video", path=tmp_path / "p.mp4", spawned_at=100.0)
    adopted = intervals.adopt(prestarted, tmp_path / "v.mp4")
    assert adopted.adopted and prestarted.claimed
    assert _resolve_video_start_offset(adopted, 104.0) == -4.0
    on_demand = intervals.Interval(kind="video", path=tmp_path / "v.mp4", spawned_at=100.0)
    assert _resolve_video_start_offset(on_demand, 104.0) == 0.0


def test_adoption_collects_the_pending_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_display(monkeypatch)
    prestarted = intervals.start_video(
        "UDID",
        tmp_path / "p.mp4",
        spawn=_spawn(_Proc("video", [])),
        confirm_started=True,
        defer_confirmation=True,
    )
    adopted = intervals.adopt(prestarted, tmp_path / "v.mp4")
    adopted.confirm_start()
    assert adopted.start_confirmed is True
    assert adopted.true_start == prestarted.true_start


def _patch_starters(monkeypatch: pytest.MonkeyPatch, log: list[str], **log_kw: bool) -> None:
    monkeypatch.setattr(simctl, "lit_display", lambda udid, run: None)
    monkeypatch.setattr(
        intervals._functions,
        "_SubprocessProc",
        lambda argv, out: _spawn(
            _Proc("video", log) if "recordVideo" in argv else _Proc("log", log, **log_kw)
        )(argv, out),
    )


def test_the_sink_spawns_every_capture_before_confirming_the_log_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log: list[str] = []
    _patch_starters(monkeypatch, log, writes=False)
    missed: list[str] = []
    sink = FileSink(tmp_path, udid="UDID", on_log_start_miss=missed.append)

    started = sink.start_scenario_intervals("s", ["video", "deviceLog"])

    assert log == ["spawn video", "spawn log", "confirm log"]
    assert [iv.kind for iv in started] == ["video", "deviceLog"]  # the requested order is kept
    assert started[0].start_confirmed is True
    assert missed == ["deviceLog"]


def test_prestart_waits_for_the_log_and_leaves_the_video_to_adoption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log: list[str] = []
    _patch_starters(monkeypatch, log)
    stale = tmp_path / "prestart-UDID.mp4"
    stale.write_text("old", encoding="utf-8")

    captures = start_captures(
        "UDID", Prestart(tmp_path, ("video", "deviceLog")), lambda *a, **k: ""
    )

    assert log == ["spawn video", "spawn log", "confirm log"]
    assert not stale.exists()  # recordVideo would refuse to overwrite it
    assert captures[0].start_confirmed is None
    captures[0].confirm_start()
    assert captures[0].start_confirmed is True


def test_a_capture_that_cannot_spawn_is_left_to_the_on_demand_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_a: object, **_k: object) -> intervals.Interval:
        raise OSError("no xcrun")

    log: list[str] = []
    _patch_starters(monkeypatch, log)
    monkeypatch.setattr(intervals, "start_video", refuse)
    captures = start_captures(
        "UDID", Prestart(tmp_path, ("video", "deviceLog")), lambda *a, **k: ""
    )
    assert [iv.kind for iv in captures] == ["deviceLog"]


def test_abandoning_stops_only_what_nothing_adopted(tmp_path: Path) -> None:
    log: list[str] = []
    paths = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    for path in paths:
        path.write_text("x", encoding="utf-8")
    orphan, adopted = (
        intervals.Interval(kind="video", path=p, _proc=_Proc(p.stem, log), measure_origin=False)
        for p in paths
    )
    intervals.adopt(adopted, tmp_path / "v.mp4")

    abandon_captures([orphan, adopted])

    assert log == ["signal a", "wait a"]
    assert not paths[0].exists() and paths[1].exists()


def _config(platform: str, extra: str = "", defaults: str = "") -> str:
    subject = {"ios": "{id: com.x}", "android": "{id: com.x}", "web": "{url: 'http://x'}"}
    return (
        f"{defaults}targets:\n  s:\n    platform: {platform}\n    subject: {subject[platform]}\n"
        f"{extra}"
    )


def test_prestart_defaults_to_nothing_and_a_target_replaces_the_default() -> None:
    assert resolve(load_config(_config("ios")), "s").prestart == []
    defaults = "defaults:\n  evidence: {prestart: [video, deviceLog]}\n"
    assert resolve(load_config(_config("ios", defaults=defaults)), "s").prestart == [
        "video",
        "deviceLog",
    ]
    own = "    evidence: {prestart: [deviceLog]}\n"
    assert resolve(load_config(_config("ios", own, defaults)), "s").prestart == ["deviceLog"]


@pytest.mark.parametrize("platform", ["android", "web"])
def test_prestart_is_refused_off_ios(platform: str) -> None:
    with pytest.raises(ValueError, match=r"evidence\.prestart needs an iOS target"):
        load_config(_config(platform, "    evidence: {prestart: [video]}\n"))


def test_prestart_takes_only_the_two_settled_kinds() -> None:
    with pytest.raises(ValueError, match="prestart"):
        load_config(_config("ios", "    evidence: {prestart: [appTrace]}\n"))


def test_a_fault_in_the_start_watch_reaches_the_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Broken(_Proc):
        def await_stderr(self, needle: str, timeout: float) -> float | None:
            raise OSError("stderr unreadable")

    _no_display(monkeypatch)
    with pytest.raises(OSError, match="stderr unreadable"):
        intervals.start_video(
            "UDID",
            tmp_path / "v.mp4",
            spawn=_spawn(_Broken("video", [])),
            confirm_started=True,
        )


def test_an_interrupted_prestart_stops_what_it_spawned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Interrupted(_Proc):
        interrupted = False

        def await_stdout(self, timeout: float) -> float | None:
            raise KeyboardInterrupt

    log: list[str] = []
    _no_display(monkeypatch)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, ""))
    monkeypatch.setattr(
        intervals._functions,
        "_SubprocessProc",
        lambda argv, out: (
            _Proc("video", log) if "recordVideo" in argv else _Interrupted("log", log)
        ),
    )
    with pytest.raises(KeyboardInterrupt):
        start_captures("UDID", Prestart(tmp_path, ("video", "deviceLog")), lambda *a, **k: "")
    assert "signal video" in log


def test_a_capture_that_cannot_be_stopped_does_not_stop_the_abandon(tmp_path: Path) -> None:
    log: list[str] = []
    captures = [
        intervals.Interval(
            kind="video",
            path=tmp_path / f"{name}.mp4",
            _proc=_Proc(name, log, fail_wait=name == "a"),
            measure_origin=False,
        )
        for name in ("a", "b")
    ]
    abandon_captures(captures)
    assert log == ["signal a", "wait a", "signal b", "wait b"]


def test_an_interval_with_no_process_stops_cleanly(tmp_path: Path) -> None:
    interval = intervals.Interval(kind="deviceLog", path=tmp_path / "d.log")
    assert interval.stop() == tmp_path / "d.log"


def test_a_capture_whose_signal_fails_is_left_out_of_the_later_phases(tmp_path: Path) -> None:
    class _Unsignallable(_Proc):
        def signal(self, sig: int) -> None:
            raise OSError("gone")

    log: list[str] = []
    broken = intervals.Interval(
        kind="video", path=tmp_path / "v.mp4", _proc=_Unsignallable("video", log)
    )
    quiet = intervals.Interval(kind="deviceLog", path=tmp_path / "d.log")
    results = intervals.stop_together([broken, quiet])
    assert log == []  # nothing waits on a process that was never signalled
    assert isinstance(results[0][1], OSError)
    assert results[1][1] == tmp_path / "d.log"
    assert intervals._NullProc().await_stdout(0.0) is None


def test_a_deferred_app_trace_waits_only_when_asked(tmp_path: Path) -> None:
    log: list[str] = []
    interval = intervals.start_app_trace(
        "UDID",
        tmp_path / "a.raw",
        tmp_path / "a.json",
        "com.x",
        spawn=_spawn(_Proc("trace", log)),
        defer_confirmation=True,
    )
    assert log == ["spawn trace"]
    interval.confirm_start()
    assert log == ["spawn trace", "confirm trace"]
    assert interval.start_confirmed is True


def test_a_following_recorder_with_no_live_segment_signals_nothing(tmp_path: Path) -> None:
    log: list[str] = []
    recorder = intervals._functions._FollowingRecorder(
        "UDID",
        tmp_path / "v.mp4",
        1,
        _Proc("video", log),
        0.0,
        _spawn(_Proc("next", log)),
        lambda *a, **k: "",
    )
    recorder._proc = None
    recorder.signal(signal.SIGINT)
    recorder.wait(1.0)
    assert log == []


def test_a_capture_owing_a_stop_grace_holds_back_no_other_signal(tmp_path: Path) -> None:
    log: list[str] = []
    silent = intervals.start_device_log(
        "UDID", tmp_path / "d.log", spawn=_spawn(_Proc("log", log, writes=False))
    )
    video = intervals.Interval(kind="video", path=tmp_path / "v.mp4", _proc=_Proc("video", log))
    adopted = intervals.adopt(silent, tmp_path / "device.log")
    log.clear()

    results = intervals.stop_together([adopted, video])

    assert log[:3] == ["signal video", "confirm log", "signal log"]
    assert [iv.kind for iv, _ in results] == ["deviceLog", "video"]
