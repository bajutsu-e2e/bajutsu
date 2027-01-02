"""An unexpected exception in one scenario fails that scenario and leaves the run going."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _runner import _eff, _el

from bajutsu.common.config import Effective
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import FileSink
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.runner import Lease, run_and_report
from bajutsu.common.runner.options import RunOptions
from bajutsu.common.scenario import Scenario

# Both quote kinds and a backslash, so `repr` escapes the `'` as well as the backslash.
_SECRET = "tok-123456\\abc'de\"f"
_OK = {"tap": {"id": "ok"}}


class _Boom(FakeDriver):
    def __init__(self, error: BaseException) -> None:
        super().__init__([_el("ok", "OK", ["button"])])
        self.error = error

    def tap(self, sel: base.Selector, *, timeout: float | None = None) -> None:
        if sel.get("id") == "boom":
            raise self.error
        super().tap(sel)


def _lease(run_dir: Path, error: BaseException) -> Callable[[Effective, Scenario], Lease]:
    def lease(eff: Effective, scenario: Scenario) -> Lease:
        return Lease(
            driver=_Boom(error),
            sink=FileSink(run_dir, secrets=[_SECRET]),
            relaunch=None,
            control=None,
            collector=None,
            release=lambda: None,
        )

    return lease


def _run(tmp_path: Path, first: dict[str, Any], error: BaseException | None = None) -> Any:
    runs = tmp_path / "runs"
    scenarios = [
        Scenario.model_validate({"name": "a", **first}),
        Scenario.model_validate({"name": "b", "steps": [_OK]}),
    ]
    return run_and_report(
        _eff(),
        scenarios,
        _lease(runs / "run1", error or ValueError(f"bad value {_SECRET!r}")),
        runs,
        "run1",
        options=RunOptions(
            bindings={"secrets.API_TOKEN": _SECRET},
            secret_values=[_SECRET],
        ),
    )


def _all_text(root: Path) -> str:
    return "\n".join(p.read_text(errors="replace") for p in root.rglob("*") if p.is_file())


def _assert_no_secret(tmp_path: Path, text: str) -> None:
    for spelled in (_SECRET, repr(_SECRET)[1:-1], "tok-123456"):
        assert spelled not in text
        assert spelled not in _all_text(tmp_path)


def test_a_header_with_a_newline_fails_only_its_scenario(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    http = {
        "http": {
            "method": "GET",
            "url": "http://127.0.0.1:9/",
            "headers": {"X-Trace": "${secrets.API_TOKEN}\nnext"},
        }
    }
    cleanup = [{"on": "always", "steps": [_OK]}]
    results, _ = _run(tmp_path, {"steps": [http], "cleanup": cleanup})
    a, b = results
    assert not a.ok and b.ok
    # The `http` step handles this one itself, naming the error's class and no value.
    assert "cannot be sent over HTTP (ValueError)" in a.failure
    assert [o.ok for o in a.after_outcomes] == [True]
    assert not (tmp_path / "runs" / "run1" / "00-a" / "internal_error.log").exists()
    out = capsys.readouterr()
    _assert_no_secret(tmp_path, a.failure + caplog.text + out.out + out.err)


@pytest.mark.parametrize("phase", ["setup", "steps", "cleanup"])
def test_an_unexpected_exception_in_any_phase_is_contained(tmp_path: Path, phase: str) -> None:
    boom = {"tap": {"id": "boom"}}
    first: dict[str, Any] = {"steps": [_OK]}
    first[phase] = [{"on": "always", "steps": [boom]}] if phase == "cleanup" else [boom]
    results, _ = _run(tmp_path, first)
    a, b = results
    assert b.ok
    assert "internal error: ValueError: bad value" in a.failure
    _assert_no_secret(tmp_path, a.failure)


def test_an_unexpected_exception_in_expect_is_contained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.common.orchestrator.loop import _functions

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"invalid pattern {_SECRET}")

    monkeypatch.setattr(_functions, "_evaluate_expect", boom)
    results, _ = _run(tmp_path, {"steps": [_OK], "expect": [{"exists": {"id": "ok"}}]})
    a, b = results
    assert b.ok
    assert a.failure == "internal error: RuntimeError: invalid pattern [REDACTED]"


@pytest.mark.parametrize("error", [KeyboardInterrupt(), base.BackendCrashError("dead")])
def test_interrupts_and_backend_crashes_are_not_internal_errors(
    tmp_path: Path, error: BaseException
) -> None:
    first = {"steps": [{"tap": {"id": "boom"}}]}
    if isinstance(error, KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            _run(tmp_path, first, error)
        return
    results, _ = _run(tmp_path, first, error)
    assert "internal error" not in results[0].failure


def test_a_log_that_cannot_be_written_keeps_the_failure(caplog: pytest.LogCaptureFixture) -> None:
    def refuse(text: str) -> None:
        raise OSError("disk full")

    scenario = Scenario.model_validate({"name": "a", "steps": [{"tap": {"id": "boom"}}]})
    result = run_scenario(_Boom(ValueError("x")), scenario, write_error_log=refuse)
    assert result.failure == "internal error: ValueError: x"
    assert "disk full" in caplog.text


def test_a_log_write_failing_with_any_error_keeps_the_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def refuse(text: str) -> None:
        "\udcff".encode()  # what a surrogate-escaped path in a traceback does to the writer

    scenario = Scenario.model_validate({"name": "a", "steps": [{"tap": {"id": "boom"}}]})
    result = run_scenario(_Boom(ValueError("x")), scenario, write_error_log=refuse)
    assert result.failure == "internal error: ValueError: x"
    assert "surrogates not allowed" in caplog.text


def test_an_exchange_error_quoting_a_secret_is_masked() -> None:
    error = f"Invalid header value {(_SECRET + chr(10)).encode()!r}"
    masked = Redactor(None, values=[_SECRET]).redact_exchange({"error": error})["error"]
    assert "tok-123456" not in masked and "Invalid header value" in masked
