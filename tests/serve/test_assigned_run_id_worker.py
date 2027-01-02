"""The worker's side of the server-assigned run id: it reaches the spawned `run` and nothing it starts."""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any

import pytest
from run_cli import RUN_APP
from typer.testing import CliRunner

from bajutsu.common.platform_lifecycle import ReadinessResult
from bajutsu.common.runner import launch
from bajutsu.run import ASSIGNED_RUN_ID_ENV
from bajutsu.serve.jobs import _spawn_env
from bajutsu.serve.server import worker_job
from bajutsu.serve.state import Job

_ID = "20300101-000000"
_CONFIG = "targets:\n  demo:\n    platform: ios\n    subject: { id: com.example.demo }\n"
_SCENARIO = (
    "- name: passes\n  steps: []\n  expect:\n    - exists: { id: home.spinner, negate: true }\n"
)


class _Proc:
    pid = 0
    returncode = 0
    stdout = io.StringIO("")

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def poll(self) -> int:
        return 0


@pytest.mark.parametrize("assigned", [_ID, None])
def test_the_spawned_run_receives_only_the_jobs_own_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, assigned: str | None
) -> None:
    monkeypatch.setenv(ASSIGNED_RUN_ID_ENV, "inherited")
    seen: list[str | None] = []

    def popen(cmd: list[str], **kwargs: Any) -> _Proc:
        seen.append(kwargs["env"].get(ASSIGNED_RUN_ID_ENV))
        return _Proc()

    spec: dict[str, Any] = {"job_id": "j1", "cmd": ["python", "-m", "bajutsu.run.internal"]}
    if assigned:
        spec["assigned_run_id"] = assigned
    worker_job.execute_job_spec(spec, popen=popen, cwd=tmp_path)
    assert seen == [assigned]


def test_an_inherited_id_is_dropped_from_a_job_with_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ASSIGNED_RUN_ID_ENV, "inherited")
    assert ASSIGNED_RUN_ID_ENV not in _spawn_env(Job(cmd=[]))


@pytest.mark.parametrize("batch", [True, False])
def test_only_the_server_records_a_leased_cloud_batch_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, batch: bool
) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(
        worker_job, "run_job", lambda state, job, **_: seen.append(state.repository)
    )
    repository = object()
    spec: dict[str, Any] = {"job_id": "j1", "cmd": ["python", "-m", "bajutsu.run.internal"]}
    if batch:
        spec["batch"] = {
            "provider": "devicefarm",
            "scenario": "s.yaml",
            "target": "demo",
            "config": "c.yaml",
            "platform": "ios",
            "app_path": "a.ipa",
        }
    worker_job.execute_job_spec(spec, cwd=tmp_path, repository=repository)
    assert seen == [None if batch else repository]


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(
        launch, "await_ready", lambda *_a, **_k: ReadinessResult(True, "skipped", 0.0)
    )
    scenario, config = tmp_path / "s.yaml", tmp_path / "bajutsu.config.yaml"
    scenario.write_text(_SCENARIO, encoding="utf-8")
    config.write_text(_CONFIG, encoding="utf-8")
    return CliRunner().invoke(
        RUN_APP,
        [
            *("--scenario", str(scenario), "--target", "demo", "--backend", "fake"),
            *("--config", str(config), "--runs-dir", str(tmp_path / "runs")),
        ],
    )


def test_a_run_takes_the_assigned_id_and_removes_it_from_its_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ASSIGNED_RUN_ID_ENV, _ID)
    result = _run(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert (tmp_path / "runs" / _ID / "manifest.json").is_file()
    assert ASSIGNED_RUN_ID_ENV not in os.environ


@pytest.mark.parametrize("assigned", [_ID, "../outside"])
def test_a_run_refuses_an_id_it_cannot_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, assigned: str
) -> None:
    (tmp_path / "runs" / _ID).mkdir(parents=True)
    monkeypatch.setenv(ASSIGNED_RUN_ID_ENV, assigned)
    result = _run(tmp_path, monkeypatch)
    assert result.exit_code == 2
    assert "assigned run id" in result.output
    assert list((tmp_path / "runs").iterdir()) == [tmp_path / "runs" / _ID]
