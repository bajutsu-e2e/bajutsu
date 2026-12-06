"""Tests for scripts/resident_laps.py — the stage-lap summary of the resident server (BE-0537)."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import resident_laps as rl

_LOG = """\
12-06 10:00:00.000  1  2 D BajutsuResidentServer: source waits: idle=3ms dump=200ms drop=0ms dump=100ms total=310ms budget=3500ms
12-06 10:00:01.000  1  2 D BajutsuResidentServer: source waits: idle=5ms dump=300ms total=320ms budget=3500ms
12-06 10:00:02.000  1  2 W BajutsuResidentServer: act waits: idle=1000ms total=3500ms budget=3500ms
12-06 10:00:03.000  1  2 D OtherTag: source waits: idle=9ms total=9ms budget=1ms
unrelated line
"""


def test_parse_groups_by_label_and_sums_repeated_stages() -> None:
    requests = rl.parse(_LOG.splitlines())
    assert set(requests) == {"source", "act"}
    assert requests["source"][0] == {"idle": 3, "dump": 300, "drop": 0, "total": 310}
    assert requests["act"] == [{"idle": 1000, "total": 3500}]


def test_summarize_takes_median_and_p90_counting_a_missing_stage_as_zero() -> None:
    stats = rl.summarize(rl.parse(_LOG.splitlines()))["source"]
    assert stats["dump"] == (2, 300.0, 300.0)
    # The second request has no drop lap: it counts as 0 in the time but not in `n`.
    assert stats["drop"][0] == 1
    assert stats["drop"][1] == 0.0
    assert stats["total"][0] == 2
    assert stats["total"][1] == pytest.approx(315.0)


def test_percentile_interpolates() -> None:
    assert rl.percentile([10, 20], 0.5) == 15
    assert rl.percentile([7], 0.9) == 7


def test_render_and_main(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log = tmp_path / "logcat.txt"
    log.write_text(_LOG)
    assert rl.main([str(log)]) == 0
    out = capsys.readouterr().out
    assert "### source (2 requests)" in out
    assert "| total | 2 | 315 |" in out
    assert "| drop | 1 | 0 |" in out


def test_main_reports_a_log_without_laps(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log = tmp_path / "empty.txt"
    log.write_text("nothing here\n")
    assert rl.main([str(log)]) == 1
    assert "no resident-server lap lines" in capsys.readouterr().err
