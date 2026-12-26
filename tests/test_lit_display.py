"""Which display of a foldable Simulator gets captured, and how a recording follows it (BE-0582)."""

from __future__ import annotations

import itertools
import struct
import subprocess
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest

from bajutsu.common.backend_cli import simctl
from bajutsu.common.evidence import intervals
from bajutsu.common.platform_lifecycle.device_control import device_control

UDID = "UDID"

_ENUMERATION = """
    (1) LCD:
        Screen ID: 1
        Screen Type: Integrated
    (2) TVOut:
        Screen ID: 2
        Screen Type: TVOut
    (3) LCD-1:
        Screen ID: 3
        Screen Type: Integrated
"""


@pytest.fixture(autouse=True)
def _fresh_display_cache() -> Iterator[None]:
    simctl.forget_displays()
    yield
    simctl.forget_displays()


@pytest.fixture(autouse=True)
def _no_real_join(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(argv: list[str], timeout: float) -> None:
        raise AssertionError(f"unstubbed join: {argv}")

    monkeypatch.setattr(intervals._functions, "_run_join", unexpected)


def _stub_join(monkeypatch: pytest.MonkeyPatch, device: _Device) -> None:
    monkeypatch.setattr(intervals._functions, "_run_join", lambda argv, _: device.run(argv))


def _bmp(lit: bool) -> bytes:
    pixels = (b"\x40\x40\x40\xff" if lit else b"\x00\x00\x00\xff") * 16
    return b"BM" + b"\x00" * 8 + struct.pack("<I", 14) + pixels


class _Device:
    """A simctl stand-in with a settable lit display."""

    def __init__(self, lit: int | None, enumeration: str = _ENUMERATION) -> None:
        self.lit = lit
        self.enumeration = enumeration
        self.commands: list[list[str]] = []
        self.join_fails = False

    def run(self, args: list[str], env: Mapping[str, str] | None = None) -> str:
        self.commands.append(args)
        if "enumerate" in args:
            return self.enumeration
        if "screenshot" in args:
            display = int(next((a.split("=")[1] for a in args if a.startswith("--display=")), "1"))
            Path(args[-1]).write_bytes(_bmp(display == self.lit))
        if args[:2] == ["xcrun", "swift"]:
            if self.join_fails:
                raise subprocess.CalledProcessError(1, args)
            Path(args[3]).write_bytes(b"joined")
        return ""

    def probed(self) -> list[str]:
        return [a for cmd in self.commands for a in cmd if a.startswith("--display=")]


class _Recorder:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.stopped = False

    def signal(self, sig: int) -> None:
        self.path.write_bytes(b"segment")
        self.stopped = True

    def wait(self, timeout: float) -> None:
        pass

    def await_stderr(self, needle: str, timeout: float) -> float | None:
        return 1.0

    def await_stdout(self, timeout: float) -> float | None:
        return 1.0


class _Spawn:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, args: list[str], stdout_path: Path | None) -> _Recorder:
        self.commands.append(args)
        return _Recorder(Path(args[-1]))


def test_only_built_in_displays_are_candidates() -> None:
    assert simctl.integrated_display_ids(_ENUMERATION) == [1, 3]


def test_a_single_display_device_needs_no_choice() -> None:
    device = _Device(lit=1, enumeration="Screen ID: 1\nScreen Type: Integrated\n")
    assert simctl.lit_display(UDID, device.run) is None
    assert device.probed() == []


@pytest.mark.parametrize("lit", [1, 3])
def test_the_lit_display_is_the_one_that_is_not_black(lit: int) -> None:
    assert simctl.lit_display(UDID, _Device(lit=lit).run) == lit


@pytest.mark.parametrize("capture", [b"", b"BM" + b"\x00" * 8 + struct.pack("<I", 14)])
def test_a_capture_that_cannot_be_read_is_not_taken_as_lit(capture: bytes) -> None:
    assert simctl.displays.is_black_bitmap(capture)


def test_the_preferred_display_is_probed_first() -> None:
    device = _Device(lit=3)
    assert simctl.lit_display(UDID, device.run, prefer=3) == 3
    assert device.probed() == ["--display=3"]


def test_all_black_keeps_the_preferred_display() -> None:
    assert simctl.lit_display(UDID, _Device(lit=None).run, prefer=3) == 3


def test_an_unreadable_device_leaves_simctl_to_report_it() -> None:
    def run(args: list[str], env: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(1, args)

    assert simctl.lit_display(UDID, run) is None


def _enumerations(device: _Device) -> int:
    return sum("enumerate" in cmd for cmd in device.commands)


def test_the_display_list_is_asked_once_per_device() -> None:
    device = _Device(lit=3)
    simctl.lit_display(UDID, device.run)
    simctl.lit_display(UDID, device.run)
    assert _enumerations(device) == 1


def test_a_single_display_device_is_never_asked_again() -> None:
    device = _Device(lit=None, enumeration=_ENUMERATION.split("(3)")[0])
    for _ in range(3):
        assert simctl.lit_display(UDID, device.run) is None
    assert _enumerations(device) == 1


def test_an_unreadable_enumeration_is_asked_again() -> None:
    device = _Device(lit=None, enumeration="")
    simctl.lit_display(UDID, device.run)
    simctl.lit_display(UDID, device.run)
    assert _enumerations(device) == 2


def test_refresh_asks_simctl_again() -> None:
    device = _Device(lit=3)
    simctl.lit_display(UDID, device.run)
    simctl.lit_display(UDID, device.run, refresh=True)
    assert _enumerations(device) == 2


def test_a_failed_screenshot_drops_the_cached_list(tmp_path: Path) -> None:
    device = _Device(lit=3)
    simctl.lit_display(UDID, device.run)

    def failing(args: list[str], env: Mapping[str, str] | None = None) -> str:
        if "screenshot" in args and not any("probe" in a for a in args):
            raise subprocess.CalledProcessError(1, args)
        return device.run(args, env)

    with pytest.raises(subprocess.CalledProcessError):
        simctl.Env(UDID, run=failing).screenshot(str(tmp_path / "shot.png"))
    simctl.lit_display(UDID, device.run)
    assert _enumerations(device) == 2


def test_env_screenshot_names_the_lit_display(tmp_path: Path) -> None:
    device = _Device(lit=3)
    simctl.Env(UDID, run=device.run).screenshot(str(tmp_path / "shot.png"))
    assert "--display=3" in device.commands[-1]


def test_recording_a_single_display_device_is_unchanged(tmp_path: Path) -> None:
    spawn = _Spawn()
    device = _Device(lit=1, enumeration="")
    intervals.start_video(UDID, tmp_path / "v.mp4", spawn, env_run=device.run)
    assert spawn.commands == [intervals.record_video_cmd(UDID, str(tmp_path / "v.mp4"))]


def test_recording_follows_the_lit_display_and_joins_the_segments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spawn = _Spawn()
    device = _Device(lit=1)
    _stub_join(monkeypatch, device)
    # A clock that ticks once per read, so the segments' offsets cannot round to the same instant.
    clock = SimpleNamespace(monotonic=itertools.count().__next__)
    monkeypatch.setattr(intervals._functions, "time", clock)
    video = intervals.start_video(UDID, tmp_path / "v.mp4", spawn, env_run=device.run)
    intervals.follow_lit_display(UDID)  # pose unchanged: the recording stays
    device.lit = 3
    intervals.follow_lit_display(UDID)
    assert video.stop() == tmp_path / "v.mp4"

    displays = [a for cmd in spawn.commands for a in cmd if a.startswith("--display=")]
    assert displays == ["--display=1", "--display=3"]
    join = next(cmd for cmd in device.commands if cmd[:2] == ["xcrun", "swift"])
    assert join[4::3] == [str(tmp_path / "v.seg0.mp4"), str(tmp_path / "v.seg1.mp4")]
    assert join[5] == "0.000"
    # The second segment sits past the first one's footage, which keeps the report's step offsets.
    assert float(join[8]) > float(join[6])
    assert (tmp_path / "v.mp4").read_bytes() == b"joined"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["v.mp4"]


def test_a_failed_join_keeps_every_segment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    device = _Device(lit=1)
    device.join_fails = True
    _stub_join(monkeypatch, device)
    video = intervals.start_video(UDID, tmp_path / "v.mp4", _Spawn(), env_run=device.run)
    device.lit = 3
    intervals.follow_lit_display(UDID)
    video.stop()

    assert sorted(p.name for p in tmp_path.iterdir()) == ["v.mp4", "v.seg0.mp4", "v.seg1.mp4"]


def test_a_stopped_recording_no_longer_follows(tmp_path: Path) -> None:
    spawn = _Spawn()
    device = _Device(lit=1)
    intervals.start_video(UDID, tmp_path / "v.mp4", spawn, env_run=device.run).stop()
    device.lit = 3
    intervals.follow_lit_display(UDID)
    assert len(spawn.commands) == 1


def test_setting_a_pose_moves_the_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spawn = _Spawn()
    device = _Device(lit=1)
    _stub_join(monkeypatch, device)
    video = intervals.start_video(UDID, tmp_path / "v.mp4", spawn, env_run=device.run)
    device.lit = 3
    device_control(UDID, "com.example.app").follow_display()
    video.stop()
    assert len(spawn.commands) == 2


def test_a_posture_step_re_asks_simctl_even_with_no_recording() -> None:
    device = _Device(lit=3)
    simctl.lit_display(UDID, device.run)
    device_control(UDID, "com.example.app", env_run=device.run).follow_display()
    simctl.lit_display(UDID, device.run)
    assert _enumerations(device) == 2


def test_a_recording_that_cannot_start_drops_the_cached_list(tmp_path: Path) -> None:
    device = _Device(lit=1)
    video = intervals.start_video(UDID, tmp_path / "v.mp4", _Spawn(), env_run=device.run)
    device.lit = 3

    def broken(args: list[str], stdout_path: Path | None) -> _Recorder:
        raise OSError("no recordVideo")

    recorder = intervals._functions._following[UDID]
    recorder._spawn = broken
    recorder.follow()
    simctl.lit_display(UDID, device.run)
    video.stop()
    assert _enumerations(device) == 2


def test_an_unconfirmed_segment_start_drops_the_cached_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = _Device(lit=1)
    _stub_join(monkeypatch, device)
    video = intervals.start_video(UDID, tmp_path / "v.mp4", _Spawn(), env_run=device.run)
    monkeypatch.setattr(_Recorder, "await_stderr", lambda self, needle, timeout: None)
    device.lit = 3
    intervals.follow_lit_display(UDID)
    simctl.lit_display(UDID, device.run)
    video.stop()
    assert _enumerations(device) == 2


def test_an_unconfirmed_first_start_drops_the_cached_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = _Device(lit=1)
    monkeypatch.setattr(_Recorder, "await_stderr", lambda self, needle, timeout: None)
    video = intervals.start_video(
        UDID, tmp_path / "v.mp4", _Spawn(), confirm_started=True, env_run=device.run
    )
    simctl.lit_display(UDID, device.run)
    video.stop()
    assert _enumerations(device) == 2


def test_a_recording_that_cannot_move_does_not_fail_the_step(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(udid: str) -> None:
        raise OSError("no recorder")

    monkeypatch.setattr(intervals, "follow_lit_display", broken)
    device_control(UDID, "com.example.app").follow_display()
    assert "could not follow the lit display" in caplog.text


@pytest.mark.parametrize("failure", ["unstartable", "no file", "unconfirmed"])
def test_a_segment_that_cannot_be_recorded_keeps_the_footage_it_has(
    tmp_path: Path, failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Second(_Recorder):
        def signal(self, sig: int) -> None:
            if failure != "no file":
                super().signal(sig)

        def wait(self, timeout: float) -> None:
            pass

        def await_stderr(self, needle: str, timeout: float) -> float | None:
            return None

    class _Flaky(_Spawn):
        def __call__(self, args: list[str], stdout_path: Path | None) -> _Recorder:
            if not self.commands:
                return super().__call__(args, stdout_path)
            self.commands.append(args)
            if failure == "unstartable":
                raise OSError("spawn failed")
            return _Second(Path(args[-1]))

    device = _Device(lit=1)
    _stub_join(monkeypatch, device)
    video = intervals.start_video(UDID, tmp_path / "v.mp4", _Flaky(), env_run=device.run)
    device.lit = 3
    intervals.follow_lit_display(UDID)

    assert video.stop() == tmp_path / "v.mp4"
    assert (tmp_path / "v.mp4").is_file()


def test_a_confirmed_start_is_read_from_the_recording_that_follows(tmp_path: Path) -> None:
    video = intervals.start_video(
        UDID, tmp_path / "v.mp4", _Spawn(), confirm_started=True, env_run=_Device(lit=1).run
    )
    assert video.start_confirmed is True
    video.stop()


def test_the_only_footage_takes_the_recording_path(tmp_path: Path) -> None:
    class _FirstWritesNothing(_Spawn):
        def __call__(self, args: list[str], stdout_path: Path | None) -> _Recorder:
            recorder = super().__call__(args, stdout_path)
            if len(self.commands) == 1:
                recorder.signal = lambda sig: None  # type: ignore[method-assign]
            return recorder

    device = _Device(lit=1)
    video = intervals.start_video(
        UDID, tmp_path / "v.mp4", _FirstWritesNothing(), env_run=device.run
    )
    device.lit = 3
    intervals.follow_lit_display(UDID)
    video.stop()

    assert [p.name for p in tmp_path.iterdir()] == ["v.mp4"]


@pytest.mark.parametrize(
    ("argv", "timeout", "raised"),
    [
        (["true"], 30.0, None),
        (["false"], 30.0, subprocess.CalledProcessError),
        (["sleep", "30"], 0.1, subprocess.TimeoutExpired),
    ],
)
def test_the_join_is_bounded_and_reports_failure(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    timeout: float,
    raised: type[Exception] | None,
) -> None:
    monkeypatch.undo()  # the real runner, not the autouse stub
    if raised is None:
        intervals._functions._run_join(argv, timeout)
    else:
        with pytest.raises(raised):
            intervals._functions._run_join(argv, timeout)
