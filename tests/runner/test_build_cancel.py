"""A cancel stops a bounded host build, and the run still gets a verdict (BE-0370)."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import NoReturn

import pytest
from _runner import _eff

from bajutsu.common import bounded_process
from bajutsu.common.cancellation import (
    CANCELLED_FAILURE,
    RunCancelled,
    active_cancel_source,
    graceful_sigterm,
    not_cancelled,
)
from bajutsu.common.capability import command_gate
from bajutsu.common.devices.errors.device_error import DeviceError
from bajutsu.common.drivers.base import BackendCrashError
from bajutsu.common.platform_lifecycle.environments.xcuitest import _functions
from bajutsu.common.runner import run_all
from bajutsu.common.runner.options import RunOptions
from bajutsu.common.scenario import Scenario

posix_signals = pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX signals and process groups"
)


def _assert_gone(pid: int) -> None:
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    raise AssertionError("the build's grandchild survived the cancel")


def _cancelling_build(pidfile: Path) -> list[str]:
    # The build cancels its own run once its grandchild exists, so no timing is guessed.
    return ["sh", "-c", f"sleep 30 & echo $! > {pidfile}; kill -TERM {os.getpid()}; wait"]


@posix_signals
def test_a_cancel_kills_the_build_group(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    with graceful_sigterm(), pytest.raises(RunCancelled):
        bounded_process.run_bounded(_cancelling_build(pidfile), timeout=30)
    _assert_gone(int(pidfile.read_text()))


@posix_signals
def test_a_cancel_reaches_a_build_on_a_worker_thread(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    with graceful_sigterm(), ThreadPoolExecutor(max_workers=1) as pool:
        build = pool.submit(bounded_process.run_bounded, _cancelling_build(pidfile), timeout=30)
        # An unbounded `result()` never runs the handler when the kernel hands the signal to the
        # worker, so wait in slices as the runner's pool does.
        while not build.done():
            wait([build], timeout=0.1)
        with pytest.raises(RunCancelled):
            build.result()
    _assert_gone(int(pidfile.read_text()))


@posix_signals
def test_a_cancel_delivered_to_a_worker_thread_reaches_a_parallel_run() -> None:
    with graceful_sigterm() as cancelled:

        def lease(*_args: object) -> NoReturn:
            # The kernel may pick any thread for a process signal; pick a worker every time, once
            # the main thread has had time to block. A shorter wait only weakens the test.
            time.sleep(0.5)
            signal.pthread_kill(threading.get_ident(), signal.SIGTERM)
            for _ in range(500):
                if cancelled():
                    raise RunCancelled
                time.sleep(0.01)
            raise AssertionError("the main thread never ran the SIGTERM handler")

        results = run_all(
            _eff(),
            _scenarios("a", "b"),
            lease,
            options=RunOptions(
                workers=2,
                cancelled=cancelled,
                resolve_actuator=lambda _s: "xcuitest",
            ),
        )
    assert [r.failure for r in results] == [CANCELLED_FAILURE, CANCELLED_FAILURE]


@posix_signals
def test_a_cancel_is_still_noticed_after_another_scenario_has_raised() -> None:
    held = threading.Event()
    noticed: list[bool] = []
    with graceful_sigterm() as cancelled:

        def lease(_eff: object, scenario: Scenario) -> NoReturn:
            if scenario.name == "b":
                held.wait(5)
                raise DeviceError("device gone")
            held.set()
            time.sleep(0.5)  # lets "b" raise and the main thread move on to draining the pool
            signal.pthread_kill(threading.get_ident(), signal.SIGTERM)
            for _ in range(500):
                if cancelled():
                    break
                time.sleep(0.01)
            noticed.append(cancelled())
            raise RunCancelled

        with pytest.raises(DeviceError):
            run_all(
                _eff(),
                _scenarios("a", "b"),
                lease,
                options=RunOptions(
                    workers=2,
                    cancelled=cancelled,
                    resolve_actuator=lambda _s: "xcuitest",
                ),
            )
    assert noticed == [True]


@posix_signals
def test_a_cancelled_run_starts_no_further_build(tmp_path: Path) -> None:
    marker = tmp_path / "started"
    with graceful_sigterm():
        signal.raise_signal(signal.SIGTERM)
        with pytest.raises(RunCancelled):
            bounded_process.run_bounded(["touch", str(marker)], timeout=5)
    assert not marker.exists()


@posix_signals
def test_the_cancel_source_is_published_only_while_the_handler_is_installed() -> None:
    with graceful_sigterm() as cancelled:
        assert active_cancel_source() == cancelled
    assert active_cancel_source() is not_cancelled


@posix_signals
def test_a_cancelled_runner_build_is_still_recorded_as_run(tmp_path: Path) -> None:
    gate = command_gate.install(command_gate.CommandGate())
    build = f"sh -c 'kill -TERM {os.getpid()}; sleep 30'"
    try:
        with graceful_sigterm():
            with pytest.raises(RunCancelled):
                _functions._build_runner(build, "runner", tmp_path)
            # A second lane reaching the build after the cancel neither runs nor records it.
            with pytest.raises(RunCancelled):
                _functions._build_runner(build, "runner", tmp_path)
    finally:
        command_gate.install(command_gate.CommandGate())
    assert [r["decision"] for r in gate.records] == ["ran"]


def _scenarios(*names: str) -> list[Scenario]:
    return [Scenario.model_validate({"name": n, "steps": [{"tap": {"id": "ok"}}]}) for n in names]


def test_a_cancel_during_bring_up_fails_the_scenario_instead_of_ending_the_run() -> None:
    state = {"cancelled": False}

    def lease(*_args: object) -> NoReturn:
        state["cancelled"] = True
        raise RunCancelled

    results = run_all(
        _eff(),
        _scenarios("a", "b"),
        lease,
        options=RunOptions(
            cancelled=lambda: state["cancelled"],
            resolve_actuator=lambda _s: "xcuitest",
        ),
    )
    assert [r.failure for r in results] == [CANCELLED_FAILURE, CANCELLED_FAILURE]
    # The scenario that reached bring-up names the actuator resolved for it.
    assert results[0].backend == "xcuitest"


def test_a_cancel_during_a_crash_respawn_keeps_the_crash_in_the_failure() -> None:
    calls = {"n": 0}

    def lease(*_args: object) -> NoReturn:
        calls["n"] += 1
        if calls["n"] == 1:
            raise BackendCrashError("runner died")
        raise RunCancelled

    (result,) = run_all(
        _eff(),
        _scenarios("a"),
        lease,
        options=RunOptions(
            crash_retries=2,
        ),
    )
    assert not result.ok
    assert result.failure is not None
    assert result.failure.startswith(f"{CANCELLED_FAILURE}: ")
    assert "runner died" in result.failure


def test_a_captured_command_outliving_one_poll_slice_keeps_all_its_output() -> None:
    # `_communicate` retries `proc.communicate` after each `TimeoutExpired` slice; this pins its
    # premise that the retries accumulate what was already read rather than dropping it.
    script = "import time; print('first', flush=True); time.sleep(0.5); print('second')"
    out = bounded_process.run_bounded([sys.executable, "-c", script], timeout=30, capture=True)
    assert out.split() == ["first", "second"]
