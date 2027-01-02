"""The emulator floor `doctor` checks against each installed AVD (BE-0583)."""

from __future__ import annotations

from pathlib import Path

from bajutsu.common.devices.emulator_floor import (
    EMULATOR_FLOORS,
    emulator_floor_problems,
    emulator_summary,
    parse_avd_api_level,
    parse_emulator_version,
    read_avd_levels,
)
from bajutsu.common.devices.version import Version


def test_the_emulator_banner_gives_its_version() -> None:
    banner = "Android emulator version 31.3.14.0 (build_id 9965751) (CL:N/A)\n"
    assert parse_emulator_version(banner) == Version(31, 3, 14)
    assert parse_emulator_version("no emulator here") is None


def test_an_avd_names_its_api_level_in_the_system_image_directory() -> None:
    ini = "hw.ramSize=2048\nimage.sysdir.1=system-images/android-34/google_apis/arm64-v8a/\n"
    assert parse_avd_api_level(ini) == 34
    assert parse_avd_api_level("target=android-33\n") == 33
    assert parse_avd_api_level("hw.ramSize=2048\n") is None


def test_an_old_emulator_is_named_beside_the_image_it_cannot_start() -> None:
    problems = emulator_floor_problems(Version(31, 3), {"pixel": 34, "old": 30})
    assert len(problems) == 1
    assert "'pixel'" in problems[0]
    assert "API 34" in problems[0]
    assert "32 or later" in problems[0]


def test_a_new_enough_emulator_reports_nothing() -> None:
    assert emulator_floor_problems(Version(34, 2), {"pixel": 34}) == []


def test_an_unread_emulator_or_an_unconfirmed_level_reports_nothing() -> None:
    assert emulator_floor_problems(None, {"pixel": 34}) == []
    assert 33 not in EMULATOR_FLOORS
    assert emulator_floor_problems(Version(1), {"pixel": 33}) == []


def test_the_summary_reads_the_emulator_and_every_installed_avd(tmp_path: Path) -> None:
    avd = tmp_path / "pixel.avd"
    avd.mkdir()
    (avd / "config.ini").write_text("image.sysdir.1=system-images/android-34/x/\n")
    (tmp_path / "broken.avd").mkdir()  # no config.ini: not an AVD this reads

    lines = emulator_summary(
        "emulator", tmp_path, lambda argv: "Android emulator version 31.3.14.0\n"
    )
    assert read_avd_levels(tmp_path) == {"pixel": 34}
    assert len(lines) == 1
    assert lines[0].startswith("⚠ AVD 'pixel'")
