"""The Xcode and Simulator SDK reader (BE-0583): measured output in, facts or nothing out."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence

import pytest

from bajutsu.common.devices.toolchain import (
    ToolchainFacts,
    parse_sdk_version,
    parse_xcodebuild_version,
    read_toolchain_facts,
    run_probe,
)
from bajutsu.common.devices.version import Version

# Measured on Xcode 27.2 and 27.3 (`xcodebuild -version`, `xcrun --sdk iphonesimulator
# --show-sdk-version`).
_XCODE_27_2 = "Xcode 27.2\nBuild version 27B52\n"


def _probe(outputs: dict[str, str | None]):  # type: ignore[no-untyped-def]
    def probe(argv: Sequence[str]) -> str | None:
        return outputs.get(argv[0])

    return probe


def test_xcodebuild_output_gives_the_version_and_build() -> None:
    assert parse_xcodebuild_version(_XCODE_27_2) == (Version(27, 2), "27B52")


def test_a_suffix_after_the_numbers_is_ignored() -> None:
    # A beta's spelling is not measured, so the parser reads the numbers and drops what follows.
    assert parse_xcodebuild_version("Xcode 26.0 Beta 3\nBuild version 26A5\n") == (
        Version(26),
        "26A5",
    )


def test_a_banner_without_xcode_is_not_a_version() -> None:
    assert parse_xcodebuild_version("error 7: no developer directory\n") is None
    assert parse_xcodebuild_version("xcode-select: error: 1.2\n") is None


def test_the_sdk_version_is_the_line_that_holds_only_a_version() -> None:
    assert parse_sdk_version("27.2\n") == Version(27, 2)
    assert parse_sdk_version("note: 1.2 is deprecated\n") is None


def test_the_reader_combines_both_probes() -> None:
    facts = read_toolchain_facts(_probe({"xcodebuild": _XCODE_27_2, "xcrun": "27.2\n"}))
    assert facts == ToolchainFacts(xcode=Version(27, 2), xcode_build="27B52", sdk=Version(27, 2))


def test_an_unreadable_sdk_leaves_only_that_fact_empty() -> None:
    facts = read_toolchain_facts(_probe({"xcodebuild": _XCODE_27_2, "xcrun": None}))
    assert facts is not None
    assert facts.xcode == Version(27, 2)
    assert facts.sdk is None


def test_no_xcode_means_no_facts_at_all() -> None:
    assert read_toolchain_facts(_probe({"xcodebuild": None, "xcrun": "27.2\n"})) is None
    assert read_toolchain_facts(_probe({"xcodebuild": "garbage", "xcrun": "27.2\n"})) is None


@pytest.mark.parametrize(
    "exc", [OSError("no such tool"), subprocess.CalledProcessError(1, ["xcodebuild"])]
)
def test_run_probe_is_none_when_the_tool_is_absent_or_fails(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    def fake(*_a: object, **_k: object) -> subprocess.CompletedProcess[str]:
        raise exc

    monkeypatch.setattr(subprocess, "run", fake)
    assert run_probe(["xcodebuild", "-version"]) is None


def test_run_probe_reads_stderr_as_well_as_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(cmd: list[str], **_k: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, "", "Xcode 26.6\n")

    monkeypatch.setattr(subprocess, "run", fake)
    assert run_probe(["xcodebuild", "-version"]) == "Xcode 26.6\n"
