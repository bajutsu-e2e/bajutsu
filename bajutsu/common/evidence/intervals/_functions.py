"""Start, stop, and adopt an interval capture, correcting its origin against its own spawn."""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import re
import shutil
import signal
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from bajutsu.common import stall_diagnostics
from bajutsu.common.backend_cli import adb, simctl
from bajutsu.common.drivers import tracing
from bajutsu.common.evidence import media

from ._start_watch import _StartWatch
from ._subprocess_proc import _SubprocessProc
from .interval import _STOP_TIMEOUT, Interval
from .proc import Proc

_logger = logging.getLogger(__name__)
ADB_PROVIDER = "adb"
_JOIN_SCRIPT = Path(__file__).with_name("join_segments.swift")
# The recording that can change display, by device: a Simulator records one at a time, and the step
# that poses it reaches the recording by nothing but the udid.
_following: dict[str, _FollowingRecorder] = {}
# The join compiles a Swift script and then re-encodes the whole clip, so its deadline grows with
# the footage instead of taking the flat one a `simctl` call gets.
_JOIN_COMPILE_ALLOWANCE = 120.0
_JOIN_SECONDS_PER_SECOND = 4.0
_VIDEO_FINALIZE_TIMEOUT = 120.0
# How long `confirm_started` waits for a recording's start signal — simctl's `Recording started` on
# stderr, or the Android device-side process appearing — before giving up. Generous versus reported
# simctl/adb startup jitter, small versus the finalize timeouts above; the report's video-sync
# correction just goes uncorrected for this scenario on timeout. Overridable per lane, like the
# CI-sensitive xcuitest timeouts it sits beside (BE-0348).
_VIDEO_START_TIMEOUT = 5.0
_VIDEO_START_TIMEOUT_ENV = "BAJUTSU_VIDEO_START_TIMEOUT"
# The line `simctl io recordVideo` writes to stderr once its first frame has been processed. Its own
# `--help` names this as the signal to wait on, and it is the *only* one it offers: the mp4 stays
# zero bytes for the whole recording and is written whole at finalize, so a file-growth probe — what
# stood here before — could never confirm a start and spent its entire ceiling on every scenario.
_RECORDING_STARTED = "Recording started"
# How far *before* its own spawn a measured origin may sit before `_measured_start` stops trusting
# it. Covers the ordinary sub-frame slop — a container rounds its duration up to a whole frame, and
# the spawn instant is stamped just before a recorder that begins a beat later — without admitting a
# nominal-frame-rate timeline, whose excess grows with the recording rather than staying inside one
# frame.
_ORIGIN_SLACK = 0.2
# The far side of that same window: how long after its spawn a recorder may plausibly have opened
# its first frame. This is a claim about the *recorder* — measured at 0.15s for `simctl io
# recordVideo` on Xcode 26.6 — not about how patient a lane chose to be, so it is deliberately not
# `_video_start_timeout()`. Tying the two let `BAJUTSU_VIDEO_START_TIMEOUT: "20"` silently widen the
# iOS lane's origin acceptance to twenty seconds, admitting origins no recording can actually have.
_ORIGIN_STARTUP_CEILING = 5.0
# The shared tail of both confirmation-timeout warnings (iOS start signal, Android device-side
# process), so the two backends always describe the same condition identically. It claims only what
# the timeout establishes — that the *confirmation* is unavailable. The anchor can still be measured
# from the finished recording's own duration, which is not known until `stop()`, so an operator
# debugging a seek must not read this as "the anchor is wrong".
_ANCHOR_UNCORRECTED_MSG = (
    "this scenario's recording start could not be confirmed; its report seek offsets fall back to "
    "the scenario's own start unless the finished recording can state its duration"
)


# A `simctl spawn … log stream` signalled during its startup can die without passing the signal on,
# leaving the guest process running and still writing the capture file; seen only before the stream's
# first output (its header line, or a filtered stream's `Filtering the log data` preamble). So the
# start waits for that output, and a stop whose start gave up waits once more before signalling. The
# guest writes the output itself, so it does not prove `simctl` is ready to forward: after every stop,
# whatever still holds the capture file open is ended (`_end_orphaned_log_stream`).
_LOG_STREAM_START_TIMEOUT = 10.0
_LOG_STREAM_STOP_GRACE = 30.0
# Ceilings for finding an orphan (`lsof`) and for it to exit once signalled.
_LSOF_TIMEOUT = 10.0
_ORPHAN_EXIT_TIMEOUT = 5.0
_ORPHAN_EXIT_POLL = 0.05


# spawn(argv, stdout_path) -> a running process (stdout written to the file if given)
Spawn = Callable[[list[str], "Path | None"], Proc]


# How often the growth check asks the device for the recording's size. Deliberately coarser than
# either sibling poll, because this one is the only poll of the three that is both *device-side* and
# *purely diagnostic*. The iOS twin (`_STDERR_POLL`) also polls at 0.05s, but it `pread`s the
# child's captured stderr on the host — a read that costs nothing.
# `_await_screenrecord_started` also round-trips to the device, but at 0.2s because, when the
# first-bytes wait (`_await_screenrecord_first_bytes`, which waits device-side in one shell rather
# than polling from here) could not answer, its answer *is* the video anchor, so its resolution is
# the measurement. This check answers only yes or no, and it
# sits on the critical path: `AndroidEnvironment` prestarts the recording immediately
# before it launches the app, so every probe here is an `adb shell` round trip and a device-side
# shell spawn competing with a cold start on a two-core emulator. One second resolves "is it
# producing?" just as well as a fifth of one, at a fifth of the traffic.
_SCREENRECORD_GROWTH_POLL = 1.0
# How often `_await_screenrecord_started` asks the device for a new `screenrecord` pid. Also the
# smallest budget that wait is handed, so it always makes at least one probe even when the
# first-bytes wait before it spent their shared deadline.
_SCREENRECORD_PID_POLL = 0.2


# --- appTrace: pair start/finish log markers into timed intervals ---
#
# os_signpost intervals are meant for Instruments and do not show up in `log stream`,
# so appTrace works off ordinary log markers: a message "<name> started" opens an
# interval and "<name> finished" (or ended/done) closes it, timed by the log stamps.

_BEGIN = re.compile(r"^(?P<name>.+?) (?:started|begin)$")
_END = re.compile(r"^(?P<name>.+?) (?:finished|ended|done|end)$")


def record_video_cmd(udid: str, path: str, display: int | None = None) -> list[str]:
    """Build the simctl command that records the screen to `path` (h264)."""
    # Validate the udid inline — as simctl's own builders and adb's `screenrecord_cmd`
    # (via `checked_serial`) do — so this evidence-capture argv can't carry an option-injecting
    # / metacharacter id even if reached without the earlier `simctl.Env` boundary check.
    return [
        *simctl.simctl_command(),
        "io",
        simctl.validated_udid(udid),
        "recordVideo",
        "--codec",
        "h264",
        *([] if display is None else [f"--display={display}"]),
        path,
    ]


# The `log stream --level` values `run --log-level` accepts.
DEVICE_LOG_LEVELS = ("default", "info", "debug")
# Leaves out XCTest's accessibility-query trace: the runner's own queries cause it in the app,
# SpringBoard, and testmanagerd alike, and it buries their other lines (BE-0591).
# It names a driver mechanism, not an app, and excludes rather than includes so that the alerts and
# termination reasons a failure investigation needs stay in the log.
_DEFAULT_DEVICE_LOG_PREDICATE = 'NOT (subsystem == "com.apple.dt.xctest" AND category == "Default")'


def device_log_cmd(udid: str, predicate: str | None = None, level: str = "info") -> list[str]:
    """Build the simctl command that streams the device log, filtered by `predicate`.

    An empty `predicate` leaves out XCTest's accessibility-query trace alone. Any other value
    replaces that default, so `TRUEPREDICATE` applies no filter; `level` still applies.

    `info` by default, not `debug`: a debug stream makes every process in the Simulator emit its debug
    messages, which on a loaded CI host ran to thousands of lines a second and starved the runner it
    was meant to diagnose. Info is kept, since the stream's own default would drop an app's
    `Logger.info` lines too. `run --log-level debug` asks for debug back where a failure needs it.

    Raises:
        ValueError: `level` is not one of `DEVICE_LOG_LEVELS`.
    """
    if level not in DEVICE_LOG_LEVELS:
        raise ValueError(f"unknown device log level {level!r}; expected one of {DEVICE_LOG_LEVELS}")
    return [
        *simctl.simctl_command(),
        "spawn",
        simctl.validated_udid(udid),
        "log",
        "stream",
        "--level",
        level,
        "--style",
        "compact",
        "--predicate",
        predicate or _DEFAULT_DEVICE_LOG_PREDICATE,
    ]


def app_trace_cmd(udid: str, subsystem: str) -> list[str]:
    """Build the simctl command that streams the app's os_log `subsystem` as ndjson."""
    return [
        *simctl.simctl_command(),
        "spawn",
        simctl.validated_udid(udid),
        "log",
        "stream",
        "--predicate",
        f'subsystem == "{subsystem}"',
        "--style",
        "ndjson",
    ]


def _video_start_timeout() -> float:
    """The recording-start confirmation ceiling in seconds, from the env override or the default.

    Rejects a non-finite override (`inf`, `-inf`, `nan`) rather than passing it through `float()`'s
    successful parse: `inf` would turn the bounded confirmation poll unbounded — the fixed-wait
    determinism guarantee this whole timeout family exists to keep (prime directive 2) — and `nan`
    would silently produce a 0-second timeout (`max(0.0, nan)` keeps `0.0`, since every comparison
    against `nan` is `False`) rather than falling back to the compiled default like any other
    malformed value.
    """
    raw = os.environ.get(_VIDEO_START_TIMEOUT_ENV)
    if not raw:
        return _VIDEO_START_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        return _VIDEO_START_TIMEOUT
    return max(0.0, value) if math.isfinite(value) else _VIDEO_START_TIMEOUT


def spawn(argv: list[str], stdout_path: Path | None) -> Proc:
    """The real `Spawn`: run `argv` as a child, sending its stdout to `stdout_path`.

    Every capture below takes this as an injectable default, so a test can swap in a fake
    child without a device.
    """
    return _SubprocessProc(argv, stdout_path)


def _measured_start(path: Path, ended_at: float, spawned_at: float | None) -> float | None:
    """Where `path`'s footage begins on the monotonic clock, or None when it cannot be measured.

    A recording states its own duration, and `ended_at` is when it stopped, so the subtraction gives
    the instant its first frame was captured — the origin a report's seek offsets are relative to
    (the origin BE-0346 approximates with `true_start`).

    The subtraction is only as good as its two inputs, and each has a way of being wrong that the
    other cannot see:

    - The duration may not be a *wall-clock* measure, which is a property of the recorder rather
      than of this arithmetic: a container written at a nominal frame rate can state more seconds
      than the recorder was ever open for. That pushes the origin *before* the spawn.
    - `ended_at` may not be when the recording ended, because a recorder can stop itself. Android's
      `screenrecord` does exactly that at its own `SCREENRECORD_TIME_LIMIT_S` ceiling, so a scenario
      outlasting that ceiling stops signalling a recorder that quit minutes ago. That pushes the
      origin *after* the first frame, by the whole gap — silently worse than the proxy it outranks.

    `spawned_at` bounds both, because it is the one instant that needs no confirmation. A recording
    opens on its first frame somewhere between that spawn and `_ORIGIN_STARTUP_CEILING`; an origin
    outside that window says one of the two inputs is not describing this recording, so it is
    discarded rather than trusted. Debug rather than warning on every rejection: falling back to the
    start-confirmation proxy is the behavior every run had before this, not an evidence gap this
    function created.
    """
    duration = media.duration_seconds(path)
    if duration is None:
        _logger.debug("could not read %s's duration; its anchor stays on the start proxy", path)
        return None
    if spawned_at is None:
        # No bound, no measurement: a provider that stamps no spawn leaves nothing to check the two
        # inputs against, and an unchecked origin is exactly what the window below exists to refuse.
        _logger.debug("%s has no spawn instant to bound its origin; it stays on the proxy", path)
        return None
    origin = ended_at - duration
    # `_ORIGIN_SLACK` on the near side only: a sub-frame overshoot is ordinary rounding, while the
    # far side is the recorder's real startup and has a ceiling of its own.
    if not (spawned_at - _ORIGIN_SLACK) <= origin <= (spawned_at + _ORIGIN_STARTUP_CEILING):
        _logger.debug(
            "%s states %.3fs of footage ending at the stop, which puts its first frame %+.3fs from "
            "the spawn — outside the window a recording can open in, so its anchor stays on the "
            "start proxy",
            path,
            duration,
            origin - spawned_at,
        )
        return None
    return origin


@dataclass
class _Segment:
    path: Path
    origin: float
    duration: float


def _run_join(argv: list[str], timeout: float) -> None:
    """Run the join in its own process group, so a timeout also ends the compiler it started."""
    proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, start_new_session=True)
    try:
        returncode = proc.wait(timeout)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        raise
    if returncode:
        raise subprocess.CalledProcessError(returncode, argv)


class _FollowingRecorder:
    """A screen recording that moves between a foldable's displays, finalized as one clip.

    A device records one display at a time, so following the lit one means stopping and starting
    again. `stop()` joins the segments at the recording's own path, each at its own instant, so the
    report's step offsets hold across the joins.
    """

    def __init__(
        self,
        udid: str,
        path: Path,
        display: int,
        proc: Proc,
        spawned_at: float,
        spawn: Spawn,
        env_run: simctl.RunFn,
    ) -> None:
        self._udid = udid
        self._path = path
        self._display = display
        self._proc: Proc | None = proc
        self._current = path
        self._spawned_at = spawned_at
        self._spawn = spawn
        self._env_run = env_run
        self._segments: list[_Segment] = []
        self._signalled_at: float | None = None
        _following[udid] = self

    def await_stderr(self, needle: str, timeout: float) -> float | None:
        return self._proc.await_stderr(needle, timeout) if self._proc else None

    def await_stdout(self, timeout: float) -> float | None:
        return self._proc.await_stdout(timeout) if self._proc else None

    def follow(self) -> None:
        display = simctl.lit_display(self._udid, self._env_run, prefer=self._display)
        if display is None or display == self._display or self._proc is None:
            return
        self._finish_segment(signal.SIGINT, _VIDEO_FINALIZE_TIMEOUT)
        self._display = display
        self._current = self._path.with_name(
            f"{self._path.stem}.seg{len(self._segments)}{self._path.suffix}"
        )
        self._spawned_at = time.monotonic()
        try:
            self._proc = self._spawn(
                record_video_cmd(self._udid, str(self._current), display), None
            )
        except OSError as exc:
            simctl.forget_displays(self._udid)
            _logger.warning("could not record display %d: %s", display, exc)
            return
        if self._proc.await_stderr(_RECORDING_STARTED, _video_start_timeout()) is None:
            simctl.forget_displays(self._udid)
            _logger.warning("recordVideo on display %d did not confirm its start", display)

    def _finish_segment(self, sig: int, timeout: float, ended_at: float | None = None) -> None:
        if self._proc is None:
            return
        if ended_at is None:
            ended_at = time.monotonic()
            self._proc.signal(sig)
        self._proc.wait(timeout)
        self._proc = None
        if not self._current.is_file():
            _logger.warning("recordVideo wrote no file at %s", self._current)
            return
        duration = media.duration_seconds(self._current)
        origin = self._spawned_at if duration is None else ended_at - duration
        self._segments.append(_Segment(self._current, origin, duration or ended_at - origin))

    def signal(self, sig: int) -> None:
        if _following.get(self._udid) is self:
            del _following[self._udid]
        self._signalled_at = time.monotonic()
        if self._proc is not None:
            self._proc.signal(sig)

    def wait(self, timeout: float) -> None:
        self._finish_segment(signal.SIGINT, timeout, self._signalled_at)
        if len(self._segments) < 2:
            # The only footage can be a later segment, when the first recording wrote no file.
            for segment in self._segments:
                if segment.path != self._path:
                    segment.path.rename(self._path)
            return
        first = self._segments[0]
        head = self._path.with_name(f"{self._path.stem}.seg0{self._path.suffix}")
        first.path.rename(head)
        first.path = head
        argv = ["xcrun", "swift", str(_JOIN_SCRIPT), str(self._path)]
        for segment in self._segments:
            offset = max(0.0, segment.origin - first.origin)
            argv += [str(segment.path), f"{offset:.3f}", f"{segment.duration:.3f}"]
        footage = sum(segment.duration for segment in self._segments)
        try:
            _run_join(argv, _JOIN_COMPILE_ALLOWANCE + _JOIN_SECONDS_PER_SECOND * footage)
        except (subprocess.SubprocessError, OSError) as exc:
            # The first segment stands in for the clip and the rest stay beside it: a partial
            # recording is still evidence, and nothing captured is thrown away.
            _logger.warning("could not join the recording's segments: %s", exc)
            shutil.copyfile(head, self._path)
            return
        for segment in self._segments:
            segment.path.unlink(missing_ok=True)


def adopt(interval: Interval, target: Path) -> Interval:
    """Wrap an already-running interval so `stop()` finalizes it, then relocates its file to `target`.

    A capture started before the app launched writes to a temporary path. The sink adopts the running
    capture at scenario start and, on stop, moves the finalized file to the scenario's artifact path —
    the real finalize (the wrapped interval's stop signal and timeout) still runs, this only redirects
    the result. The web lane finalizes in place instead; this is the device twin of that
    adopt-on-stop shape. The wrapper takes `interval`'s `true_start` and `start_confirmed`, collecting
    them through its own `confirm_start()` while they are still pending: the wrapped interval settles
    when — and whether — it actually began, and neither answer moves just because its file is later
    relocated — nor does `spawned_at`, the span bound `stop()` checks the relocated file's duration
    against, or `measure_origin`, which the wrapped interval's own start settled and which decides
    whether that check runs at all. `measured_start` is deliberately *not* carried: it is settled by a
    stop, and this wrapper's own stop is the one that sees the relocated file.
    """
    interval.claimed = True

    def relocate(_: Path) -> Path:
        finalized = interval.finalize()
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(finalized), str(target))
        return target

    def inherit(wrapper: Interval) -> None:
        interval.confirm_start()
        wrapper.true_start = interval.true_start
        wrapper.start_confirmed = interval.start_confirmed
        wrapper.measure_origin = interval.measure_origin

    return Interval(
        kind=interval.kind,
        path=target,
        provider=interval.provider,
        true_start=interval.true_start,
        start_confirmed=interval.start_confirmed,
        spawned_at=interval.spawned_at,
        measure_origin=interval.measure_origin,
        orphan_path=interval.orphan_path,
        adopted=True,
        _inner=interval,
        _confirm=inherit,
        _transform=relocate,
    )


def stop_together(started: list[Interval]) -> list[tuple[Interval, Path | Exception]]:
    """Stop every capture at once, and pair each with its artifact path or the fault that lost it.

    Every capture is signalled before any is waited for, so their finalizes overlap, and one `lsof`
    then ends the orphaned `log` processes of all of them before any transform reads its file. A
    capture whose stop fails drops out alone, whatever it raised, so no fault leaves another
    recording running or unmasked; the list keeps the order of `started`.
    """
    failed: dict[int, Exception] = {}
    # A capture that still owes a wait before its signal goes last, so that wait holds back no
    # other capture's signal and the recorder films nothing past the scenario.
    signal_order = sorted(range(len(started)), key=lambda i: started[i].owes_stop_grace)
    for phase, order in (
        (Interval.signal_stop, signal_order),
        (Interval.wait_stop, range(len(started))),
    ):
        for index in order:
            if index in failed:
                continue
            try:
                phase(started[index])
            except Exception as exc:  # noqa: BLE001  # the other captures must still stop
                failed[index] = exc
    try:
        _end_orphaned_log_streams([iv.orphan_path for iv in started if iv.orphan_path])
    except Exception:  # noqa: BLE001  # the transforms and the masking must still run
        _logger.warning("could not end orphaned log streams", exc_info=True)
    results: list[tuple[Interval, Path | Exception]] = []
    for index, interval in enumerate(started):
        if index in failed:
            results.append((interval, failed[index]))
            continue
        try:
            results.append((interval, interval.finalize()))
        except Exception as exc:  # noqa: BLE001  # as above
            results.append((interval, exc))
    return results


def follow_lit_display(udid: str) -> None:
    """Move `udid`'s running recording to the display that is lit now (BE-0582).

    A no-op unless a recording is running on a device with several displays.
    """
    recorder = _following.get(udid)
    if recorder is not None:
        recorder.follow()


def start_video(
    udid: str,
    path: Path,
    spawn: Spawn = spawn,
    *,
    confirm_started: bool = False,
    defer_confirmation: bool = False,
    env_run: simctl.RunFn = simctl.real_run,
) -> Interval:
    """Begin recording the screen to `path`; stop() (SIGINT) finalizes the mp4.

    The stop gives `recordVideo` the generous `_VIDEO_FINALIZE_TIMEOUT` to write and mux the clip: a
    premature kill would truncate the mp4 (no `moov` atom) and wedge the simulator's recording session.
    `confirm_started`, when set, waits for simctl's own `Recording started` line on stderr, so the
    returned `Interval.true_start` reflects when the first frame was processed rather than when the
    process was spawned. With `defer_confirmation` the call returns at the spawn and the wait runs
    off the caller's thread until `Interval.confirm_start()` collects it; its ceiling and the stamp
    are the same either way (BE-0586). A confirmation that gives up also triggers the BE-0361 stall
    capture, which is a bounded, opt-in side effect: a dead video pipeline is evidence about the
    device, not just about this clip.
    """
    with tracing.timed("evidence.displayLookup"):
        display = simctl.lit_display(udid, env_run)
    spawned_at = time.monotonic()
    proc: Proc = spawn(record_video_cmd(udid, str(path), display), None)
    if display is not None:
        proc = _FollowingRecorder(udid, path, display, proc, spawned_at, spawn, env_run)
    # Resolved per call, not bound as a parameter default: a default binds at import time and so
    # could never see `BAJUTSU_VIDEO_START_TIMEOUT` (BE-0348).
    timeout = _video_start_timeout()

    def missed() -> None:
        simctl.forget_displays(udid)
        _logger.warning(
            "recordVideo did not report %r for %s within %ss; %s",
            _RECORDING_STARTED,
            path,
            timeout,
            _ANCHOR_UNCORRECTED_MSG,
        )
        # A recording that never reports its first frame says the Simulator's video pipeline is
        # degraded *now*, which is the same stall the runner channel dies of — so capture the state
        # while it is still there (BE-0361 unit 2). Fired here rather than inside the wait because
        # the udid the capture screenshots is a parameter of this function. Opt-in and bounded;
        # unset, it does nothing.
        stall_diagnostics.capture("video-no-bytes", stall_diagnostics.simulator_probes(udid))

    watch = _StartWatch(proc, _RECORDING_STARTED, timeout, missed) if confirm_started else None

    def confirm(iv: Interval) -> None:
        assert watch is not None
        with tracing.timed("evidence.videoConfirm"):
            iv.true_start = watch.result()
        iv.start_confirmed = iv.true_start is not None

    interval = Interval(
        kind="video",
        path=path,
        spawned_at=spawned_at,
        _proc=proc,
        _stop_signal=signal.SIGINT,
        _stop_timeout=_VIDEO_FINALIZE_TIMEOUT,
        _watch=watch,
        _confirm=None if watch is None else confirm,
    )
    if not defer_confirmation:
        interval.confirm_start()
    return interval


def start_device_log(
    udid: str,
    path: Path,
    predicate: str | None = None,
    spawn: Spawn = spawn,
    level: str = "info",
    *,
    defer_confirmation: bool = False,
) -> Interval:
    """Begin streaming the device log to `path`; stop() (SIGTERM) ends the stream.

    Blocks for up to `_LOG_STREAM_START_TIMEOUT` waiting for the stream's first output, so the
    stop can signal a stream `simctl spawn` will actually forward the signal to. With
    `defer_confirmation` that wait moves to `Interval.confirm_start()`.
    """
    proc = spawn(device_log_cmd(udid, predicate, level), path)
    interval = Interval(
        kind="deviceLog",
        path=path,
        _proc=proc,
        _stop_signal=signal.SIGTERM,
        orphan_path=path,
        _confirm=_log_stream_confirmation(proc, path),
    )
    if not defer_confirmation:
        interval.confirm_start()
    return interval


def _log_stream_confirmation(proc: Proc, path: Path) -> Callable[[Interval], None]:
    def confirm(interval: Interval) -> None:
        with tracing.timed("evidence.logFirstOutput"):
            interval.record_log_start(_log_stream_stop_grace(proc, path))

    return confirm


def _log_stream_stop_grace(proc: Proc, path: Path) -> float:
    """Wait for a just-spawned `log stream` to run; the extra wait its stop still owes it.

    An interrupt during the wait stops the stream before propagating: no caller holds it yet.
    """
    try:
        started = proc.await_stdout(_LOG_STREAM_START_TIMEOUT)
    except BaseException:
        proc.signal(signal.SIGTERM)
        proc.wait(_STOP_TIMEOUT)
        _end_orphaned_log_streams([path])
        raise
    if started is not None:
        return 0.0
    _logger.warning(
        "log stream for %s exited or wrote nothing within %ss; the evidence may miss its start",
        path,
        _LOG_STREAM_START_TIMEOUT,
    )
    return _LOG_STREAM_STOP_GRACE


def _end_orphaned_log_streams(paths: list[Path]) -> None:
    """End any guest `log` process still writing one of `paths` after its `simctl spawn` stopped.

    The guest holds the capture file itself, so `lsof` names exactly these captures' processes, never
    another capture's or another device's. Best-effort: a host without `lsof` only loses the check.
    """
    existing = [str(path) for path in paths if path.exists()]
    if not existing:
        return
    # `-c /^log$/` keeps a reader of a file (a `tail`, an indexer) out of what gets signalled.
    argv = ["lsof", "-t", "-a", "-c", "/^log$/", "--", *existing]
    try:
        found = subprocess.run(
            argv, capture_output=True, text=True, timeout=_LSOF_TIMEOUT, check=False
        ).stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        _logger.warning("could not check %s for an orphaned log stream: %s", existing, exc)
        return
    pids = [int(token) for token in found.split() if token.isdigit()]
    for pid in pids:
        _logger.warning(
            "ending an orphaned log stream (pid %s) still writing one of %s", pid, existing
        )
        _end_process(pid)


def _end_process(pid: int) -> None:
    """SIGTERM `pid` and wait for it to go, killing it at the deadline; it is not our child."""
    deadline = time.monotonic() + _ORPHAN_EXIT_TIMEOUT
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(pid, signal.SIGTERM)
        # Signal 0 only probes: it raises once the pid is gone, which ends the wait.
        while time.monotonic() < deadline:
            os.kill(pid, 0)
            time.sleep(_ORPHAN_EXIT_POLL)
        os.kill(pid, signal.SIGKILL)


# --- adb (Android) interval providers: the twins of the simctl starters above ---


def _await_screenrecord_stopped(
    serial: str,
    run: adb.RunFn,
    baseline_pids: frozenset[str] | None,
    timeout: float = _VIDEO_FINALIZE_TIMEOUT,
    poll: float = 0.2,
) -> None:
    """Wait until this recording's device-side `screenrecord` has exited, before its mp4 is pulled.

    On the stop signal the local `adb shell` client returns as soon as the connection closes, but the
    device-side `screenrecord` is still writing the mp4's `moov` atom. Pulling then races that write
    and yields a truncated, moov-less (unplayable) file — the Android recording instability. Poll to a
    bounded deadline (a condition wait on the process's exit, not a fixed sleep). If the probe can't
    run or never clears, proceed anyway so it can never hang the run — the pull stays best-effort —
    but log a warning: the pull may then copy a still-finalizing (truncated, moov-less) mp4, the very
    failure this wait exists to prevent, so it must not be silent.

    Only this recording is waited for: a pid in `baseline_pids` was running before it spawned (a
    crash-retry's leak, another tool's recording) and may outlive it by minutes, so waiting on it
    held every scenario's end to the full deadline after its steps were done. This recording's own
    pid is also interrupted device-side once, so its stop does not depend on `adb shell` relaying the
    local SIGINT. With no baseline (its probe failed) this recording cannot be told apart from
    another, so every recorder is waited for and none is signalled.
    """
    deadline = time.monotonic() + timeout
    interrupted = False
    while time.monotonic() < deadline:
        try:
            # Digits only: an image can print a banner into the output, and a non-pid token would
            # never clear, holding the stop to its deadline.
            running = {
                pid for pid in run(adb.screenrecord_pids_cmd(serial)).split() if pid.isdigit()
            }
        except (subprocess.CalledProcessError, OSError) as exc:
            _logger.warning(
                "could not probe device-side screenrecord (%s); pulling anyway — the video may be "
                "truncated (no moov atom)",
                exc,
            )
            return
        own = running - baseline_pids if baseline_pids is not None else running
        if not own:
            return
        if baseline_pids is not None and not interrupted:
            # Best-effort: the local SIGINT usually reached it already, and the wait still bounds it.
            # Latched only once the send succeeds, so a transient adb failure is retried next poll.
            with contextlib.suppress(subprocess.CalledProcessError, OSError):
                run(adb.interrupt_pids_cmd(serial, sorted(own)))
                interrupted = True
        time.sleep(poll)
    _logger.warning(
        "device-side screenrecord still running after %ss; pulling anyway — the video may be "
        "truncated (no moov atom)",
        timeout,
    )


def _screenrecord_pids(serial: str, run: adb.RunFn) -> set[str] | None:
    """The device-side `screenrecord` pids right now, or None on a probe failure."""
    try:
        return {pid for pid in run(adb.screenrecord_pids_cmd(serial)).split() if pid}
    except (subprocess.CalledProcessError, OSError) as exc:
        # Without a baseline a leaked recording cannot be told from this one: it may confirm a start
        # that never happened, and the stop must wait on it too — disclose rather than mistime.
        _logger.warning(
            "could not probe device-side screenrecord on %s before spawning (%s); a leaked "
            "recording from an earlier attempt may now confirm a start that never happened or "
            "delay this recording's stop",
            serial,
            exc,
        )
        return None


def _clear_screenrecord_target(serial: str, run: adb.RunFn, device_path: str) -> bool:
    """Remove a leftover recording at `device_path` before a new one spawns; whether that worked.

    `_await_screenrecord_first_bytes` reads "the file has a byte" as "the recorder muxed its first
    frame", which is only true of a file this spawn created: an earlier attempt's finalized mp4
    already has bytes, and `screenrecord` truncates it only once it opens the path. A failed removal
    is disclosed and hands the anchor back to the pid confirmation, which a stale file cannot fool.
    """
    try:
        run(adb.rm_cmd(serial, device_path))
    except (subprocess.CalledProcessError, OSError) as exc:
        _logger.warning(
            "could not clear %s on %s before spawning screenrecord (%s); its start is confirmed by "
            "the device-side process instead of its first bytes",
            device_path,
            serial,
            exc,
        )
        return False
    return True


def _await_screenrecord_first_bytes(
    serial: str, run: adb.RunFn, device_path: str, timeout: float
) -> float | None:
    """The instant the device-side recording first held a byte, or None when it never did in time.

    `screenrecord` opens its output empty and writes nothing until the muxer starts, which happens
    when the encoder hands over its first frame — so the file's first byte is the closest signal to
    the recording's origin the device offers, closer than the process merely existing (the encoder
    is not even configured then). The wait runs device-side in one `adb shell`
    (`adb.await_file_bytes_cmd`), and the instant is stamped on its return: late by at most one
    device poll plus the round trip, about a tenth of a second, and late is the harmless direction —
    the report's highlight then trails the picture by that much instead of leading it.
    """
    try:
        answer = run(adb.await_file_bytes_cmd(serial, device_path, timeout))
    except (subprocess.CalledProcessError, OSError) as exc:
        _logger.debug(
            "waiting for screenrecord's first bytes on %s failed (%s); falling back to its pid",
            serial,
            exc,
        )
        return None
    # The last line, not the whole output: an image can print a banner ahead of the command's own.
    lines = answer.strip().splitlines()
    if lines and lines[-1].strip() == "1":
        return time.monotonic()
    # Disclosed like the sibling waits' own give-ups: without a line here, a run whose anchor fell
    # back to the weaker pid signal looks identical to one that never needed the fallback.
    _logger.warning(
        "screenrecord on %s wrote no bytes within %ss; its start is confirmed by the device-side "
        "process instead of its first bytes",
        serial,
        timeout,
    )
    return None


def _await_screenrecord_started(
    serial: str,
    run: adb.RunFn,
    baseline_pids: frozenset[str],
    timeout: float = _VIDEO_START_TIMEOUT,
    poll: float = _SCREENRECORD_PID_POLL,
) -> float | None:
    """Wait until the device-side `screenrecord` process exists, not merely spawned locally.

    The mirror of `_await_screenrecord_stopped`: a *new* pid (not already present in
    `baseline_pids`, captured before this attempt spawned) means the process is running
    device-side. This confirms less than the iOS video signal does (a process existing is not proof
    the encoder is yet emitting frames), but it is still a real, earlier signal than the moment the
    local `adb shell` client returned, and it lands before the app launches either way. The baseline
    guards a crash-retry (BE-0049) or any other leaked `screenrecord` still running on the same
    device: without it, that unrelated process's pid would confirm a start that never happened.
    Poll to a bounded deadline (a condition wait, not a fixed sleep); a probe failure is retried like
    any other unmet condition rather than aborting the wait early, since — unlike
    `_await_screenrecord_stopped` — nothing here needs to avoid hanging the pull. Give up and warn
    only once the deadline itself is reached, rather than guess a start time.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        # Stamped *before* the probe: `adb shell pgrep` is a full round trip, so reading the clock
        # after it returns charges that latency to the recording's start and biases the video anchor
        # late — seeking early on every derived offset, the same direction as the drift this
        # correction removes.
        probed_at = time.monotonic()
        try:
            current = {pid for pid in run(adb.screenrecord_pids_cmd(serial)).split() if pid}
        except (subprocess.CalledProcessError, OSError) as exc:
            _logger.debug(
                "transient probe failure while confirming screenrecord start on %s (%s); retrying",
                serial,
                exc,
            )
            time.sleep(poll)
            continue
        if current - baseline_pids:
            return probed_at
        time.sleep(poll)
    _logger.warning(
        "device-side screenrecord on %s did not appear within %ss; %s",
        serial,
        timeout,
        _ANCHOR_UNCORRECTED_MSG,
    )
    return None


def _screenrecord_file_size(serial: str, run: adb.RunFn, device_path: str) -> int:
    """The device-side recording's current size, or 0 when nothing could be read.

    0 is also the honest answer for the ordinary case (the file does not exist until the first byte
    lands), so a probe failure is indistinguishable from it and is disclosed by the one caller that
    needs the distinction — the pre-spawn baseline, whose whole job is to not be fooled by an
    earlier attempt's leftover bytes.
    """
    try:
        return adb.parse_file_size(run(adb.file_size_cmd(serial, device_path))) or 0
    except (subprocess.CalledProcessError, OSError):
        return 0


def _screenrecord_baseline_size(serial: str, run: adb.RunFn, device_path: str) -> int:
    """The recording file's size *before* this spawn, so leftover bytes can't confirm a start."""
    try:
        size = adb.parse_file_size(run(adb.file_size_cmd(serial, device_path)))
    except (subprocess.CalledProcessError, OSError) as exc:
        # A 0 from a failed probe reads as "no leftover bytes", silently disabling the stale-retry
        # guard the baseline exists for, so the failure is disclosed rather than swallowed.
        _logger.warning(
            "could not size %s on %s before spawning screenrecord (%s); a finalized earlier "
            "attempt's leftover bytes may now confirm growth that never happened",
            device_path,
            serial,
            exc,
        )
        return 0
    return size or 0


def _await_screenrecord_growing(
    serial: str,
    run: adb.RunFn,
    device_path: str,
    baseline_size: int,
    timeout: float = _VIDEO_START_TIMEOUT,
    poll: float = _SCREENRECORD_GROWTH_POLL,
) -> bool:
    """Wait until the device-side recording grows past `baseline_size`, confirming it emits frames.

    The Android-only growth check (BE-0367); iOS has no twin, because `simctl io recordVideo` leaves
    its mp4 at zero bytes until finalize and answers the same question on stderr. `screenrecord`'s
    process existing — all `_await_screenrecord_started` can see — is not proof the encoder is
    producing: a wedged renderer leaves the process alive and the file empty, and that is the
    difference between a slow run and a stalled one. Poll to a bounded deadline (a condition wait,
    not a fixed sleep); a probe failure is retried like any other unmet condition, since a stalled
    device is exactly where the probe itself is most likely to fail transiently.

    The healthy case costs exactly one probe, because a producing recording has already passed its
    baseline by the time the first one lands. Only a stall pays the rest, and `_SCREENRECORD_GROWTH_POLL`
    keeps even that bounded (see its comment for why this poll is coarser than its two siblings).

    Returns:
        Whether growth was confirmed before the deadline. False is a stall signal the caller acts
        on, never a run-ending failure — the recording continues either way.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _screenrecord_file_size(serial, run, device_path) > baseline_size:
            return True
        time.sleep(poll)
    return False


def _confirm_screenrecord_growing(
    serial: str, run: adb.RunFn, device_path: str, baseline_size: int
) -> None:
    """Check the recording is producing bytes; on no growth, warn and capture the stall's state.

    Deliberately observational: it leaves `true_start` and `start_confirmed` exactly as the pid
    confirmation settled them. Whether "the encoder is producing nothing" should also drive the
    BE-0354 recovery rung is a recovery-semantics question, not a diagnostics one, so BE-0367
    records the condition and changes no verdict or recovery behavior.
    """
    if _await_screenrecord_growing(serial, run, device_path, baseline_size, _video_start_timeout()):
        return
    _logger.warning(
        "screenrecord on %s produced no new bytes in %s within %ss; the recording may be empty "
        "and the device's renderer wedged",
        serial,
        device_path,
        _video_start_timeout(),
    )
    stall_diagnostics.capture("screenrecord-no-growth", stall_diagnostics.device_probes(serial))


def start_screenrecord(
    serial: str,
    path: Path,
    spawn: Spawn = spawn,
    run: adb.RunFn = adb.real_run,
    *,
    time_limit: int | None = None,
    size: str | None = None,
    bit_rate: int | None = None,
    confirm_started: bool = False,
) -> Interval:
    """Record the Android screen; stop() (SIGINT) finalizes the mp4, then pulls it off the device.

    `screenrecord` writes device-side (it cannot stream to a host file), so recording is a running
    process plus a post-stop transform: wait for the device-side finalize, pull the mp4 to `path`,
    then remove it device-side. SIGINT (not a kill) lets `screenrecord` flush a complete mp4, the same
    reason simctl recordVideo finalizes on SIGINT. Two waits guard the finalize: `stop()` gives the
    *local* `adb shell` client `_VIDEO_FINALIZE_TIMEOUT` before any hard kill, then the transform waits
    for the *device-side* `screenrecord` to exit (`_await_screenrecord_stopped`) — the local client
    returns before the device finishes writing the moov atom, so pulling without that wait races the
    finalize into a truncated, unplayable file. `confirm_started`, when set, clears the device-side
    path and waits for the recording's first bytes, so the returned `Interval.true_start` is the
    moment the muxer started on the first frame — the anchor the report seeks against, since this
    recorder's own duration ends at its last frame rather than at the stop (`measure_origin`). Where
    that wait cannot answer, it polls for the device-side process instead, sharing the same deadline
    (a weaker signal, but still real and earlier than the local client merely returning), and the
    finished file's duration stays available to outrank that pid instant.

    `time_limit`/`size`/`bit_rate` forward to `adb.screenrecord_cmd` (see its docstring) for a caller
    whose recording window and artifact-size budget need bounding, e.g. an install+test window run
    outside `bajutsu run`.
    """
    device_path = adb.VIDEO_DEVICE_PATH
    # Captured before spawning: a leaked screenrecord from a crash-retry (BE-0049) or any other
    # stale process on the same device must not confirm a start that never happened. Clearing the
    # target makes the first-bytes wait below trustworthy; where the clear failed, the size baseline
    # guards the growth check the same way — a leftover mp4 from a finalized earlier attempt
    # already has bytes. Taken whether or not the start is confirmed: the stop reads the same baseline
    # to wait for this recording alone rather than for a leaked one too.
    baseline = _screenrecord_pids(serial, run)
    baseline_pids = frozenset(baseline) if baseline is not None else None
    cleared = confirm_started and _clear_screenrecord_target(serial, run, device_path)
    baseline_size = (
        _screenrecord_baseline_size(serial, run, device_path)
        if confirm_started and not cleared
        else 0
    )
    spawned_at = time.monotonic()
    proc = spawn(
        adb.screenrecord_cmd(
            serial, device_path, time_limit=time_limit, size=size, bit_rate=bit_rate
        ),
        None,
    )
    # Resolved per call for the same reason as `start_video`'s (BE-0348). The first bytes are the
    # anchor: this recorder's own duration cannot place its origin exactly (`measure_origin` below),
    # so this instant is what every seek offset in the report is measured from. They also answer the
    # growth question outright, so a recording confirmed this way skips that probe.
    #
    # One deadline covers both start waits, so a slow device that times out the first-bytes wait
    # pays no second full timeout for the pid before the app even launches. The pid still gets one
    # probe: whether the process exists is what BE-0354's recovery rung reads, and a spent budget
    # must not turn a live recording into an unconfirmed one.
    deadline = time.monotonic() + _video_start_timeout()
    first_bytes_at = (
        _await_screenrecord_first_bytes(serial, run, device_path, _video_start_timeout())
        if cleared
        else None
    )
    true_start = first_bytes_at
    if confirm_started and true_start is None:
        remaining = max(_SCREENRECORD_PID_POLL, deadline - time.monotonic())
        true_start = _await_screenrecord_started(
            serial, run, baseline_pids or frozenset(), remaining
        )
        # Only worth asking once the process is known to exist: with no process there is nothing
        # to produce bytes, that path already warned, and a second full timeout would buy no new
        # fact. This one separates a live-but-producing-nothing recording — a wedged renderer —
        # from a healthy one, and is the second of BE-0367's two stall triggers.
        if true_start is not None:
            _confirm_screenrecord_growing(serial, run, device_path, baseline_size)

    def transform(target: Path) -> Path:
        # The local `adb shell` has returned, but the device-side screenrecord is still finalizing;
        # wait for it to exit so the pull gets a complete mp4 rather than a moov-less truncation.
        _await_screenrecord_stopped(serial, run, baseline_pids)
        # Let a failed pull surface (like the iOS video provider): swallowing it would record a video
        # artifact path with no file behind it, turning a real problem into a silent one.
        run(adb.pull_cmd(serial, device_path, str(target)))
        # The recording is pulled; a failed cleanup of the device copy must not fail the run.
        with contextlib.suppress(subprocess.CalledProcessError, OSError):
            run(adb.rm_cmd(serial, device_path))
        return target

    return Interval(
        kind="video",
        path=path,
        provider=ADB_PROVIDER,
        true_start=true_start,
        start_confirmed=(true_start is not None) if confirm_started else None,
        spawned_at=spawned_at,
        # Only the first-byte anchor outranks the end-based measurement; a pid instant stamped after
        # a timed-out wait does not, so the measurement stays on for that fallback.
        measure_origin=first_bytes_at is None,
        _proc=proc,
        _stop_signal=signal.SIGINT,
        _stop_timeout=_VIDEO_FINALIZE_TIMEOUT,
        _transform=transform,
    )


def start_logcat(serial: str, path: Path, spawn: Spawn = spawn) -> Interval:
    """Begin streaming `adb logcat` to `path`; stop() (SIGTERM) ends the stream (the deviceLog twin)."""
    proc = spawn(adb.logcat_cmd(serial), path)
    return Interval(
        kind="deviceLog", path=path, provider=ADB_PROVIDER, _proc=proc, _stop_signal=signal.SIGTERM
    )


def _parse_ts(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S.%f%z")
    except ValueError:
        return None


def parse_app_trace(ndjson_text: str) -> list[dict[str, object]]:
    """Pair '<name> started' / '<name> finished' log lines into timed intervals."""
    events: list[tuple[datetime, str]] = []
    for raw in ndjson_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("eventType") != "logEvent":
            continue
        message = str(event.get("eventMessage") or "").strip()
        stamp = _parse_ts(event.get("timestamp"))
        if stamp is not None:
            events.append((stamp, message))
    return _pair_markers(events)


def parse_logcat_app_trace(text: str) -> list[dict[str, object]]:
    """Pair the app's markers in a `-v year,usec,zone` logcat stream, as `parse_app_trace` does (BE-0478).

    The same `_BEGIN` / `_END` patterns, so a marker an app logs with `android.util.Log` reads the
    same as one it logs with `os_log`.
    """
    events = [event for line in text.splitlines() if (event := adb.parse_logcat_line(line))]
    return _pair_markers(events)


def _pair_markers(events: list[tuple[datetime, str]]) -> list[dict[str, object]]:
    # Each "<name> finished" closes the latest open "<name> started".
    begins: dict[str, datetime] = {}
    out: list[dict[str, object]] = []
    for stamp, message in events:
        begin = _BEGIN.match(message)
        if begin:
            begins[begin.group("name")] = stamp
            continue
        end = _END.match(message)
        if end and end.group("name") in begins:
            start = begins.pop(end.group("name"))
            out.append(
                {
                    "name": end.group("name"),
                    "begin": start.isoformat(),
                    "end": stamp.isoformat(),
                    "durationMs": round((stamp - start).total_seconds() * 1000, 1),
                }
            )
    return out


def start_logcat_app_trace(
    serial: str,
    raw_path: Path,
    json_path: Path,
    tag: str,
    since: str | None,
    spawn: Spawn = spawn,
) -> Interval:
    """Stream the app's *tag* from logcat to raw_path; on stop, write the parsed trace (BE-0478).

    *since* is the device-clock instant the stream starts from (`adb.logcat_app_trace_cmd`).
    """
    proc = spawn(adb.logcat_app_trace_cmd(serial, tag, since), raw_path)

    def transform(raw: Path) -> Path:
        text = raw.read_text(encoding="utf-8", errors="ignore") if raw.exists() else ""
        json_path.write_text(json.dumps(parse_logcat_app_trace(text), indent=2), encoding="utf-8")
        return json_path

    return Interval(
        kind="appTrace",
        path=raw_path,
        provider=ADB_PROVIDER,
        _proc=proc,
        _stop_signal=signal.SIGTERM,
        _transform=transform,
    )


def start_app_trace(
    udid: str,
    raw_path: Path,
    json_path: Path,
    subsystem: str,
    spawn: Spawn = spawn,
    *,
    defer_confirmation: bool = False,
) -> Interval:
    """Stream the app's logs to raw_path; on stop, write the parsed trace to json_path.

    Waits at the start for the stream's first output, as `start_device_log` does.
    """
    proc = spawn(app_trace_cmd(udid, subsystem), raw_path)

    def transform(raw: Path) -> Path:
        text = raw.read_text(encoding="utf-8", errors="ignore") if raw.exists() else ""
        json_path.write_text(json.dumps(parse_app_trace(text), indent=2), encoding="utf-8")
        return json_path

    interval = Interval(
        kind="appTrace",
        path=raw_path,
        _proc=proc,
        _stop_signal=signal.SIGTERM,
        _transform=transform,
        orphan_path=raw_path,
        _confirm=_log_stream_confirmation(proc, raw_path),
    )
    if not defer_confirmation:
        interval.confirm_start()
    return interval
