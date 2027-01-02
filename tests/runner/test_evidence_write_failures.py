"""#3036: failed network/stream-event evidence writes are warned about and recorded as
skipped captures instead of aborting the whole run."""

from __future__ import annotations

from pathlib import Path

import pytest
from _runner import _eff, _lease

from bajutsu.common.evidence.network import NetworkExchange
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.runner import pipeline, run_all
from bajutsu.common.runner.options import EvidenceDirs
from bajutsu.common.scenario import Scenario


def test_network_evidence_write_failure_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _boom(*args: object, **kwargs: object) -> object:
        raise OSError("disk full (test)")

    monkeypatch.setattr(pipeline, "_write_network", _boom)
    lease = _lease(_eff(), Scenario.model_validate({"name": "s", "steps": []}))
    result = RunResult(scenario="s", ok=True, steps=[])
    step = NetworkExchange(path="/step", source="step", durationMs=1000.0)

    pipeline._record_target_evidence(
        result,
        {"": lease},
        RunArtifactWriter(tmp_path, Redactor(None)),
        "00-s",
        multi=False,
        step_exchanges=[(step, 4.0)],
    )

    assert any(
        skip.kind == "network" and skip.reason.startswith("writing network.json failed:")
        for skip in result.skipped_captures
    )
    assert "writing network.json" in caplog.text


def test_stream_event_evidence_write_failure_does_not_abort_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _boom(*args: object, **kwargs: object) -> object:
        raise OSError("disk full (test)")

    monkeypatch.setattr(pipeline, "_write_stream_events", _boom)
    scenario = Scenario.model_validate({"name": "a", "steps": [{"tap": {"id": "ok"}}]})

    results = run_all(
        _eff(),
        [scenario],
        _lease,
        dirs=EvidenceDirs(
            run_dir=tmp_path / "run1",
        ),
    )

    assert results[0].ok, results[0].failure
    assert any(
        skip.kind == "events" and skip.reason.startswith("writing events.json failed:")
        for skip in results[0].skipped_captures
    )
    assert "writing stream events failed" in caplog.text
