"""Tests for `bajutsu serve`'s run-job logic, driving it with an injected Popen."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _shared import FakeProc, _admitted, fake_popen, project

from bajutsu import serve as srv
from bajutsu.common.backend_cli import simctl as simctl_mod
from bajutsu.serve import jobs as srv_jobs
from bajutsu.serve import operations as ops
from bajutsu.serve import state as srv_state
from bajutsu.serve.helpers import unknown_target_error
from bajutsu.serve.logbus import InMemoryLogBus
from bajutsu.serve.uploads import Upload


def test_run_job_captures_output_and_run_id(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=fake_popen(["step 0 ok\n", "PASS  runs/20260610-1/manifest.json\n"]),
    )
    job = state.register(srv.Job(cmd=["x"]))
    srv.run_job(state, job)
    v = job.view()
    assert v["status"] == "done" and v["exitCode"] == 0 and v["ok"] is True
    assert v["runId"] == "20260610-1"
    assert "step 0 ok" in v["lines"]


def test_run_job_cloud_batch_records_the_manifest_verdict(tmp_path: Path) -> None:
    # A cloud-batch job (BE-0336) runs its scenario on a remote device via the batch seam, not a local
    # subprocess. run_job lands the downloaded run under runs_dir and sets the job's verdict from that
    # run's own manifest — the same pass/fail a local run reports, off the `run`/CI verdict path.
    import json

    from bajutsu.common.cloud.devicefarm import verdict_from_manifest
    from bajutsu.serve import batch_provider as bp

    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)

    class _Provider:
        def submit(
            self,
            request: Any,
            *,
            work_dir: Path,
            dest: Path,
            checkpoint: Any = None,
            job_id: str = "",
            interrupt: Any = None,
            share: Any = None,
        ) -> Any:
            run_dir = dest / "runs" / "20260101-1"
            run_dir.mkdir(parents=True)
            (run_dir / "manifest.json").write_text(
                json.dumps({"ok": True, "scenarios": [{"scenario": "alpha", "ok": True}]}),
                encoding="utf-8",
            )
            return verdict_from_manifest(dest)

    saved = dict(bp._PROVIDERS)
    bp.register("fake", _Provider())
    try:
        request = bp.BatchRequest(
            provider="fake",
            scenario="smoke.yaml",
            target="demo",
            config=str(cfg),
            platform="ios",
            app_path=str(tmp_path / "app.ipa"),
        )
        job = state.register(srv.Job(batch=request))
        srv.run_job(state, job)
    finally:
        bp._PROVIDERS.clear()
        bp._PROVIDERS.update(saved)

    v = job.view()
    assert v["status"] == "done" and v["exitCode"] == 0 and v["ok"] is True
    assert v["runId"] == "20260101-1"
    # The downloaded run is landed under runs_dir so serve records and renders it like a local run.
    assert (runs / "20260101-1" / "manifest.json").exists()


def test_run_job_cloud_batch_fails_loud_on_an_unknown_provider(tmp_path: Path) -> None:
    # An unknown provider must surface as a failed run (non-zero exit, the error on the transcript),
    # never a silently stranded job (determinism first).
    from bajutsu.serve import batch_provider as bp

    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    request = bp.BatchRequest(
        provider="nope",
        scenario="smoke.yaml",
        target="demo",
        config=str(cfg),
        platform="ios",
        app_path=str(tmp_path / "app.ipa"),
    )
    job = state.register(srv.Job(batch=request))
    srv.run_job(state, job)

    v = job.view()
    assert v["status"] == "done" and v["exitCode"] == 1 and v["ok"] is False
    assert any("unknown batch provider" in line for line in v["lines"])


def test_run_job_cloud_batch_fails_loud_when_submit_raises(tmp_path: Path) -> None:
    # A provider whose submit() raises (e.g. a network or AWS error) must end up as a failed job
    # (status="done", exitCode=1, error on the transcript), never a stranded worker. run_job has no
    # outer except, so an uncaught exception here would leave the job at status="running" forever.
    from bajutsu.serve import batch_provider as bp

    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)

    class _BrokenProvider:
        def submit(
            self,
            request: Any,
            *,
            work_dir: Path,
            dest: Path,
            checkpoint: Any = None,
            job_id: str = "",
            interrupt: Any = None,
            share: Any = None,
        ) -> Any:
            raise RuntimeError("simulated AWS failure")

    saved = dict(bp._PROVIDERS)
    bp.register("broken", _BrokenProvider())
    try:
        request = bp.BatchRequest(
            provider="broken",
            scenario="smoke.yaml",
            target="demo",
            config=str(cfg),
            platform="ios",
            app_path=str(tmp_path / "app.ipa"),
        )
        job = state.register(srv.Job(batch=request))
        srv.run_job(state, job)
    finally:
        bp._PROVIDERS.clear()
        bp._PROVIDERS.update(saved)

    v = job.view()
    assert v["status"] == "done" and v["exitCode"] == 1 and v["ok"] is False
    assert any("cloud-batch run failed" in line for line in v["lines"])


def test_land_batch_run_does_not_claim_a_colliding_existing_run(tmp_path: Path) -> None:
    # A fresh cloud run id shouldn't collide, but if one already exists under runs_dir it belongs to
    # another run — landing must not claim it (which would point history/rendering at unrelated data)
    # nor overwrite it. It returns None and leaves the existing run untouched.
    import json

    from bajutsu.serve.jobs import _land_batch_run

    download = tmp_path / "download"
    (download / "runs" / "20260101-1").mkdir(parents=True)
    (download / "runs" / "20260101-1" / "manifest.json").write_text(
        json.dumps({"ok": True, "scenarios": []}), encoding="utf-8"
    )
    runs_root = tmp_path / "runs"
    existing = runs_root / "20260101-1"
    existing.mkdir(parents=True)
    (existing / "manifest.json").write_text("EXISTING", encoding="utf-8")

    assert _land_batch_run(download, runs_root) is None
    # The pre-existing run is untouched — not overwritten by the download's manifest.
    assert (existing / "manifest.json").read_text() == "EXISTING"


def test_land_batch_run_lands_a_manifest_nested_under_the_device_farm_prefix(
    tmp_path: Path,
) -> None:
    # Device Farm's Customer Artifacts zip does not unpack `runs/` at the download root: it wraps the
    # collected `$DEVICEFARM_LOG_DIR` under `Host_Machine_Files/$DEVICEFARM_LOG_DIR/`, so the run lands
    # at `<download>/Host_Machine_Files/$DEVICEFARM_LOG_DIR/runs/<run_id>/manifest.json`. Landing must
    # find the run wherever `runs/<run_id>/manifest.json` sits — matching how `verdict_from_manifest`
    # globs the whole tree — not only at `<download>/runs/`, or a real cloud run passes but never lands.
    import json

    from bajutsu.serve.jobs import _land_batch_run

    download = tmp_path / "download"
    nested = download / "Host_Machine_Files" / "$DEVICEFARM_LOG_DIR" / "runs" / "20260817-064608"
    nested.mkdir(parents=True)
    (nested / "manifest.json").write_text(
        json.dumps({"ok": True, "scenarios": [{"name": "s1", "ok": True}]}), encoding="utf-8"
    )
    runs_root = tmp_path / "runs"

    run_id = _land_batch_run(download, runs_root)

    assert run_id == "20260817-064608"
    assert (runs_root / "20260817-064608" / "manifest.json").is_file()


def test_land_batch_run_warns_when_the_download_carries_more_than_one_manifest(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # One scenario is one run is one manifest, so a >1 case means the landed run (a single deterministic
    # pick) can't match the job's verdict, which `verdict_from_manifest` aggregates across every manifest.
    # Land the deterministic first pick, but warn loudly so the disagreement isn't silent.
    import json
    import logging

    from bajutsu.serve.jobs import _land_batch_run

    download = tmp_path / "download"
    for name in ("20260101-1", "20260101-2"):
        (download / "runs" / name).mkdir(parents=True)
        (download / "runs" / name / "manifest.json").write_text(
            json.dumps({"ok": True, "scenarios": []}), encoding="utf-8"
        )
    runs_root = tmp_path / "runs"

    with caplog.at_level(logging.WARNING):
        run_id = _land_batch_run(download, runs_root)

    # The deterministic first pick still lands; the extra manifest is what the warning is about.
    assert run_id == "20260101-1"
    assert any("more than one manifest" in record.message for record in caplog.records)


def test_land_batch_run_ignores_manifests_outside_runs_subdirectory(tmp_path: Path) -> None:
    # _land_batch_run globs the whole tree but keeps only a manifest whose parent's parent is a runs/
    # directory. A malformed download with a manifest.json at the top of download_dir has parent
    # `download` (parent's parent is tmp_path, not "runs"), so it is filtered out, manifests is empty,
    # and _land_batch_run returns None via the `if not manifests` branch — valid_run_id and
    # shutil.move are never reached.
    import json

    from bajutsu.serve.jobs import _land_batch_run

    download = tmp_path / "download"
    download.mkdir()
    (download / "manifest.json").write_text(
        json.dumps({"ok": True, "scenarios": []}), encoding="utf-8"
    )
    runs_root = tmp_path / "runs"

    result = _land_batch_run(download, runs_root)

    # No runs/ subdirectory → empty manifests → None; nothing lands under runs_root.
    assert result is None
    assert not runs_root.exists() or not any(runs_root.iterdir())


def test_land_batch_run_does_not_land_through_a_symlinked_run_directory(tmp_path: Path) -> None:
    # Path.rglob uses recurse_symlinks=False by default (Python 3.13), so a symlinked run
    # directory under downloads/runs/ is never descended into — its manifest.json is not found,
    # and _land_batch_run returns None via the empty-manifests branch before shutil.move is ever
    # called. This test pins that safety property: the real_dir backing the symlink is untouched.
    import json

    from bajutsu.serve.jobs import _land_batch_run

    download = tmp_path / "download"
    real_dir = tmp_path / "real_run"
    real_dir.mkdir(parents=True)
    (real_dir / "manifest.json").write_text(
        json.dumps({"ok": True, "scenarios": [{"name": "s1", "ok": True}]}), encoding="utf-8"
    )
    runs_subdir = download / "runs"
    runs_subdir.mkdir(parents=True)
    runs_subdir.joinpath("20260101-1").symlink_to(real_dir)
    runs_root = tmp_path / "runs"

    result = _land_batch_run(download, runs_root)

    # rglob did not descend into the symlink, so no manifest was found — None, real_dir untouched.
    assert result is None
    assert real_dir.exists()


def test_record_provenance_merges_not_clobbers(tmp_path: Path) -> None:
    # BE-0090: the run subprocess already wrote a provenance block (scenario fingerprint + the
    # commandExecutions record); serve must merge its upload identity in, not overwrite both away.
    import json

    from bajutsu.serve.jobs import _record_provenance

    runs = tmp_path / "runs"
    run_dir = runs / "20260610-1"
    run_dir.mkdir(parents=True)
    subprocess_block = {
        "scenarioHash": "sha256:abc",
        "commandExecutions": [{"decision": "sandboxed"}],
    }
    (run_dir / "manifest.json").write_text(
        json.dumps({"runId": "20260610-1", "provenance": subprocess_block}), encoding="utf-8"
    )
    state = srv.ServeState(config=None, runs_dir=runs, cwd=tmp_path)
    job = srv.Job(cmd=["x"], run_id="20260610-1", provenance={"source": "upload", "sha256": "z"})
    _record_provenance(state, job)
    prov = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))["provenance"]
    assert prov["scenarioHash"] == "sha256:abc"  # subprocess block survives
    assert prov["commandExecutions"] == [{"decision": "sandboxed"}]  # the record survives
    assert prov["source"] == "upload" and prov["sha256"] == "z"  # serve's identity merged in


@pytest.mark.parametrize(
    ("manifest", "cancelled"),
    [
        ('{"ok": false, "scenarios": [{"ok": false, "failure": "cancelled"}]}', True),
        ('{"ok": false, "scenarios": [{"ok": false, "failure": "boom"}]}', False),
        ("not json", False),
    ],
)
def test_a_run_cancelled_outside_serve_reads_cancelled(
    tmp_path: Path, manifest: str, cancelled: bool
) -> None:
    from bajutsu.serve.jobs import _note_cancelled_run

    run_dir = tmp_path / "runs" / "20260610-1"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(manifest, encoding="utf-8")
    state = srv.ServeState(config=None, runs_dir=tmp_path / "runs", cwd=tmp_path)
    job = srv.Job(cmd=["x"], run_id="20260610-1", exit_code=1, status="done")
    _note_cancelled_run(state, job)
    assert job.view()["cancelled"] is cancelled


def test_run_job_marks_failure(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=fake_popen(["FAIL  runs/r/manifest.json\n"], code=1),
    )
    job = state.register(srv.Job(cmd=["x"]))
    srv.run_job(state, job)
    assert job.view()["ok"] is False and job.view()["runId"] == "r"


def test_run_job_builds_app_when_binary_missing(tmp_path: Path) -> None:
    """A missing binary triggers the app's `build` command before the run; both spawns share the
    injected Popen, so we record each command and synthesize the binary during the build."""
    scn_dir, cfg, runs = project(tmp_path)
    app_path = "MyApp.app"
    calls: list[Any] = []

    def popen(cmd: Any, **_kw: Any) -> FakeProc:
        calls.append(cmd)
        if cmd == ["make", "build"]:  # the build command — create the binary it produces
            (tmp_path / app_path).mkdir()
            return FakeProc(["compiling…\n"])
        return FakeProc(["PASS  runs/r/manifest.json\n"])  # the run

    state = srv.ServeState(
        scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, popen=popen
    )
    job = state.register(srv.Job(cmd=["run"], app_path=app_path, build="make build"))
    srv.run_job(state, job)
    v = job.view()
    assert calls == [["make", "build"], ["run"]]  # build first (shlex-split), then the run
    assert v["ok"] is True and v["runId"] == "r"
    assert any("building: make build" in line for line in v["lines"])
    assert any("build ok" in line for line in v["lines"])


def test_run_job_skips_build_when_binary_exists(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    (tmp_path / "MyApp.app").mkdir()  # binary already present → no build
    calls: list[Any] = []

    def popen(cmd: Any, **_kw: Any) -> FakeProc:
        calls.append(cmd)
        return FakeProc(["PASS  runs/r/manifest.json\n"])

    state = srv.ServeState(
        scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, popen=popen
    )
    job = state.register(srv.Job(cmd=["run"], app_path="MyApp.app", build="make build"))
    srv.run_job(state, job)
    assert calls == [["run"]]  # only the run spawned; the build was skipped
    assert job.view()["ok"] is True


def test_run_job_build_failure_skips_the_run(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    spawned: list[Any] = []

    def popen(cmd: Any, **_kw: Any) -> FakeProc:
        spawned.append(cmd)
        return FakeProc(["build error\n"], code=2)  # build never creates the binary

    state = srv.ServeState(
        scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, popen=popen
    )
    job = state.register(srv.Job(cmd=["run"], app_path="MyApp.app", build="make build"))
    srv.run_job(state, job)
    v = job.view()
    assert spawned == [["make", "build"]]  # the run is not spawned when the build fails
    assert v["status"] == "done" and v["ok"] is False and v["exitCode"] == 2
    assert any("build failed" in line for line in v["lines"])


def test_target_build_info_reads_config(tmp_path: Path) -> None:
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject: {id: com.example.demo, path: build/Demo.app, build: make demo}\n"
            "  droid:\n"
            "    platform: android\n"
            "    subject: {id: com.example.droid, path: build/demo.apk, build: make apk}\n"
            "  bare:\n"
            "    platform: ios\n"
            "    subject: {id: com.example.bare}\n"
        ),
        encoding="utf-8",
    )
    assert srv.target_build_info(cfg, "demo") == ("build/Demo.app", "make demo")
    assert srv.target_build_info(cfg, "droid") == ("build/demo.apk", "make apk")  # Android too
    assert srv.target_build_info(cfg, "bare") == (None, None)  # neither set
    assert srv.target_build_info(cfg, "nope") == (None, None)  # unknown app → no build
    assert srv.target_build_info(tmp_path / "missing.yaml", "demo") == (None, None)  # no config


def test_unknown_target_error_names_a_template_and_lists_no_targets(tmp_path: Path) -> None:
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        (
            "templates:\n"
            "  tpl: {platform: ios}\n"
            "targets:\n"
            "  demo:\n"
            "    extends: tpl\n"
            "    subject: {id: com.example.demo}\n"
        ),
        encoding="utf-8",
    )
    assert unknown_target_error(cfg, "demo") is None
    assert unknown_target_error(cfg, "tpl") == "'tpl' is a template, not a target"
    assert unknown_target_error(cfg, "ghost") == (
        "unknown target: 'ghost' (define targets.ghost in config)"
    )
    # An unreadable config is the job's own load error to report, not this guard's.
    assert unknown_target_error(tmp_path / "missing.yaml", "demo") is None


def test_target_scenarios_dir_reads_config(tmp_path: Path) -> None:
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            "    subject: {id: com.example.demo}\n"
            "    paths: {scenarios: scn/dir}\n"
            "  bare:\n"
            "    platform: ios\n"
            "    subject: {id: com.example.bare}\n"
        ),
        encoding="utf-8",
    )
    assert srv.target_scenarios_dir(cfg, "demo") == Path("scn/dir")
    assert srv.target_scenarios_dir(cfg, "bare") is None  # unset
    assert srv.target_scenarios_dir(cfg, "nope") is None  # unknown app
    assert srv.target_scenarios_dir(tmp_path / "missing.yaml", "demo") is None  # no config


def test_list_fs_lists_dirs_and_yaml(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.yaml").write_text("- name: a\n  steps: []\n", encoding="utf-8")
    (tmp_path / "b.yml").write_text("x", encoding="utf-8")
    (tmp_path / "note.txt").write_text("x", encoding="utf-8")  # non-yaml, excluded
    (tmp_path / ".hidden").write_text("x", encoding="utf-8")  # hidden, excluded
    got = srv.list_fs(tmp_path, None)
    assert got["cwd"] == str(tmp_path.resolve())
    assert got["parent"] is None  # at the browse ceiling
    assert got["dirs"] == ["sub"]
    assert got["files"] == ["a.yaml", "b.yml"]
    # Descending into a subdir exposes a parent to climb back to (but not above root).
    deeper = srv.list_fs(tmp_path, "sub")
    assert deeper["parent"] == str(tmp_path.resolve())


def test_list_fs_blocks_traversal(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError, match="outside root"):
        srv.list_fs(root, "..")
    with pytest.raises(ValueError, match="outside root"):
        srv.list_fs(root, str(tmp_path))  # absolute, outside root


def test_run_job_boots_devices_before_running(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    boots: list[str] = []

    def simctl(args: list[str], _e: object = None) -> str:
        boots.append(args[3])  # ["xcrun","simctl","bootstatus",<udid>,"-b"]
        return ""

    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=fake_popen(["PASS  runs/r/manifest.json\n"]),
        simctl=simctl,
    )
    job = state.register(srv.Job(cmd=["x"], udids=["U1", "U2"]))
    srv.run_job(state, job)
    assert sorted(boots) == ["U1", "U2"]  # every picked device booted before the run (parallel)
    v = job.view()
    assert v["ok"] is True and v["runId"] == "r"
    assert any("booting U1" in line for line in v["lines"])


def test_run_job_boot_failure_skips_the_run(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    spawned: list[Any] = []

    def simctl(args: list[str], _e: object = None) -> str:
        raise subprocess.CalledProcessError(1, args, stderr="Invalid device")

    def popen(*a: Any, **_k: Any) -> FakeProc:
        spawned.append(a)
        return FakeProc([])

    state = srv.ServeState(
        scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, popen=popen, simctl=simctl
    )
    job = state.register(srv.Job(cmd=["x"], udids=["BAD"]))
    srv.run_job(state, job)
    v = job.view()
    assert v["status"] == "done" and v["ok"] is False
    assert spawned == []  # the run is not spawned when a device won't boot
    assert any("boot failed" in line for line in v["lines"])


def test_run_job_boot_timeout_fails_the_job_rather_than_passing_silently(tmp_path: Path) -> None:
    """A wedged host times the `bootstatus` out; the job must fail, not report a boot it never got.

    The boot runs on a thread, so a `DeviceTimeout` the handler missed would die there and leave the
    error map empty — reporting success and spawning the run against a Simulator that never came up
    (BE-0363).
    """
    scn_dir, cfg, runs = project(tmp_path)
    spawned: list[Any] = []

    def simctl(args: list[str], _e: object = None) -> str:
        raise simctl_mod.DeviceTimeout("device operation timed out after 300s: " + " ".join(args))

    def popen(*a: Any, **_k: Any) -> FakeProc:
        spawned.append(a)
        return FakeProc([])

    state = srv.ServeState(
        scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, popen=popen, simctl=simctl
    )
    job = state.register(srv.Job(cmd=["x"], udids=["WEDGED"]))
    srv.run_job(state, job)
    v = job.view()
    assert v["status"] == "done" and v["ok"] is False
    assert spawned == []
    assert any("boot failed" in line and "timed out" in line for line in v["lines"])


def test_run_job_terminates_process_on_output_error(tmp_path: Path) -> None:
    """If stdout iteration raises, the process must be terminated so it doesn't leak."""
    scn_dir, cfg, runs = project(tmp_path)
    terminated: list[bool] = []

    class _ExplodingProc:
        def __init__(self) -> None:
            self.returncode = 1

        @property
        def stdout(self):
            def _boom() -> Iterator[str]:
                yield "line 1\n"
                raise OSError("broken pipe")

            return _boom()

        def wait(self) -> None:
            pass

        def terminate(self) -> None:
            terminated.append(True)

    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=lambda *_a, **_kw: _ExplodingProc(),
    )
    job = state.register(srv.Job(cmd=["run"]))
    srv.run_job(state, job)
    assert terminated, "process was not terminated after stdout error"
    assert job.view()["status"] == "done"


def test_terminate_signals_the_whole_process_group(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancel must reach the job's children (a record job shells out to `claude -p`): _terminate
    signals the process group, not just the top process."""
    calls: list[Any] = []
    monkeypatch.setattr(os, "getpgid", lambda pid: pid)  # own session → group == pid
    monkeypatch.setattr(os, "killpg", lambda pgid, sig: calls.append((pgid, sig)))

    class _Proc:
        pid = 4321

        def terminate(self) -> None:
            calls.append("terminate")

    srv_jobs._terminate(_Proc())
    assert calls == [(4321, signal.SIGTERM)]  # group killed; the single-process fallback not used


def test_terminate_falls_back_to_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """When there is no process group (a fake proc / unsupported platform), fall back to terminate()."""
    calls: list[str] = []

    def _no_group(pid: int) -> int:
        raise ProcessLookupError

    monkeypatch.setattr(os, "getpgid", _no_group)
    monkeypatch.setattr(os, "killpg", lambda *_a: calls.append("killpg"))

    class _Proc:
        pid = 1

        def terminate(self) -> None:
            calls.append("terminate")

    srv_jobs._terminate(_Proc())
    assert calls == ["terminate"]  # killpg failed → fell back to the process


def test_build_app_terminates_process_on_output_error(tmp_path: Path) -> None:
    """If stdout iteration raises during build, the build process must be terminated."""
    scn_dir, cfg, runs = project(tmp_path)
    terminated: list[bool] = []

    class _ExplodingProc:
        def __init__(self) -> None:
            self.returncode = 1

        @property
        def stdout(self):
            def _boom() -> Iterator[str]:
                yield "compiling…\n"
                raise OSError("broken pipe")

            return _boom()

        def wait(self) -> None:
            pass

        def terminate(self) -> None:
            terminated.append(True)

    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=lambda *_a, **_kw: _ExplodingProc(),
    )
    job = state.register(srv.Job(cmd=["run"], app_path="Missing.app", build="make build"))
    srv.run_job(state, job)
    assert terminated, "build process was not terminated after stdout error"
    assert job.view()["status"] == "done"


def test_register_assigns_an_id_and_the_log_bus(tmp_path: Path) -> None:
    # The caller builds a bare Job (no id, no bus); register stamps the sequence id and wires the
    # state's log bus, and the job is then retrievable by that id.
    state = srv.ServeState(runs_dir=tmp_path / "runs")
    job = state.register(srv.Job(cmd=["x"]))
    assert job.id == "1"
    assert job.bus is state.logbus
    assert state.jobs["1"] is job
    assert state.register(srv.Job(cmd=["y"])).id == "2"  # ids increment


def test_register_rejects_an_already_registered_job(tmp_path: Path) -> None:
    # Registering the same Job twice would orphan its earlier state.jobs entry — guard against it.
    state = srv.ServeState(runs_dir=tmp_path / "runs")
    job = state.register(srv.Job(cmd=["x"]))
    with pytest.raises(ValueError, match="already registered"):
        state.register(job)


def test_register_does_not_alias_caller_collections(tmp_path: Path) -> None:
    # The registered job must not alias the caller's list/dict (prior new_job semantics): mutating
    # them afterward must not change the job.
    state = srv.ServeState(runs_dir=tmp_path / "runs")
    udids = ["U1"]
    materials = {"a.yaml": "x"}
    job = state.register(srv.Job(cmd=["x"], udids=udids, materials=materials))
    udids.append("U2")
    materials["b.yaml"] = "y"
    assert job.udids == ["U1"]
    assert job.materials == {"a.yaml": "x"}


def test_try_new_job_caps_concurrency_per_user(tmp_path: Path) -> None:
    # A per-user cap stops one user from monopolizing the scarce device pool (BE-0015 7c-3).
    state = srv.ServeState(runs_dir=tmp_path / "runs", max_concurrent_per_user=1)
    assert _admitted(state, srv.Job(cmd=[], actor="alice"))  # alice's first job
    assert not _admitted(state, srv.Job(cmd=[], actor="alice"))  # alice is at her cap
    assert _admitted(state, srv.Job(cmd=[], actor="bob"))  # a different user is unaffected


def test_try_new_job_per_user_cap_ignores_anonymous_jobs(tmp_path: Path) -> None:
    # Token/anonymous jobs (no identity) aren't subject to the per-user cap — only the global one.
    state = srv.ServeState(runs_dir=tmp_path / "runs", max_concurrent_per_user=1)
    assert _admitted(state, srv.Job(cmd=[], actor=None))
    assert _admitted(state, srv.Job(cmd=[], actor=None))


def test_try_new_job_per_user_unlimited_by_default(tmp_path: Path) -> None:
    # Default 0 = unlimited, so behavior is unchanged unless an operator opts in.
    state = srv.ServeState(runs_dir=tmp_path / "runs")
    assert _admitted(state, srv.Job(cmd=[], actor="alice"))
    assert _admitted(state, srv.Job(cmd=[], actor="alice"))


def test_try_new_job_caps_concurrency_per_org(tmp_path: Path) -> None:
    # A per-org cap keeps one tenant from monopolizing the scarce Mac pool, even when its users each
    # stay under the per-user cap (BE-0016 Tier B pool fairness).
    state = srv.ServeState(runs_dir=tmp_path / "runs", max_concurrent_per_org=1)
    assert _admitted(state, srv.Job(cmd=[], org="acme"))  # acme's first job
    assert not _admitted(state, srv.Job(cmd=[], org="acme"))  # acme is at its org cap
    assert _admitted(state, srv.Job(cmd=[], org="globex"))  # a different org is unaffected


def test_try_new_job_per_org_unlimited_by_default(tmp_path: Path) -> None:
    # Default 0 = unlimited, so a single-tenant deploy (every job in the default org) is unchanged.
    state = srv.ServeState(runs_dir=tmp_path / "runs")
    assert _admitted(state, srv.Job(cmd=[], org="acme"))
    assert _admitted(state, srv.Job(cmd=[], org="acme"))


def test_try_new_job_per_user_and_per_org_caps_compose(tmp_path: Path) -> None:
    # Both caps apply: a job is registered only when under its user's cap and its org's cap.
    state = srv.ServeState(
        runs_dir=tmp_path / "runs", max_concurrent_per_user=1, max_concurrent_per_org=2
    )
    assert _admitted(state, srv.Job(cmd=[], actor="alice", org="acme"))
    # bob is a second acme user (under the org cap of 2), his own first job (under the per-user cap).
    assert _admitted(state, srv.Job(cmd=[], actor="bob", org="acme"))
    # carol would be acme's third in-flight job — blocked by the org cap even though it's her first.
    assert not _admitted(state, srv.Job(cmd=[], actor="carol", org="acme"))
    # alice's second job is blocked by her per-user cap, regardless of org headroom.
    assert not _admitted(state, srv.Job(cmd=[], actor="alice", org="globex"))


# The concurrency logic lives in JobRegistry (BE-0198), so it is tested directly against the
# registry — the id sequence, the register-twice guard, and each cap — without standing up a full
# ServeState, whose __post_init__ resolves stores, secrets, and a launch dir that the caps don't
# depend on.


def test_job_registry_assigns_monotonic_ids_and_the_log_bus() -> None:
    # The registry is the sole owner of the id sequence: ids increment from "1", each registered job
    # is wired to the registry's log bus, and it is then retrievable by that id.
    bus = InMemoryLogBus()
    reg = srv_state.JobRegistry(logbus=bus)
    first = reg.register(srv.Job(cmd=["x"]))
    second = reg.register(srv.Job(cmd=["y"]))
    assert (first.id, second.id) == ("1", "2")
    assert first.bus is bus
    assert reg.jobs["1"] is first


def test_job_registry_takes_its_ids_from_the_shared_draw() -> None:
    # Replicas share one counter in the store (BE-0521), so the registry never numbers on its own.
    draws: list[int] = []

    def draw(count: int) -> int:
        draws.append(count)
        return 40

    reg = srv_state.JobRegistry(logbus=InMemoryLogBus(), draw_ids=draw)
    assert reg.register(srv.Job(cmd=["x"])).id == "40"
    assert reg.reserve_ids(2) == ["40", "41"]
    assert draws == [1, 2]


def test_job_registry_counts_its_own_ids_when_there_is_no_store() -> None:
    reg = srv_state.JobRegistry(logbus=InMemoryLogBus(), draw_ids=lambda _count: None)
    assert reg.register(srv.Job(cmd=["x"])).id == "1"
    assert reg.register(srv.Job(cmd=["y"])).id == "2"


def test_job_registry_rejects_an_already_registered_job() -> None:
    # Registering a job that already has an id would orphan its earlier entry — guard against it.
    reg = srv_state.JobRegistry(logbus=InMemoryLogBus())
    job = reg.register(srv.Job(cmd=["x"]))
    with pytest.raises(ValueError, match="already registered"):
        reg.register(job)


def test_job_registry_caps_concurrency_globally() -> None:
    # The global cap rejects once the running count reaches it (BE-0051).
    reg = srv_state.JobRegistry(logbus=InMemoryLogBus())
    assert _admitted(reg, srv.Job(cmd=[]), max_concurrent=1)
    assert not _admitted(reg, srv.Job(cmd=[]), max_concurrent=1)


def test_job_registry_caps_concurrency_per_user() -> None:
    # The per-user cap is scoped to an identified actor; a different actor is unaffected (BE-0015 7c-3).
    reg = srv_state.JobRegistry(logbus=InMemoryLogBus())
    assert _admitted(reg, srv.Job(cmd=[], actor="alice"), max_concurrent_per_user=1)
    assert not _admitted(reg, srv.Job(cmd=[], actor="alice"), max_concurrent_per_user=1)
    assert _admitted(reg, srv.Job(cmd=[], actor="bob"), max_concurrent_per_user=1)


def test_job_registry_caps_concurrency_per_org() -> None:
    # The per-org cap is scoped to a job's org; a different org is unaffected (BE-0016 Tier B).
    reg = srv_state.JobRegistry(logbus=InMemoryLogBus())
    assert _admitted(reg, srv.Job(cmd=[], org="acme"), max_concurrent_per_org=1)
    assert not _admitted(reg, srv.Job(cmd=[], org="acme"), max_concurrent_per_org=1)
    assert _admitted(reg, srv.Job(cmd=[], org="globex"), max_concurrent_per_org=1)


def test_job_registry_puts_no_cap_of_its_own_on_batch_jobs() -> None:
    # The server-side device budget is gone (BE-0452): a Device Farm worker's `maxJobConcurrency`
    # bounds its own jobs, so the registry registers every batch job the other caps admit.
    from bajutsu.serve.batch_provider import BatchRequest

    request = BatchRequest(
        provider="devicefarm",
        scenario="scenarios/s.yaml",
        target="demo",
        config="bajutsu.config.yaml",
        platform="android",
        app_path="app.apk",
    )
    reg = srv_state.JobRegistry(logbus=InMemoryLogBus())
    assert _admitted(reg, srv.Job(batch=request))
    assert _admitted(reg, srv.Job(batch=request))


def test_job_registry_counts_only_running_jobs() -> None:
    # active_jobs and in_flight_by_org count only running jobs; a finished job drops out of both.
    reg = srv_state.JobRegistry(logbus=InMemoryLogBus())
    reg.register(srv.Job(cmd=[], org="acme"))
    reg.register(srv.Job(cmd=[], org="acme"))
    reg.register(srv.Job(cmd=[], org="beta"))
    reg.register(srv.Job(cmd=[], org="acme")).status = "done"
    assert reg.active_jobs() == 3
    assert reg.in_flight_by_org() == {"acme": 2, "beta": 1}


def test_job_registry_admits_a_job_under_an_id_it_reserved() -> None:
    """A group's ids are drawn before its store write, and its jobs enter after it (BE-0484)."""
    bus = InMemoryLogBus()
    reg = srv_state.JobRegistry(logbus=bus)
    assert reg.reserve_ids(2) == ["1", "2"]
    job = srv.Job(cmd=[], id="2")

    assert reg.admit(job) is job and job.bus is bus and reg.jobs["2"] is job
    assert reg.register(srv.Job(cmd=[])).id == "3"


def test_job_registry_counts_a_group_job_once_it_is_leased() -> None:
    """A queued group job holds no slot; the jobs table says which are leased (BE-0484)."""
    leased: dict[tuple[str, str | None], int] = {("acme", "alice"): 2}

    def registry() -> srv_state.JobRegistry:
        # A fresh one per probe: a job a cap holds would otherwise take the next probe's slot.
        reg = srv_state.JobRegistry(logbus=InMemoryLogBus(), leased_groups=lambda: dict(leased))
        for job_id in reg.reserve_ids(3):
            reg.admit(srv.Job(cmd=[], id=job_id, org="acme", actor="alice", group_id="g1"))
        reg.register(srv.Job(cmd=[], org="beta"))
        return reg

    reg = registry()
    assert reg.active_jobs() == 3
    assert reg.in_flight_by_org() == {"acme": 2, "beta": 1}
    assert not _admitted(registry(), srv.Job(cmd=[], org="acme"), max_concurrent_per_org=2)
    assert not _admitted(registry(), srv.Job(cmd=[], actor="alice"), max_concurrent_per_user=2)
    assert not _admitted(registry(), srv.Job(cmd=[]), max_concurrent=3)
    assert _admitted(registry(), srv.Job(cmd=[]), max_concurrent=4)


def test_job_registry_fails_a_registration_whose_lease_read_fails() -> None:
    def broken() -> dict[tuple[str, str | None], int]:
        raise RuntimeError("database is down")

    reg = srv_state.JobRegistry(logbus=InMemoryLogBus(), leased_groups=broken)

    with pytest.raises(RuntimeError, match="database is down"):
        _admitted(reg, srv.Job(cmd=[]), max_concurrent=1)


def _bundle(uploads_dir: Path, name: str) -> Upload:
    """An Upload backed by a real extraction dir under *uploads_dir* (BE-0073)."""
    d = uploads_dir / name
    d.mkdir(parents=True)
    cfg = d / "bajutsu.config.yaml"
    cfg.write_text("targets: {}\n", encoding="utf-8")
    return Upload(dir=d, config=cfg, filename=f"{name}.zip", sha256="x", size=1, org="default")


def test_bind_upload_points_config_and_cwd_at_the_bundle(tmp_path: Path) -> None:
    # Binding a bundle makes it the active config: `config`/`cwd` point into the extracted tree, so
    # the normal run/record/crawl flow resolves the bundle's relative paths (BE-0073).
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path, uploads_dir=uploads)
    up = _bundle(uploads, "u1")
    state.bind_upload(up, None)
    assert state.binding.upload is up
    assert state.binding.config == up.config and state.binding.cwd == up.root


def test_bind_upload_replaces_the_previous_bundle(tmp_path: Path) -> None:
    # Only one bundle is *bound* at a time, but binding a second no longer removes the first's
    # extraction dir (BE-0243): it is now a durable, sha256-keyed cache entry, independent of any
    # single bind, the same way binding a different Git source never sweeps the Git checkout cache.
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    state = srv.ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path, uploads_dir=uploads)
    first = _bundle(uploads, "first")
    state.bind_upload(first, None)
    second = _bundle(uploads, "second")
    state.bind_upload(second, None)
    assert state.binding.upload is second and first.dir.exists()
    assert second.dir.exists()


def test_binding_another_source_keeps_the_extraction_cache(tmp_path: Path) -> None:
    # Switching away from a bundle drops the *binding* — the bundle, its owner, and its cwd go with
    # the replaced value — but the extraction cache dir itself persists (BE-0243), ready for reuse.
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    picked = tmp_path / "next.config.yaml"
    picked.write_text("targets: {}\n", encoding="utf-8")
    state = srv.ServeState(
        runs_dir=tmp_path / "runs", cwd=tmp_path, uploads_dir=uploads, root=tmp_path
    )
    up = _bundle(uploads, "u1")
    state.bind_upload(up, None)

    assert ops.bind_config(state, "next.config.yaml")[1] == 200

    assert state.binding.upload is None and up.dir.exists()
    assert state.binding.cwd == picked.resolve().parent


class _CapturingProvider:
    """A batch provider that records the checkpoint it was handed and lands a passing run."""

    def __init__(self) -> None:
        self.checkpoint: Any = "unset"

    def submit(
        self,
        request: Any,
        *,
        work_dir: Path,
        dest: Path,
        checkpoint: Any = None,
        job_id: str = "",
        interrupt: Any = None,
        share: Any = None,
    ) -> Any:
        import json

        from bajutsu.common.cloud.devicefarm import verdict_from_manifest

        self.checkpoint = checkpoint
        run_dir = dest / "runs" / "20260101-1"
        run_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(
            json.dumps({"ok": True, "scenarios": [{"scenario": "alpha", "ok": True}]}),
            encoding="utf-8",
        )
        return verdict_from_manifest(dest)


def _batch_state(tmp_path: Path, provider: Any, **kwargs: Any) -> tuple[srv.ServeState, srv.Job]:
    from bajutsu.serve import batch_provider as bp

    scn_dir, cfg, runs = project(tmp_path)
    bp.register("fake", provider)
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, **kwargs)
    request = bp.BatchRequest(
        provider="fake",
        scenario="smoke.yaml",
        target="demo",
        config=str(cfg),
        platform="ios",
        app_path=str(tmp_path / "app.ipa"),
    )
    job = state.register(srv.Job(batch=request))
    return state, job


def test_batch_job_hands_the_provider_its_lease_checkpoint(tmp_path: Path) -> None:
    # A leased worker sets the job's checkpoint, its route to the server's stored ARN, so a poll
    # interrupted by a restart resumes the scheduled run rather than losing it (BE-0448).
    from bajutsu.serve import batch_provider as bp

    provider = _CapturingProvider()
    checkpoint = object()
    saved = dict(bp._PROVIDERS)
    try:
        state, job = _batch_state(tmp_path, provider)
        job.batch_checkpoint = checkpoint  # type: ignore[assignment]
        srv.run_job(state, job)
    finally:
        bp._PROVIDERS.clear()
        bp._PROVIDERS.update(saved)

    assert provider.checkpoint is checkpoint
    assert job.view()["ok"] is True


def test_batch_job_without_a_lease_has_no_checkpoint(tmp_path: Path) -> None:
    # A job nobody leased (`worker --once`) has no server to store an ARN on, so the checkpoint is
    # None and nothing is resumed across a restart (BE-0448).
    from bajutsu.serve import batch_provider as bp

    provider = _CapturingProvider()
    saved = dict(bp._PROVIDERS)
    try:
        state, job = _batch_state(tmp_path, provider)
        srv.run_job(state, job)
    finally:
        bp._PROVIDERS.clear()
        bp._PROVIDERS.update(saved)

    assert provider.checkpoint is None
    assert job.view()["ok"] is True


def test_batch_run_arn_persists_across_a_repository_reload(serve_engine: Any) -> None:
    # The scheduled run ARN persists in the jobs table, so a fresh repository over the same database
    # (a serve restart) still resolves it — the durable state resume relies on (BE-0336 Unit 5).
    from bajutsu.serve.server.db import SqlRepository
    from bajutsu.serve.server.models import Base

    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.enqueue_job("j1", "o", {}, capabilities=[])

    assert repo.load_batch_run_arn("j1") is None
    assert repo.lease_job("w1", []) is not None
    assert repo.save_batch_run_arn("j1", "arn:run/xyz", worker_id="w1") is True

    assert SqlRepository(engine).load_batch_run_arn("j1") == "arn:run/xyz"


def test_only_the_lease_holder_stores_a_batch_run_arn(serve_engine: Any) -> None:
    # A worker whose lease was reclaimed must not overwrite the run the job's next attempt resumes,
    # so the save is checked against the lease owner as the heartbeat is (BE-0448).
    from bajutsu.serve.server.db import SqlRepository
    from bajutsu.serve.server.models import Base

    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.enqueue_job("j1", "o", {}, capabilities=[])

    assert repo.save_batch_run_arn("j1", "arn:run/queued", worker_id="w1") is False
    assert repo.lease_job("w1", []) is not None
    assert repo.save_batch_run_arn("j1", "arn:run/stale", worker_id="w2") is False
    assert repo.save_batch_run_arn("gone", "arn:run/x", worker_id="w1") is False
    assert repo.load_batch_run_arn("j1") is None


# --- cooperative cancellation of a `run` job (BE-0370) ---


class _SignalProc:
    """A proc double that records *how* a cancel reached it.

    Deliberately carries no `pid`: `_terminate`'s group-wide `killpg` would otherwise resolve a real
    process group on the host, so today's kill path lands on `terminate()` here and is counted there.
    """

    def __init__(
        self,
        lines: list[str] | None = None,
        code: int = 0,
        wedged: bool = False,
        unkillable: bool = False,
    ) -> None:
        self.stdout: Any = iter(lines or [])
        self.returncode = code
        self.signals: list[int] = []
        self.terminated = 0
        self.killed = 0
        self.alive = True
        # A wedged run answers neither signal and never exits, so a bounded `wait` on it times out —
        # what the escalation's unwind window sees before it resorts to SIGKILL.
        self.wedged = wedged
        # A process stuck in the kernel outlives even SIGKILL; nothing serve can do ends it.
        self.unkillable = unkillable

    def send_signal(self, sig: int) -> None:
        self.signals.append(sig)

    def terminate(self) -> None:
        self.terminated += 1

    def kill(self) -> None:
        self.killed += 1
        if not self.unkillable:
            self.alive = False

    def poll(self) -> int | None:
        return None if self.alive else self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self.wedged and timeout is not None:
            raise subprocess.TimeoutExpired(cmd="x", timeout=timeout)
        self.alive = False
        return self.returncode


def _run_state(tmp_path: Path, proc: _SignalProc) -> srv.ServeState:
    scn_dir, cfg, runs = project(tmp_path)
    return srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=lambda _cmd, **_kw: proc,
    )


def test_cancelling_a_run_job_signals_the_leader_alone(tmp_path: Path) -> None:
    # The group also holds the backend driver the in-flight scenario is actuating through (a
    # Playwright browser, an `xcodebuild test`), so a group-wide kill would crash that scenario before
    # its next safe boundary — the abrupt failure BE-0370 removes.
    proc = _SignalProc(["step 0 ok\n"])
    state = _run_state(tmp_path, proc)
    job = state.register(srv.Job(cmd=["x"], graceful_cancel=True))
    assert srv_jobs._register_proc(job, proc, graceful=job.graceful_cancel)

    assert srv_jobs.cancel_job(job)

    assert proc.signals == [signal.SIGTERM]
    assert proc.terminated == 0  # today's kill path was not taken
    assert job.view()["cancelled"] is True


def test_cancelling_a_record_job_keeps_todays_kill(tmp_path: Path) -> None:
    # `record` / `crawl` produce no RunResult or manifest, so there is no verdict to preserve.
    proc = _SignalProc()
    state = _run_state(tmp_path, proc)
    job = state.register(srv.Job(cmd=["x"]))  # no `graceful_cancel`
    assert srv_jobs._register_proc(job, proc)

    assert srv_jobs.cancel_job(job)

    assert proc.signals == []
    assert proc.terminated == 1


def test_cancelling_a_run_jobs_build_phase_keeps_todays_kill(tmp_path: Path) -> None:
    # A `run` job declares the cooperative path, but its on-demand build subprocess is not the run:
    # `bajutsu run` has not started, so there is nothing to finish gracefully.
    proc = _SignalProc()
    state = _run_state(tmp_path, proc)
    job = state.register(srv.Job(cmd=["x"], build="make build", graceful_cancel=True))
    assert srv_jobs._register_proc(job, proc)  # the build registers without `graceful=`

    assert srv_jobs.cancel_job(job)

    assert proc.signals == []
    assert proc.terminated == 1


def test_a_wedged_run_is_killed_once_its_grace_window_expires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The bound runs off the request thread — `POST /api/jobs/{id}/cancel` returns as soon as the
    # signal is sent — and it has to end on SIGKILL: the run installed a SIGTERM handler that absorbs
    # a second signal, and a run wedged past executing Python never runs that handler at all, so
    # neither the leader-only signal nor the group-wide SIGTERM can be relied on to end it.
    monkeypatch.setenv("BAJUTSU_CANCEL_GRACE", "0.05")
    sigkilled = threading.Event()
    monkeypatch.setattr(srv_jobs, "_kill", lambda _proc: sigkilled.set())
    proc = _SignalProc(wedged=True)
    state = _run_state(tmp_path, proc)
    job = state.register(srv.Job(cmd=["x"], graceful_cancel=True))
    assert srv_jobs._register_proc(job, proc, graceful=True)

    srv_jobs.cancel_job(job)

    assert sigkilled.wait(10)
    # In order: the leader alone is asked to stop, then the group gets its SIGTERM (the pid-less
    # double resolves no process group, so `_terminate` falls back to the process itself), and only
    # then does the escalation reach SIGKILL.
    assert proc.signals == [signal.SIGTERM]
    assert proc.terminated == 1


def test_a_run_that_closed_itself_out_is_not_killed_afterwards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The escalation fires on a timer, so it can tick after a run has already finished writing its
    # manifest. It must find that run gone and leave it alone rather than signalling a reaped pid.
    monkeypatch.setenv("BAJUTSU_CANCEL_GRACE", "0.05")
    signalled = threading.Event()
    monkeypatch.setattr(srv_jobs, "_terminate", lambda _proc: signalled.set())
    monkeypatch.setattr(srv_jobs, "_kill", lambda _proc: signalled.set())
    proc = _SignalProc()
    state = _run_state(tmp_path, proc)
    job = state.register(srv.Job(cmd=["x"], graceful_cancel=True))
    assert srv_jobs._register_proc(job, proc, graceful=True)

    proc.wait()  # the run closed itself out before the cancel's window could expire
    srv_jobs.cancel_job(job)

    assert not signalled.wait(0.5)


def _cancel_mid_stream(job: srv.Job, lines: list[str]) -> Any:
    """Stream *lines*, cancelling *job* after the first one.

    The window this item covers starts once the run is registered and streaming: a cancel *before*
    `_register_proc` keeps today's immediate kill, so a test that sets `cancelled` up front would
    exercise that path instead of this one.
    """

    def stream() -> Any:
        yield lines[0]
        srv_jobs.cancel_job(job)
        yield from lines[1:]

    return stream()


def test_a_cooperatively_cancelled_run_is_recorded_as_a_failed_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The point of the whole item: the run still prints its `FAIL runs/<id>/manifest.json` line, so
    # `_persist_run` learns the run id and records the attempt instead of persisting nothing.
    monkeypatch.setenv(
        "BAJUTSU_CANCEL_GRACE", "600"
    )  # the escalation must not fire during the test
    proc = _SignalProc(code=1)
    state = _run_state(tmp_path, proc)
    job = state.register(srv.Job(cmd=["x"], graceful_cancel=True))
    proc.stdout = _cancel_mid_stream(
        job, ["scenario 1/2 cancelled\n", "FAIL  runs/20260610-9/manifest.json\n"]
    )

    srv.run_job(state, job)

    v = job.view()
    assert v["runId"] == "20260610-9"  # the id `_persist_run` records the run under
    assert v["status"] == "done" and v["ok"] is False
    assert proc.signals == [signal.SIGTERM] and proc.terminated == 0


def test_a_graceful_cancel_sweeps_the_process_group_after_the_leader_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A driver child that outlived the runner's own teardown would otherwise be orphaned on the serve
    # host. The group is read while the leader is alive, since its pid can be reused once reaped.
    monkeypatch.setenv("BAJUTSU_CANCEL_GRACE", "600")
    swept: list[int | None] = []
    monkeypatch.setattr(srv_jobs, "_pgid_of", lambda _proc: 4242)
    monkeypatch.setattr(srv_jobs, "_sweep_group", swept.append)
    proc = _SignalProc(code=1)
    state = _run_state(tmp_path, proc)
    job = state.register(srv.Job(cmd=["x"], graceful_cancel=True))
    proc.stdout = _cancel_mid_stream(
        job, ["scenario 1/2 cancelled\n", "FAIL  runs/20260610-9/manifest.json\n"]
    )

    srv.run_job(state, job)

    assert swept == [4242]


def test_an_ordinary_run_never_sweeps_the_process_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    swept: list[int | None] = []
    monkeypatch.setattr(srv_jobs, "_pgid_of", lambda _proc: 4242)
    monkeypatch.setattr(srv_jobs, "_sweep_group", swept.append)
    proc = _SignalProc(["PASS  runs/20260610-9/manifest.json\n"])
    state = _run_state(tmp_path, proc)
    job = state.register(srv.Job(cmd=["x"], graceful_cancel=True))

    srv.run_job(state, job)

    assert swept == []  # nothing was cancelled, so the group is left alone


def test_the_grace_window_reaches_the_spawned_run(monkeypatch: pytest.MonkeyPatch) -> None:
    # The run's own internal deadline is bound to the window serve is waiting out, so the two can
    # never race each other into killing the run before its manifest is written.
    monkeypatch.setenv("BAJUTSU_CANCEL_GRACE", "45")
    env = srv_jobs._spawn_env(srv.Job(cmd=["x"], graceful_cancel=True))
    assert env["BAJUTSU_CANCEL_GRACE"] == "45"


def test_only_a_cooperative_job_is_told_the_grace_window(monkeypatch: pytest.MonkeyPatch) -> None:
    # A `record` / `crawl` spawn installs no handler, so naming a window for it would describe a bound
    # nothing enforces.
    monkeypatch.delenv("BAJUTSU_CANCEL_GRACE", raising=False)
    assert "BAJUTSU_CANCEL_GRACE" not in srv_jobs._spawn_env(srv.Job(cmd=["x"]))
    assert "BAJUTSU_CANCEL_GRACE" in srv_jobs._spawn_env(srv.Job(cmd=["x"], graceful_cancel=True))


def test_sweeping_an_unknown_process_group_is_a_no_op() -> None:
    srv_jobs._sweep_group(None)  # a proc double with no readable pid must not raise


def test_the_build_phase_of_a_run_job_registers_as_uncancellable(tmp_path: Path) -> None:
    # `_build_app` runs before `bajutsu run` exists, so its subprocess installs no SIGTERM handler.
    # Registering it as cooperative would add the whole grace window to every cancelled build before
    # the kill it needs, so the build phase must register plainly even on a `graceful_cancel` job.
    scn_dir, cfg, runs = project(tmp_path)
    proc = _SignalProc(["compiling\n"])
    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=lambda _cmd, **_kw: proc,
    )
    job = state.register(
        srv.Job(cmd=["x"], app_path="Demo.app", build="make build", graceful_cancel=True)
    )

    assert srv_jobs._build_app(state, job)
    assert job.proc_graceful is False

    srv_jobs.cancel_job(job)

    assert proc.signals == []  # today's kill, not the cooperative request
    assert proc.terminated == 1


def test_escalating_a_run_that_dies_on_sigkill_reports_no_further_fault(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # `kill` only queues the signal, so reading `poll()` straight afterwards says nothing about
    # whether it worked. Concluding a fault from that read would report an unkillable job on every
    # escalation that in fact succeeded.
    proc = _SignalProc(wedged=True)  # ignores the SIGTERM stage, so the escalation reaches SIGKILL
    with caplog.at_level(logging.WARNING, logger="bajutsu.serve.jobs"):
        srv_jobs._escalate(proc)
    assert proc.killed == 1
    assert "stuck in the kernel" not in caplog.text


def test_escalating_a_run_that_outlives_sigkill_says_so(caplog: pytest.LogCaptureFixture) -> None:
    # The one incident this disclosure exists for: a job the Web UI can never end, which otherwise
    # leaves no trace but a job that never finishes.
    proc = _SignalProc(wedged=True, unkillable=True)
    with caplog.at_level(logging.WARNING, logger="bajutsu.serve.jobs"):
        srv_jobs._escalate(proc)
    assert proc.killed == 1
    assert "stuck in the kernel" in caplog.text


def test_land_batch_run_leaves_an_unsafe_run_id_unlanded(tmp_path: Path) -> None:
    # A remote run id that is not one safe path segment must never be moved under runs_root.
    import json

    from bajutsu.serve.jobs import _land_batch_run

    download = tmp_path / "download"
    bad = download / "runs" / "not a safe id"
    bad.mkdir(parents=True)
    (bad / "manifest.json").write_text(json.dumps({"ok": True, "scenarios": []}), encoding="utf-8")
    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    assert _land_batch_run(download, runs_root) is None
    assert list(runs_root.iterdir()) == []


def test_cancelling_a_finished_job_changes_nothing() -> None:
    from bajutsu.serve import jobs

    job = srv.Job(cmd=["x"])
    job.status = "done"

    assert jobs.cancel_job(job) is False
    assert job.cancelled is False


def test_build_app_terminates_process_on_decode_error(tmp_path: Path) -> None:
    # A UnicodeDecodeError is a ValueError, not an OSError; it must not orphan the child.
    scn_dir, cfg, runs = project(tmp_path)
    terminated: list[bool] = []

    class _Proc:
        returncode = 1

        @property
        def stdout(self):
            def _boom() -> Iterator[str]:
                yield "compiling…\n"
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

            return _boom()

        def wait(self) -> None:
            pass

        def terminate(self) -> None:
            terminated.append(True)

    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=lambda *_a, **_kw: _Proc(),
    )
    job = state.register(srv.Job(cmd=["run"], app_path="Missing.app", build="make build"))
    srv.run_job(state, job)
    assert terminated
    assert any("reading the build's output failed" in line for line in job.lines)
    assert job.view()["status"] == "done"


def test_build_output_with_an_invalid_utf8_byte_is_replaced_not_fatal(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    script = tmp_path / "build.sh"
    script.write_text("#!/bin/sh\nprintf 'ok\\n\\377bad\\n'\n")
    script.chmod(0o755)
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    job = state.register(srv.Job(cmd=["x"], app_path="Missing.app", build=str(script)))
    assert srv_jobs._build_app(state, job)
    assert any("bad" in line for line in job.lines)


def test_run_job_terminates_process_on_decode_error(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    terminated: list[bool] = []

    class _Proc:
        returncode = 1

        @property
        def stdout(self):
            def _boom() -> Iterator[str]:
                yield "line 1\n"
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

            return _boom()

        def wait(self) -> None:
            pass

        def terminate(self) -> None:
            terminated.append(True)

    state = srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        cwd=tmp_path,
        popen=lambda *_a, **_kw: _Proc(),
    )
    job = state.register(srv.Job(cmd=["run"]))
    srv.run_job(state, job)
    assert terminated, "run process was not terminated after a decode error"
    assert any("reading the job's output failed" in line for line in job.lines)
    assert job.view()["status"] == "done"


def test_run_output_with_an_invalid_utf8_byte_is_replaced_not_fatal(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    script = tmp_path / "run.sh"
    script.write_text("#!/bin/sh\nprintf 'ok\\n\\377bad\\n'\n")
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    job = state.register(srv.Job(cmd=["/bin/sh", str(script)]))
    srv.run_job(state, job)
    assert any("bad" in line for line in job.lines)
    assert job.exit_code == 0
