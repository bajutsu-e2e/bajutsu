"""Tests for interval evidence: command builders and the start/stop lifecycle."""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any

import pytest
from conftest import json_str

from bajutsu.common import stall_diagnostics
from bajutsu.common.backend_cli import simctl
from bajutsu.common.evidence import intervals
from bajutsu.common.evidence.core import FileSink


class FakeProc:
    """A spawned child stand-in; `confirms` decides whether its stderr ever reports the start."""

    def __init__(self, *, confirms: bool = True) -> None:
        self.stopped_with: int | None = None
        self.stopped_timeout: float | None = None
        self.awaited: list[tuple[str, float]] = []
        self.awaited_stdout: list[float] = []
        self._confirms = confirms

    def signal(self, sig: int) -> None:
        self.stopped_with = sig

    def wait(self, timeout: float) -> None:
        self.stopped_timeout = timeout

    def await_stderr(self, needle: str, timeout: float) -> float | None:
        self.awaited.append((needle, timeout))
        return time.monotonic() if self._confirms else None

    def await_stdout(self, timeout: float) -> float | None:
        self.awaited_stdout.append(timeout)
        return time.monotonic() if self._confirms else None


class FakeDevice:
    """An `adb` runner answering the distinct probes `start_screenrecord` makes.

    "Is the recording process there?" (`pgrep`) and "is it producing bytes?" (the file's size) are
    different questions with different answers, so a fake serving one canned string for both would
    let a pid be read as a byte count. Each sequence serves its entries in order and then holds its
    last, the same shape the driver-side act fakes use. `first_bytes` answers the device-side
    first-bytes wait (`0` by default: never, so the pid path decides), and `rm_fails` makes the
    pre-spawn clear raise, the way a vanished device does.
    """

    def __init__(
        self,
        *,
        pids: list[str] | None = None,
        sizes: list[str] | None = None,
        first_bytes: str = "0",
        rm_fails: bool = False,
    ) -> None:
        self._pids = list(pids or [""])
        self._sizes = list(sizes or ["0"])
        self._first_bytes = first_bytes
        self._rm_fails = rm_fails
        self.calls: list[list[str]] = []

    @staticmethod
    def _next(seq: list[str]) -> str:
        return seq.pop(0) if len(seq) > 1 else seq[0]

    def __call__(self, argv: list[str]) -> str:
        self.calls.append(argv)
        tail = argv[-1]
        if "pgrep" in tail:
            return self._next(self._pids)
        if "stat -c" in tail:
            return self._next(self._sizes)
        if "while [ ! -s" in tail:
            return self._first_bytes
        if argv[-3:-1] == ["rm", "-f"] and self._rm_fails:
            raise subprocess.CalledProcessError(1, argv)
        return ""

    def size_probes(self) -> list[list[str]]:
        return [argv for argv in self.calls if "stat -c" in argv[-1]]

    def first_bytes_waits(self) -> list[list[str]]:
        return [argv for argv in self.calls if "while [ ! -s" in argv[-1]]


def test_record_video_cmd() -> None:
    assert intervals.record_video_cmd("UDID", "/tmp/v.mp4") == [
        "xcrun",
        "simctl",
        "io",
        "UDID",
        "recordVideo",
        "--codec",
        "h264",
        "/tmp/v.mp4",
    ]


def test_interval_cmds_reject_unvalidated_udid() -> None:
    # These evidence-capture builders embed the udid in a simctl argv, so they validate it inline
    # (mirroring adb's `screenrecord_cmd`/`logcat_cmd` via `checked_serial`) — a bad --udid can't
    # reach xcrun even if evidence capture is entered without the earlier Env-boundary check.
    with pytest.raises(simctl.DeviceError, match="invalid udid"):
        intervals.record_video_cmd("-rf; rm", "/tmp/v.mp4")
    with pytest.raises(simctl.DeviceError, match="invalid udid"):
        intervals.device_log_cmd("--set")
    with pytest.raises(simctl.DeviceError, match="invalid udid"):
        intervals.app_trace_cmd("a b", "com.x")


def test_device_log_cmd_with_and_without_predicate() -> None:
    base = intervals.device_log_cmd("UDID")
    assert base[:6] == ["xcrun", "simctl", "spawn", "UDID", "log", "stream"]
    # With no predicate of the caller's, only the XCTest query trace is left out, in every process.
    default = 'NOT (subsystem == "com.apple.dt.xctest" AND category == "Default")'
    assert base[base.index("--predicate") + 1] == default
    # `run` passes `None` for an empty `--log-predicate`; a direct caller's "" means the same.
    assert intervals.device_log_cmd("UDID", "") == base
    # Info, not debug: a debug stream loads the whole Simulator, and the default would drop info too.
    assert base[base.index("--level") + 1] == "info"
    debug = intervals.device_log_cmd("UDID", level="debug")
    assert debug[debug.index("--level") + 1] == "debug"
    with pytest.raises(ValueError, match="unknown device log level"):
        intervals.device_log_cmd("UDID", level="verbose")
    # A caller's predicate replaces the default rather than joining it, so TRUEPREDICATE
    # brings the whole log back.
    for own in ('subsystem == "com.x"', "TRUEPREDICATE"):
        withp = intervals.device_log_cmd("UDID", own)
        assert withp.count("--predicate") == 1
        assert withp[withp.index("--predicate") + 1] == own


def test_start_video_lifecycle() -> None:
    calls: list[tuple[list[str], Path | None]] = []
    proc = FakeProc()

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        calls.append((argv, stdout_path))
        return proc

    interval = intervals.start_video("UDID", Path("/tmp/v.mp4"), spawn=spawn)
    assert interval.kind == "video" and interval.provider == "simctl"
    argv, stdout_path = calls[0]
    assert argv == intervals.record_video_cmd("UDID", "/tmp/v.mp4")
    assert stdout_path is None  # recordVideo writes its own file
    assert interval.stop() == Path("/tmp/v.mp4")
    assert proc.stopped_with == signal.SIGINT  # SIGINT finalizes the mp4
    # Video gets the generous finalize window, not the short log-stream grace: a premature kill would
    # truncate the mp4 (no moov atom) and wedge the simulator's recording session.
    assert proc.stopped_timeout == intervals._VIDEO_FINALIZE_TIMEOUT


def test_start_video_confirm_started_false_by_default_leaves_true_start_none() -> None:
    interval = intervals.start_video("UDID", Path("/tmp/v.mp4"), spawn=lambda argv, out: FakeProc())
    assert interval.true_start is None  # no poll attempted; every existing caller is unaffected


def test_start_video_confirm_started_waits_for_simctls_own_start_line(tmp_path: Path) -> None:
    # The confirmation asks the recorder rather than its output file: `simctl io recordVideo` leaves
    # the mp4 at zero bytes until finalize and announces its first processed frame on stderr, the
    # signal its own `--help` names. The wait must be for that line, at the lane's ceiling.
    proc = FakeProc()
    interval = intervals.start_video(
        "UDID", tmp_path / "v.mp4", spawn=lambda argv, out: proc, confirm_started=True
    )
    assert isinstance(interval.true_start, float)
    assert proc.awaited == [(intervals._RECORDING_STARTED, intervals._video_start_timeout())]


def test_video_start_timeout_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    # A loaded CI host can extend the recording-start confirmation ceiling without a code change
    # (the ios-e2e workflow raises it), the treatment its three sibling xcuitest timeouts already
    # have; a blank or malformed value falls back to the compiled default (BE-0348).
    monkeypatch.delenv(intervals._VIDEO_START_TIMEOUT_ENV, raising=False)
    assert intervals._video_start_timeout() == intervals._VIDEO_START_TIMEOUT
    monkeypatch.setenv(intervals._VIDEO_START_TIMEOUT_ENV, "20")
    assert intervals._video_start_timeout() == 20.0
    monkeypatch.setenv(intervals._VIDEO_START_TIMEOUT_ENV, "not-a-number")
    assert intervals._video_start_timeout() == intervals._VIDEO_START_TIMEOUT


def test_video_start_timeout_rejects_non_finite_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    # `float()` parses "inf"/"-inf"/"nan" successfully, so the plain `except ValueError` fallback
    # does not catch them. Left unguarded, "inf" would make `deadline = time.monotonic() + timeout`
    # unreachable in `await_stderr`/`_await_screenrecord_started` — an unbounded wait,
    # which prime directive 2 (determinism first) forbids outright — and "nan" would silently produce
    # a 0-second timeout via `max(0.0, nan) == 0.0` (every comparison against nan is False) rather
    # than falling back to the compiled default like any other malformed value.
    for raw in ("inf", "-inf", "Infinity", "nan"):
        monkeypatch.setenv(intervals._VIDEO_START_TIMEOUT_ENV, raw)
        assert intervals._video_start_timeout() == intervals._VIDEO_START_TIMEOUT, raw


def test_confirming_starters_resolve_the_timeout_per_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The override is useless if a starter binds the ceiling as a parameter default: a default is
    # evaluated at import time, long before a test (or a CI lane) sets the variable. Both production
    # call sites must therefore resolve it per call — proven by setting the variable *after* import
    # and watching the deadline each starter actually polls to (BE-0348).
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    monkeypatch.setenv(intervals._VIDEO_START_TIMEOUT_ENV, "0.01")
    seen: list[float] = []

    def record(timeout: float) -> None:
        seen.append(timeout)

    video_proc = FakeProc()
    intervals.start_video(
        "UDID", tmp_path / "v.mp4", spawn=lambda a, o: video_proc, confirm_started=True
    )
    record(video_proc.awaited[0][1])

    monkeypatch.setattr(
        intervals._functions,
        "_await_screenrecord_first_bytes",
        lambda serial, run, path, timeout: record(timeout),
    )
    pid_budgets: list[float] = []
    monkeypatch.setattr(
        intervals._functions,
        "_await_screenrecord_started",
        lambda serial, run, baseline, timeout: pid_budgets.append(timeout),
    )
    intervals.start_screenrecord(
        "SER",
        tmp_path / "a.mp4",
        spawn=lambda a, o: FakeProc(),
        run=lambda argv: "",
        confirm_started=True,
    )
    assert seen == [0.01, 0.01]
    # The pid fallback spends what is left of that same deadline, floored at one probe.
    assert pid_budgets == [intervals._functions._SCREENRECORD_PID_POLL]


def test_start_video_separates_an_unconfirmed_start_from_an_unattempted_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BE-0354: `true_start` is None both for a capture nobody confirmed and for one whose confirmation
    # timed out, and only the second says the device's capture pipeline is not producing — the signal
    # the crash retry picks its recovery rung from. `start_confirmed` is what tells them apart.
    unattempted = intervals.start_video(
        "UDID", tmp_path / "a.mp4", spawn=lambda argv, out: FakeProc()
    )
    assert unattempted.start_confirmed is None

    stalled = intervals.start_video(
        "UDID",
        tmp_path / "b.mp4",
        spawn=lambda argv, out: FakeProc(confirms=False),
        confirm_started=True,
    )
    assert stalled.start_confirmed is False

    confirmed = intervals.start_video(
        "UDID", tmp_path / "c.mp4", spawn=lambda argv, out: FakeProc(), confirm_started=True
    )
    assert confirmed.start_confirmed is True


def test_a_recording_that_never_produces_bytes_captures_the_stall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BE-0361 unit 2's second trigger. A dead video pipeline is the same degradation the runner
    # channel dies of, so the capture fires here too — but only on the stall, never on a healthy
    # start, and never on a capture nobody asked to confirm.
    captured: list[tuple[str, str | None]] = []
    # `simulator_probes` hands back its udid, so the recorded pair names the device the probes would
    # have screenshotted as well as the trigger that fired.
    monkeypatch.setattr(stall_diagnostics, "simulator_probes", lambda udid=None: udid)
    monkeypatch.setattr(
        stall_diagnostics, "capture", lambda reason, probes: captured.append((reason, probes))
    )

    intervals.start_video(
        "UDID", tmp_path / "ok.mp4", spawn=lambda argv, out: FakeProc(), confirm_started=True
    )
    intervals.start_video("UDID", tmp_path / "unattempted.mp4", spawn=lambda argv, out: FakeProc())
    assert captured == []

    intervals.start_video(
        "UDID",
        tmp_path / "stalled.mp4",
        spawn=lambda argv, out: FakeProc(confirms=False),
        confirm_started=True,
    )
    assert captured == [("video-no-bytes", "UDID")]


def test_adopt_carries_the_start_confirmation_onto_the_relocated_capture(tmp_path: Path) -> None:
    # Android hands its pre-launch recording over for the sink to adopt; whether that recording ever
    # confirmed it began does not change because its file is later moved.
    running = intervals.Interval(kind="video", path=tmp_path / "tmp.mp4", start_confirmed=False)
    assert intervals.adopt(running, tmp_path / "final.mp4").start_confirmed is False


def test_start_video_warns_when_the_recorder_never_reports_its_start(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A recorder that never announces its first frame must not hang the caller — the wait gives up at
    # the deadline and leaves `true_start` unconfirmed, with a warning so a scenario whose video never
    # started is diagnosable rather than silently mistimed.
    with caplog.at_level("WARNING"):
        interval = intervals.start_video(
            "UDID",
            tmp_path / "never-started.mp4",
            spawn=lambda argv, out: FakeProc(confirms=False),
            confirm_started=True,
        )
    assert interval.true_start is None
    assert any("did not report" in r.message for r in caplog.records)


def test_the_default_proc_answers_the_stderr_wait_with_no_confirmation() -> None:
    # An `Interval` constructed without a running child (the default `_NullProc`) must still satisfy
    # the `Proc` shape the confirmation calls through, and answer that nothing confirmed a start.
    interval = intervals.Interval(kind="video", path=Path("/tmp/v.mp4"))
    assert interval._proc.await_stderr(intervals._RECORDING_STARTED, 0.0) is None


def test_await_stderr_returns_the_instant_the_line_appears(tmp_path: Path) -> None:
    # The real `Proc`, not a fake: a child that prints the line proves the wait is a condition wait on
    # that output rather than a fixed sleep — it returns on the first read, well inside the ceiling.
    proc = intervals.spawn(["sh", "-c", "printf 'Recording started\n' >&2; sleep 30"], None)
    try:
        started = proc.await_stderr(intervals._RECORDING_STARTED, 5.0)
        assert isinstance(started, float)
    finally:
        proc.signal(signal.SIGKILL)
        proc.wait(5.0)


def test_await_stderr_gives_up_at_the_deadline_on_a_silent_child(tmp_path: Path) -> None:
    proc = intervals.spawn(["sh", "-c", "sleep 30"], None)
    try:
        assert proc.await_stderr(intervals._RECORDING_STARTED, 0.15) is None
    finally:
        proc.signal(signal.SIGKILL)
        proc.wait(5.0)


def test_await_stderr_sees_a_line_split_across_two_reads(tmp_path: Path) -> None:
    # stderr arrives in whatever chunks the child flushes, so the needle can straddle two reads. The
    # wait carries one needle-width tail between reads for exactly this case.
    proc = intervals.spawn(
        ["sh", "-c", "printf 'Recording st' >&2; sleep 0.3; printf 'arted\n' >&2; sleep 30"], None
    )
    try:
        assert isinstance(proc.await_stderr(intervals._RECORDING_STARTED, 5.0), float)
    finally:
        proc.signal(signal.SIGKILL)
        proc.wait(5.0)


def test_await_stderr_reads_once_even_at_a_zero_length_deadline() -> None:
    # A child that answered before the first poll must not be failed by a zero-second ceiling: the
    # wait always reads once before it checks the deadline (the one-read floor its siblings keep).
    proc = intervals.spawn(["sh", "-c", "printf 'Recording started\n' >&2; sleep 30"], None)
    try:
        # A condition wait, not a fixed sleep: block until the line really is on stderr, then
        # prove a zero-second ceiling still reads it (each call rescans from offset 0).
        assert proc.await_stderr(intervals._RECORDING_STARTED, 5.0) is not None
        assert isinstance(proc.await_stderr(intervals._RECORDING_STARTED, 0.0), float)
    finally:
        proc.signal(signal.SIGKILL)
        proc.wait(5.0)


def test_adopt_finalizes_then_relocates_to_target(tmp_path: Path) -> None:
    # A device backend starts recording before launch into a temp path; the sink adopts the running
    # interval and, on stop, finalizes it (real signal/timeout) and moves the file to the artifact
    # path. Prove the wrapped stop runs and the finalized file lands at the target.
    proc = FakeProc()
    temp = tmp_path / "_tmp" / "prestart-UDID.mp4"
    temp.parent.mkdir()
    temp.write_bytes(b"clip")
    running = intervals.start_video("UDID", temp, spawn=lambda argv, out: proc)

    target = tmp_path / "scenario" / "scenario.mp4"
    adopted = intervals.adopt(running, target)
    assert adopted.kind == "video" and adopted.path == target

    assert adopted.stop() == target
    assert proc.stopped_with == signal.SIGINT  # the wrapped interval's real finalize still runs
    assert proc.stopped_timeout == intervals._VIDEO_FINALIZE_TIMEOUT
    assert target.read_bytes() == b"clip" and not temp.exists()  # moved, not copied


def test_start_device_log_lifecycle() -> None:
    calls: list[tuple[list[str], Path | None]] = []
    proc = FakeProc()

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        calls.append((argv, stdout_path))
        return proc

    interval = intervals.start_device_log("UDID", Path("/tmp/d.log"), 'process == "X"', spawn=spawn)
    assert interval.kind == "deviceLog"
    argv, stdout_path = calls[0]
    assert argv == intervals.device_log_cmd("UDID", 'process == "X"')
    assert stdout_path == Path("/tmp/d.log")  # the stream is written to the file
    assert interval.stop() == Path("/tmp/d.log")
    assert proc.stopped_with == signal.SIGTERM
    assert (
        proc.stopped_timeout == intervals._STOP_TIMEOUT
    )  # a log stream ends at once — short grace


@pytest.mark.parametrize("kind", ["deviceLog", "appTrace"])
@pytest.mark.parametrize("confirms", [True, False])
def test_a_log_stream_is_not_signalled_before_it_runs(
    tmp_path: Path, kind: str, confirms: bool, caplog: pytest.LogCaptureFixture
) -> None:
    # Signalled earlier, `simctl spawn` exits and leaves the guest stream running in the Simulator.
    proc = FakeProc(confirms=confirms)
    if kind == "deviceLog":
        interval = intervals.start_device_log(
            "UDID", tmp_path / "d.log", spawn=lambda argv, out: proc
        )
    else:
        interval = intervals.start_app_trace(
            "UDID", tmp_path / "a.raw", tmp_path / "a.json", "com.x", spawn=lambda argv, out: proc
        )
    assert proc.awaited_stdout == [intervals._LOG_STREAM_START_TIMEOUT]
    assert interval.start_confirmed is confirms  # the result discloses a stream that wrote nothing
    interval.stop()
    assert proc.stopped_with == signal.SIGTERM
    waited_again = [] if confirms else [intervals._LOG_STREAM_STOP_GRACE]
    assert proc.awaited_stdout[1:] == waited_again
    assert ("exited or wrote nothing" in caplog.text) is not confirms


@pytest.mark.parametrize("kind", ["deviceLog", "appTrace"])
def test_an_interrupted_start_wait_stops_the_log_stream(tmp_path: Path, kind: str) -> None:
    class Interrupted(FakeProc):
        def await_stdout(self, timeout: float) -> float | None:
            raise KeyboardInterrupt

    proc = Interrupted()

    def start() -> None:
        if kind == "deviceLog":
            intervals.start_device_log("UDID", tmp_path / "d.log", spawn=lambda argv, out: proc)
        else:
            intervals.start_app_trace(
                "UDID", tmp_path / "a.raw", tmp_path / "a.json", "com.x", spawn=lambda a, o: proc
            )

    with pytest.raises(KeyboardInterrupt):
        start()
    assert proc.stopped_with == signal.SIGTERM


@pytest.mark.parametrize("dies_on_term", [True, False])
def test_a_process_still_writing_the_capture_is_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dies_on_term: bool
) -> None:
    path = tmp_path / "device.log"
    path.write_text("header")
    signals: list[tuple[int, int]] = []

    def kill(pid: int, sig: int) -> None:
        if sig == 0 and dies_on_term:
            raise ProcessLookupError
        if sig != 0:
            signals.append((pid, sig))

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        assert argv[-1] == str(path)
        return subprocess.CompletedProcess(argv, 0, stdout="4242\n", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(intervals._functions, "_ORPHAN_EXIT_TIMEOUT", 0.1)
    interval = intervals.start_device_log("UDID", path, spawn=lambda argv, out: FakeProc())
    interval.stop()
    escalated = [] if dies_on_term else [(4242, signal.SIGKILL)]
    assert signals == [(4242, signal.SIGTERM), *escalated]


@pytest.mark.parametrize(
    "failure", [FileNotFoundError("lsof"), subprocess.TimeoutExpired("lsof", 1)]
)
def test_an_unusable_lsof_never_fails_the_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    path = tmp_path / "device.log"
    path.write_text("header")

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        raise failure

    monkeypatch.setattr(subprocess, "run", run)
    interval = intervals.start_device_log("UDID", path, spawn=lambda argv, out: FakeProc())
    assert interval.stop() == path


def test_a_later_starter_raising_stops_the_earlier_recordings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proc = FakeProc()
    video = intervals.Interval(
        kind="video", path=tmp_path / "v.mp4", _proc=proc, measure_origin=False
    )

    def boom(*_: object, **__: object) -> intervals.Interval:
        raise KeyboardInterrupt

    monkeypatch.setattr(intervals, "start_video", lambda *a, **k: video)
    monkeypatch.setattr(intervals, "start_device_log", boom)
    sink = FileSink(tmp_path, udid="UDID")
    with pytest.raises(KeyboardInterrupt):
        sink.start_scenario_intervals("s", ["video", "deviceLog"])
    assert proc.stopped_with == signal.SIGTERM


@pytest.mark.parametrize(
    ("script", "wrote"),
    [("echo header; exec sleep 30", True), ("true", False), ("exec sleep 30", False)],
)
def test_await_stdout_reports_whether_the_child_wrote(
    tmp_path: Path, script: str, wrote: bool
) -> None:
    proc = intervals._SubprocessProc(["sh", "-c", script], tmp_path / "out.log")
    try:
        # A writer and an early exit both answer long before the deadline; a silent child runs it out.
        timeout = 0.15 if script == "exec sleep 30" else 30.0
        assert (proc.await_stdout(timeout) is not None) is wrote
    finally:
        proc.signal(signal.SIGKILL)
        proc.wait(5.0)


def test_await_stdout_is_none_without_a_stdout_file() -> None:
    proc = intervals._SubprocessProc(["true"], None)
    try:
        assert proc.await_stdout(30.0) is None
    finally:
        proc.signal(signal.SIGKILL)
        proc.wait(5.0)


# --- adb (Android) interval providers ---


def test_start_screenrecord_records_device_side_then_pulls_on_stop(tmp_path: Path) -> None:
    from bajutsu.common.backend_cli import adb

    spawn_calls: list[tuple[list[str], Path | None]] = []
    run_calls: list[list[str]] = []
    proc = FakeProc()

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        spawn_calls.append((argv, stdout_path))
        return proc

    def run(argv: list[str]) -> str:
        run_calls.append(argv)
        return ""

    target = tmp_path / "scenario.mp4"
    interval = intervals.start_screenrecord("SER", target, spawn=spawn, run=run)
    assert interval.kind == "video" and interval.provider == "adb"

    argv, stdout_path = spawn_calls[0]
    assert argv == adb.screenrecord_cmd("SER")  # records to the device-side default path
    assert stdout_path is None  # screenrecord writes device-side, not to a host file

    assert interval.stop() == target
    assert proc.stopped_with == signal.SIGINT  # SIGINT finalizes the mp4
    assert proc.stopped_timeout == intervals._VIDEO_FINALIZE_TIMEOUT  # same generous flush window
    # The pre-spawn baseline is probed (so the stop waits for this recording alone), the device-side
    # screenrecord's exit is awaited (so the moov atom is written), then the mp4 is pulled, then the
    # device copy is removed — in that order. The fake `run` reports no pid, so the wait clears on
    # its first poll.
    assert run_calls == [
        adb.screenrecord_pids_cmd("SER"),
        adb.screenrecord_pids_cmd("SER"),
        adb.pull_cmd("SER", adb.VIDEO_DEVICE_PATH, str(target)),
        adb.rm_cmd("SER", adb.VIDEO_DEVICE_PATH),
    ]


def test_start_screenrecord_forwards_bound_and_size_options(tmp_path: Path) -> None:
    from bajutsu.common.backend_cli import adb

    spawn_calls: list[list[str]] = []

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        spawn_calls.append(argv)
        return FakeProc()

    def run(argv: list[str]) -> str:
        return ""

    intervals.start_screenrecord(
        "SER",
        tmp_path / "scenario.mp4",
        spawn=spawn,
        run=run,
        time_limit=900,
        size="540x1200",
        bit_rate=2_000_000,
    )
    assert spawn_calls[0] == adb.screenrecord_cmd(
        "SER", time_limit=900, size="540x1200", bit_rate=2_000_000
    )


def test_start_screenrecord_cleanup_failure_does_not_fail_stop(tmp_path: Path) -> None:
    proc = FakeProc()
    ran: list[str] = []

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        return proc

    def run(argv: list[str]) -> str:
        if "pull" in argv:
            ran.append("pull")
            return ""
        if "rm" in argv:  # the device-side cleanup — allowed to fail without failing the run
            ran.append("rm")
            raise OSError("device gone")
        return ""

    target = tmp_path / "scenario.mp4"
    interval = intervals.start_screenrecord("SER", target, spawn=spawn, run=run)
    assert interval.stop() == target  # a failed cleanup is suppressed
    assert ran == ["pull", "rm"]  # the pull succeeded first; only the later cleanup failed


def test_screenrecord_pids_cmd_tolerates_no_match() -> None:
    from bajutsu.common.backend_cli import adb

    # `|| true` keeps a no-match pgrep at exit 0 so the RunFn (check=True) doesn't raise; the poll
    # reads the device-side process's presence from stdout, not the exit code.
    cmd = adb.screenrecord_pids_cmd("SER")
    assert cmd == ["adb", "-s", "SER", "shell", "pgrep -x screenrecord || true"]


def test_start_screenrecord_waits_for_device_side_exit_before_pull(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The device-side screenrecord finalizes the moov atom after the local adb client returns; the
    # transform must poll until it exits before pulling, else the pull races into a truncated mp4.
    monkeypatch.setattr(time, "sleep", lambda _s: None)  # no real waiting in the test
    proc = FakeProc()
    order: list[str] = []
    # Nothing before the spawn; then still recording, still recording, and gone.
    pid_replies = iter(["", "1234", "1234", ""])

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        return proc

    def run(argv: list[str]) -> str:
        if "pgrep" in " ".join(argv):
            order.append("poll")
            return next(pid_replies)
        order.append(
            "pull"
            if "pull" in argv
            else "rm"
            if "rm" in argv
            else "kill"
            if "kill" in argv[-1]
            else "other"
        )
        return ""

    interval = intervals.start_screenrecord("SER", tmp_path / "scenario.mp4", spawn=spawn, run=run)
    assert interval.stop() == tmp_path / "scenario.mp4"
    # The baseline, then polled until the pid list came back empty — interrupting this recording's
    # own pid once on the way — and only then pulled (never before).
    assert order == ["poll", "poll", "kill", "poll", "poll", "pull", "rm"]


def test_await_screenrecord_stopped_warns_on_probe_error(caplog: pytest.LogCaptureFixture) -> None:
    # A probe that errors must not hang the pull, but the fallback can't be silent — it may pull a
    # still-finalizing (truncated) mp4, the failure the wait exists to prevent.
    def run(argv: list[str]) -> str:
        raise OSError("adb gone")

    with caplog.at_level("WARNING"):
        intervals._await_screenrecord_stopped("SER", run, frozenset())
    assert any("could not probe" in r.message for r in caplog.records)


def test_await_screenrecord_stopped_warns_on_timeout(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # If screenrecord never exits, the wait gives up at the deadline and pulls anyway — with a warning
    # so a truncated recording is diagnosable rather than silent.
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    def run(argv: list[str]) -> str:
        return "1234"  # device-side screenrecord always reports as still running

    with caplog.at_level("WARNING"):
        intervals._await_screenrecord_stopped("SER", run, frozenset(), timeout=0.01, poll=0.001)
    assert any("still running" in r.message for r in caplog.records)


def test_start_screenrecord_confirm_started_false_by_default_leaves_true_start_none(
    tmp_path: Path,
) -> None:
    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        return FakeProc()

    def run(argv: list[str]) -> str:
        return ""

    interval = intervals.start_screenrecord("SER", tmp_path / "scenario.mp4", spawn=spawn, run=run)
    assert interval.true_start is None  # no poll attempted; every existing caller is unaffected


def test_start_screenrecord_confirm_started_sets_true_start_on_first_poll(tmp_path: Path) -> None:
    # A new pid on the very first poll (none was present at the pre-spawn baseline) proves the
    # confirmation is a real condition wait on the device-side process, not a fixed sleep — no
    # monkeypatched clock needed.
    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        return FakeProc()

    device = FakeDevice(pids=["", "1234"], sizes=["0", "512"])

    interval = intervals.start_screenrecord(
        "SER", tmp_path / "scenario.mp4", spawn=spawn, run=device, confirm_started=True
    )
    assert isinstance(interval.true_start, float)


def test_start_screenrecord_confirm_started_ignores_a_leaked_pid_from_a_stale_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A leaked screenrecord from a crash-retry (BE-0049), or any other process already running on
    # the same device, must not confirm a start that never happened — only a *new* pid, absent from
    # the pre-spawn baseline, counts.
    #
    # Drive the start waits' shared deadline with a clock that advances a second per read, so every
    # wait makes real probes (which must see only the leaked pid) and still reaches its deadline
    # however many reads the confirmation sequence takes.
    ticks = iter(range(10_000))

    def monotonic() -> float:
        return float(next(ticks))

    monkeypatch.setattr(time, "monotonic", monotonic)
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        return FakeProc()

    def run(argv: list[str]) -> str:
        return "1234"  # the same leaked pid, before spawn and on every later poll

    interval = intervals.start_screenrecord(
        "SER", tmp_path / "scenario.mp4", spawn=spawn, run=run, confirm_started=True
    )
    assert interval.true_start is None


def test_start_screenrecord_warns_and_captures_when_the_recording_never_grows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The process existing is all `_await_screenrecord_started` can see, and a wedged renderer
    # leaves it alive with an empty file — the difference between a slow run and a stalled one
    # (BE-0367). Growth never confirming must warn and fire the stall probe.
    monkeypatch.setenv(intervals._VIDEO_START_TIMEOUT_ENV, "0.01")
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    captured: list[tuple[str, str]] = []
    # `device_probes` hands back its serial, so the recorded pair names the device the probes would
    # have read as well as the trigger that fired.
    monkeypatch.setattr(stall_diagnostics, "device_probes", lambda serial: serial)
    monkeypatch.setattr(
        stall_diagnostics,
        "capture",
        lambda reason, probes: captured.append((probes, reason)),
    )
    device = FakeDevice(pids=["", "1234"], sizes=["0"])  # process appears; the file stays empty

    with caplog.at_level("WARNING"):
        interval = intervals.start_screenrecord(
            "SER",
            tmp_path / "scenario.mp4",
            spawn=lambda a, o: FakeProc(),
            run=device,
            confirm_started=True,
        )

    assert any("produced no new bytes" in r.message for r in caplog.records)
    assert captured == [("SER", "screenrecord-no-growth")]
    # Observational only: the pid confirmation still settled the anchor, and BE-0354's recovery rung
    # reads exactly what it read before. Deciding that a producing-nothing recording should change
    # recovery is a separate question this item deliberately leaves alone.
    assert isinstance(interval.true_start, float)
    assert interval.start_confirmed is True


def test_start_screenrecord_growth_is_confirmed_only_past_the_pre_spawn_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A crash-retry (BE-0049) reuses the scenario id and so the one fixed device-side path, so a
    # finalized earlier attempt's leftover mp4 already has bytes. Without the baseline those bytes
    # would confirm growth that never happened — the same trap the iOS video baseline guards. The
    # pre-spawn clear normally removes them; this is the path where that clear failed.
    monkeypatch.setenv(intervals._VIDEO_START_TIMEOUT_ENV, "0.01")
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    monkeypatch.setattr(stall_diagnostics, "capture", lambda reason, probes: None)
    device = FakeDevice(pids=["", "1234"], sizes=["4096"], rm_fails=True)  # leftover, never growing

    with caplog.at_level("WARNING"):
        intervals.start_screenrecord(
            "SER",
            tmp_path / "scenario.mp4",
            spawn=lambda a, o: FakeProc(),
            run=device,
            confirm_started=True,
        )

    assert any("produced no new bytes" in r.message for r in caplog.records)


def test_start_screenrecord_growth_check_is_skipped_when_no_process_appeared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # With no process there is nothing to produce bytes, that path already warned, and a second full
    # timeout would buy no new fact — so no size probe runs at all (the cleared target needs no
    # pre-spawn baseline either).
    monkeypatch.setenv(intervals._VIDEO_START_TIMEOUT_ENV, "0.01")
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    captured: list[str] = []
    monkeypatch.setattr(
        stall_diagnostics, "capture", lambda reason, probes: captured.append(reason)
    )
    device = FakeDevice(pids=[""], sizes=["0"])  # the device-side process never appears

    with caplog.at_level("WARNING"):
        interval = intervals.start_screenrecord(
            "SER",
            tmp_path / "scenario.mp4",
            spawn=lambda a, o: FakeProc(),
            run=device,
            confirm_started=True,
        )

    assert interval.true_start is None
    assert device.size_probes() == []
    assert not any("produced no new bytes" in r.message for r in caplog.records)
    assert captured == []


def test_start_screenrecord_anchors_on_the_recordings_first_bytes(tmp_path: Path) -> None:
    # screenrecord's mp4 ends at its last encoded frame, not at the stop, so its duration cannot
    # place its origin; the first byte the device writes — the muxer starting on the first frame —
    # is the anchor instead, and it answers the growth question too, so no size probe follows.
    device = FakeDevice(pids=["", "1234"], first_bytes="1")
    before = time.monotonic()

    interval = intervals.start_screenrecord(
        "SER",
        tmp_path / "scenario.mp4",
        spawn=lambda a, o: FakeProc(),
        run=device,
        confirm_started=True,
    )

    assert interval.true_start is not None and interval.true_start >= before
    assert interval.start_confirmed is True
    # The first byte outranks the end-based measurement, which is late by any static tail.
    assert interval.measure_origin is False
    # Cleared before the spawn, so a leftover file cannot satisfy the wait; then waited on once.
    rm_at = next(i for i, argv in enumerate(device.calls) if argv[-3:-1] == ["rm", "-f"])
    wait_at = device.calls.index(device.first_bytes_waits()[0])
    assert rm_at < wait_at
    assert device.size_probes() == []
    assert not any("pgrep" in argv[-1] for argv in device.calls[wait_at:])


def test_start_screenrecord_falls_back_to_the_pid_when_its_first_bytes_never_come(
    tmp_path: Path,
) -> None:
    device = FakeDevice(pids=["", "1234"], sizes=["0", "512"], first_bytes="0")

    interval = intervals.start_screenrecord(
        "SER",
        tmp_path / "scenario.mp4",
        spawn=lambda a, o: FakeProc(),
        run=device,
        confirm_started=True,
    )

    assert isinstance(interval.true_start, float)
    assert len(device.first_bytes_waits()) == 1
    # A pid instant stamped after the first-bytes wait gave up is a worse anchor than the finished
    # file's own duration, so that measurement stays on for this fallback.
    assert interval.measure_origin is True


def test_start_screenrecord_budgets_both_start_waits_against_one_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A slow device that times out the first-bytes wait must not then pay a second full timeout for
    # the pid before the app launches — yet the pid still gets its one probe, since whether the
    # process exists is what BE-0354's recovery rung reads.
    budgets: list[float] = []

    def fake_started(serial: str, run: object, baseline: object, timeout: float) -> float:
        budgets.append(timeout)
        return 1.0

    monkeypatch.setattr(intervals._functions, "_await_screenrecord_started", fake_started)
    monkeypatch.setattr(intervals._functions, "_confirm_screenrecord_growing", lambda *a: None)
    clock = iter([0.0, 0.0, 100.0, 100.0, 100.0])
    monkeypatch.setattr(time, "monotonic", lambda: next(clock, 100.0))
    device = FakeDevice(first_bytes="0")

    interval = intervals.start_screenrecord(
        "SER",
        tmp_path / "scenario.mp4",
        spawn=lambda a, o: FakeProc(),
        run=device,
        confirm_started=True,
    )

    assert budgets == [intervals._functions._SCREENRECORD_PID_POLL]
    assert interval.start_confirmed is True


def test_await_screenrecord_first_bytes_discloses_a_wait_that_gave_up(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("WARNING"):
        assert (
            intervals._await_screenrecord_first_bytes("SER", lambda argv: "0\n", "/x.mp4", 5.0)
            is None
        )
    assert any("wrote no bytes within" in r.message for r in caplog.records)


def test_start_screenrecord_skips_the_first_bytes_wait_when_the_clear_failed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A leftover file that could not be removed would satisfy the wait before this recording wrote
    # anything, so the pid confirmation — which a stale file cannot fool — decides instead.
    device = FakeDevice(pids=["", "1234"], sizes=["0", "512"], first_bytes="1", rm_fails=True)

    with caplog.at_level("WARNING"):
        interval = intervals.start_screenrecord(
            "SER",
            tmp_path / "scenario.mp4",
            spawn=lambda a, o: FakeProc(),
            run=device,
            confirm_started=True,
        )

    assert device.first_bytes_waits() == []
    assert isinstance(interval.true_start, float)
    assert any("could not clear" in r.message for r in caplog.records)


def test_await_screenrecord_first_bytes_reads_only_the_last_line_and_survives_a_probe_error() -> (
    None
):
    def banner_then_answer(argv: list[str]) -> str:
        return "WARNING: linker banner 1\n0\n"

    def failing(argv: list[str]) -> str:
        raise OSError("device offline")

    assert (
        intervals._await_screenrecord_first_bytes("SER", banner_then_answer, "/x.mp4", 1.0) is None
    )
    assert intervals._await_screenrecord_first_bytes("SER", failing, "/x.mp4", 1.0) is None


def test_an_interval_whose_origin_is_not_measured_keeps_no_measured_start(tmp_path: Path) -> None:
    # A readable mp4 inside the origin window would otherwise be trusted — and for screenrecord it
    # is late by however long the screen sat still before the stop.
    path = tmp_path / "v.mp4"
    path.write_bytes(_mp4_bytes(2.5))
    interval = intervals.Interval(
        kind="video",
        path=path,
        spawned_at=time.monotonic() - 2.6,
        measure_origin=False,
        _proc=FakeProc(),
    )
    interval.stop()
    assert interval.measured_start is None


def test_adopt_keeps_whether_the_origin_is_measured(tmp_path: Path) -> None:
    # The production Android path adopts a prestarted recording; dropping the flag there would
    # quietly turn the end-based measurement back on after the first byte already anchored it.
    inner = intervals.Interval(kind="video", path=tmp_path / "pre.mp4", measure_origin=False)
    assert intervals.adopt(inner, tmp_path / "out.mp4").measure_origin is False


def test_start_screenrecord_makes_no_size_probe_without_confirm_started(tmp_path: Path) -> None:
    # Every existing caller leaves `confirm_started` off, and must pay no extra device round trip
    # for a check it never asked for.
    device = FakeDevice()
    intervals.start_screenrecord(
        "SER", tmp_path / "scenario.mp4", spawn=lambda a, o: FakeProc(), run=device
    )
    assert device.size_probes() == []


def test_await_screenrecord_growing_returns_as_soon_as_the_file_grows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A real condition wait, not a fixed sleep: growth on the first poll returns immediately, so no
    # clock needs monkeypatching for this to finish.
    device = FakeDevice(sizes=["10"])
    assert intervals._await_screenrecord_growing("SER", device, "/sdcard/x.mp4", 0, timeout=60.0)
    assert len(device.size_probes()) == 1


def test_the_growth_poll_stays_cheap_on_the_launch_path(monkeypatch: pytest.MonkeyPatch) -> None:
    # This poll sits on the critical path — `AndroidEnvironment` prestarts the recording immediately
    # before it launches the app — and every probe is an `adb shell` round trip plus a device-side
    # shell spawn, competing with a cold start on a two-core emulator. So it must stay coarser than
    # its two siblings: the iOS twin `pread`s captured stderr on the host for free, and the pid
    # confirmation's answer is the video anchor, so its resolution is the measurement. This one
    # answers only yes or no.
    assert intervals._SCREENRECORD_GROWTH_POLL > 0.2
    # And a full stall — the worst case, the only one that pays more than a single probe — must stay
    # in single digits rather than the ~25 round trips a 0.2s cadence would spend. Driven on a fake
    # clock that each `sleep` advances, so this counts the probes the cadence really produces rather
    # than however many a no-op `sleep` would spin through.
    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    device = FakeDevice(sizes=["0"])  # never grows, so the poll runs to its deadline

    assert not intervals._await_screenrecord_growing(
        "SER", device, "/sdcard/x.mp4", 0, timeout=intervals._VIDEO_START_TIMEOUT
    )
    assert len(device.size_probes()) <= 10


def test_await_screenrecord_growing_retries_past_a_transient_probe_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A stalled device is exactly where the probe itself is most likely to fail transiently, so a
    # failed read is an unmet condition to retry, never a reason to declare the recording dead.
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    calls = 0

    def run(argv: list[str]) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise subprocess.CalledProcessError(1, argv)
        return "512"

    assert intervals._await_screenrecord_growing("SER", run, "/sdcard/x.mp4", 0, timeout=60.0)


def test_screenrecord_baseline_size_discloses_a_failed_probe(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A 0 from a failed probe reads as "no leftover bytes", silently disabling the stale-retry guard
    # the baseline exists for — so it must be said out loud rather than mistimed in silence.
    def run(argv: list[str]) -> str:
        raise subprocess.CalledProcessError(1, argv)

    with caplog.at_level("WARNING"):
        assert intervals._screenrecord_baseline_size("SER", run, "/sdcard/x.mp4") == 0
    assert any("could not size" in r.message for r in caplog.records)


def test_await_screenrecord_started_warns_on_timeout(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # If the device-side process never appears, the wait gives up at the deadline rather than hang,
    # leaving true_start unconfirmed — with a warning so a scenario whose video never started is
    # diagnosable rather than silently mistimed.
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    def run(argv: list[str]) -> str:
        return ""  # never reports as running

    with caplog.at_level("WARNING"):
        result = intervals._await_screenrecord_started(
            "SER", run, frozenset(), timeout=0.01, poll=0.001
        )
    assert result is None
    assert any("did not appear" in r.message for r in caplog.records)


def test_await_screenrecord_started_retries_past_a_transient_probe_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A transient adb hiccup (device offline for one poll, an adb server restart) must not abort
    # the whole wait the way `_await_screenrecord_stopped` deliberately does — nothing here needs to
    # avoid hanging a pull, so retrying to the deadline is strictly more resilient.
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    replies: Iterator[str | Exception] = iter(
        [OSError("adb gone"), "1234"]
    )  # one transient failure, then the real pid

    def run(argv: list[str]) -> str:
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    result = intervals._await_screenrecord_started("SER", run, frozenset(), timeout=1.0, poll=0.001)
    assert isinstance(result, float)


def test_await_screenrecord_started_warns_on_persistent_probe_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A probe that never recovers must still give up at the deadline rather than hang forever, with
    # the same "did not appear" disclosure a plain timeout gets — the caller cannot tell "adb is
    # broken" from "the process never started" apart anyway, and both leave the scenario uncorrected.
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    def run(argv: list[str]) -> str:
        raise OSError("adb gone")

    with caplog.at_level("WARNING"):
        result = intervals._await_screenrecord_started(
            "SER", run, frozenset(), timeout=0.01, poll=0.001
        )
    assert result is None
    assert any("did not appear" in r.message for r in caplog.records)


def test_screenrecord_pids_warns_when_the_baseline_probe_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The adb twin of `_file_size(disclose=True)`: an empty baseline reads as "nothing was running
    # device-side", so a failed pre-spawn probe silently disables the leaked-process guard the
    # baseline exists for — it must disclose rather than mistime the scenario silently.
    def run(argv: list[str]) -> str:
        raise OSError("adb gone")

    with caplog.at_level("WARNING"):
        pids = intervals._screenrecord_pids("SER", run)
    assert pids is None
    assert any("could not probe device-side screenrecord" in r.message for r in caplog.records)


def test_start_screenrecord_pull_failure_surfaces(tmp_path: Path) -> None:
    # The pull is deliberately NOT suppressed: swallowing it would leave a video artifact path with
    # no file behind it. A failed pull must propagate out of stop() (the FileSink then drops it).
    proc = FakeProc()

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        return proc

    def run(argv: list[str]) -> str:
        if "pull" in argv:
            raise subprocess.CalledProcessError(1, argv)
        return ""

    interval = intervals.start_screenrecord("SER", tmp_path / "scenario.mp4", spawn=spawn, run=run)
    with pytest.raises(subprocess.CalledProcessError):
        interval.stop()


def test_start_logcat_streams_to_file(tmp_path: Path) -> None:
    from bajutsu.common.backend_cli import adb

    calls: list[tuple[list[str], Path | None]] = []
    proc = FakeProc()

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        calls.append((argv, stdout_path))
        return proc

    path = tmp_path / "device.log"
    interval = intervals.start_logcat("SER", path, spawn=spawn)
    assert interval.kind == "deviceLog" and interval.provider == "adb"
    argv, stdout_path = calls[0]
    assert argv == adb.logcat_cmd("SER")
    assert stdout_path == path  # the logcat stream is written to the file
    assert interval.stop() == path
    assert proc.stopped_with == signal.SIGTERM


def test_interval_kinds_registry() -> None:
    assert frozenset({"video", "deviceLog", "appTrace", "webcam"}) == intervals.INTERVAL_KINDS


# --- appTrace: log-marker interval parsing ---

_NDJSON = "\n".join(
    [
        '{"eventType": "logEvent", "eventMessage": "reindex started",'
        ' "timestamp": "2026-06-05 01:01:11.681183+0900"}',
        '{"eventType": "logEvent", "eventMessage": "noise here",'
        ' "timestamp": "2026-06-05 01:01:11.900000+0900"}',
        "not json — should be skipped",
        '{"eventType": "logEvent", "eventMessage": "reindex finished",'
        ' "timestamp": "2026-06-05 01:01:12.881183+0900"}',
    ]
)


def test_parse_app_trace_pairs_markers() -> None:
    trace = intervals.parse_app_trace(_NDJSON)
    assert len(trace) == 1
    interval = trace[0]
    assert interval["name"] == "reindex"
    assert interval["durationMs"] == 1200.0  # 12.881 - 11.681 = 1.2s
    assert json_str(interval["begin"]).startswith("2026-06-05T01:01:11")


def test_parse_app_trace_skips_lines_that_are_not_timed_log_events() -> None:
    # The raw stream opens with a plain-text preamble, and a marker without a usable stamp cannot
    # be timed, so each is skipped without losing the pair around it.
    def event(message: str, stamp: object, kind: str = "logEvent") -> str:
        return json.dumps({"eventType": kind, "eventMessage": message, "timestamp": stamp})

    text = "\n".join(
        [
            "Filtering the log data using a predicate",
            "",
            event("load started", "2026-01-01 00:00:00.000000+0000"),
            event("load finished", "2026-01-01 00:00:09.000000+0000", kind="activityCreateEvent"),
            event("load finished", None),
            event("load finished", "yesterday"),
            event("load finished", "2026-01-01 00:00:01.000000+0000"),
        ]
    )
    (interval,) = intervals.parse_app_trace(text)
    assert interval["name"] == "load"
    assert interval["durationMs"] == 1000


def test_parse_app_trace_ignores_unpaired() -> None:
    text = (
        '{"eventType": "logEvent", "eventMessage": "load started",'
        ' "timestamp": "2026-06-05 01:01:11.000000+0900"}'
    )
    assert intervals.parse_app_trace(text) == []


def test_subprocess_proc_closes_file_on_popen_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If Popen raises after the output file is opened, the file handle must be closed."""
    import subprocess as sp

    out = tmp_path / "out.log"
    opened_files: list[IO[Any]] = []
    _real_open = Path.open

    def tracking_open(self: Path, *a: Any, **kw: Any) -> IO[Any]:
        f: IO[Any] = _real_open(self, *a, **kw)
        opened_files.append(f)
        return f

    monkeypatch.setattr(Path, "open", tracking_open)
    monkeypatch.setattr(sp, "Popen", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("no")))

    with contextlib.suppress(OSError):
        intervals._SubprocessProc(["fake"], out)
    assert len(opened_files) == 1
    assert opened_files[0].closed, "file handle leaked — not closed after Popen failure"


def test_subprocess_proc_kills_after_timeout_when_signal_ignored() -> None:
    # A process that ignores the stop signal is hard-killed once the finalize window elapses, so
    # stop() returns promptly instead of hanging. The window is generous for real video finalize; a
    # tiny one here keeps the test fast while proving the timeout is honored and the kill is the backstop.
    import sys
    import time

    proc = intervals._SubprocessProc(
        [
            sys.executable,
            "-c",
            "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(30)",
        ],
        None,
    )
    start = time.monotonic()
    proc.signal(signal.SIGINT)
    proc.wait(0.5)
    assert time.monotonic() - start < 10, (
        "stop() should kill after the timeout, not wait out sleep(30)"
    )


def test_app_trace_cmd() -> None:
    cmd = intervals.app_trace_cmd("UDID", "com.x.app")
    assert cmd[:6] == ["xcrun", "simctl", "spawn", "UDID", "log", "stream"]
    assert "--predicate" in cmd and 'subsystem == "com.x.app"' in cmd
    assert "ndjson" in cmd


def test_start_app_trace_writes_parsed_json(tmp_path: Path) -> None:
    raw = tmp_path / "appTrace.raw"
    out = tmp_path / "appTrace.json"
    proc = FakeProc()

    def spawn(argv: list[str], stdout_path: Path | None) -> FakeProc:
        assert stdout_path == raw
        raw.write_text(_NDJSON, encoding="utf-8")  # the "stream" writes raw ndjson
        return proc

    interval = intervals.start_app_trace("UDID", raw, out, "com.x.app", spawn=spawn)
    assert interval.kind == "appTrace"
    assert interval.stop() == out  # transform turns raw -> parsed json
    import json as _json

    parsed = _json.loads(out.read_text())
    assert parsed[0]["name"] == "reindex" and parsed[0]["durationMs"] == 1200.0


# --- the recording's own origin, measured from the finished file ---


def _mp4_bytes(seconds: float) -> bytes:
    """A minimal ISO base media file whose movie header states `seconds` of footage."""
    import struct

    def box(kind: bytes, payload: bytes) -> bytes:
        return (len(payload) + 8).to_bytes(4, "big") + kind + payload

    mvhd = bytes([0]) + b"\0\0\0" + b"\0" * 8 + struct.pack(">II", 1000, round(seconds * 1000))
    return box(b"ftyp", b"isom") + box(b"moov", box(b"mvhd", mvhd + b"\0" * 80))


def test_start_video_stamps_the_span_its_duration_is_checked_against(tmp_path: Path) -> None:
    # `spawned_at` is the one instant that is never in doubt — no confirmation, no signal — which is
    # what makes it the bound a measured duration is sanity-checked against.
    interval = intervals.start_video("UDID", tmp_path / "v.mp4", spawn=lambda argv, out: FakeProc())
    assert isinstance(interval.spawned_at, float)


def test_stop_measures_where_the_footage_begins_from_the_finished_file(tmp_path: Path) -> None:
    # The origin a report seeks against: the recording states its own duration and `stop()` knows
    # when it ended, so the origin is a measurement rather than the start-confirmation proxy — which
    # arrives at whatever distance from the first frame its own signal happens to have. A spawn 2.6s
    # back puts a 2.5s clip's first frame a tenth of a second after it: inside the window a
    # recording can open in, from both sides.
    path = tmp_path / "v.mp4"
    path.write_bytes(_mp4_bytes(2.5))
    interval = intervals.Interval(
        kind="video", path=path, spawned_at=time.monotonic() - 2.6, _proc=FakeProc()
    )
    before = time.monotonic()
    interval.stop()
    assert interval.measured_start is not None
    # 2.5s of footage ending at the stop: the origin is 2.5s before it, give or take the instants
    # this test itself spends around the call.
    assert before - 2.5 - 0.5 < interval.measured_start <= before - 2.5 + 0.5


def test_a_duration_longer_than_the_recording_was_open_for_is_not_a_measurement(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A container written at a nominal frame rate can state more seconds than the recorder ever ran
    # — Playwright's short clips do. Trusting that would place the origin before the recorder
    # existed, which is the near side of the window the spawn bounds, so the proxy stays in charge.
    path = tmp_path / "v.mp4"

    def spawn(argv: list[str], out: Path | None) -> FakeProc:
        path.write_bytes(_mp4_bytes(600.0))
        return FakeProc()

    interval = intervals.start_video("UDID", path, spawn=spawn)
    with caplog.at_level("DEBUG"):
        interval.stop()
    assert interval.measured_start is None
    assert any("outside the window a recording can open in" in r.message for r in caplog.records)


def test_a_lane_wide_start_ceiling_does_not_widen_the_measured_origin_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The window's far side is `_ORIGIN_STARTUP_CEILING` — a claim about how long a *recorder* can
    # take to open its first frame — deliberately not `_video_start_timeout()`, which says only how
    # patient a lane chose to be. While the two were one value, the iOS lane's 20s override silently
    # admitted origins twenty seconds past the spawn, which no recording can actually have.
    monkeypatch.setenv(intervals._VIDEO_START_TIMEOUT_ENV, "600")
    path = tmp_path / "v.mp4"
    interval = intervals.start_video("UDID", path, spawn=lambda argv, out: FakeProc())
    # A clip far shorter than the span it was open for puts its origin long after the spawn.
    path.write_bytes(_mp4_bytes(0.5))
    assert interval.spawned_at is not None
    interval.spawned_at -= intervals._ORIGIN_STARTUP_CEILING + 10.0
    with caplog.at_level("DEBUG"):
        interval.stop()
    assert interval.measured_start is None
    assert any("outside the window a recording can open in" in r.message for r in caplog.records)


def test_an_unreadable_recording_leaves_the_origin_to_the_start_proxy(tmp_path: Path) -> None:
    # A dropped pull or a truncated finalize must degrade to the behavior every run had before this,
    # never to a guessed origin.
    path = tmp_path / "v.mp4"
    interval = intervals.start_video("UDID", path, spawn=lambda argv, out: FakeProc())
    interval.stop()
    assert interval.measured_start is None


def test_only_a_video_interval_measures_its_origin(tmp_path: Path) -> None:
    # A log stream has no timeline to anchor and no duration to read; asking would just cost a read.
    path = tmp_path / "device.log"
    path.write_bytes(_mp4_bytes(1.0))  # even so shaped, a deviceLog is never measured
    interval = intervals.start_device_log("UDID", path, spawn=lambda argv, out: FakeProc())
    interval.stop()
    assert interval.measured_start is None


def test_the_end_instant_follows_where_the_recording_actually_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two shapes, one difference: a subprocess recorder stops the moment the signal lands and then
    # spends its finalize writing a clip it already captured, while Playwright films right through
    # the context close `stop()` performs. Run the same slow stop under both flags — the flagged one
    # must place the origin a whole close later, which is exactly the tail the other must not charge
    # to the recording's head. A fake clock that only the stop advances keeps the comparison exact:
    # with a real sleep, a loaded runner's scheduling noise exceeded any tolerance worth asserting.
    close_seconds = 0.05
    now = 1000.0
    monkeypatch.setattr(time, "monotonic", lambda: now)

    class SlowStop:
        def signal(self, sig: int) -> None:
            nonlocal now
            now += close_seconds

        def wait(self, timeout: float) -> None:
            pass

        def await_stderr(self, needle: str, timeout: float) -> float | None:
            return None

        def await_stdout(self, timeout: float) -> float | None:
            return None

    def measured(*, stops_when_stop_returns: bool) -> float:
        path = tmp_path / f"v-{stops_when_stop_returns}.mp4"
        path.write_bytes(_mp4_bytes(1.0))
        interval = intervals.Interval(
            kind="video",
            path=path,
            spawned_at=time.monotonic() - 1.1,
            _proc=SlowStop(),
            stops_when_stop_returns=stops_when_stop_returns,
        )
        interval.stop()
        assert interval.measured_start is not None
        return interval.measured_start - time.monotonic()  # relative, so the two are comparable

    at_signal = measured(stops_when_stop_returns=False)
    at_return = measured(stops_when_stop_returns=True)
    assert at_return - at_signal == pytest.approx(close_seconds)


def test_adopt_carries_the_span_bound_onto_the_relocated_capture(tmp_path: Path) -> None:
    # `spawned_at` bounds the duration check, and a recording's spawn does not move because its file
    # is later relocated — the same reason `adopt` carries the start confirmation forward.
    running = intervals.Interval(kind="video", path=tmp_path / "tmp.mp4", spawned_at=12.5)
    assert intervals.adopt(running, tmp_path / "final.mp4").spawned_at == 12.5


def test_adopt_measures_the_relocated_file_not_the_temp_one(tmp_path: Path) -> None:
    # Android records to a temp path and the sink adopts it; the wrapper's own stop is the one that
    # sees the finalized file at its artifact path, so that is where the origin is measured from.
    temp = tmp_path / "_tmp" / "prestart-UDID.mp4"
    temp.parent.mkdir()
    temp.write_bytes(_mp4_bytes(1.5))
    running = intervals.Interval(
        kind="video", path=temp, spawned_at=time.monotonic() - 1.6, _proc=FakeProc()
    )

    target = tmp_path / "scenario" / "scenario.mp4"
    adopted = intervals.adopt(running, target)
    before = time.monotonic()
    assert adopted.stop() == target
    assert adopted.measured_start is not None
    assert before - 1.5 - 0.5 < adopted.measured_start <= before - 1.5 + 0.5


def test_a_recorder_that_stopped_itself_is_not_measured(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # The opposite failure to an over-long duration, and the one the span bound alone cannot see:
    # Android's `screenrecord` stops at its own time limit, so a scenario outlasting that ceiling
    # signals a recorder that quit long before. The duration is comfortably *under* the span, yet
    # `ended_at` is not when the recording ended, so the origin lands late by that whole gap —
    # silently worse than the proxy it would outrank. Spawned 60s ago with a 1s clip: the first
    # frame would sit 59s after the spawn, which no recorder's startup explains.
    path = tmp_path / "v.mp4"
    path.write_bytes(_mp4_bytes(1.0))
    interval = intervals.Interval(
        kind="video", path=path, spawned_at=time.monotonic() - 60.0, _proc=FakeProc()
    )
    with caplog.at_level("DEBUG"):
        interval.stop()
    assert interval.measured_start is None
    assert any("outside the window a recording can open in" in r.message for r in caplog.records)


def test_a_recording_with_no_spawn_instant_stays_on_the_proxy(tmp_path: Path) -> None:
    # `spawned_at` is what the two inputs are checked against, so a provider that stamps none leaves
    # the origin unvalidated — and an unchecked origin is what the window exists to refuse.
    path = tmp_path / "v.mp4"
    path.write_bytes(_mp4_bytes(1.0))
    interval = intervals.Interval(kind="video", path=path, _proc=FakeProc())
    interval.stop()
    assert interval.measured_start is None


class _StopDevice:
    """An `adb` runner for the stop path: a leaked `screenrecord` (999) outlives this one (1234).

    `own_exits_on_kill` models a device whose `adb shell` never relays the local SIGINT: this
    recording's pid then stays until the device-side interrupt reaches it.
    """

    def __init__(self, *, own_exits_on_kill: bool = False) -> None:
        self.stopped = False
        self.killed: list[str] = []
        self.polls_after_stop = 0
        self._own_exits_on_kill = own_exits_on_kill
        self._spawned = False

    def spawn(self, argv: list[str], stdout_path: Path | None) -> FakeProc:
        self._spawned = True
        device = self

        class _Proc(FakeProc):
            def signal(self, sig: int) -> None:
                super().signal(sig)
                device.stopped = True

            def wait(self, timeout: float) -> None:
                pass

        return _Proc()

    def _own_alive(self) -> bool:
        if not self._spawned:
            return False
        if self._own_exits_on_kill:
            return "1234" not in self.killed
        # The relayed SIGINT finalizes this recording within one poll of the stop.
        return not (self.stopped and self.polls_after_stop > 1)

    def __call__(self, argv: list[str]) -> str:
        tail = argv[-1]
        if "pgrep" in tail:
            if self.stopped:
                self.polls_after_stop += 1
            return "999 1234" if self._own_alive() else "999"
        if tail.startswith("for p in "):
            self.killed.extend(tail.removeprefix("for p in ").split(";")[0].split())
        return ""


def _bounded_sleep(monkeypatch: pytest.MonkeyPatch, limit: int = 50) -> None:
    # A stop that waits for a process which never exits spins to its 120s deadline; fail fast instead.
    calls = {"n": 0}

    def sleep(_s: float) -> None:
        calls["n"] += 1
        if calls["n"] > limit:
            raise AssertionError("stop() is still waiting for a screenrecord that is not its own")

    monkeypatch.setattr(time, "sleep", sleep)


def test_screenrecord_stop_ignores_a_leaked_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A screenrecord already running before this one spawned (a crash-retry's leak, another tool's
    # recording) must not hold this recording's stop until the finalize deadline: the scenario's
    # steps are done, so the run must end as soon as *this* recording has finalized.
    _bounded_sleep(monkeypatch)
    device = _StopDevice()
    target = tmp_path / "scenario.mp4"
    interval = intervals.start_screenrecord("SER", target, spawn=device.spawn, run=device)
    with caplog.at_level("WARNING"):
        assert interval.stop() == target
    assert not any("still running" in r.message for r in caplog.records)
    assert "999" not in device.killed  # the leaked recording is never signalled


def test_screenrecord_stop_interrupts_its_own_device_side_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Where `adb shell` does not relay the local SIGINT, the device-side recorder would run on to its
    # 180s limit; the stop interrupts that one process device-side so it finalizes now.
    _bounded_sleep(monkeypatch)
    device = _StopDevice(own_exits_on_kill=True)
    target = tmp_path / "scenario.mp4"
    interval = intervals.start_screenrecord("SER", target, spawn=device.spawn, run=device)
    assert interval.stop() == target
    assert device.killed == ["1234"]


def test_screenrecord_stop_without_a_baseline_waits_for_every_recorder_and_signals_none(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # With no pre-spawn baseline this recording cannot be told apart from another, so the stop keeps
    # the wait on every recorder (warning at its deadline) and never signals a process it cannot
    # prove is its own.
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    device = _StopDevice()
    device.spawn([], None)
    with caplog.at_level("WARNING"):
        intervals._await_screenrecord_stopped("SER", device, None, timeout=0.01, poll=0.001)
    assert any("still running" in r.message for r in caplog.records)
    assert device.killed == []


def test_interrupt_pids_cmd_quotes_each_pid() -> None:
    from bajutsu.common.backend_cli import adb

    # The pids come from device output, so a metacharacter must not run as extra shell.
    cmd = adb.interrupt_pids_cmd("SER", ["1234", "1;reboot"])
    assert cmd[-1].startswith("for p in 1234 '1;reboot'; do ")


@pytest.mark.skipif(not Path("/proc/self/status").exists(), reason="reads /proc, as Android does")
def test_a_second_interrupt_spares_a_recorder_that_is_already_finalizing(tmp_path: Path) -> None:
    from bajutsu.common.backend_cli import adb

    # `screenrecord` catches one stop signal and restores the default action, so a second one kills
    # it before it writes the `moov` atom. This stand-in stops the same way, then finalizes on cue.
    recorder = (
        "import pathlib, signal, sys, time\n"
        "root = pathlib.Path(sys.argv[1])\n"
        "def stop(*_):\n"
        "    signal.signal(signal.SIGINT, signal.SIG_DFL)\n"
        "    (root / 'stopping').touch()\n"
        "signal.signal(signal.SIGINT, stop)\n"
        "(root / 'ready').touch()\n"
        "while not (root / 'finish').exists():\n"
        "    time.sleep(0.01)\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", recorder, str(tmp_path)])

    def appears(name: str) -> None:
        deadline = time.monotonic() + 10
        while not (tmp_path / name).exists():
            assert time.monotonic() < deadline, name
            time.sleep(0.01)

    try:
        script = adb.interrupt_pids_cmd("SER", [str(proc.pid)])[-1]
        appears("ready")
        subprocess.run(["sh", "-c", script], check=True)
        appears("stopping")
        subprocess.run(["sh", "-c", script], check=True)
        (tmp_path / "finish").touch()
        assert proc.wait(timeout=10) == 0
    finally:
        proc.kill()


def test_screenrecord_stop_ignores_non_pid_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    # A banner word in the pgrep output is not a process this recording owns; it must not hold the
    # stop to its deadline.
    _bounded_sleep(monkeypatch)
    replies = iter(["banner 1234", "banner"])
    killed: list[str] = []

    def run(argv: list[str]) -> str:
        if "pgrep" in argv[-1]:
            return next(replies)
        killed.append(argv[-1])
        return ""

    intervals._await_screenrecord_stopped("SER", run, frozenset(), poll=0.001)
    assert [cmd.split(";")[0] for cmd in killed] == ["for p in 1234"]


def test_screenrecord_stop_retries_a_failed_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    # One transient adb failure must not disable the device-side interrupt for the rest of the stop.
    _bounded_sleep(monkeypatch)
    sends = {"n": 0}

    def run(argv: list[str]) -> str:
        if "pgrep" in argv[-1]:
            return "" if sends["n"] >= 2 else "1234"
        sends["n"] += 1
        if sends["n"] == 1:
            raise OSError("device offline")
        return ""

    intervals._await_screenrecord_stopped("SER", run, frozenset(), poll=0.001)
    assert sends["n"] == 2


def test_run_levels_match_the_streams_own() -> None:
    from bajutsu.run.cli import DeviceLogLevel

    assert tuple(level.value for level in DeviceLogLevel) == intervals.DEVICE_LOG_LEVELS


def test_run_refuses_an_unknown_log_level_at_parse_time() -> None:
    # Exit 2 before any device work, rather than a ValueError at the first deviceLog capture.
    from typer.testing import CliRunner

    from bajutsu.cli import app

    result = CliRunner().invoke(app, ["run", "--target", "t", "--log-level", "verbose"])
    assert result.exit_code == 2
    # CI's terminal gets colored help, whose escape codes split the option name; compare plain text.
    assert "--log-level" in re.sub(r"\x1b\[[0-9;]*m", "", result.output)


def test_file_sink_hands_its_log_level_to_the_device_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `run --log-level` reaches the stream through the sink, as `--log-predicate` does.
    from bajutsu.common.evidence.core.file_sink import FileSink

    seen: dict[str, object] = {}

    def fake_start(udid: str, path: Path, predicate: str | None = None, **kw: object) -> object:
        seen.update(udid=udid, predicate=predicate, level=kw.get("level"))
        return intervals.Interval(kind="deviceLog", path=path, _proc=FakeProc())

    monkeypatch.setattr(intervals, "start_device_log", fake_start)
    sink = FileSink(tmp_path, udid="UDID", log_predicate='process == "X"', log_level="debug")
    sink._start_simctl_interval("deviceLog", tmp_path / "device.log", "scenario")
    assert seen == {"udid": "UDID", "predicate": 'process == "X"', "level": "debug"}
