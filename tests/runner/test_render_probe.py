"""Pin how a failed render probe turns a foreground failure into a reported host fault."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.runner.recovery import is_host_fault, is_host_fault_on_wedged_render
from bajutsu.common.runner.recovery.render_probe import render_probe_failed

_NOW = datetime(2026, 12, 1, 7, 30, tzinfo=UTC)
_WEDGED = (
    "probed at 2026-12-01T07:03:14Z against ABC\n"
    "screenshot: STILL RUNNING after 23s — killed (the render service is not answering)\n"
    "recordVideo: exit 0, 0 bytes in 5s\n"
)
_HEALTHY = "screenshot: exit 0 in 2s, 51234 bytes\nrecordVideo: exit 0, 0 bytes in 5s\n"
_FOREGROUND = base.ElementNotFound("app did not reach the foreground: 'com.example.app'")


def _probe(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "render-probe.txt"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_hung_screenshot_is_a_failed_probe() -> None:
    assert render_probe_failed(_WEDGED)


def test_a_screenshot_that_exits_nonzero_or_writes_nothing_is_a_failed_probe() -> None:
    assert render_probe_failed("screenshot: exit 1 in 3s, 0 bytes\n")
    assert render_probe_failed("screenshot: exit 0 in 3s, 0 bytes\n")


def test_a_healthy_screenshot_passes_even_when_the_video_is_empty() -> None:
    # recordVideo yields no bytes on every scenario of these runners, so it is no wedge evidence.
    assert not render_probe_failed(_HEALTHY)


def test_an_unreadable_or_empty_report_is_no_evidence() -> None:
    assert not render_probe_failed("")
    assert not render_probe_failed("probed at now against <no booted device>\n")
    assert not render_probe_failed("screenshot: some line this parser does not know\n")


def test_a_recovery_reading_after_the_reboot_supersedes_the_first() -> None:
    recovered = _WEDGED + "recovery screenshot: exit 0, 40000 bytes\n"
    assert not render_probe_failed(recovered)
    assert render_probe_failed(_HEALTHY + "recovery screenshot: STILL RUNNING after 15s — killed\n")


def test_a_foreground_failure_on_a_wedged_host_is_a_host_fault(tmp_path: Path) -> None:
    probe = _probe(tmp_path, _WEDGED)
    assert not is_host_fault(_FOREGROUND)  # the base diagnosis is unchanged
    assert is_host_fault_on_wedged_render(_FOREGROUND, probe, _NOW)
    assert is_host_fault_on_wedged_render(
        base.ElementNotFound("openUrl: the app did not reach the foreground"), probe, _NOW
    )


def test_a_foreground_failure_on_a_healthy_host_stays_a_contract_failure(tmp_path: Path) -> None:
    assert not is_host_fault_on_wedged_render(_FOREGROUND, _probe(tmp_path, _HEALTHY), _NOW)


def test_a_probe_left_by_an_earlier_run_is_no_evidence(tmp_path: Path) -> None:
    probe = _probe(tmp_path, _WEDGED)
    assert not is_host_fault_on_wedged_render(_FOREGROUND, probe, _NOW + timedelta(days=3))


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("screenshot: STILL RUNNING after 23s\n", id="still-running"),
        pytest.param("probed at not-a-time against X\n" + _WEDGED, id="unreadable-time"),
    ],
)
def test_a_probe_without_a_readable_stamp_is_no_evidence(text: Any, tmp_path: Path) -> None:
    assert not is_host_fault_on_wedged_render(_FOREGROUND, _probe(tmp_path, text), _NOW)


def test_a_padded_byte_count_still_reads_as_empty() -> None:
    # BSD `wc -c` left-pads its count; the action trims it, and the parser tolerates it regardless.
    assert render_probe_failed("screenshot: exit 0 in 3s,        0 bytes\n")


def test_a_missing_probe_is_no_evidence(tmp_path: Path) -> None:
    assert not is_host_fault_on_wedged_render(_FOREGROUND, tmp_path / "absent.txt", _NOW)


def test_other_failures_are_never_reclassified_by_the_probe(tmp_path: Path) -> None:
    probe = _probe(tmp_path, _WEDGED)
    for exc in (
        base.ElementNotFound("no match for label 'Save'"),
        base.AmbiguousSelector("two matches"),
        AssertionError("did not reach the foreground"),
    ):
        assert not is_host_fault_on_wedged_render(exc, probe, _NOW)


def test_a_stamp_without_a_zone_is_read_as_utc(tmp_path: Path) -> None:
    text = _WEDGED.replace("07:03:14Z", "07:03:14")
    assert is_host_fault_on_wedged_render(_FOREGROUND, _probe(tmp_path, text), _NOW)
