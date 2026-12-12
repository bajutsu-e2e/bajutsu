"""The Xcode and Simulator SDK versions on this Mac, read once and never guessed (BE-0583).

A capability can need a version of the tools that drive it (`setLocation` needs a runner built with
Xcode 16.3 or later). Preflight can only judge that against a fact it read, so this module turns the
output of two probes into `ToolchainFacts`:

- `xcodebuild -version`, whose first line is `Xcode 27.2` and whose second is `Build version 27B52`
  (measured on Xcode 27.2 and 27.3; a beta or release candidate is not measured, so the parser reads
  the leading numbers of the first line and ignores any suffix after them);
- `xcrun --sdk iphonesimulator --show-sdk-version`, which prints the SDK's version (`27.2`).

The probes run through an injected function, so the reader stays pure and tests never spawn a
process. A probe that fails, or prints something this parser does not recognize, leaves that fact
`None`; a host without Xcode yields no facts at all. A refusal downstream rests on a read version,
never on a default (prime directive 2).
"""

from __future__ import annotations

import functools
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from bajutsu.common.devices.version import Version

# Runs a command and returns its combined output, or None when the command is absent or fails.
Probe = Callable[[Sequence[str]], str | None]

_XCODE_RE = re.compile(r"^\s*Xcode\s+(\d+(?:\.\d+){0,2})", re.MULTILINE)
_BUILD_RE = re.compile(r"^\s*Build version\s+(\S+)", re.MULTILINE)
_SDK_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,2})\s*$", re.MULTILINE)

_PROBE_TIMEOUT_S = 15


@dataclass(frozen=True)
class ToolchainFacts:
    """What this Mac's active Xcode reports; each field is `None` when its probe read nothing."""

    xcode: Version | None
    xcode_build: str | None = None
    sdk: Version | None = None


def parse_xcodebuild_version(text: str) -> tuple[Version, str | None] | None:
    """The Xcode version and build number in `xcodebuild -version` output, or None.

    Args:
        text: The command's combined stdout and stderr.
    """
    match = _XCODE_RE.search(text)
    if match is None:
        return None
    build = _BUILD_RE.search(text)
    return Version.parse(match.group(1)), build.group(1) if build else None


def parse_sdk_version(text: str) -> Version | None:
    """The version `xcrun --show-sdk-version` prints on a line of its own, or None."""
    match = _SDK_RE.search(text)
    return None if match is None else Version.parse(match.group(1))


def run_probe(argv: Sequence[str]) -> str | None:
    """Run *argv* and return its output, or None for an absent tool, a failure, or a timeout."""
    try:
        proc = subprocess.run(
            list(argv), capture_output=True, text=True, timeout=_PROBE_TIMEOUT_S, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout + proc.stderr


def read_toolchain_facts(probe: Probe = run_probe) -> ToolchainFacts | None:
    """Read the active Xcode and the Simulator SDK, or None when there is no Xcode to read.

    Args:
        probe: How a command runs, injected so a test feeds measured output without a process.
    """
    xcode_out = probe(["xcodebuild", "-version"])
    parsed = None if xcode_out is None else parse_xcodebuild_version(xcode_out)
    if parsed is None:
        return None
    sdk_out = probe(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-version"])
    sdk = None if sdk_out is None else parse_sdk_version(sdk_out)
    return ToolchainFacts(xcode=parsed[0], xcode_build=parsed[1], sdk=sdk)


@functools.cache
def current_toolchain_facts() -> ToolchainFacts | None:
    """This Mac's toolchain, probed once per process; every run reads the same facts."""
    return read_toolchain_facts()
