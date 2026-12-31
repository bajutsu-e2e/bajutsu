"""One capture's stop or scrub fault must leave no other capture running or unmasked."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from bajutsu.common.evidence import intervals
from bajutsu.common.evidence.core import DroppedCaptureSink, FileSink
from bajutsu.common.scenario import Redact

_SECRET = "Sup3rSecretValue"


class _Proc(intervals.Proc):
    def __init__(self, fault: Exception | None = None, *, phase: str = "signal") -> None:
        self.fault, self.phase = fault, phase
        self.calls: list[str] = []

    def signal(self, sig: int) -> None:
        self._call("signal")

    def wait(self, timeout: float) -> None:
        self._call("wait")

    def _call(self, phase: str) -> None:
        self.calls.append(phase)
        if self.fault is not None and self.phase == phase:
            raise self.fault

    def await_stderr(self, needle: str, timeout: float) -> float | None:
        return None

    def await_stdout(self, timeout: float) -> float | None:
        return None


def _log(run: Path, name: str) -> Path:
    path = run / "00-s" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"value {_SECRET} end\n", encoding="utf-8")
    return path


def _sink(run: Path) -> FileSink:
    return FileSink(run, redact=Redact(), secrets=[_SECRET])


@pytest.mark.parametrize("phase", ["signal", "wait"])
def test_a_failing_stop_still_stops_and_masks_the_rest(tmp_path: Path, phase: str) -> None:
    run = tmp_path / "run"
    first, second = _log(run, "device.log"), _log(run, "other.log")
    broken = _Proc(RuntimeError("boom"), phase=phase)
    healthy = _Proc()
    sink = _sink(run)

    artifacts = sink.finish_scenario_intervals(
        "00-s",
        [
            intervals.Interval(kind="deviceLog", path=first, _proc=broken),
            intervals.Interval(kind="deviceLog", path=second, _proc=healthy),
        ],
    )

    assert healthy.calls == ["signal", "wait"]
    assert [a.name for a in artifacts] == ["00-s/other.log"]
    assert _SECRET not in second.read_text(encoding="utf-8")
    assert not first.exists()
    assert isinstance(sink, DroppedCaptureSink)
    assert [kind for kind, _ in sink.take_dropped_captures()] == ["deviceLog"]
    assert sink.take_dropped_captures() == []


def test_a_failing_transform_removes_the_raw_app_trace(tmp_path: Path) -> None:
    run = tmp_path / "run"
    raw = _log(run, "appTrace.raw")

    def transform(_: Path) -> Path:
        raise ValueError("unparsable")

    sink = _sink(run)
    assert (
        sink.finish_scenario_intervals(
            "00-s", [intervals.Interval(kind="appTrace", path=raw, _transform=transform)]
        )
        == []
    )
    assert not raw.exists()


def test_a_log_that_cannot_be_masked_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = tmp_path / "run"
    first, second = _log(run, "device.log"), _log(run, "other.log")
    original = Path.write_text

    def write_text(path: Path, *args: object, **kwargs: object) -> int:
        if path.name == "device.log":
            raise OSError("disk full")
        return original(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "write_text", write_text)
    sink = _sink(run)

    artifacts = sink.finish_scenario_intervals(
        "00-s",
        [
            intervals.Interval(kind="deviceLog", path=first),
            intervals.Interval(kind="deviceLog", path=second),
        ],
    )

    assert [a.name for a in artifacts] == ["00-s/other.log"]
    assert not first.exists()
    assert _SECRET not in second.read_text(encoding="utf-8")
    ((kind, reason),) = sink.take_dropped_captures()
    assert kind == "deviceLog" and "masked" in reason


def test_a_failing_start_removes_the_earlier_recordings(tmp_path: Path) -> None:
    run = tmp_path / "run"

    def driver_interval(kind: str, path: Path, **_: object) -> intervals.Interval:
        if kind == "video":
            raise RuntimeError("no recorder")
        path.write_text(f"{_SECRET}\n", encoding="utf-8")
        return intervals.Interval(kind=kind, path=path)

    sink = FileSink(run, secrets=[_SECRET], driver_interval=driver_interval)
    with pytest.raises(RuntimeError, match="no recorder"):
        sink.start_scenario_intervals("00-s", ["deviceLog", "video"])
    assert not (run / "00-s" / "device.log").exists()


def _adopt_with_failing_relocate(
    run: Path, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> FileSink:
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(f"value {_SECRET} end\n", encoding="utf-8")

    def move(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "move", move)
    pre = intervals.Interval(kind="deviceLog", path=staging)
    sink = FileSink(run, secrets=[_SECRET], prestarted_intervals=[pre])
    started = sink.start_scenario_intervals("00-s", ["deviceLog"])
    assert sink.finish_scenario_intervals("00-s", started) == []
    return sink


def test_a_failing_relocate_removes_the_staging_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = tmp_path / "run"
    staging = run / "_prestart_tmp" / "prestart-u.log"

    sink = _adopt_with_failing_relocate(run, staging, monkeypatch)

    assert not staging.exists()
    ((_, reason),) = sink.take_dropped_captures()
    assert reason.endswith("its files were deleted")


def test_a_staging_file_outside_the_run_directory_is_left_and_disclosed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staging = tmp_path / "elsewhere" / "device.log"

    sink = _adopt_with_failing_relocate(tmp_path / "run", staging, monkeypatch)

    assert staging.exists()
    ((_, reason),) = sink.take_dropped_captures()
    assert "outside the run directory" in reason
    assert "deleted" not in reason


def test_a_gone_staging_file_outside_the_run_directory_does_not_raise(tmp_path: Path) -> None:
    run = tmp_path / "run"
    interval = intervals.Interval(
        kind="deviceLog", path=run / "00-s" / "device.log", _proc=_Proc(RuntimeError("boom"))
    )
    staged = tmp_path / "elsewhere" / "device.log"
    interval._inner = intervals.Interval(
        kind="deviceLog", path=staged, _proc=_Proc(RuntimeError("boom"))
    )
    sink = _sink(run)

    assert sink.finish_scenario_intervals("00-s", [interval]) == []

    ((_, reason),) = sink.take_dropped_captures()
    assert "deleted" not in reason


def test_a_drop_with_no_file_on_disk_claims_no_deletion(tmp_path: Path) -> None:
    run = tmp_path / "run"
    sink = _sink(run)
    interval = intervals.Interval(
        kind="deviceLog", path=run / "00-s" / "device.log", _proc=_Proc(RuntimeError("boom"))
    )

    assert sink.finish_scenario_intervals("00-s", [interval]) == []

    ((_, reason),) = sink.take_dropped_captures()
    assert "deleted" not in reason
