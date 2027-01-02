"""Tests for the simctl command layer (builders + injectable runner)."""

from __future__ import annotations

import logging
import plistlib
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.backend_cli import simctl

# A real `xcrun simctl list devices available -j` payload, captured once from a macOS host and
# committed so the parsers are checked against the shape Xcode actually emits — not only against the
# hand-typed literals above, which are internally consistent and so blind to schema drift (BE-0304).
# Only the home-directory username in the `dataPath` / `logPath` values was normalized to `runner`;
# the parsers read none of those, so the structure the parsers touch (`devices`, per-device `udid` /
# `name` / `state`, the runtime keys) is exactly as captured.
_REAL_LIST_DEVICES = Path(__file__).parents[1] / "data" / "simctl_list_devices_available.json"


def test_command_builders() -> None:
    assert simctl.erase_cmd("U") == ["xcrun", "simctl", "erase", "U"]
    assert simctl.boot_cmd("U") == ["xcrun", "simctl", "boot", "U"]
    assert simctl.openurl_cmd("U", "app://x") == ["xcrun", "simctl", "openurl", "U", "app://x"]
    assert simctl.screenshot_cmd("U", "/p.png") == [
        "xcrun",
        "simctl",
        "io",
        "U",
        "screenshot",
        "/p.png",
    ]
    assert simctl.launch_cmd("U", "com.x", ["-flag", "1"]) == [
        "xcrun",
        "simctl",
        "launch",
        "--terminate-running-process",
        "U",
        "com.x",
        "-flag",
        "1",
    ]
    assert simctl.list_devices_cmd() == ["xcrun", "simctl", "list", "devices", "available", "-j"]
    assert simctl.bootstatus_cmd("U") == ["xcrun", "simctl", "bootstatus", "U", "-b"]
    assert simctl.install_cmd("U", "/p.app") == ["xcrun", "simctl", "install", "U", "/p.app"]
    assert simctl.uninstall_cmd("U", "com.x") == ["xcrun", "simctl", "uninstall", "U", "com.x"]
    assert simctl.get_app_container_cmd("U", "com.x") == [
        "xcrun",
        "simctl",
        "get_app_container",
        "U",
        "com.x",
        "app",
    ]


def test_uninstall_is_idempotent() -> None:
    """uninstall() of an app that isn't installed is a no-op, not a crash."""

    def absent(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(2, args, stderr="not installed")

    simctl.Env("U", run=absent).uninstall("com.x")  # swallows the error


def test_is_installed_reflects_get_app_container() -> None:
    import subprocess

    def present(args: list[str], e: Mapping[str, str] | None = None) -> str:
        return "/path/to.app"

    def absent(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(2, args, stderr="No such file or directory")

    assert simctl.Env("U", run=present).is_installed("com.x") is True
    assert simctl.Env("U", run=absent).is_installed("com.x") is False  # missing -> False, no raise


def test_app_container_is_the_installed_path_or_none() -> None:
    import subprocess

    def absent(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(2, args, stderr="No such file or directory")

    assert simctl.Env("U", run=lambda a, e: "/p/A.app\n").app_container("com.x") == "/p/A.app"
    assert simctl.Env("U", run=lambda a, e: "\n").app_container("com.x") is None
    assert simctl.Env("U", run=absent).app_container("com.x") is None
    assert simctl.Env("U", run=_timing_out).app_container("com.x") is None


def test_app_container_exists_is_false_only_for_an_absent_container() -> None:
    import subprocess

    def absent(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(2, args, stderr="No such file or directory")

    def shut_down(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(149, args, stderr="Unable to lookup in current state")

    assert simctl.Env("U", run=lambda a, e: "/path/to.app").app_container_exists("com.x") is True
    assert simctl.Env("U", run=absent).app_container_exists("com.x") is False
    # Any other simctl failure is the device's, not a missing app, and is not reported as one.
    with pytest.raises(subprocess.CalledProcessError):
        simctl.Env("U", run=shut_down).app_container_exists("com.x")
    assert simctl.Env("U", run=shut_down).is_installed("com.x") is False  # the lenient reading
    # Unlike `is_installed`, a wedged device is not reported as "not installed" (BE-0455).
    with pytest.raises(simctl.DeviceTimeout):
        simctl.Env("U", run=_timing_out).app_container_exists("com.x")


# Recorded shape of `xcrun simctl spawn <udid> launchctl list` (iOS 26): header, a running app, an
# exited app whose job is still listed, a system daemon, and a bundle id sharing the target's prefix.
_LAUNCHCTL_LIST = (
    "PID\tStatus\tLabel\n"
    "4242\t0\tUIKitApplication:com.example.demo[2f1a][rb-legacy]\n"
    "-\t0\tUIKitApplication:com.example.gone[9c3e][rb-legacy]\n"
    "311\t0\tcom.apple.springboard\n"
    "5151\t0\tUIKitApplication:com.example.demo.widget[77aa][rb-legacy]\n"
)


@pytest.mark.parametrize(
    ("bundle_id", "running"),
    [
        ("com.example.demo", True),
        ("com.example.gone", False),  # listed, but its PID column is `-`
        ("com.example.demo.wid", False),  # a prefix of another app's id is not that app
        ("com.example.absent", False),
    ],
)
def test_is_app_running_reads_a_numeric_pid_off_the_apps_launchd_job(
    bundle_id: str, running: bool
) -> None:
    calls: list[list[str]] = []

    def run(args: list[str], e: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        return _LAUNCHCTL_LIST

    assert simctl.Env("UDID", run=run).is_app_running(bundle_id) is running
    assert calls == [["xcrun", "simctl", "spawn", "UDID", "launchctl", "list"]]


def test_is_app_running_propagates_a_device_failure() -> None:
    with pytest.raises(simctl.DeviceTimeout):
        simctl.Env("UDID", run=_timing_out).is_app_running("com.x")


def test_booted_udids_parses_simctl() -> None:
    import json

    payload = json.dumps(
        {
            "devices": {
                "com.apple.CoreSimulator.SimRuntime.iOS-26-0": [
                    {"udid": "AAA", "state": "Booted"},
                    {"udid": "BBB", "state": "Shutdown"},
                ],
            }
        }
    )
    assert simctl.booted_udids(run=lambda args, e: payload) == ["AAA"]

    def boom(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise OSError("simctl not found")

    assert simctl.booted_udids(run=boom) == []  # failure -> empty, never raises


def test_resolve_udid_walks_a_stubbed_device_list() -> None:
    # Every branch is driven by a stub, so this file's coverage never depends on whether the host
    # running the gate has a Simulator booted (issue #2158).
    import json

    def returning(stdout: str) -> simctl.RunFn:
        def run(args: list[str], e: Mapping[str, str] | None = None) -> str:
            return stdout

        return run

    def listing(*devices: dict[str, str]) -> simctl.RunFn:
        return returning(json.dumps({"devices": {"iOS-26-0": list(devices), "iOS-18-6": []}}))

    def failing(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(1, args)

    assert simctl.resolve_udid("CONCRETE", run=failing) == "CONCRETE"  # never probes
    first_booted = listing(
        {"udid": "OFF", "state": "Shutdown"},
        {"udid": "", "state": "Booted"},
        {"udid": "AAA", "state": "Booted"},
        {"udid": "BBB", "state": "Booted"},
    )
    assert simctl.resolve_udid("booted", run=first_booted) == "AAA"
    assert simctl.resolve_udid("booted", run=listing({"udid": "OFF", "state": "Shutdown"})) == (
        "booted"
    )
    assert simctl.resolve_udid("booted", run=returning("{}")) == "booted"
    assert simctl.resolve_udid("booted", run=returning("not json")) == "booted"
    assert simctl.resolve_udid("booted", run=failing) == "booted"

    def missing_xcrun(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise FileNotFoundError(2, "No such file or directory", "xcrun")

    # A host without `xcrun` (the Linux gate) folds into the fallback, as every sibling probe does.
    assert simctl.resolve_udid("booted", run=missing_xcrun) == "booted"


def test_device_booted_is_three_valued() -> None:
    import json

    payload = json.dumps(
        {
            "devices": {
                "com.apple.CoreSimulator.SimRuntime.iOS-26-0": [
                    {"udid": "AAA", "state": "Booted"},
                    {"udid": "BBB", "state": "Shutdown"},
                ],
            }
        }
    )
    assert simctl.device_booted("AAA", run=lambda args, e: payload) is True
    assert simctl.device_booted("BBB", run=lambda args, e: payload) is False

    def boom(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise OSError("simctl not found")

    # A probe that could not run reads as unknown, not as "not booted" — the same distinction
    # device_available makes, and for the same reason: a wedged host must not be misread as healthy.
    assert simctl.device_booted("AAA", run=boom) is None


def test_runtime_label_humanizes_identifier() -> None:
    assert simctl.runtime_label("com.apple.CoreSimulator.SimRuntime.iOS-26-5") == "iOS 26.5"
    assert simctl.runtime_label("com.apple.CoreSimulator.SimRuntime.watchOS-11-0") == "watchOS 11.0"


def test_device_catalog_maps_udid_to_model_and_os() -> None:
    import json

    payload = json.dumps(
        {
            "devices": {
                "com.apple.CoreSimulator.SimRuntime.iOS-17-2": [
                    {"udid": "AAA", "name": "iPhone 15", "isAvailable": True},
                    {"name": "no-udid-skipped"},
                ],
            }
        }
    )
    catalog = simctl.device_catalog(run=lambda args, e: payload)
    assert catalog == {"AAA": {"name": "iPhone 15", "runtime": "iOS 17.2"}}

    def boom(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise OSError("simctl not found")

    assert simctl.device_catalog(run=boom) == {}  # failure -> empty, never raises


def test_device_recovery_command_builders() -> None:
    assert simctl.list_all_devices_cmd() == ["xcrun", "simctl", "list", "devices", "-j"]
    assert simctl.list_devicetypes_cmd() == ["xcrun", "simctl", "list", "devicetypes", "-j"]
    assert simctl.create_cmd("bajutsu-recovered", "com.apple.x.iPhone-17") == [
        "xcrun",
        "simctl",
        "create",
        "bajutsu-recovered",
        "com.apple.x.iPhone-17",
    ]


@pytest.mark.parametrize("bad", ["", "-rf"])
def test_create_cmd_rejects_an_option_shaped_argument(bad: str) -> None:
    with pytest.raises(simctl.DeviceError):
        simctl.create_cmd(bad, "com.apple.x.iPhone-17")
    with pytest.raises(simctl.DeviceError):
        simctl.create_cmd("name", bad)


def test_device_available_is_three_valued() -> None:
    import json

    payload = json.dumps(
        {"devices": {"com.apple.CoreSimulator.SimRuntime.iOS-26-0": [{"udid": "AAA"}]}}
    )
    assert simctl.device_available("AAA", run=lambda args, e: payload) is True
    assert simctl.device_available("BBB", run=lambda args, e: payload) is False

    def boom(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise OSError("simctl not found")

    # A probe that could not run reads as unknown, never as "the device is gone": creating a
    # replacement on a host too sick to list its devices would replace a device needlessly.
    assert simctl.device_available("AAA", run=boom) is None


def test_device_type_of_reads_the_unfiltered_listing() -> None:
    import json

    payload = json.dumps(
        {
            "devices": {
                "com.apple.CoreSimulator.SimRuntime.iOS-26-0": [
                    {"udid": "AAA", "deviceTypeIdentifier": "com.apple.x.iPhone-17-Pro"},
                    {"udid": "BBB"},
                ]
            }
        }
    )
    calls: list[list[str]] = []

    def run(args: list[str], e: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        return payload

    assert simctl.device_type_of("AAA", run=run) == (
        "com.apple.x.iPhone-17-Pro",
        "com.apple.CoreSimulator.SimRuntime.iOS-26-0",
    )
    assert calls == [simctl.list_all_devices_cmd()]
    assert simctl.device_type_of("BBB", run=run) is None  # listed, but carries no type
    assert simctl.device_type_of("CCC", run=run) is None


def test_create_device_returns_the_new_udid() -> None:
    calls: list[list[str]] = []

    def run(args: list[str], e: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        return "AAAA-BBBB\n"

    assert simctl.create_device("com.apple.x.iPhone-17", run=run) == "AAAA-BBBB"
    assert calls == [simctl.create_cmd("bajutsu-recovered", "com.apple.x.iPhone-17")]


def test_create_device_pins_the_given_runtime() -> None:
    calls: list[list[str]] = []

    def run(args: list[str], e: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        return "AAAA-BBBB\n"

    udid = simctl.create_device(
        "com.apple.x.iPhone-17", run=run, runtime="com.apple.CoreSimulator.SimRuntime.iOS-26-0"
    )
    assert udid == "AAAA-BBBB"
    assert calls == [
        simctl.create_cmd(
            "bajutsu-recovered",
            "com.apple.x.iPhone-17",
            "com.apple.CoreSimulator.SimRuntime.iOS-26-0",
        )
    ]


def test_create_device_never_falls_back_to_an_unpinned_create() -> None:
    # A replacement on another runtime would change the OS a run observes (BE-0452), so a pinned
    # create that fails is the end of the recovery rather than a retry on whatever simctl picks.
    calls: list[list[str]] = []

    def run(args: list[str], e: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        raise subprocess.CalledProcessError(1, args, stderr="Invalid runtime")

    with pytest.raises(simctl.DeviceError, match="Invalid runtime"):
        simctl.create_device(
            "com.apple.x.iPhone-17", run=run, runtime="com.apple.CoreSimulator.SimRuntime.iOS-19-0"
        )
    assert len(calls) == 1


def test_create_device_wraps_an_oserror() -> None:
    def run(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise OSError("cannot fork")

    with pytest.raises(simctl.DeviceError, match="cannot fork"):
        simctl.create_device(
            "com.apple.x.iPhone-17", run=run, runtime="com.apple.CoreSimulator.SimRuntime.iOS-19-0"
        )


def test_create_device_fails_loudly_when_no_runtime_remains() -> None:
    def boom(args: list[str], e: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(
            1, args, stderr="Invalid runtime: no runtimes are installed"
        )

    with pytest.raises(simctl.DeviceError, match="no runtimes are installed"):
        simctl.create_device("com.apple.x.iPhone-17", run=boom)

    # A device type simctl accepted but printed nothing for leaves no udid to return.
    with pytest.raises(simctl.DeviceError, match="printed no udid"):
        simctl.create_device("com.apple.x.iPhone-17", run=lambda args, e: "\n")


def test_locale_args() -> None:
    assert simctl.locale_args("ja_JP") == ["-AppleLocale", "ja_JP", "-AppleLanguages", "(ja)"]
    assert simctl.locale_args("en") == ["-AppleLocale", "en", "-AppleLanguages", "(en)"]


def test_child_env_prefix() -> None:
    assert simctl.child_env({"FOO": "1"}) == {"SIMCTL_CHILD_FOO": "1"}


def test_env_uses_injected_runner() -> None:
    calls: list[tuple[list[str], Mapping[str, str] | None]] = []

    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        calls.append((args, extra_env))
        return ""

    e = simctl.Env("UDID", run=fake_run)
    e.erase()
    e.launch("com.x", ["-a"], {"K": "v"})
    e.openurl("app://settings")

    assert calls[0] == (["xcrun", "simctl", "erase", "UDID"], None)
    assert calls[1][0] == [
        "xcrun",
        "simctl",
        "launch",
        "--terminate-running-process",
        "UDID",
        "com.x",
        "-a",
    ]
    assert calls[1][1] == {"SIMCTL_CHILD_K": "v"}
    assert calls[2] == (["xcrun", "simctl", "openurl", "UDID", "app://settings"], None)


def test_shutdown_is_idempotent() -> None:
    """shutdown() of an already-shut-down device is a no-op, not a crash."""
    calls: list[list[str]] = []

    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        raise subprocess.CalledProcessError(
            1, args, stderr="Unable to shutdown device in current state: Shutdown"
        )

    simctl.Env("UDID", run=fake_run).shutdown()  # swallows the error
    assert calls == [["xcrun", "simctl", "shutdown", "UDID"]]


def test_command_builders_reject_unvalidated_udid() -> None:
    # Each builder validates the udid inline, so a direct builder call (bypassing Env, as
    # serve does with bootstatus_cmd) can't smuggle an option-injecting / metacharacter id into
    # xcrun argv — the same guarantee every argv builder gives.
    for builder in (simctl.erase_cmd, simctl.boot_cmd, simctl.bootstatus_cmd, simctl.pbpaste_cmd):
        with pytest.raises(simctl.DeviceError, match="invalid udid"):
            builder("-rf; rm")
    with pytest.raises(simctl.DeviceError, match="invalid udid"):
        simctl.launch_cmd("--set", "com.x")


def test_env_validates_udid_at_construction() -> None:
    # Env validates once in __init__ against the shared device-id policy, so every self.udid argv
    # builder (erase/boot/launch/…) is covered — a malicious --udid can never reach a subprocess
    # argv, not just the hand-patched ones. A leading `-` (option injection) / shell metacharacter /
    # space / over-length id is rejected as a DeviceError, so the CLI exits 2 cleanly.
    for bad in ["-rf", "--set", "a b", "a;b", "a$b", "", "x" * 129]:
        with pytest.raises(simctl.DeviceError, match="invalid udid"):
            simctl.Env(bad)
    # UUID- / device-shaped ids and the `booted` alias pass through unchanged.
    for good in ["booted", "U", "A1B2C3D4-1122-3344-5566-77889900AABB"]:
        assert simctl.Env(good).udid == good


def test_parsers_accept_a_real_captured_payload() -> None:
    """`device_catalog` / `booted_udids` parse a real captured payload, not just hand-typed JSON.

    The value is schema fidelity: a future Xcode that renamed `state` or restructured `devices`
    would slip past the hand-typed literals (they encode today's schema by construction) but break
    against this captured one — the gap BE-0304 closes. Injecting the payload through the parsers'
    `run` seam keeps the test hermetic (no `xcrun` on the Linux gate).
    """
    payload = _REAL_LIST_DEVICES.read_text(encoding="utf-8")

    catalog = simctl.device_catalog(run=lambda args, e: payload)
    assert catalog, "the captured payload should yield a non-empty device catalog"
    for udid, entry in catalog.items():
        assert udid  # every catalogued device is keyed by a real udid
        assert entry["name"], f"{udid} has no device name"
        # `runtime_label` humanizes the runtime id to e.g. "iOS 26.5"; a schema change to the
        # runtime key would surface here as a raw identifier instead of the "<OS> <ver>" shape.
        assert entry["runtime"].startswith("iOS "), entry["runtime"]

    # The same payload carries per-device `state`, so the booted filter runs against the real shape;
    # the captured host had booted simulators, so the parser must find them (and each must be in the
    # catalog above — booted devices are a subset of the available ones).
    booted = simctl.booted_udids(run=lambda args, e: payload)
    assert booted, "the captured payload had booted simulators; the parser should find them"
    assert set(booted) <= set(catalog)


def test_device_error_keeps_command_and_simctl_stderr() -> None:
    exc = subprocess.CalledProcessError(
        149,
        ["xcrun", "simctl", "erase", "U"],
        output="",
        stderr="Unable to erase contents and settings in current state: Booted\n",
    )
    err = simctl.device_error(exc)
    assert isinstance(err, simctl.DeviceError)
    msg = str(err)
    assert "exit 149" in msg
    assert "xcrun simctl erase U" in msg
    assert "Booted" in msg  # simctl's own (actionable) stderr is preserved


def test_run_pbcopy_passes_stdin_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append({"cmd": cmd, **kw})
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    simctl.Env("UDID").set_clipboard("hello")

    assert len(calls) == 1  # first attempt succeeds, no retry
    assert calls[0]["cmd"] == ["xcrun", "simctl", "pbcopy", "UDID"]
    assert calls[0]["input"] == "hello"
    assert calls[0]["timeout"] == simctl._PBCOPY_TIMEOUT_S
    assert calls[0]["check"] is True


def test_run_pbcopy_retries_transient_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    # simctl exits 60 (ETIMEDOUT) on a flaky pasteboard sync; a re-run clears it.
    attempts = {"n": 0}

    def flaky_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise subprocess.CalledProcessError(60, cmd, output="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    slept: list[float] = []
    monkeypatch.setattr(subprocess, "run", flaky_run)
    monkeypatch.setattr(time, "sleep", slept.append)

    simctl.Env("UDID").set_clipboard("x")  # succeeds on the third attempt, no raise

    assert attempts["n"] == 3
    assert len(slept) == 2  # slept between the two retries only


def test_run_pbcopy_recovers_past_three_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    # A wedged pasteboard can outlast three quick tries (the CI flake this budget was widened
    # for); the retry budget must reach far enough to clear it.
    assert simctl._PBCOPY_MAX_ATTEMPTS >= 4
    attempts = {"n": 0}

    def flaky_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        attempts["n"] += 1
        if attempts["n"] < 4:
            raise subprocess.CalledProcessError(60, cmd, output="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", flaky_run)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    simctl.Env("UDID").set_clipboard("x")  # succeeds on the fourth attempt, no raise

    assert attempts["n"] == 4


def test_run_pbcopy_reraises_after_exhausting_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = {"n": 0}

    def always_timeout(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        attempts["n"] += 1
        raise subprocess.CalledProcessError(60, cmd, output="", stderr="")

    monkeypatch.setattr(subprocess, "run", always_timeout)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    with pytest.raises(subprocess.CalledProcessError):
        simctl.Env("UDID").clear_clipboard()

    assert attempts["n"] == simctl._PBCOPY_MAX_ATTEMPTS  # bounded, fails loudly after the last


def test_run_pbcopy_fast_fails_non_transient_error(monkeypatch: pytest.MonkeyPatch) -> None:
    # A deterministic simctl failure (bad UDID, un-booted device) won't clear on a re-run, so it
    # surfaces on the first attempt — no retry, no backoff.
    attempts = {"n": 0}

    def bad_device(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        attempts["n"] += 1
        raise subprocess.CalledProcessError(149, cmd, output="", stderr="Invalid device")

    slept: list[float] = []
    monkeypatch.setattr(subprocess, "run", bad_device)
    monkeypatch.setattr(time, "sleep", slept.append)

    with pytest.raises(subprocess.CalledProcessError):
        simctl.Env("UDID").set_clipboard("x")

    assert attempts["n"] == 1  # fast-failed, not retried
    assert slept == []


def test_run_pbcopy_retries_python_side_hang(monkeypatch: pytest.MonkeyPatch) -> None:
    # A hang (no simctl exit) surfaces as TimeoutExpired from the subprocess bound; retry it too.
    attempts = {"n": 0}

    def hang_then_ok(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise subprocess.TimeoutExpired(cmd, simctl._PBCOPY_TIMEOUT_S)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", hang_then_ok)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    simctl.Env("UDID").set_clipboard("x")

    assert attempts["n"] == 2


# --- the Simulator's own system language (BE-0320) --- #


def _globals(mapping: dict[str, object]) -> str:
    """A `defaults export -globalDomain -` payload, as the guest's `defaults` renders it."""
    return plistlib.dumps(mapping).decode()


def test_system_locale_command_builders() -> None:
    # `AppleLanguages` is written as a one-element array (the language subtag alone, matching the
    # app's own `-AppleLanguages` launch argument), `AppleLocale` as the full locale string.
    assert simctl.system_locale_cmds("U", "ja_JP") == [
        [
            "xcrun",
            "simctl",
            "spawn",
            "U",
            "defaults",
            "write",
            "-globalDomain",
            "AppleLanguages",
            "-array",
            "ja",
        ],
        [
            "xcrun",
            "simctl",
            "spawn",
            "U",
            "defaults",
            "write",
            "-globalDomain",
            "AppleLocale",
            "-string",
            "ja_JP",
        ],
    ]
    assert simctl.export_globals_cmd("U") == [
        "xcrun",
        "simctl",
        "spawn",
        "U",
        "defaults",
        "export",
        "-globalDomain",
        "-",
    ]


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("-array", id="array"),
        pytest.param("--globalDomain", id="globalDomain"),
        pytest.param("ja JP", id="ja-JP"),
        pytest.param("ja;rm", id="ja-rm"),
        pytest.param("", id="empty"),
    ],
)
def test_system_locale_builders_reject_an_option_injecting_locale(bad: str) -> None:
    # A locale is config-supplied, so it reaches an argv the same way a --udid does: a leading `-`
    # would be read by `defaults` as an option. Rejected before any subprocess sees it.
    with pytest.raises(simctl.DeviceError, match="invalid locale"):
        simctl.system_locale_cmds("U", bad)


@pytest.mark.parametrize(
    "locale",
    [
        pytest.param("en_US", id="en_US"),
        pytest.param("ja_JP", id="ja_JP"),
        pytest.param("fr", id="fr"),
        pytest.param("zh_Hans_CN", id="zh_Hans_CN"),
    ],
)
def test_language_of_matches_the_app_launch_argument(locale: str) -> None:
    # The Simulator's system language and the app's own `-AppleLanguages` must never name different
    # languages — that disagreement is exactly what BE-0320 removes.
    language = simctl.language_of(locale)
    assert simctl.locale_args(locale)[3] == f"({language})"


def test_pin_system_locale_skips_the_write_when_the_device_already_matches() -> None:
    # The already-pinned case costs one read and no write, so the caller pays no extra boot cycle.
    calls: list[list[str]] = []

    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        return _globals({"AppleLanguages": ["ja"], "AppleLocale": "ja_JP"})

    assert simctl.Env("UDID", run=fake_run).pin_system_locale("ja_JP") is False
    assert calls == [simctl.export_globals_cmd("UDID")]


def test_pin_system_locale_writes_when_the_device_carries_another_language() -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        return _globals({"AppleLanguages": ["en", "ja"], "AppleLocale": "en_JP"})

    assert simctl.Env("UDID", run=fake_run).pin_system_locale("ja_JP") is True
    assert calls[1:] == simctl.system_locale_cmds("UDID", "ja_JP")


def test_a_region_tagged_language_needs_no_rewrite() -> None:
    # The shape a freshly created Simulator inherits from its host: `en-US`, not the bare `en` the
    # pin writes. It already selects the same language, so an exact string comparison would rewrite
    # and reboot every device that was already right — a boot cycle added to every cold spawn.
    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        return _globals({"AppleLanguages": ["en-US"], "AppleLocale": "en_US"})

    e = simctl.Env("UDID", run=fake_run)
    assert e.system_locale_matches("en_US") is True
    assert e.pin_system_locale("en_US") is False


def test_a_fallback_language_behind_the_pinned_one_is_a_mismatch() -> None:
    # The write is a one-element array on purpose: a language queued behind the pinned one lets
    # SpringBoard fall back to it for any string the pinned language lacks, which is the "matched by
    # accident" behaviour BE-0320 removes. A right *primary* language is therefore not a match.
    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        return _globals({"AppleLanguages": ["ja", "en"], "AppleLocale": "ja_JP"})

    e = simctl.Env("UDID", run=fake_run)
    assert e.system_locale_matches("ja_JP") is False
    assert e.pin_system_locale("ja_JP") is True


def test_a_matching_language_with_another_region_is_a_mismatch() -> None:
    # `AppleLocale` decides date / number rendering even when the language agrees, so it is compared
    # too — dropping it from the comparison must not go unnoticed.
    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        return _globals({"AppleLanguages": ["en"], "AppleLocale": "en_GB"})

    assert simctl.Env("UDID", run=fake_run).system_locale_matches("en_US") is False


def test_a_domain_with_no_pinned_language_is_a_mismatch_not_an_unknown() -> None:
    # Readable but carrying no language is positive evidence that nothing pinned it — a mismatch.
    # Classifying it as unknown would let the post-reboot verification pass on a write that never
    # survived the shutdown.
    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        return _globals({"AppleLocale": "ja_JP"})

    assert simctl.Env("UDID", run=fake_run).system_locale_matches("ja_JP") is False


def test_pin_system_locale_rejects_an_option_injecting_locale_before_touching_the_device() -> None:
    # The validation callers actually reach: a malformed locale raises before any subprocess runs,
    # rather than after a wasted round trip (or only when the language happens to differ).
    calls: list[list[str]] = []

    def fake_run(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        calls.append(args)
        return ""

    with pytest.raises(simctl.DeviceError, match="invalid locale"):
        simctl.Env("UDID", run=fake_run).pin_system_locale("-array")
    assert calls == []


def test_system_locale_matches_reports_an_unreadable_domain_as_unknown() -> None:
    # A domain that cannot be read or parsed is neither a match nor a mismatch: the caller writes
    # (it cannot confirm) but never *fails* on it, since nothing was observed to be wrong.
    def unparseable(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        return "not a plist"

    def failing(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(1, args, stderr="device not booted")

    for run in (unparseable, failing):
        assert simctl.Env("UDID", run=run).system_locale_matches("ja_JP") is None
    # A payload that parses but is not a dict is unreadable too (a mangled export), unlike a
    # readable domain that merely lacks the key — that one is a mismatch, covered above.
    mangled = plistlib.dumps([]).decode()
    assert simctl.Env("UDID", run=lambda a, e: mangled).system_locale_matches("ja") is None


def test_device_type_label_recovers_the_model_name() -> None:
    assert (
        simctl.device_type_label("com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro")
        == "iPhone 17 Pro"
    )
    assert (
        simctl.device_type_label("com.apple.CoreSimulator.SimDeviceType.iPad-Pro-11-inch-M4")
        == "iPad Pro 11 inch M4"
    )
    # The family token is what `serve`'s capability inventory reads by substring, so it must survive.
    assert "iphone" in simctl.device_type_label("com.apple.x.iPhone-16").lower()


# --- Bounded simctl calls (BE-0363) -----------------------------------------------------------


def test_the_bound_is_chosen_from_the_subcommand() -> None:
    # The classification is what lets a new call site inherit the right bound without its author
    # knowing one exists, so it is checked against the builders rather than hand-typed argvs.
    for cmd in (
        simctl.bootstatus_cmd("U"),
        simctl.boot_cmd("U"),
        simctl.erase_cmd("U"),
        simctl.install_cmd("U", "/p.app"),
        simctl.uninstall_cmd("U", "com.x"),
        simctl.privacy_cmd("U", "reset", "all", "com.x"),
        simctl.shutdown_cmd("U"),
        simctl.terminate_cmd("U", "com.x"),
    ):
        assert simctl._timeout_for(cmd) == simctl._DEVICE_BLOCKING_TIMEOUT_S
    for cmd in (
        simctl.list_booted_cmd(),
        simctl.list_devicetypes_cmd(),
        simctl.launch_cmd("U", "com.x"),
    ):
        assert simctl._timeout_for(cmd) == simctl._SIMCTL_TIMEOUT_S
    # A device that legitimately blocks must be given far longer than one that does not, or the
    # short bound would kill every boot.
    assert simctl._DEVICE_BLOCKING_TIMEOUT_S > simctl._SIMCTL_TIMEOUT_S


def test_every_call_carries_its_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append({"cmd": cmd, **kw})
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    simctl.real_run(simctl.list_booted_cmd())
    simctl.real_run(simctl.bootstatus_cmd("UDID"))

    assert calls[0]["timeout"] == simctl._SIMCTL_TIMEOUT_S
    assert calls[1]["timeout"] == simctl._DEVICE_BLOCKING_TIMEOUT_S


def test_a_call_that_never_returns_raises_a_device_fault(monkeypatch: pytest.MonkeyPatch) -> None:
    # Driven against a real subprocess that outlives its bound, since what is under test is the
    # translation of `subprocess.run`'s own timeout — not a stub standing in for it.
    # `_timeout_for` reads the bound in `_functions`'s own globals, so patching the package's
    # re-export would rebind a name nothing resolves and this call would run its real 60s.
    monkeypatch.setattr(simctl._functions, "_SIMCTL_TIMEOUT_S", 0.3)
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]

    with pytest.raises(simctl.DeviceTimeout) as excinfo:
        simctl.real_run(sleeper)

    message = str(excinfo.value)
    assert "0.3s" in message  # the deadline it exceeded
    assert sys.executable in message  # and the command that exceeded it
    # A device fault, so the handlers that already convert one keep working unchanged.
    assert isinstance(excinfo.value, simctl.DeviceError)


def test_the_healthy_path_is_untouched() -> None:
    assert simctl.real_run([sys.executable, "-c", "print('ok')"]) == "ok\n"
    # A failing command still raises rather than returning empty stdout: the whole error
    # architecture above (`device_error`, the probes' fallbacks) reads that raise, not a "".
    with pytest.raises(subprocess.CalledProcessError):
        simctl.real_run([sys.executable, "-c", "raise SystemExit(3)"])


def _timing_out(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
    raise simctl.DeviceTimeout("device operation timed out after 60s: xcrun simctl list")


def test_a_probe_folds_a_timeout_into_its_fallback(caplog: pytest.LogCaptureFixture) -> None:
    # BE-0344's recovery ladder decides on what a probe observed, so a probe must not raise; the
    # log is what keeps the wedge from passing silently.
    caplog.set_level(logging.WARNING, logger="bajutsu.common.backend_cli.simctl")

    assert simctl.resolve_udid("booted", run=_timing_out) == "booted"
    assert simctl.booted_udids(run=_timing_out) == []
    assert simctl.device_booted("AAA", run=_timing_out) is None
    assert simctl.device_catalog(run=_timing_out) == {}
    assert simctl.device_available("AAA", run=_timing_out) is None
    assert simctl.device_type_of("AAA", run=_timing_out) is None
    assert simctl.Env("UDID", run=_timing_out).system_locale_matches("ja_JP") is None
    assert simctl.Env("UDID", run=_timing_out).is_installed("com.x") is False

    logged = [r.getMessage() for r in caplog.records]
    assert len(logged) == 8  # one trace per probe, none of them silent
    assert all("timed out" in message for message in logged)
    # Each names the fallback it reported, so a trace says what the caller was told, not only that
    # something timed out.
    assert len(set(logged)) == 8


def test_a_timeout_is_not_absorbed_by_the_idempotent_calls() -> None:
    # These suppress the ordinary "already in that state" failure. A hang is not that, and is the
    # signal the recovery ladder exists to act on.
    env = simctl.Env("UDID", run=_timing_out)
    for call in (env.shutdown, env.boot, lambda: env.uninstall("com.x")):
        with pytest.raises(simctl.DeviceTimeout):
            call()
    with pytest.raises(simctl.DeviceTimeout):
        env.terminate("com.x")

    # The failure they *do* exist to absorb still passes silently.
    def failing(args: list[str], extra_env: Mapping[str, str] | None = None) -> str:
        raise subprocess.CalledProcessError(1, args, output="", stderr="already off")

    quiet = simctl.Env("UDID", run=failing)
    quiet.shutdown()
    quiet.boot()
    quiet.uninstall("com.x")
    quiet.terminate("com.x")


def _flaky_reads(failures: list[Exception], text: str = "copied") -> tuple[simctl.RunFn, list[int]]:
    """A RunFn whose `pbpaste` raises each of `failures` in turn, then returns `text`."""
    calls = [0]

    def run(cmd: list[str], _env: Mapping[str, str] | None = None) -> str:
        assert cmd == simctl.pbpaste_cmd("UDID")
        calls[0] += 1
        if calls[0] <= len(failures):
            raise failures[calls[0] - 1]
        return text

    return run, calls


def test_get_clipboard_retries_a_stalled_pasteboard_read(monkeypatch: pytest.MonkeyPatch) -> None:
    # The on-device conformance suite went red on a single pbpaste that simctl gave up on (exit 60)
    # or that outlived its deadline; a read has no side effect, so asking again is safe.
    slept: list[float] = []
    monkeypatch.setattr(time, "sleep", slept.append)
    cmd = simctl.pbpaste_cmd("UDID")
    run, calls = _flaky_reads(
        [
            subprocess.CalledProcessError(60, cmd, output="", stderr="Operation timed out"),
            simctl.DeviceTimeout("device operation timed out after 20s"),
        ]
    )
    assert simctl.Env("UDID", run=run).get_clipboard() == "copied"
    assert calls[0] == 3
    assert len(slept) == 2  # slept between attempts only


def test_get_clipboard_raises_the_last_stall_after_its_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    stalls: list[Exception] = [
        simctl.DeviceTimeout(f"stall {i}") for i in range(simctl._PBPASTE_MAX_ATTEMPTS)
    ]
    run, calls = _flaky_reads(stalls)
    with pytest.raises(simctl.DeviceTimeout, match=f"stall {simctl._PBPASTE_MAX_ATTEMPTS - 1}"):
        simctl.Env("UDID", run=run).get_clipboard()
    assert calls[0] == simctl._PBPASTE_MAX_ATTEMPTS  # bounded, fails loudly after the last


def test_get_clipboard_fails_fast_on_a_non_transient_error(monkeypatch: pytest.MonkeyPatch) -> None:
    # An un-booted device or a bad UDID won't clear on a re-run, so it surfaces at once.
    monkeypatch.setattr(time, "sleep", lambda _s: pytest.fail("must not back off"))
    cmd = simctl.pbpaste_cmd("UDID")
    run, calls = _flaky_reads([subprocess.CalledProcessError(149, cmd, output="", stderr="")])
    with pytest.raises(subprocess.CalledProcessError):
        simctl.Env("UDID", run=run).get_clipboard()
    assert calls[0] == 1


def test_a_pbpaste_attempt_gets_its_own_short_bound() -> None:
    # Each attempt is short because the read is retried rather than waited out.
    assert simctl._timeout_for(simctl.pbpaste_cmd("U")) == simctl._PBPASTE_TIMEOUT_S
    assert simctl._PBPASTE_TIMEOUT_S < simctl._SIMCTL_TIMEOUT_S


def test_every_builder_starts_with_the_command_bajutsu_simctl_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A Simulator outside the default device set is reached through a wrapper that knows its set.
    monkeypatch.setenv(simctl.SIMCTL_COMMAND_ENV, "set-wrapper --quiet simctl")
    assert simctl.boot_cmd("U") == ["set-wrapper", "--quiet", "simctl", "boot", "U"]
    assert simctl.list_devices_cmd()[:3] == ["set-wrapper", "--quiet", "simctl"]
    # The subcommand, and so the deadline, is still read after the `simctl` word.
    assert (
        simctl._timeout_for(simctl.install_cmd("U", "/a.app")) == simctl._DEVICE_BLOCKING_TIMEOUT_S
    )


def test_an_unset_or_blank_bajutsu_simctl_keeps_xcrun_simctl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(simctl.SIMCTL_COMMAND_ENV, raising=False)
    assert simctl.simctl_command() == ["xcrun", "simctl"]
    monkeypatch.setenv(simctl.SIMCTL_COMMAND_ENV, "  ")
    assert simctl.simctl_command() == ["xcrun", "simctl"]


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("xcrun devicectl", id="xcrun-devicectl"),
        pytest.param("/opt/tools/bin/simctl", id="opt-tools-bin-simctl"),
    ],
)
def test_a_bajutsu_simctl_that_is_not_a_simctl_command_is_refused(
    value: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A path ending in simctl is refused too: the per-subcommand deadline finds the literal word.
    monkeypatch.setenv(simctl.SIMCTL_COMMAND_ENV, value)
    with pytest.raises(simctl.DeviceError, match="must end in a simctl command"):
        simctl.boot_cmd("U")
