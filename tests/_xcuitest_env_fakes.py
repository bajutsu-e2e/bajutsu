"""A faked runner process, driver factory and `simctl` for the XCUITest environment tests."""

from __future__ import annotations

import plistlib
import signal
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common import backends
from bajutsu.common.backend_cli import simctl
from bajutsu.common.drivers.xcuitest import XcuitestChannelError
from bajutsu.common.platform_lifecycle.environments.xcuitest import (
    _WARM_HEALTH_TIMEOUT_S,
    xcuitest_environment,
)


class FakeRunnerProc:
    """A fake runner process: `poll()` reports liveness, `terminate()`/`kill()` end it.

    Each instance registers itself in `FAKE_PROCS` under a unique pid so `patch_group_signals` can
    route a group signal back to it — the discard signals the runner's *process group*, not the bare
    process, so a fake that only implemented `terminate()` would never see the signal at all.
    """

    _next_pid = 9000

    def __init__(self) -> None:
        self.alive = True
        self.terminated = (
            False  # observed by the mid-run-crash test (a dead runner is not signalled)
        )
        type(self)._next_pid += 1
        self.pid = type(self)._next_pid
        FAKE_PROCS[self.pid] = self

    def poll(self) -> int | None:
        return None if self.alive else 0

    def terminate(self) -> None:
        self.terminated = True
        self.alive = False

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.alive = False


FAKE_PROCS: dict[int, FakeRunnerProc] = {}


def patch_group_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    """Route the discard's process-group signals to the `FakeRunnerProc` they name.

    Every fake process is its own group leader here (`getpgid` is the identity), so a SIGTERM to the
    group ends exactly the fake that was spawned. Without this the real `os.killpg` would signal
    whatever group on the test host happens to carry the fake's pid.
    """
    monkeypatch.setattr("os.getpgid", lambda pid: pid)

    def _killpg(pgid: int, sig: int) -> None:
        proc = FAKE_PROCS.get(pgid)
        if proc is None:
            raise ProcessLookupError(pgid)
        proc.terminate() if sig == signal.SIGTERM else proc.kill()

    monkeypatch.setattr("os.killpg", _killpg)


def write_runner(tmp_path: Path, *, host_bundle_id: str | None = None) -> Path:
    """A minimal `.xctestrun`; `host_bundle_id` adds the XCTRunner app id a real one always carries."""
    runner = tmp_path / "Runner.xctestrun"
    target: dict[str, Any] = {"TestingEnvironmentVariables": {}}
    if host_bundle_id is not None:
        target["TestHostBundleIdentifier"] = host_bundle_id
    with runner.open("wb") as f:
        plistlib.dump({"Target": target}, f)
    return runner


def globals_plist(locale: str | None) -> str:
    """The device's global preference domain as `defaults export` renders it (BE-0320).

    `None` models a device that carries no pinned language — an unwritten domain — which is what a
    fresh fake device starts from.
    """
    if locale is None:
        return plistlib.dumps({}).decode()
    language, _, _ = locale.partition("_")
    return plistlib.dumps({"AppleLanguages": [language], "AppleLocale": locale}).decode()


# What each faked `make_driver` call was handed, newest last. Module-level rather than another
# element of `fake_toolchain`'s return tuple, which some thirty existing tests already unpack.
DRIVER_KWARGS: list[dict[str, object]] = []


# C901 folds each nested function's count into the function enclosing it, so this score measures
# the fake simctl/driver closures defined below, not branching here. Ruff bounds each of those on
# its own, so the exemption loses no signal (BE-0386).
def fake_toolchain(  # noqa: C901
    monkeypatch: pytest.MonkeyPatch,
    *,
    wedged: dict[str, bool] | None = None,
    system_locale: dict[str, str | None] | None = None,
    export_fails: bool = False,
    stays_booted_after_shutdown: bool = False,
) -> tuple[list[list[str]], list[list[str]], simctl.RunFn]:
    """Fake Popen (the runner), the driver factory, and simctl; return (popen log, simctl log, run).

    The returned `run` is the fake simctl runner to hand the environment as `env_run`. `wedged`, when
    given, makes the driver's *warm* health probe (`_WARM_HEALTH_TIMEOUT_S`) raise while `wedged["v"]`
    is True, so a test can wedge the reused runner; the cold-startup `await_ready` (the long timeout)
    always succeeds, so a respawn still comes up.

    The kwargs each `make_driver` call received are recorded into the module-level `DRIVER_KWARGS`
    (reset per fixture), so a test can assert on the callbacks the environment injects.

    `system_locale`, when given, models the device's global preference domain in `["v"]` — the fake
    device answers `defaults export` from it and a `defaults write` updates it, so a test can drive
    the BE-0320 pin the way a real Simulator would answer. Omitted, the domain reads as unwritten and
    every cold spawn pins it. `export_fails` instead makes every read of that domain fail, modelling
    a device whose pin can be written but never confirmed.

    The fake device also tracks whether it is booted, so the pin's own post-shutdown read-back
    (BE-0359) sees what a real device would. `stays_booted_after_shutdown` models a CoreSimulator
    wedged enough that `simctl shutdown` silently no-ops — the case that read-back exists to catch.
    """
    popen_argvs: list[list[str]] = []
    simctl_calls: list[list[str]] = []
    DRIVER_KWARGS.clear()
    domain: dict[str, str | None] = system_locale if system_locale is not None else {"v": None}
    booted = {"v": True}  # the leased device starts booted, as one handed over by the pool is

    def _popen(argv: list[str], **_kw: Any) -> FakeRunnerProc:
        popen_argvs.append(argv)
        return FakeRunnerProc()

    class _Driver:
        def await_ready(self, timeout: float = 10.0) -> None:
            if wedged is not None and wedged["v"] and timeout == _WARM_HEALTH_TIMEOUT_S:
                raise XcuitestChannelError("wedged")

        def health_ready(self) -> bool:
            return True  # the cold runner answers /health at once (BE-0319 unit 3)

    def _run(argv: list[str], env: Mapping[str, str] | None = None) -> str:
        simctl_calls.append(argv)
        if argv[2:3] == ["erase"]:
            domain["v"] = None  # a real erase wipes the device's preferences with everything else
        if argv[2:3] == ["shutdown"] and not stays_booted_after_shutdown:
            booted["v"] = False
        if argv[2:3] in (["boot"], ["bootstatus"]):
            booted["v"] = True
        if argv[2:5] == ["list", "devices", "booted"]:
            return device_json(["UDID"] if booted["v"] else [])
        if argv[2:3] == ["list"]:
            # The device listing a cold prep reads to record what kind of device this is, so a
            # replacement can later be cloned from it.
            return device_json(["UDID"])
        if argv[4:7] == ["defaults", "export", "-globalDomain"]:
            if export_fails:
                raise subprocess.CalledProcessError(1, argv, stderr="device not booted")
            return globals_plist(domain["v"])
        if argv[4:8] == ["defaults", "write", "-globalDomain", "AppleLocale"]:
            domain["v"] = argv[-1]
        return ""

    def _make_driver(_actuator: str, _udid: str, deps: backends.XcuitestDeps) -> _Driver:
        # Recorded, not discarded: the environment injects `runner_alive` and BE-0361's `on_stall`
        # here, and a swallowed deps object would let either wiring be deleted with the suite still green.
        DRIVER_KWARGS.append(vars(deps))
        return _Driver()

    monkeypatch.setattr(subprocess, "Popen", _popen)
    monkeypatch.setattr(backends, "make_driver", _make_driver)
    patch_group_signals(monkeypatch)
    return popen_argvs, simctl_calls, _run


def device_json(udids: list[str], *, device_type: str = "com.apple.x.iPhone-17-Pro") -> str:
    import json

    return json.dumps(
        {
            "devices": {
                "com.apple.CoreSimulator.SimRuntime.iOS-26-0": [
                    {"udid": u, "deviceTypeIdentifier": device_type, "state": "Booted"}
                    for u in udids
                ]
            }
        }
    )


def fix_bridge_port(monkeypatch: pytest.MonkeyPatch, allocate: Callable[[], int]) -> None:
    """Replace the XCUITest environment's runner-bridge port allocation with *allocate*."""
    # Patched where the spawn resolves it, not on the package's re-export (BE-0411).
    monkeypatch.setattr(xcuitest_environment, "_allocate_port", allocate)
