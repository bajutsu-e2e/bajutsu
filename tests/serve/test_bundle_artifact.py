"""Tests for a CI dispatch off an uploaded project bundle named per request (BE-0530).

A `bundle` artifact is stored without binding anything, and a `run` or `run-set` naming it by
`bundleArtifact` resolves its config, scenarios, and routing against that bundle alone — on a
deployment whose fallback holds no config at all, as a multi-org one started without `--config`
does. Covered over a recording executor and an in-memory object store, with no worker or device.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from _fakes.stores import FakeObjectStore
from _shared import queue_repository

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.operations.upload import bundle_presence, named_bundle
from bajutsu.serve.server.object_store import upload_store_key
from bajutsu.serve.server.scenarios import (
    LocalTreeScenarioStorage,
    ObjectScenarioStorage,
    StorageScenarioStore,
)
from bajutsu.serve.state import ConfigBinding
from bajutsu.serve.upload_artifacts import artifact_store_key

_CONFIG = (
    "targets:\n"
    "  demo:\n"
    "    platform: ios\n"
    "    subject: {id: com.example.demo, path: ./build/Demo.app}\n"
    "    paths: {scenarios: ./scenarios}\n"
    "  web:\n"
    "    platform: web\n"
    "    subject: {url: 'http://localhost'}\n"
    "    paths: {scenarios: ./web-scenarios}\n"
)
_SCENARIO = "- name: a\n  steps:\n    - tap: { id: x }\n"
_MACHINE_ORG = "acme"


def _bundle(*, config: str = _CONFIG, app: bool = True) -> bytes:
    entries = {
        "bajutsu.config.yaml": config,
        "scenarios/smoke.yaml": _SCENARIO,
        "scenarios/other.yaml": _SCENARIO,
        "web-scenarios/w.yaml": _SCENARIO,
    }
    if app:
        # A simulator `.app` is a directory, so the app check must accept one.
        entries["build/Demo.app/Info.plist"] = "plist"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


class _Recorder:
    def __init__(self) -> None:
        self.jobs: list[srv.Job] = []

    def dispatch(self, state: srv.ServeState, job: srv.Job) -> None:
        self.jobs.append(job)


def _hosted(tmp_path: Path) -> tuple[srv.ServeState, FakeObjectStore]:
    """A multi-org deployment started with no `--config`: the fallback binding holds nothing."""
    state = srv.ServeState(
        runs_dir=tmp_path / "runs",
        cwd=tmp_path,
        uploads_dir=tmp_path / "uploads",
        executor=_Recorder(),
        repository=queue_repository(),
    )
    store = FakeObjectStore()
    state.object_store = store
    return state, store


def _upload(state: srv.ServeState, tmp_path: Path, blob: bytes, org: str = _MACHINE_ORG) -> str:
    path = tmp_path / "upload.zip"
    path.write_bytes(blob)
    sha = hashlib.sha256(blob).hexdigest()
    resp, code = ops.store_bundle_artifact(state, path, sha256=sha, machine_org=org)
    assert code == 200, resp
    return sha


def _run(state: srv.ServeState, **body: Any) -> tuple[Any, int]:
    return ops.start_run(
        state, {"scenario": "smoke.yaml", "target": "demo", **body}, machine_org=_MACHINE_ORG
    )


def _run_set(state: srv.ServeState, **body: Any) -> tuple[Any, int]:
    return ops.start_run_set(state, {"target": "demo", **body}, machine_org=_MACHINE_ORG)


def _pinned(state: srv.ServeState, sha: str) -> ConfigBinding:
    upload, err = named_bundle(state, _MACHINE_ORG, sha)
    assert upload is not None, err
    return ConfigBinding(config=upload.config, cwd=upload.root, upload=upload, org=_MACHINE_ORG)


def _jobs(state: srv.ServeState) -> list[srv.Job]:
    return sorted(state.jobs.values(), key=lambda j: int(j.id))


def _last(state: srv.ServeState) -> srv.Job:
    assert isinstance(state.executor, _Recorder)
    return state.executor.jobs[-1]


# --- unit 1: a store-only bundle artifact -----------------------------------------------------


def test_storing_a_bundle_answers_like_the_other_kinds(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    blob = _bundle()
    path = tmp_path / "b.zip"
    path.write_bytes(blob)
    sha = hashlib.sha256(blob).hexdigest()
    resp, code = ops.store_bundle_artifact(state, path, sha256=sha, machine_org=_MACHINE_ORG)
    assert code == 200
    assert resp == {"ok": True, "kind": "bundle", "sha256": sha, "size": len(blob)}


def test_a_stored_bundle_binds_nothing_and_remembers_nothing(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    _upload(state, tmp_path, _bundle())
    assert state.binding_for(None, _MACHINE_ORG).config is None
    assert not state.bindings
    assert state.repository is not None
    record = state.repository.get_org(_MACHINE_ORG)
    assert record is None or record.config_source is None


def test_a_stored_bundle_lands_under_the_upload_key_every_worker_fetches(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    blob = _bundle()
    sha = _upload(state, tmp_path, blob)
    assert store.objects[upload_store_key("", _MACHINE_ORG, sha)] == blob


def test_a_bundle_without_a_config_is_refused(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("scenarios/smoke.yaml", _SCENARIO)
    path = tmp_path / "b.zip"
    path.write_bytes(buf.getvalue())
    resp, code = ops.store_bundle_artifact(
        state, path, sha256=hashlib.sha256(buf.getvalue()).hexdigest(), machine_org=_MACHINE_ORG
    )
    assert code == 400
    assert "error" in resp
    assert not store.objects


def test_the_exists_probe_answers_for_a_bundle(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    sha = hashlib.sha256(_bundle()).hexdigest()
    probe = ops.artifact_exists(state, "bundle", sha, machine_org=_MACHINE_ORG)
    assert probe == ({"exists": False}, 200)
    _upload(state, tmp_path, _bundle())
    assert ops.artifact_exists(state, "bundle", sha, machine_org=_MACHINE_ORG) == (
        {"exists": True},
        200,
    )
    # Another org's identical upload is not this org's.
    assert ops.artifact_exists(state, "bundle", sha, machine_org="other") == (
        {"exists": False},
        200,
    )


def test_the_exists_probe_reads_the_extraction_cache_without_a_store(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    state.object_store = None
    sha = _upload(state, tmp_path, _bundle())
    assert ops.artifact_exists(state, "bundle", sha, machine_org=_MACHINE_ORG) == (
        {"exists": True},
        200,
    )


def test_a_store_write_that_fails_refuses_the_upload(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    store.fail_with = RuntimeError("503 slow down")
    blob = _bundle()
    path = tmp_path / "b.zip"
    path.write_bytes(blob)
    resp, code = ops.store_bundle_artifact(
        state, path, sha256=hashlib.sha256(blob).hexdigest(), machine_org=_MACHINE_ORG
    )
    assert code == 400
    assert "could not persist" in resp["error"]


def test_the_exists_probe_is_a_miss_without_a_store_or_a_cached_bundle(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    state.object_store = None
    _upload(state, tmp_path, _bundle())
    assert bundle_presence(state, _MACHINE_ORG, "b" * 64) is False


def test_the_store_answers_whatever_the_cache_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle())

    def denied(self: Path) -> Any:
        raise PermissionError(self)

    monkeypatch.setattr(Path, "iterdir", denied)
    assert bundle_presence(state, _MACHINE_ORG, sha) is True
    state.object_store = None
    assert bundle_presence(state, _MACHINE_ORG, sha) is None


def test_a_failed_store_write_leaves_no_probe_hit(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    store.fail_with = RuntimeError("503")
    blob = _bundle()
    path = tmp_path / "b.zip"
    path.write_bytes(blob)
    sha = hashlib.sha256(blob).hexdigest()
    _resp, code = ops.store_bundle_artifact(state, path, sha256=sha, machine_org=_MACHINE_ORG)
    assert code == 400
    store.fail_with = None
    assert ops.artifact_exists(state, "bundle", sha, machine_org=_MACHINE_ORG) == (
        {"exists": False},
        200,
    )
    assert _run(state, bundleArtifact=sha)[1] == 400


def test_a_stored_zip_that_fails_validation_refuses_the_run(tmp_path: Path) -> None:
    # Bytes in the store under the bundle key that are no valid bundle: a corrupt or foreign write.
    state, store = _hosted(tmp_path)
    blob = b"not a zip"
    sha = hashlib.sha256(blob).hexdigest()
    store.objects[upload_store_key("", _MACHINE_ORG, sha)] = blob
    resp, code = _run(state, bundleArtifact=sha)
    assert code == 400
    assert "invalid bundle" in resp["error"]


def test_a_bundle_is_never_confused_with_a_per_kind_artifact(tmp_path: Path) -> None:
    # The per-kind key and the bundle key differ, so a `binary` of the same bytes is no bundle.
    state, store = _hosted(tmp_path)
    blob = _bundle()
    sha = hashlib.sha256(blob).hexdigest()
    store.objects[artifact_store_key("", _MACHINE_ORG, "binary", sha)] = blob
    assert ops.artifact_exists(state, "bundle", sha, machine_org=_MACHINE_ORG) == (
        {"exists": False},
        200,
    )


# --- unit 2: bundleArtifact on run ------------------------------------------------------------


def test_without_a_bundle_the_empty_fallback_still_refuses(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    resp, code = _run(state)
    assert code == 400
    assert resp["error"] == "open a config first"


def test_a_run_dispatches_against_the_named_bundle(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle())
    resp, code = _run(state, bundleArtifact=sha)
    assert code == 200, resp
    job = _last(state)
    assert job.bundle == {"id": sha, "artifacts": None, "scenarios_filename": None}
    assert job.config_source == "uploaded"
    assert job.org == _MACHINE_ORG
    assert job.provenance == {"source": "bundleArtifact", "sha256": sha}
    # The request bound nothing: the fallback and every session slot stay as they were.
    assert state.binding_for(None, _MACHINE_ORG).config is None
    assert not state.bindings


def test_a_run_reads_the_bundle_through_the_hosted_scenario_store(tmp_path: Path) -> None:
    # The hosted store asks `targets_for` which apps exist and reads the bound tree, so both must see
    # the pinned bundle; against the empty fallback the target would have no scenarios dir at all.
    state, store = _hosted(tmp_path)
    state.scenarios = StorageScenarioStore(
        LocalTreeScenarioStorage(
            state,
            ObjectScenarioStorage(store, lambda session, org: state.targets_for(org, session)),
        )
    )
    sha = _upload(state, tmp_path, _bundle())
    resp, code = _run(state, bundleArtifact=sha)
    assert code == 200, resp
    job = _last(state)
    assert job.materials["scenarios/smoke.yaml"] == _SCENARIO
    assert job.bundle is not None and job.bundle["id"] == sha
    resp, code = _run_set(state, bundleArtifact=sha)
    assert code == 200, resp


def test_a_run_resolves_a_bundle_fetched_from_the_store(tmp_path: Path) -> None:
    # Another replica stored it: this one holds no extraction yet, so it fetches the zip.
    state, store = _hosted(tmp_path)
    blob = _bundle()
    sha = hashlib.sha256(blob).hexdigest()
    store.objects[upload_store_key("", _MACHINE_ORG, sha)] = blob
    _resp, code = _run(state, bundleArtifact=sha)
    assert code == 200


@pytest.mark.parametrize("digest", ["not-hex", "A" * 64, 7])
def test_a_malformed_bundle_digest_is_refused(tmp_path: Path, digest: object) -> None:
    state, _ = _hosted(tmp_path)
    resp, code = _run(state, bundleArtifact=digest)
    assert code == 400
    assert "bundleArtifact" in resp["error"]


def test_an_unknown_bundle_is_refused(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    resp, code = _run(state, bundleArtifact="b" * 64)
    assert code == 400
    assert "not stored" in resp["error"]


def test_another_orgs_bundle_never_resolves(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle(), org="other")
    resp, code = _run(state, bundleArtifact=sha)
    assert code == 400
    assert "not stored" in resp["error"]


def test_a_store_that_cannot_answer_is_a_retryable_error(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    store.fail_with = RuntimeError("503 slow down")
    _resp, code = _run(state, bundleArtifact="b" * 64)
    assert code == 503


def test_a_scenarios_override_beside_a_bundle_is_refused(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle())
    scenarios = b"zip"
    scn_sha = hashlib.sha256(scenarios).hexdigest()
    store.objects[artifact_store_key("", _MACHINE_ORG, "scenarios", scn_sha)] = scenarios
    resp, code = _run(state, bundleArtifact=sha, scenariosArtifact=scn_sha)
    assert code == 400
    assert "scenariosArtifact" in resp["error"]
    assert not _jobs(state)


def test_a_device_target_with_no_app_in_the_bundle_is_refused(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle(app=False))
    resp, code = _run(state, bundleArtifact=sha)
    assert code == 400
    assert "subject.path" in resp["error"]


def test_a_run_may_build_the_app_a_bundle_left_out_but_a_run_set_may_not(tmp_path: Path) -> None:
    config = _CONFIG.replace(
        "    subject: {id: com.example.demo, path: ./build/Demo.app}\n",
        "    subject: {id: com.example.demo, path: ./build/Demo.app, build: 'make app'}\n",
    )
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle(config=config, app=False))
    assert _run(state, bundleArtifact=sha)[1] == 200
    resp, code = _run_set(state, bundleArtifact=sha)
    assert code == 400
    assert "subject.path" in resp["error"]


def test_a_binary_override_supplies_the_app_a_bundle_left_out(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle(app=False))
    binary = b"app"
    bin_sha = hashlib.sha256(binary).hexdigest()
    store.objects[artifact_store_key("", _MACHINE_ORG, "binary", bin_sha)] = binary
    resp, code = _run(state, bundleArtifact=sha, binaryArtifact=bin_sha)
    assert code == 200, resp
    job = _last(state)
    assert job.overrides is not None and job.overrides.binary == bin_sha
    assert job.provenance == {
        "source": "bundleArtifact",
        "sha256": sha,
        "binaryArtifact": bin_sha,
    }


def test_a_web_target_installs_nothing_and_needs_no_app(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle(app=False))
    _resp, code = ops.start_run(
        state,
        {"scenario": "w.yaml", "target": "web", "bundleArtifact": sha},
        machine_org=_MACHINE_ORG,
    )
    assert code == 200


def test_a_bundles_targets_belong_to_the_org_that_stored_it(tmp_path: Path) -> None:
    # As for a bound upload (BE-0375), the binding's org owns every target, whatever `orgs:` says:
    # the org boundary is the store key, which another org's request never resolves.
    state, _ = _hosted(tmp_path)
    config = _CONFIG + "orgs:\n  other:\n    targets: [demo]\n"
    sha = _upload(state, tmp_path, _bundle(config=config))
    assert state.targets_for(_MACHINE_ORG) == []
    with state.pinned_binding(_pinned(state, sha)):
        assert sorted(state.targets_for(_MACHINE_ORG)) == ["demo", "web"]
        # Another org's request never reads the pin.
        assert state.targets_for("other") == []
    resp, code = _run(state, bundleArtifact=sha)
    assert code == 200, resp


def test_a_pin_ends_with_its_request(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle())
    with state.pinned_binding(_pinned(state, sha)):
        assert state.binding_for("s-1", _MACHINE_ORG).origin == "request"
    assert state.binding_for("s-1", _MACHINE_ORG).config is None


# --- unit 2: bundleArtifact on run-set --------------------------------------------------------


def test_a_run_set_fans_out_the_bundles_scenarios(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle())
    resp, code = _run_set(state, bundleArtifact=sha)
    assert code == 200, resp
    jobs = _jobs(state)
    assert sorted(j.intent.scenario for j in jobs if j.intent is not None) == [
        "scenarios/other.yaml",
        "scenarios/smoke.yaml",
    ]
    for job in jobs:
        assert job.bundle is not None and job.bundle["id"] == sha
        assert job.provenance == {"source": "bundleArtifact", "sha256": sha}
    assert state.binding_for(None, _MACHINE_ORG).config is None


def test_a_run_set_takes_a_binary_override_beside_a_bundle(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle(app=False))
    binary = b"app"
    bin_sha = hashlib.sha256(binary).hexdigest()
    store.objects[artifact_store_key("", _MACHINE_ORG, "binary", bin_sha)] = binary
    resp, code = _run_set(state, bundleArtifact=sha, binaryArtifact=bin_sha)
    assert code == 200, resp
    for job in _jobs(state):
        assert job.overrides is not None and job.overrides.binary == bin_sha
        assert job.provenance is not None and job.provenance["binaryArtifact"] == bin_sha


def test_a_run_set_without_a_bundle_still_refuses_either_override(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(_CONFIG, encoding="utf-8")
    state.binding = ConfigBinding(config=cfg, cwd=tmp_path)
    for field in ("binaryArtifact", "scenariosArtifact"):
        resp, code = _run_set(state, **{field: "b" * 64})
        assert code == 400
        assert field in resp["error"]
    # Only the binary is lifted by a bundle, so only its refusal offers one as the way out.
    resp, _ = _run_set(state, scenariosArtifact="b" * 64)
    assert "bundleArtifact" not in resp["error"]


def test_a_run_set_refuses_a_scenarios_override_beside_a_bundle(tmp_path: Path) -> None:
    state, _ = _hosted(tmp_path)
    sha = _upload(state, tmp_path, _bundle())
    resp, code = _run_set(state, bundleArtifact=sha, scenariosArtifact="b" * 64)
    assert code == 400
    assert "scenariosArtifact" in resp["error"]


def test_a_reused_group_key_with_another_bundle_or_binary_conflicts(tmp_path: Path) -> None:
    state, store = _hosted(tmp_path)
    first = _upload(state, tmp_path, _bundle())
    second = _upload(state, tmp_path, _bundle(config=_CONFIG + "# changed\n"))
    binary = b"app"
    bin_sha = hashlib.sha256(binary).hexdigest()
    store.objects[artifact_store_key("", _MACHINE_ORG, "binary", bin_sha)] = binary
    key = "gha/1/1"
    _resp, code = _run_set(state, bundleArtifact=first, groupKey=key)
    assert code == 200
    # The same request again is a retry, answered with the group it made.
    _resp, code = _run_set(state, bundleArtifact=first, groupKey=key)
    assert code == 200
    _resp, code = _run_set(state, bundleArtifact=second, groupKey=key)
    assert code == 409
    _resp, code = _run_set(state, bundleArtifact=first, binaryArtifact=bin_sha, groupKey=key)
    assert code == 409
