"""The webcam interval: ffmpeg's argv, its confirmed first frame, SIGINT stop, and the sink wiring."""

from __future__ import annotations

import signal
import subprocess
from pathlib import Path

import pytest
from _interval_fakes import FakeProc

from bajutsu.common.config.schema import WebcamSettings
from bajutsu.common.evidence import intervals
from bajutsu.common.evidence.core import FileSink

_LISTING = """\
[AVFoundation indev @ 0x1] AVFoundation video devices:
[AVFoundation indev @ 0x1] [0] FaceTime HD Camera
[AVFoundation indev @ 0x1] [1] Capture screen 0
[AVFoundation indev @ 0x1] AVFoundation audio devices:
[AVFoundation indev @ 0x1] [0] MacBook Pro Microphone
"""


def test_webcam_cmd_reads_the_named_camera_and_writes_h264() -> None:
    argv = intervals.webcam_cmd("FaceTime HD Camera", "1280x720", 30, "/tmp/webcam.mp4")
    assert argv[0] == "ffmpeg"
    assert argv[argv.index("-f") + 1] == "avfoundation"
    assert argv[argv.index("-i") + 1] == "FaceTime HD Camera:none"  # audio switched off
    assert argv[argv.index("-framerate") + 1] == "30"
    assert argv[argv.index("-video_size") + 1] == "1280x720"
    assert argv[argv.index("-c:v") + 1] == "libx264"
    assert argv[-1] == "/tmp/webcam.mp4"


@pytest.mark.parametrize("name", ["", "Cam:0"])
def test_webcam_cmd_refuses_a_name_avfoundation_would_split(name: str) -> None:
    with pytest.raises(ValueError, match="unusable webcam device name"):
        intervals.webcam_cmd(name, "1280x720", 30, "/tmp/w.mp4")


def test_start_webcam_confirms_on_the_first_frame_and_stops_with_sigint(tmp_path: Path) -> None:
    proc = FakeProc()
    calls: list[list[str]] = []

    def spawn(argv: list[str], out: Path | None) -> FakeProc:
        calls.append(argv)
        return proc

    interval = intervals.start_webcam("Cam", "640x480", 15, tmp_path / "webcam.mp4", spawn=spawn)
    assert interval.kind == "webcam" and interval.provider == "ffmpeg"
    assert interval.start_confirmed is True and isinstance(interval.true_start, float)
    assert proc.awaited == [("frame=", intervals._video_start_timeout())]
    assert interval.stop() == tmp_path / "webcam.mp4"
    # SIGINT lets ffmpeg write the mp4's index; a kill would leave a clip no player opens.
    assert proc.stopped_with == signal.SIGINT
    assert proc.stopped_timeout == intervals._VIDEO_FINALIZE_TIMEOUT


def test_a_silent_camera_is_an_unconfirmed_start(tmp_path: Path) -> None:
    interval = intervals.start_webcam(
        "Cam", "640x480", 15, tmp_path / "w.mp4", spawn=lambda a, o: FakeProc(confirms=False)
    )
    assert interval.start_confirmed is False and interval.true_start is None


def test_camera_listing_parses_only_the_video_section() -> None:
    assert intervals.parse_cameras(_LISTING) == ["FaceTime HD Camera", "Capture screen 0"]


def test_list_cameras_reads_ffmpegs_stderr() -> None:
    def run(argv: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        assert "-list_devices" in argv
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr=_LISTING)

    assert intervals.list_cameras(run=run)[0] == "FaceTime HD Camera"


def test_match_camera_is_exact_and_never_guesses() -> None:
    cams = ["FaceTime HD Camera", "Cam", "Cam"]
    assert intervals.match_camera("FaceTime HD Camera", cams) == "FaceTime HD Camera"
    with pytest.raises(ValueError, match="no camera named 'Face'"):
        intervals.match_camera("Face", cams)
    with pytest.raises(ValueError, match="2 cameras are named 'Cam'"):
        intervals.match_camera("Cam", cams)


def _webcam_sink(tmp_path: Path, **kw: object) -> FileSink:
    return FileSink(tmp_path, webcam=WebcamSettings(device="Cam"), **kw)  # type: ignore[arg-type]


def test_sink_records_the_webcam_with_no_device_lane(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No udid, no driver lane, nothing prestarted: the screen kinds would be skipped, the camera is
    # a host device and still records.
    seen: list[tuple[str, str, int, Path]] = []

    def fake_start(device: str, size: str, fps: int, path: Path) -> intervals.Interval:
        seen.append((device, size, fps, path))
        return intervals.Interval(kind="webcam", path=path, provider="ffmpeg", _proc=FakeProc())

    monkeypatch.setattr(intervals, "start_webcam", fake_start)
    sink = _webcam_sink(tmp_path)
    started = sink.start_scenario_intervals("scn", ["video", "webcam"])
    assert [iv.kind for iv in started] == ["webcam"]
    assert seen == [("Cam", "1280x720", 30, tmp_path / "scn" / "webcam.mp4")]


def test_a_webcam_clip_is_recorded_opaque_not_text_scrubbed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_start(device: str, size: str, fps: int, path: Path) -> intervals.Interval:
        path.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        return intervals.Interval(kind="webcam", path=path, provider="ffmpeg", _proc=FakeProc())

    monkeypatch.setattr(intervals, "start_webcam", fake_start)
    sink = _webcam_sink(tmp_path)
    started = sink.start_scenario_intervals("scn", ["webcam"])
    arts = sink.finish_scenario_intervals("scn", started)
    assert [(a.name, a.kind, a.provider) for a in arts] == [("scn/webcam.mp4", "webcam", "ffmpeg")]
    assert (tmp_path / "scn" / "webcam.mp4").read_bytes().startswith(b"\x00\x00\x00\x18ftyp")


def test_an_unconfirmed_webcam_never_raises_the_devices_video_stall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stalls: list[int] = []

    def fake_start(device: str, size: str, fps: int, path: Path) -> intervals.Interval:
        return intervals.Interval(
            kind="webcam", path=path, provider="ffmpeg", start_confirmed=False, _proc=FakeProc()
        )

    monkeypatch.setattr(intervals, "start_webcam", fake_start)
    sink = _webcam_sink(tmp_path, on_video_start_stall=lambda: stalls.append(1))
    sink.start_scenario_intervals("scn", ["webcam"])
    assert stalls == []


def test_a_sink_without_a_camera_starts_nothing(tmp_path: Path) -> None:
    sink = FileSink(tmp_path)
    assert sink.start_scenario_intervals("scn", ["webcam"]) == []


def test_a_clip_ffmpeg_never_wrote_is_dropped_not_shipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_start(device: str, size: str, fps: int, path: Path) -> intervals.Interval:
        return intervals.Interval(kind="webcam", path=path, provider="ffmpeg", _proc=FakeProc())

    monkeypatch.setattr(intervals, "start_webcam", fake_start)
    sink = _webcam_sink(tmp_path)
    started = sink.start_scenario_intervals("scn", ["webcam"])
    assert sink.finish_scenario_intervals("scn", started) == []


def test_an_extra_target_never_records_the_webcam() -> None:
    from bajutsu.common.orchestrator.loop._functions import _without_webcam

    assert _without_webcam(["video", "webcam", "deviceLog"]) == ["video", "deviceLog"]
