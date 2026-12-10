"""Whether this host can record the webcam a config asks for, decided before a run starts.

A run without the footage it requested cannot answer the question the footage exists for, so each
condition is a stop and not a skipped capture: the host is not macOS, `ffmpeg` is missing, the named
camera matches none or several, or the camera cannot deliver a frame (most often macOS camera
permission). `run` stops on the first failing check and `doctor` lists them all. Injectable probes
keep it testable without a camera.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping

from bajutsu.common.config import Effective
from bajutsu.common.config.schema import WebcamSettings
from bajutsu.common.evidence import intervals
from bajutsu.common.orchestrator.evidence_rules import requested_intervals
from bajutsu.common.scenario import Scenario

from .preflight import Check, Which

FFMPEG_INSTALL = "brew install ffmpeg"
CAMERA_PERMISSION = "System Settings > Privacy & Security > Camera"
# One frame is enough to prove the camera answers; the ceiling covers a camera that wakes slowly.
_PROBE_TIMEOUT = 20.0

# (device, size, fps) -> None when a frame arrived, else why not.
FrameProbe = Callable[[str, str, int], str | None]


def requested(scenarios: Iterable[Scenario], eff: Effective) -> bool:
    """Whether any scenario, capture rule, or the target's own capture list asks for a webcam."""
    return any("webcam" in requested_intervals(s, eff.capture) for s in scenarios)


def probe_frame(device: str, size: str, fps: int) -> str | None:  # pragma: no cover - real camera
    """Record one frame from *device*; None on success, ffmpeg's last stderr line on failure."""
    argv = intervals.webcam_cmd(device, size, fps, "-")
    # Reuse the recording argv up to the output, then discard the frame instead of writing a file.
    argv = [*argv[:-1], "-frames:v", "1", "-f", "null", "-"]
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, timeout=_PROBE_TIMEOUT, check=False
        )
    except subprocess.TimeoutExpired:
        return f"no frame within {_PROBE_TIMEOUT:g}s"
    if proc.returncode == 0:
        return None
    lines = [ln for ln in (proc.stderr or "").splitlines() if ln.strip()]
    return lines[-1].strip() if lines else f"ffmpeg exited {proc.returncode}"


def webcam_checks(
    settings: WebcamSettings | None,
    *,
    platform: str = sys.platform,
    which: Which = shutil.which,
    list_cameras: Callable[[], list[str]] = intervals.list_cameras,
    frame: FrameProbe = probe_frame,
) -> list[Check]:
    """Every condition a `webcam` capture needs, in the order a reader would fix them.

    A failing check ends the list: the later ones would only fail for the same reason (no camera
    can be listed without ffmpeg, and none probed on a host that is not macOS).
    """
    if platform != "darwin":
        return [
            Check(
                "webcam platform",
                False,
                f"webcam capture needs macOS, since it records through avfoundation (this host is {platform})",
            )
        ]
    checks = [Check("platform", True, "macOS")]
    path = which("ffmpeg")
    if path is None:
        return [
            *checks,
            Check(
                "ffmpeg",
                False,
                f"webcam capture needs ffmpeg, which is not on PATH; install it with `{FFMPEG_INSTALL}`",
            ),
        ]
    checks.append(Check("ffmpeg", True, path))
    if settings is None or not settings.device:
        return [
            *checks,
            Check(
                "webcam device",
                False,
                "webcam capture needs `evidence.webcam.device`; name the camera on the target this machine runs",
            ),
        ]
    try:
        name = intervals.match_camera(settings.device, list_cameras())
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        return [*checks, Check("webcam device", False, str(exc))]
    checks.append(Check("webcam device", True, name))
    why = frame(name, settings.size, settings.fps)
    if why is not None:
        return [
            *checks,
            Check(
                "camera permission",
                False,
                f"webcam capture got no frame from {name!r} ({why}); allow this terminal under "
                f"{CAMERA_PERMISSION}, and check no other app holds the camera",
            ),
        ]
    return [*checks, Check("camera permission", True, f"{name!r} delivered a frame")]


def webcam_problem(
    scenarios: Iterable[Scenario], effs: Mapping[str, Effective], primary: str, **probes: object
) -> str | None:
    """The message to stop a run with, or None when no webcam is asked for or all checks pass."""
    eff = effs[primary]
    if not requested(scenarios, eff):
        return None
    failed = next((c for c in webcam_checks(eff.webcam, **probes) if not c.ok), None)  # type: ignore[arg-type]
    return None if failed is None else failed.detail


def doctor_checks(eff: Effective, **probes: object) -> list[Check]:
    """The checks `doctor` appends when the target's own capture list asks for a webcam.

    Scenarios are not read here, so a scenario that requests `webcam` on its own is caught by `run`
    alone; `doctor` answers for what the config declares.
    """
    if not any(t.partition(".")[0] == "webcam" for t in eff.capture):
        return []
    return webcam_checks(eff.webcam, **probes)  # type: ignore[arg-type]
