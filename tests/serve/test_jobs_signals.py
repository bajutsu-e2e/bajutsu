"""The signal helpers of a serve job's cancel path, on proc doubles that need no real process."""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.serve import jobs as srv_jobs


class _Proc:
    """A proc double: `poll` answers like Popen, and each signal records itself."""

    def __init__(self, *, running: bool = True, pid: int = 2**22 + 7) -> None:
        self._running = running
        self.pid = pid
        self.sent: list[int] = []
        self.killed = False

    def poll(self) -> int | None:
        return None if self._running else 0

    def send_signal(self, sig: int) -> None:
        self.sent.append(sig)

    def kill(self) -> None:
        self.killed = True


def test_a_double_with_no_poll_is_assumed_still_running() -> None:
    assert srv_jobs._still_running(object()) is True
    assert srv_jobs._still_running(_Proc(running=True)) is True
    assert srv_jobs._still_running(_Proc(running=False)) is False


def test_sweeping_no_group_does_nothing() -> None:
    srv_jobs._sweep_group(None)


def test_sweeping_a_group_that_is_gone_is_silent() -> None:
    srv_jobs._sweep_group(2**22 + 11)


def test_kill_falls_back_to_the_proc_when_its_group_cannot_be_read() -> None:
    proc = _Proc()
    srv_jobs._kill(proc)
    assert proc.killed is True


def test_escalating_an_already_finished_run_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[Any] = []
    monkeypatch.setattr(srv_jobs, "_terminate", called.append)
    srv_jobs._escalate(_Proc(running=False))
    assert called == []


def test_escalating_a_run_that_the_terminate_ends_never_kills_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Unwinds(_Proc):
        def wait(self, timeout: float) -> int:
            return 0

    proc = _Unwinds()
    killed: list[Any] = []
    monkeypatch.setattr(srv_jobs, "_terminate", lambda _: setattr(proc, "_running", False))
    monkeypatch.setattr(srv_jobs, "_kill", killed.append)
    srv_jobs._escalate(proc)
    assert killed == []


def test_a_graceful_stop_with_no_signal_channel_falls_back_to_terminating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[Any] = []
    monkeypatch.setattr(srv_jobs, "_terminate", called.append)
    proc = object()  # no `send_signal`: the leader cannot be reached at all
    srv_jobs._request_graceful_stop(proc)
    assert called == [proc]
