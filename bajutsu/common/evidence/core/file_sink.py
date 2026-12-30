"""The sink that writes artifacts to disk under the run directory."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from bajutsu.common.drivers import base
from bajutsu.common.evidence import intervals
from bajutsu.common.evidence.patterns import PatternCounter
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.scenario import Redact

from ._functions import _interval_filename, begin_after_screenshot, capture, write_wait_diagnostic
from ._shared import _logger
from .artifact import Artifact

if TYPE_CHECKING:
    from bajutsu.common.config.schema import WebcamSettings
    from bajutsu.common.orchestrator.waits import WaitTrace
    from bajutsu.common.platform_lifecycle import ReadinessResult


class DriverInterval(Protocol):
    """A driver's own interval lane: `Driver.driver_interval` on web and Android.

    `subsystem` and `json_path` reach appTrace alone (BE-0478); a lane with no appTrace ignores them.
    """

    def __call__(
        self,
        kind: str,
        path: Path,
        *,
        subsystem: str | None = None,
        json_path: Path | None = None,
    ) -> intervals.Interval | None:
        """Start one interval recording of *kind* into *path*, or None when the lane has none."""


class FileSink:
    """Write artifacts to disk under the run dir.

    Instant artifacts go under run_dir/<step_id>/ and the scenario's interval
    recordings under run_dir/<scenario_id>/. Interval captures come from the driver
    (`driver_interval`, web / Android) when it supplies one, else the simctl path,
    which needs a `udid`; without either they are skipped. `log_predicate` replaces the
    simctl device-log stream's default filter (e.g. to narrow by subsystem) and `log_level` sets its `log stream --level`;
    `log_subsystem` is the app's os_log subsystem for appTrace.
    """

    def __init__(
        self,
        run_dir: Path,
        udid: str | None = None,
        log_predicate: str | None = None,
        log_subsystem: str | None = None,
        redact: Redact | None = None,
        log_level: str = "info",
        secrets: list[str] | None = None,
        driver_interval: DriverInterval | None = None,
        prestarted_intervals: list[intervals.Interval] | None = None,
        readiness: ReadinessResult | None = None,
        provenance: Mapping[str, object] | None = None,
        on_video_start_stall: Callable[[], None] | None = None,
        video_extension: str = "mp4",
        unavailable: frozenset[str] = frozenset(),
        pattern_counter: PatternCounter | None = None,
        webcam: WebcamSettings | None = None,
        on_log_start_miss: Callable[[str], None] | None = None,
    ) -> None:
        self.udid = udid
        # The camera a `webcam` capture records. A host device with no tie to the simulator or the
        # driver lane, so the sink starts it itself whatever lane the scenario runs on.
        self.webcam = webcam
        # Interval kinds this lane's route cannot record (BE-0467), already disclosed as a
        # `SkippedCapture`; never started, so a simctl recorder is not pointed at a real device.
        self.unavailable = unavailable
        # The container the recording driver actually writes (`mp4` for simctl/adb, `webm` for
        # Playwright) — the caller derives it from the driver so the reserved filename matches the
        # real bytes (see `_interval_filename`).
        self.video_extension = video_extension
        self.log_predicate = log_predicate
        self.log_level = log_level
        self.log_subsystem = log_subsystem  # for appTrace: the app's os_log subsystem
        self.redactor = Redactor(redact, values=secrets, counter=pattern_counter)
        # Every byte this sink writes goes through the run's artifact writer, which holds the run
        # directory so nothing here does (BE-0331).
        self._writer = RunArtifactWriter(run_dir, self.redactor)
        # When set (a web or Android lane), interval evidence comes from this driver-supplied provider
        # instead of the simctl starters below — the device pool injects the driver's `driver_interval`.
        self.driver_interval = driver_interval
        # Captures the environment already began before the app launched (Android's video, or an
        # opted-in iOS Simulator's video and device log, so the launch is recorded); the sink adopts the running one at scenario start rather
        # than starting a fresh one on demand. Keyed by kind — at most one per kind.
        self._prestarted = {iv.kind: iv for iv in (prestarted_intervals or [])}
        # The launch readiness outcome and the run's BE-0049 provenance, folded into a first-wait
        # timeout diagnostic so the failure is decidable from artifacts alone (BE-0231 Unit 1).
        self.readiness = readiness
        self.provenance = provenance
        # Called when a recording that was asked to confirm its start never did (BE-0354). The device
        # pool wires it to a per-lease flag the crash retry reads to pick its recovery rung; None (a
        # sink built outside a lease) simply drops the signal. Purely advisory — the evidence gap
        # itself is already warned about where the confirmation timed out.
        self.on_video_start_stall = on_video_start_stall
        # Called with the kind of a log stream that wrote nothing when it started, so the result can
        # disclose that the log may miss its opening lines (BE-0586).
        self.on_log_start_miss = on_log_start_miss
        self._dropped: list[tuple[str, str]] = []

    def add_secret_values(self, values: Sequence[str]) -> None:
        """Mask *values*, derived mid-scenario, in every artifact this sink writes next (BE-0472).

        A lease builds one sink per scenario, so widening it here reaches no other scenario.
        """
        self._writer.add_secret_values(values)
        self.redactor = self._writer.redactor

    def capture(
        self,
        driver: base.Driver,
        step_id: str,
        kinds: list[str],
        *,
        elements: list[base.Element] | None = None,
        elements_source: str | None = None,
        reuse_before_screenshot: Artifact | None = None,
    ) -> list[Artifact]:
        return capture(
            driver,
            self._writer,
            step_id,
            kinds,
            elements=elements,
            elements_source=elements_source,
            reuse_before_screenshot=reuse_before_screenshot,
        )

    def begin_after_screenshot(
        self, driver: base.Driver, step_id: str
    ) -> Callable[[], list[Artifact]]:
        return begin_after_screenshot(driver, self._writer, step_id)

    def wait_diagnostic(
        self,
        step_id: str,
        *,
        trace: WaitTrace,
        elements: list[base.Element],
    ) -> Artifact | None:
        """Write the first-wait timeout diagnostic under <step_id>/ and record it as an artifact."""
        name = write_wait_diagnostic(
            self._writer,
            step_id,
            trace=trace,
            elements=elements,
            readiness=self.readiness,
            provenance=self.provenance,
        )
        return Artifact(name, "waitDiagnostic", "runner")

    def write_step_document(
        self,
        step_id: str,
        name: str,
        document: Any,
        *,
        kind: str,
        bound: Callable[[Any], Any] | None = None,
    ) -> Artifact | None:
        """Write *document* under <step_id>/, masked whole before *bound* cuts it (BE-0533)."""
        masked = self._writer.redact_document(document)
        if bound is not None:
            masked = bound(masked)
        path = f"{step_id}/{name}"
        self._writer.write_redacted_document(path, masked)
        return Artifact(path, kind, "runner")

    def start_scenario_intervals(
        self, scenario_id: str, kinds: list[str]
    ) -> list[intervals.Interval]:
        """Start the whole-scenario recordings under <scenario_id>/.

        A kind the environment already began before launch (`_prestarted`: Android's video, and on
        an opted-in iOS Simulator the video and device log) is adopted rather than started, so the
        capture spans the app launch; the finalized file is
        relocated here on stop. Otherwise a driver-supplied lane records via the injected
        `driver_interval` provider (Playwright-native on web, adb `logcat` on Android),
        and failing that the simctl starters drive iOS, which need a `udid`.

        Every simctl capture is spawned before any start is confirmed, so their start waits overlap
        (BE-0586); the webcam and the driver-supplied lanes still confirm inside their own start.
        """
        if not kinds:
            return []
        lane = bool(self._prestarted) or self.driver_interval is not None or self.udid is not None
        # The webcam records on the host, so it needs no device lane: only the kinds that do are
        # dropped when none can record.
        wanted = [k for k in kinds if lane or k.partition(".")[0] == "webcam"]
        if not wanted:
            return []  # no lane can record: skip without creating an empty scenario dir
        started: list[intervals.Interval] = []
        try:
            for token in wanted:
                kind = token.partition(".")[0]
                if kind in self.unavailable:
                    continue
                interval = self._start_interval(kind, scenario_id)
                if interval is not None:
                    started.append(interval)
            # Logs first: their waits are what a stop depends on, and a recorder's ceiling counts
            # from its spawn, so waiting on it last costs it nothing.
            for interval in sorted(started, key=lambda iv: iv.kind in ("video", "webcam")):
                interval.confirm_start()
        except BaseException:
            # No caller holds `started` yet, so a later starter raising would leave the earlier
            # recordings running on the device.
            for interval in started:
                try:
                    interval.stop()
                except Exception:  # noqa: BLE001  # every started capture is stopped before the original error re-raises
                    _logger.warning("could not stop %s capture", interval.kind, exc_info=True)
                # No artifact will name these files, so nothing would mask them later.
                self._discard(interval.kind, self._capture_files(scenario_id, interval))
            raise
        self._report_missed_starts(started)
        return started

    def _report_missed_starts(self, started: list[intervals.Interval]) -> None:
        """Tell the lease which captures never reported that they began."""
        # A recording that was asked to confirm its start and never did says the device's capture
        # pipeline is not producing — the earliest symptom of the wedge whose recovery rung the crash
        # retry picks from it (BE-0354). Reported once per scenario, after every kind has started.
        # Only the screen recording says anything about the device: an unconfirmed webcam start is a
        # camera problem, and must not move the lease onto a replacement device.
        if self.on_video_start_stall is not None and any(
            iv.kind == "video" and iv.start_confirmed is False for iv in started
        ):
            self.on_video_start_stall()
        if self.on_log_start_miss is not None:
            for interval in started:
                if interval.kind in ("deviceLog", "appTrace") and interval.start_confirmed is False:
                    self.on_log_start_miss(interval.kind)

    def _start_interval(self, kind: str, scenario_id: str) -> intervals.Interval | None:
        """Start one recording on whichever lane owns `kind`, or None for a kind none records."""
        # An external recorder (simctl, screenrecord, Playwright) writes the file itself, so the
        # sink reserves the path; `finish_scenario_intervals` below closes the loop (BE-0331).
        if kind == "webcam":
            return self._start_webcam(scenario_id)
        target = self._writer.reserve(
            f"{scenario_id}/{_interval_filename(kind, self.video_extension)}"
        )
        pre = self._prestarted.get(kind)
        if pre is not None:
            return intervals.adopt(pre, target)
        if self.driver_interval is not None:
            # A driver-supplied lane owns every kind it records; one it declines (None) is simply
            # absent — it must never fall through to the simctl starters (they would run against a
            # non-simctl device, e.g. an Android serial).
            return self._start_driver_interval(self.driver_interval, kind, target, scenario_id)
        if self.udid is not None:
            return self._start_simctl_interval(kind, target, scenario_id)
        return None

    def _start_webcam(self, scenario_id: str) -> intervals.Interval | None:
        """Start the host-side camera recording, or None when no camera is configured.

        The run's preflight stops a run that requests `webcam` without a device, so None here only
        covers a sink built outside that path. It is logged and nothing more: the result carries no
        `SkippedCapture`, since that disclosure is keyed on an interval that did start.
        """
        if self.webcam is None or not self.webcam.device:
            _logger.warning("webcam requested but no `evidence.webcam.device` is configured")
            return None
        target = self._writer.reserve(f"{scenario_id}/{_interval_filename('webcam')}")
        return intervals.start_webcam(self.webcam.device, self.webcam.size, self.webcam.fps, target)

    def _start_driver_interval(
        self, driver_interval: DriverInterval, kind: str, target: Path, scenario_id: str
    ) -> intervals.Interval | None:
        """Start one interval on the driver's lane, handing appTrace its subsystem and JSON path.

        appTrace needs both to stream and parse (BE-0478); without a subsystem it records nothing,
        as on the simctl path.
        """
        if kind != "appTrace":
            return driver_interval(kind, target)
        if not self.log_subsystem:
            return None
        return driver_interval(
            kind,
            target,
            subsystem=self.log_subsystem,
            json_path=self._writer.reserve(f"{scenario_id}/appTrace.json"),
        )

    def _start_simctl_interval(
        self, kind: str, target: Path, scenario_id: str
    ) -> intervals.Interval | None:
        """Start one simctl interval capture (iOS), or None for a kind this lane does not record."""
        assert self.udid is not None
        if kind == "video":
            return intervals.start_video(
                self.udid, target, confirm_started=True, defer_confirmation=True
            )
        if kind == "deviceLog":
            return intervals.start_device_log(
                self.udid,
                target,
                self.log_predicate,
                level=self.log_level,
                defer_confirmation=True,
            )
        if kind == "appTrace" and self.log_subsystem:
            return intervals.start_app_trace(
                self.udid,
                target,
                self._writer.reserve(f"{scenario_id}/appTrace.json"),
                self.log_subsystem,
                defer_confirmation=True,
            )
        return None

    def finish_scenario_intervals(
        self, scenario_id: str, started: list[intervals.Interval]
    ) -> list[Artifact]:
        """Finalize each recording into an artifact.

        Artifact names are relative to the run dir so the HTML report (written there)
        can link/embed them directly. Each finalized file crosses redaction here — the loop
        `start_scenario_intervals`' reservation left open (BE-0331). The captures are stopped
        together (BE-0586).
        """
        out: list[Artifact] = []
        for interval, result in intervals.stop_together(started):
            if isinstance(result, Exception):
                # A fault while finalizing (e.g. the adb `screenrecord` pull raising when the device
                # vanished) drops just this artifact, and does not fail an otherwise-passing scenario
                # over evidence I/O. Its files were never masked, so they are deleted, and the gap is
                # disclosed, never a phantom artifact with no file behind it.
                _logger.warning(
                    "dropping %s evidence: capture stop failed: %s",
                    interval.kind,
                    result,
                    exc_info=result,
                )
                self._drop(
                    interval.kind,
                    self._capture_files(scenario_id, interval),
                    f"the recording could not be finalized ({type(result).__name__})",
                    left_outside=self._staged_outside(interval),
                )
                continue
            path = result
            if interval.kind == "webcam" and (not path.is_file() or path.stat().st_size == 0):
                # ffmpeg exited before it wrote a frame (the camera was taken or unplugged): no
                # artifact, so the result discloses a skipped capture and no empty player ships.
                _logger.warning("dropping webcam evidence: ffmpeg wrote no clip to %s", path)
                continue
            # The recording landed in the scenario dir it was reserved under, so its artifact name is
            # that reservation's — a transform (appTrace's parse, adb's pull) only ever renames within it.
            name = f"{scenario_id}/{path.name}"
            # appTrace also has a raw stream beside it; both must be scrubbed before the artifact ships.
            # A video (and a webcam clip) is opaque bytes the sink cannot inspect, so it is recorded as written unmasked
            # rather than scrubbed — the honesty BE-0151 established for screenshots. Keyed on
            # `interval.kind`, not the file's extension: a Playwright recording's real container
            # (webm) must be just as opaque to the scrubber as simctl/adb's mp4.
            to_scrub = [(name, interval.kind in ("video", "webcam"))]
            if interval.kind == "appTrace":
                to_scrub.append((f"{scenario_id}/appTrace.raw", False))
            unsafe = [n for n, opaque in to_scrub if not self._scrub_or_record(n, opaque=opaque)]
            if unsafe:
                # Redaction is a security control: a file it could not mask is deleted (fail
                # closed), and named loudly rather than left to leak.
                _logger.warning(
                    "dropping %s evidence: could not redact secrets in %s (failing closed)",
                    interval.kind,
                    ", ".join(unsafe),
                )
                self._drop(interval.kind, unsafe, "the recording could not be masked")
                continue
            out.append(Artifact(name=name, kind=interval.kind, provider=interval.provider))
        return out

    def take_dropped_captures(self) -> list[tuple[str, str]]:
        """The `(kind, reason)` of every recording dropped since the last call."""
        dropped, self._dropped = self._dropped, []
        return dropped

    def _capture_files(self, scenario_id: str, interval: intervals.Interval) -> list[str]:
        """The run-relative names of the files a recording may have left behind."""
        names = [interval.path.name]
        if interval.kind == "appTrace":
            names += ["appTrace.raw", "appTrace.json"]
        files = [f"{scenario_id}/{name}" for name in dict.fromkeys(names)]
        # A failed relocation leaves an adopted recording where it was staged, unmasked.
        staged = interval.staging_path
        run_dir = self._writer.run_dir.resolve()
        if staged is not None and staged.resolve().is_relative_to(run_dir):
            files.append(str(staged.resolve().relative_to(run_dir)))
        return files

    def _staged_outside(self, interval: intervals.Interval) -> bool:
        """Whether a staging file remains outside the run directory, where nothing is deleted."""
        staged = interval.staging_path
        return (
            staged is not None
            and staged.exists()
            and not staged.resolve().is_relative_to(self._writer.run_dir.resolve())
        )

    def _drop(
        self, kind: str, names: list[str], reason: str, *, left_outside: bool = False
    ) -> None:
        """Delete a recording that must not ship and remember to disclose it."""
        deleted, failed = self._discard(kind, names)
        if failed:
            outcome = "DELETION FAILED"
        elif left_outside:
            outcome = "a staging file outside the run directory was left in place"
        elif deleted:
            outcome = "its files were deleted"
        else:
            outcome = "no file was found to delete"
        self._dropped.append((kind, f"{reason}; {outcome}"))

    def _discard(self, kind: str, names: list[str]) -> tuple[bool, bool]:
        """Delete the run-relative `names`; whether any file was removed, and whether any stayed."""
        deleted = failed = False
        for name in names:
            present = (self._writer.run_dir / name).exists()
            if not self._writer.discard(name):
                _logger.error("could not delete unmasked %s evidence %s", kind, name)
                failed = True
            elif present:
                deleted = True
        return deleted, failed

    def _scrub_or_record(self, name: str, *, opaque: bool) -> bool:
        """Close a reserved recording's redaction loop; return whether it is safe to ship."""
        try:
            if opaque:
                self._writer.record_unmasked(name)
                return True
            if name.endswith("appTrace.json"):
                return self._writer.scrub_reserved_json(name)
            return self._writer.scrub_reserved(name)
        except Exception:  # noqa: BLE001  # an unmasked file is deleted, and the rest still masked
            _logger.warning("could not redact %s", name, exc_info=True)
            return False
