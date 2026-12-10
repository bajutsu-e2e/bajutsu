"""Record an attached camera with ffmpeg's `avfoundation` input as a scenario-wide interval."""

from __future__ import annotations

import logging
import re
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from ._functions import (
    _ANCHOR_UNCORRECTED_MSG,
    _VIDEO_FINALIZE_TIMEOUT,
    Spawn,
    _video_start_timeout,
    spawn,
)
from .interval import Interval

_logger = logging.getLogger(__name__)

WEBCAM_PROVIDER = "ffmpeg"
# ffmpeg's progress line once its first frame has been encoded: the only signal it gives that the
# camera is delivering, so it is the confirmed start (the counterpart of simctl's `Recording started`).
_FIRST_FRAME = "frame="
# How long the device listing may take; it only enumerates and exits.
_LIST_TIMEOUT = 15.0

_VIDEO_SECTION = re.compile(r"AVFoundation video devices:")
_AUDIO_SECTION = re.compile(r"AVFoundation audio devices:")
_DEVICE_LINE = re.compile(r"\[\d+\]\s+(?P<name>.+?)\s*$")


def webcam_cmd(device: str, size: str, fps: int, path: str) -> list[str]:
    """Build the ffmpeg command that records camera *device* to *path* as H.264 in an mp4.

    The device sits right after `-i`, so a name beginning with `-` cannot read as an option. A colon
    is avfoundation's own video/audio separator, which no camera name may carry here, and audio is
    switched off by naming `none` for it.
    """
    if not device or ":" in device:
        raise ValueError(f"unusable webcam device name: {device!r}")
    return [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-y",
        "-f",
        "avfoundation",
        "-framerate",
        str(fps),
        "-video_size",
        size,
        "-i",
        f"{device}:none",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        path,
    ]


def start_webcam(device: str, size: str, fps: int, path: Path, spawn: Spawn = spawn) -> Interval:
    """Begin recording the camera to `path`; stop() (SIGINT) lets ffmpeg write the mp4's index.

    A forced kill would leave an mp4 with no `moov` atom, which no player opens, so the stop gives
    ffmpeg the generous finalize timeout. The start is confirmed by the first progress line on
    stderr; one that stays silent past the bounded wait leaves `start_confirmed` False and the
    anchor to the finished clip's measured duration.
    """
    spawned_at = time.monotonic()
    proc = spawn(webcam_cmd(device, size, fps, str(path)), None)
    true_start = proc.await_stderr(_FIRST_FRAME, _video_start_timeout())
    start_confirmed = true_start is not None
    if not start_confirmed:
        _logger.warning(
            "ffmpeg did not report a first webcam frame for %s within %ss; %s",
            path,
            _video_start_timeout(),
            _ANCHOR_UNCORRECTED_MSG,
        )
    return Interval(
        kind="webcam",
        path=path,
        provider=WEBCAM_PROVIDER,
        true_start=true_start,
        start_confirmed=start_confirmed,
        spawned_at=spawned_at,
        _proc=proc,
        _stop_signal=signal.SIGINT,
        _stop_timeout=_VIDEO_FINALIZE_TIMEOUT,
    )


def parse_cameras(listing: str) -> list[str]:
    """The video device names in ffmpeg's `-list_devices` output, in listing order."""
    names: list[str] = []
    in_video = False
    for line in listing.splitlines():
        if _VIDEO_SECTION.search(line):
            in_video = True
        elif _AUDIO_SECTION.search(line):
            in_video = False
        elif in_video and (m := _DEVICE_LINE.search(line)):
            names.append(m.group("name"))
    return names


def list_cameras(
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[str]:
    """Ask ffmpeg which cameras avfoundation sees (it prints them to stderr and exits non-zero)."""
    proc = run(
        ["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
        capture_output=True,
        text=True,
        timeout=_LIST_TIMEOUT,
        check=False,
    )
    return parse_cameras(proc.stderr or "")


def match_camera(device: str, cameras: list[str]) -> str:
    """The one camera named exactly *device*; no match or more than one raises, never guesses."""
    hits = [c for c in cameras if c == device]
    if not hits:
        raise ValueError(f"no camera named {device!r}; avfoundation lists {cameras or 'none'}")
    if len(hits) > 1:
        raise ValueError(
            f"{len(hits)} cameras are named {device!r}; the name must pick exactly one"
        )
    return hits[0]
