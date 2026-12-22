"""The strategies that pose a foldable simulator's hinge for `setPosture` (BE-0582).

A strategy poses the device and reads the angle back. The target's `posture.strategy` names it, and
selection never falls back to another: a route that cannot run fails the step with its own reason
rather than posing the device through a route the config did not name.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shlex
import signal
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, cast

from bajutsu.common.capability import command_gate
from bajutsu.common.capability.command_gate import CommandRefused
from bajutsu.common.devices.os import DeviceOS
from bajutsu.common.drivers import base
from bajutsu.common.native_windows import is_native_windows, kill_process_tree
from bajutsu.common.scenario import Posture, PostureStrategyName

_logger = logging.getLogger(__name__)

# The iOS runtimes whose `runner-hid` route was measured, as `(major, minor)`. The route rests on a
# private HID interface that Apple can change in any Xcode update, so a runtime outside this list
# still runs and warns instead of being refused: the allow-list records what was verified, not what
# works. Extend it only from a measurement, never from a report.
RUNNER_HID_VERIFIED_RUNTIMES: frozenset[tuple[int, int]] = frozenset({(27, 2)})


class PostureStrategy(Protocol):
    """One route to a foldable simulator's hinge."""

    name: str

    def set(self, angle: float) -> None:
        """Pose the hinge at *angle* degrees.

        Raises:
            base.UnsupportedAction: The route cannot run on this device or toolchain.
        """
        raise NotImplementedError

    def get(self) -> float:
        """The hinge angle in degrees, as the route reads it back."""
        raise NotImplementedError


class XcuitestHingeStrategy:
    """Pose the hinge through the runner's `XCUIDevice.hinge` (needs the iOS 27.3 runtime).

    The lease's own driver serves it, so the driver is read at call time, since the control is built
    before a lease has one.
    """

    name = "xcuitest-hinge"

    def __init__(self, driver: Callable[[], base.Driver | None]) -> None:
        self._driver = driver

    def set(self, angle: float) -> None:
        cast("Callable[[float], float]", self._route("set_posture"))(angle)

    def get(self) -> float:
        return cast("Callable[[], float]", self._route("get_posture"))()

    def _route(self, method: str) -> Callable[..., object]:
        call = getattr(self._driver(), method, None)
        if not callable(call):
            raise base.UnsupportedAction("setPosture needs the XCUITest runner")
        return cast("Callable[..., object]", call)


class RunnerHidStrategy:
    """Pose the hinge by sending Device Hub's HID event from the runner (measured on iOS 27.2).

    It needs the opt-in `posture.strategy: runner-hid`, since it rests on a private interface.
    """

    name = "runner-hid"

    def __init__(
        self,
        driver: Callable[[], base.Driver | None],
        device_os: Callable[[], DeviceOS | None],
    ) -> None:
        self._driver = driver
        self._device_os = device_os
        self._warned = False

    def set(self, angle: float) -> None:
        self._warn_outside_the_verified_runtimes()
        cast("Callable[[float], float]", self._route("set_posture_hid"))(angle)

    def get(self) -> float:
        return cast("Callable[[], float]", self._route("get_posture_hid"))()

    def _route(self, method: str) -> Callable[..., object]:
        call = getattr(self._driver(), method, None)
        if not callable(call):
            raise base.UnsupportedAction("setPosture needs the XCUITest runner")
        return cast("Callable[..., object]", call)

    def _warn_outside_the_verified_runtimes(self) -> None:
        if self._warned:
            return
        self._warned = True
        os_ = self._device_os()
        if os_ is not None and (os_.major, os_.minor) in RUNNER_HID_VERIFIED_RUNTIMES:
            return
        seen = os_.display if os_ is not None else "an unknown iOS version"
        verified = ", ".join(
            f"iOS {major}.{minor}" for major, minor in sorted(RUNNER_HID_VERIFIED_RUNTIMES)
        )
        _logger.warning(
            "posture strategy runner-hid was measured on %s only; this device runs %s, so the "
            "private HID interface may behave differently",
            verified,
            seen,
        )


# One run of a configured command is bounded, never waited on for a fixed pause (directive 2). A
# route whose read-back is slower than this fails the step with its own reason.
_COMMAND_TIMEOUT_S = 30.0
_COMMAND_FIELD = "posture.command"
_READBACK_FIELD = "posture.readback"
# A read-back that prints the angle alone. Anything richer needs `readbackPattern`: reading "the first
# number" of a JSON state would take a digit out of the device's UDID for the angle.
_DEFAULT_ANGLE = re.compile(r"\A\s*(-?\d+(?:\.\d+)?)\s*\Z")

# argv, the seconds it is bounded by, and the directory it runs in -> the finished process. Injected
# so no strategy test spawns; `_run_argv`'s own tests spawn, since the bound is what they pin.
CommandRunFn = Callable[[Sequence[str], float, "Path | None"], "subprocess.CompletedProcess[str]"]


def _run_argv(
    argv: Sequence[str], timeout: float, cwd: Path | None
) -> subprocess.CompletedProcess[str]:
    """Run *argv* in its own process group, so the bound also ends a helper the command left running.

    `subprocess.run` kills only the direct child on a timeout and then waits for its pipes to close,
    which a daemon the tool started keeps open: the bound would never end the wait.
    """
    proc = subprocess.Popen(
        list(argv),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd=cwd,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if is_native_windows():
            kill_process_tree(proc.pid)
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
        # A helper that made its own session escapes the group and still holds the pipes, so the
        # reap is bounded as well: the command's bound has to end the wait even then.
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.communicate(timeout=1.0)
        raise
    return subprocess.CompletedProcess(list(argv), proc.returncode, out, err)


def render_argv(template: str, *, udid: str, angle: float | None = None) -> list[str]:
    """The argument vector *template* names, with `{udid}` and `{angle}` put in after the split.

    Splitting first keeps a substituted value to one argument and out of any shell: a udid or an
    angle can never add a word or a metacharacter to the command.

    Raises:
        base.UnsupportedAction: *template* is not a well-formed command line.
    """
    try:
        words = shlex.split(template)
    except ValueError as exc:
        raise base.UnsupportedAction(
            f"the posture command {template!r} is not valid shell syntax ({exc})"
        ) from exc
    angle_text = "" if angle is None else f"{angle:g}"
    return [w.replace("{udid}", udid).replace("{angle}", angle_text) for w in words]


class ExternalCommandStrategy:
    """Pose the hinge with the commands the target's config names (a team's own tool).

    Bajutsu ships no private interface for this route: the commands are the team's, and the worker's
    command policy (BE-0492) decides whether they run on this worker at all.
    """

    name = "external-command"

    def __init__(self, posture: Posture, *, udid: str, run: CommandRunFn = _run_argv) -> None:
        assert posture.command is not None and posture.readback is not None
        self._command = posture.command
        self._readback = posture.readback
        self._pattern = (
            re.compile(posture.readback_pattern) if posture.readback_pattern else _DEFAULT_ANGLE
        )
        self._udid = udid
        self._run = run
        self._recorded_readback = False

    def set(self, angle: float) -> None:
        self._execute(
            self._command, _COMMAND_FIELD, render_argv(self._command, udid=self._udid, angle=angle)
        )

    def get(self) -> float:
        out = self._execute(
            self._readback,
            _READBACK_FIELD,
            render_argv(self._readback, udid=self._udid),
            # Polled by the settle, so one record carries the decision instead of one per poll.
            record=not self._recorded_readback,
        )
        self._recorded_readback = True
        match = self._pattern.search(out)
        if match is None or match.group(1) is None:
            raise base.UnsupportedAction(
                f"the posture readback {self._readback!r} printed no angle; the output must be the "
                "angle alone, or posture.readbackPattern must capture it"
            )
        try:
            return float(match.group(1))
        except ValueError as exc:
            raise base.UnsupportedAction(
                f"the posture readback {self._readback!r} printed {match.group(1)!r}, not an angle"
            ) from exc

    def _execute(self, template: str, field: str, argv: list[str], *, record: bool = True) -> str:
        gate = command_gate.current()
        try:
            gate.check("posture", field, template)
        except CommandRefused as exc:
            raise base.UnsupportedAction(str(exc)) from None
        try:
            done = self._run(argv, _COMMAND_TIMEOUT_S, gate.config_dir)
        except subprocess.TimeoutExpired:
            # A command that started and ran past its bound still leaves its trace (BE-0492).
            if record:
                gate.record(field, template, cwd=gate.config_dir)
            raise base.UnsupportedAction(
                f"the posture command {template!r} ran past {_COMMAND_TIMEOUT_S:g}s"
            ) from None
        except OSError as exc:
            raise base.UnsupportedAction(
                f"the posture command {template!r} cannot run: {exc}"
            ) from exc
        if record:
            gate.record(field, template, exit_code=done.returncode, cwd=gate.config_dir)
        if done.returncode != 0:
            detail = (done.stderr or done.stdout or "").strip().splitlines()
            raise base.UnsupportedAction(
                f"the posture command {template!r} exited {done.returncode}"
                + (f": {detail[-1]}" if detail else "")
            )
        return done.stdout or ""


def select_posture_strategy(
    name: PostureStrategyName,
    *,
    driver: Callable[[], base.Driver | None],
    device_os: Callable[[], DeviceOS | None] = lambda: None,
    config: Posture | None = None,
    udid: str = "",
    run: CommandRunFn = _run_argv,
) -> PostureStrategy:
    """The strategy a target's `posture.strategy` names.

    Args:
        name: The configured strategy.
        driver: The lease's driver, read when a strategy needs the runner.
        device_os: The device's OS version, which the `runner-hid` allow-list is checked against.
        config: The target's posture block, which `external-command` reads its commands from.
        udid: The device `{udid}` stands for in those commands.
        run: How `external-command` spawns a command, injectable for tests.

    Raises:
        ValueError: *name* is not a known strategy.
    """
    if name == "xcuitest-hinge":
        return XcuitestHingeStrategy(driver)
    if name == "runner-hid":
        return RunnerHidStrategy(driver, device_os)
    if name == "external-command":
        if config is None:
            raise ValueError("the external-command strategy needs the target's posture config")
        return ExternalCommandStrategy(config, udid=udid, run=run)
    raise ValueError(f"unknown posture strategy: {name!r}")
