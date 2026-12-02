"""Tests for composing a stored artifact triple into the active config (bajutsu serve, BE-0268).

`POST /api/compose` assembles a `(config, scenarios, binary)` triple from artifacts already uploaded
through `POST /api/artifacts/*` and binds the composed tree as the active config — the compose
picker's server side, and the combination matrix's cheap path (a new cell is a new triple over
stored artifacts, never a fresh upload). These exercise the wire path against a real
ThreadingHTTPServer plus one direct-call provenance check, no Simulator needed."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any

from _shared import _post, _serve, fake_popen

from bajutsu import serve as srv
from bajutsu.serve import operations as ops

_FULL_CONFIG = (
    b"targets:\n"
    b"  demo:\n"
    b"    platform: ios\n"
    b"    subject: {id: com.example.demo, path: ./build/Demo.app}\n"
    b"    paths: {scenarios: ./scenarios}\n"
)
_SCENARIOS_ONLY_CONFIG = (
    b"targets:\n"
    b"  demo:\n"
    b"    platform: ios\n"
    b"    subject: {id: com.example.demo}\n"
    b"    paths: {scenarios: ./scenarios}\n"
)


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _scenarios_zip() -> bytes:
    return _zip({"scenarios/smoke.yaml": b"- name: a\n  steps: []\n"})


def _app_zip() -> bytes:
    return _zip({"Info.plist": b"<plist/>", "Demo": b"\x7fELF"})


def _state(tmp_path: Path) -> srv.ServeState:
    runs = tmp_path / "runs"
    runs.mkdir(exist_ok=True)
    return srv.ServeState(
        runs_dir=runs,
        cwd=tmp_path,
        root=tmp_path,
        uploads_dir=tmp_path / "uploads",
        popen=fake_popen(["PASS  runs/up-1/manifest.json\n"]),
    )


def _post_bytes(port: int, path: str, data: bytes) -> Any:
    import json
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers={"Content-Type": "application/octet-stream"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def test_compose_binds_a_stored_triple_as_the_active_config(tmp_path: Path) -> None:
    # No object store: the artifacts land in the local cache on upload, and compose resolves them
    # straight from there — the plain `make serve` case.
    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _FULL_CONFIG)["sha256"]
        scenarios_sha = _post_bytes(port, "/api/artifacts/scenarios", _scenarios_zip())["sha256"]
        binary_sha = _post_bytes(port, "/api/artifacts/binary", _app_zip())["sha256"]
        status, resp = _post(
            port,
            "/api/compose",
            {"config": config_sha, "scenarios": scenarios_sha, "binary": binary_sha},
        )
        assert status == 200 and resp["ok"] is True
        assert resp["targets"] == ["demo"]
        assert resp["source"]["kind"] == "upload"
        assert resp["source"]["artifacts"] == {
            "config": config_sha,
            "scenarios": scenarios_sha,
            "binary": binary_sha,
        }
        # The bound config is the one written into the composed tree, not the raw artifact blob.
        assert Path(resp["config"]).name == "bajutsu.config.yaml"
        assert Path(resp["config"]).read_bytes() == _FULL_CONFIG
    finally:
        server.shutdown()
        server.server_close()


def test_compose_needs_only_the_legs_the_config_references(tmp_path: Path) -> None:
    # A scenarios-only config composes from config + scenarios alone; no binary leg required.
    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _SCENARIOS_ONLY_CONFIG)["sha256"]
        scenarios_sha = _post_bytes(port, "/api/artifacts/scenarios", _scenarios_zip())["sha256"]
        status, resp = _post(
            port, "/api/compose", {"config": config_sha, "scenarios": scenarios_sha}
        )
        assert status == 200 and resp["targets"] == ["demo"]
        assert "binary" not in resp["source"]["artifacts"]
    finally:
        server.shutdown()
        server.server_close()


def test_compose_accepts_a_single_yaml_scenarios_artifact(tmp_path: Path) -> None:
    # The scenarios drop zone takes a single .yaml, not only a .zip: the server writes it into the
    # config's scenarios dir (named from scenariosName, normalized to .yaml) and binds the triple.
    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _SCENARIOS_ONLY_CONFIG)["sha256"]
        yaml_blob = b"- name: smoke\n  steps: []\n"
        scenarios_sha = _post_bytes(port, "/api/artifacts/scenarios", yaml_blob)["sha256"]
        status, resp = _post(
            port,
            "/api/compose",
            {"config": config_sha, "scenarios": scenarios_sha, "scenariosName": "smoke.yml"},
        )
        assert status == 200 and resp["targets"] == ["demo"]
        assert (Path(resp["config"]).parent / "scenarios" / "smoke.yaml").is_file()
    finally:
        server.shutdown()
        server.server_close()


def test_compose_ignores_scenarios_name_for_a_zip_artifact(tmp_path: Path) -> None:
    # A zip's name is irrelevant to the composed tree (materialize_composition content-sniffs it), so
    # supplying scenariosName for a zip must NOT fragment the compose cache: the same triple with and
    # without the name composes to the same tree. Enforced server-side, not just by the UI's gate.
    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _SCENARIOS_ONLY_CONFIG)["sha256"]
        scenarios_sha = _post_bytes(port, "/api/artifacts/scenarios", _scenarios_zip())["sha256"]
        _, without = _post(port, "/api/compose", {"config": config_sha, "scenarios": scenarios_sha})
        _, with_name = _post(
            port,
            "/api/compose",
            {"config": config_sha, "scenarios": scenarios_sha, "scenariosName": "irrelevant.yml"},
        )
        assert without["config"] == with_name["config"]  # one composition, name ignored for a zip
    finally:
        server.shutdown()
        server.server_close()


def test_compose_swapping_one_leg_is_a_new_triple_not_a_new_upload(tmp_path: Path) -> None:
    # The combination matrix: two scenario sets against one config compose into two distinct trees,
    # each a fresh triple over already-stored artifacts — no re-upload of the shared config.
    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _SCENARIOS_ONLY_CONFIG)["sha256"]
        a_sha = _post_bytes(port, "/api/artifacts/scenarios", _scenarios_zip())["sha256"]
        b_sha = _post_bytes(
            port, "/api/artifacts/scenarios", _zip({"scenarios/other.yaml": b"- name: b\n"})
        )["sha256"]
        _, resp_a = _post(port, "/api/compose", {"config": config_sha, "scenarios": a_sha})
        _, resp_b = _post(port, "/api/compose", {"config": config_sha, "scenarios": b_sha})
        assert resp_a["config"] != resp_b["config"]  # distinct composed trees
    finally:
        server.shutdown()
        server.server_close()


def test_compose_rejects_a_missing_config_leg(tmp_path: Path) -> None:
    server, port = _serve(_state(tmp_path))
    try:
        status, resp = _post(port, "/api/compose", {"scenarios": hashlib.sha256(b"x").hexdigest()})
        assert status == 400 and "config" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def test_compose_rejects_a_malformed_config_sha(tmp_path: Path) -> None:
    server, port = _serve(_state(tmp_path))
    try:
        status, resp = _post(port, "/api/compose", {"config": "not-a-sha"})
        assert status == 400 and "error" in resp
    finally:
        server.shutdown()
        server.server_close()


def test_compose_404s_when_a_leg_was_never_stored(tmp_path: Path) -> None:
    # A well-formed sha for a leg that was never uploaded (and no object store to fetch it from) is
    # a clean 404, not a crash — the `_fetch_artifact` no-object-store miss path.
    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _SCENARIOS_ONLY_CONFIG)["sha256"]
        absent = hashlib.sha256(b"never uploaded").hexdigest()
        status, resp = _post(port, "/api/compose", {"config": config_sha, "scenarios": absent})
        assert status == 404 and "not available" in resp["error"]
    finally:
        server.shutdown()
        server.server_close()


def _store_artifact(state: srv.ServeState, tmp_path: Path, kind: str, blob: bytes) -> str:
    sha = hashlib.sha256(blob).hexdigest()
    src = tmp_path / f"{kind}.blob"
    src.write_bytes(blob)
    ops.bind_artifact(state, kind, src, sha256=sha)  # type: ignore[arg-type]
    return sha


def test_composed_bind_records_triple_sha_provenance(tmp_path: Path) -> None:
    # A composed bind's manifest provenance reports `compositionId` + one `<kind>Sha` per supplied
    # artifact, never a single top-level `sha256` that would falsely imply one verifiable hash.
    state = _state(tmp_path)
    config_sha = _store_artifact(state, tmp_path, "config", _FULL_CONFIG)
    scenarios_sha = _store_artifact(state, tmp_path, "scenarios", _scenarios_zip())
    binary_sha = _store_artifact(state, tmp_path, "binary", _app_zip())
    _, status = ops.bind_composition(
        state, {"config": config_sha, "scenarios": scenarios_sha, "binary": binary_sha}
    )
    assert status == 200
    assert state.binding.upload is not None
    prov = state.binding.upload.provenance
    assert prov["compositionId"] == state.binding.upload.sha256
    assert prov["configSha"] == config_sha
    assert prov["scenariosSha"] == scenarios_sha
    assert prov["binarySha"] == binary_sha
    assert "sha256" not in prov


def test_a_composed_binds_job_carries_its_per_leg_shas_to_the_worker(tmp_path: Path) -> None:
    """A job dispatched off a composed bind carries the triple, not a single-zip reference.

    Every other test of this seam hand-writes the spec, so nothing else reaches `Upload.worker_ref`'s
    composed branch from a real bind. That branch failing open is silent and total: `_bundle_urls`
    would take the single-zip path and sign `uploads/<compositionId>.zip`, a key BE-0268 never
    writes, so every run off a composed bundle would fail with `bundle unavailable` — with the gate
    still green. The `scenarios_filename` assertion covers the other half, since composing against a
    display default instead of the name the bind used builds a different tree under the same id.
    """
    state = _state(tmp_path)
    config_sha = _store_artifact(state, tmp_path, "config", _SCENARIOS_ONLY_CONFIG)
    scenarios_sha = _store_artifact(state, tmp_path, "scenarios", b"- name: login\n  steps: []\n")

    _, status = ops.bind_composition(
        state,
        {"config": config_sha, "scenarios": scenarios_sha, "scenariosName": "login.yml"},
    )
    assert status == 200
    assert state.binding.upload is not None

    payload, status = ops.start_run(state, {"target": "demo", "scenario": "login.yaml"})
    assert status == 200, payload

    assert state.jobs[payload["jobId"]].bundle == {
        "id": state.binding.upload.sha256,  # the composition key, not any one file's digest
        "artifacts": {"config": config_sha, "scenarios": scenarios_sha},
        "scenarios_filename": "login.yml",  # what the bind composed with, not a picker default
    }


def test_composed_bind_does_not_seed_the_orgs_it_declares(tmp_path: Path) -> None:
    # A compose binds artifacts uploaded over the API, so its config's content is not the operator's
    # — the same trust line BE-0121 draws for that file's `build:`. Seeding from it would write rows
    # deciding who may sign in, and those rows outlive the bind: rebinding away would no longer
    # revoke the grant. Only `serve()`'s launch config seeds, into an empty table (BE-0375).
    from sqlalchemy import create_engine

    from bajutsu.serve.orgs import orgs_from_db
    from bajutsu.serve.server.db import SqlRepository
    from bajutsu.serve.server.models import Base

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    state = _state(tmp_path)
    state.repository = SqlRepository(engine)
    config = _FULL_CONFIG + b"orgs:\n  acme:\n    members: [alice]\n    targets: [demo]\n"
    _, status = ops.bind_composition(
        state,
        {
            "config": _store_artifact(state, tmp_path, "config", config),
            "scenarios": _store_artifact(state, tmp_path, "scenarios", _scenarios_zip()),
            "binary": _store_artifact(state, tmp_path, "binary", _app_zip()),
        },
    )
    assert status == 200
    assert orgs_from_db(state.repository) == {}


def test_compose_current_empty_when_nothing_composed_is_bound(tmp_path: Path) -> None:
    # No config / a non-composed bind: 200 with an empty seed so the UI treats "nothing to inherit"
    # as a normal empty response, never a 404.
    from _shared import _get_json

    server, port = _serve(_state(tmp_path))
    try:
        assert _get_json(port, "/api/compose/current") == {"artifacts": {}, "missing": []}
    finally:
        server.shutdown()
        server.server_close()


def test_compose_current_returns_the_active_composed_legs(tmp_path: Path) -> None:
    # After a successful compose, the resume seed exposes each supplied leg's sha + display name.
    from _shared import _get_json

    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _FULL_CONFIG)["sha256"]
        scenarios_sha = _post_bytes(port, "/api/artifacts/scenarios", _scenarios_zip())["sha256"]
        binary_sha = _post_bytes(port, "/api/artifacts/binary", _app_zip())["sha256"]
        status, _ = _post(
            port,
            "/api/compose",
            {
                "config": config_sha,
                "scenarios": scenarios_sha,
                "binary": binary_sha,
                "filename": "bajutsu.config.yaml",
            },
        )
        assert status == 200
        seed = _get_json(port, "/api/compose/current")
        assert seed["artifacts"] == {
            "config": {"sha256": config_sha, "filename": "bajutsu.config.yaml"},
            "scenarios": {"sha256": scenarios_sha, "filename": "scenarios.zip"},
            "binary": {"sha256": binary_sha, "filename": "binary"},
        }
    finally:
        server.shutdown()
        server.server_close()


def test_compose_current_empty_for_another_orgs_bind(tmp_path: Path) -> None:
    # Org tenancy: a composed bind belonging to a different org is invisible to the caller.
    state = _state(tmp_path)
    config_sha = _store_artifact(state, tmp_path, "config", _SCENARIOS_ONLY_CONFIG)
    scenarios_sha = _store_artifact(state, tmp_path, "scenarios", _scenarios_zip())
    _, status = ops.bind_composition(
        state, {"config": config_sha, "scenarios": scenarios_sha, "filename": "cfg.yaml"}
    )
    assert status == 200 and state.binding.upload is not None
    state.binding.upload.org = "other-org"
    body, code = ops.compose_current(state)
    assert code == 200 and body == {"artifacts": {}, "missing": []}


def test_compose_overwrite_one_leg_over_inherited_triple(tmp_path: Path) -> None:
    # Incremental resume: re-compose with the same config/scenarios shas and a new binary — the
    # combination matrix's cheap path, which the UI builds from GET /api/compose/current + one new
    # upload. POST /api/compose still receives a complete explicit body (no server-side fill).
    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _FULL_CONFIG)["sha256"]
        scenarios_sha = _post_bytes(port, "/api/artifacts/scenarios", _scenarios_zip())["sha256"]
        binary_a = _post_bytes(port, "/api/artifacts/binary", _app_zip())["sha256"]
        status, resp_a = _post(
            port,
            "/api/compose",
            {"config": config_sha, "scenarios": scenarios_sha, "binary": binary_a},
        )
        assert status == 200
        binary_b = _post_bytes(
            port, "/api/artifacts/binary", _zip({"Info.plist": b"<plist/>", "Demo": b"\x7fELF-v2"})
        )["sha256"]
        status, resp_b = _post(
            port,
            "/api/compose",
            {"config": config_sha, "scenarios": scenarios_sha, "binary": binary_b},
        )
        assert status == 200
        assert resp_a["config"] != resp_b["config"]
        assert resp_b["source"]["artifacts"] == {
            "config": config_sha,
            "scenarios": scenarios_sha,
            "binary": binary_b,
        }
    finally:
        server.shutdown()
        server.server_close()


def test_compose_does_not_fill_omitted_legs_from_the_live_bind(tmp_path: Path) -> None:
    # POST /api/compose is a pure function of its body: omitting binary while a richer composition
    # is bound must not silently keep the old binary sha (directive 2). A scenarios-only config
    # composes without binary, so the new bind's artifact map matches the request alone.
    from _shared import _get_json

    server, port = _serve(_state(tmp_path))
    try:
        full_sha = _post_bytes(port, "/api/artifacts/config", _FULL_CONFIG)["sha256"]
        scenarios_only_sha = _post_bytes(port, "/api/artifacts/config", _SCENARIOS_ONLY_CONFIG)[
            "sha256"
        ]
        scenarios_sha = _post_bytes(port, "/api/artifacts/scenarios", _scenarios_zip())["sha256"]
        binary_sha = _post_bytes(port, "/api/artifacts/binary", _app_zip())["sha256"]
        status, _ = _post(
            port,
            "/api/compose",
            {"config": full_sha, "scenarios": scenarios_sha, "binary": binary_sha},
        )
        assert status == 200
        status, resp = _post(
            port, "/api/compose", {"config": scenarios_only_sha, "scenarios": scenarios_sha}
        )
        assert status == 200
        assert resp["source"]["artifacts"] == {
            "config": scenarios_only_sha,
            "scenarios": scenarios_sha,
        }
        assert "binary" not in resp["source"]["artifacts"]
        seed = _get_json(port, "/api/compose/current")
        assert "binary" not in seed["artifacts"]
        assert seed["artifacts"]["config"]["sha256"] == scenarios_only_sha
    finally:
        server.shutdown()
        server.server_close()


def test_compose_records_scenarios_name_for_single_yaml_resume(tmp_path: Path) -> None:
    # A single-YAML scenarios leg salts the composition cache key with scenariosName — the resume
    # seed must surface that name so a later Compose & load can replay the same body.
    from _shared import _get_json

    server, port = _serve(_state(tmp_path))
    try:
        config_sha = _post_bytes(port, "/api/artifacts/config", _SCENARIOS_ONLY_CONFIG)["sha256"]
        scenarios_sha = _post_bytes(
            port, "/api/artifacts/scenarios", b"- name: smoke\n  steps: []\n"
        )["sha256"]
        status, _ = _post(
            port,
            "/api/compose",
            {
                "config": config_sha,
                "scenarios": scenarios_sha,
                "filename": "cfg.yaml",
                "scenariosName": "smoke.yaml",
            },
        )
        assert status == 200
        seed = _get_json(port, "/api/compose/current")
        assert seed["artifacts"]["scenarios"] == {
            "sha256": scenarios_sha,
            "filename": "smoke.yaml",
        }
    finally:
        server.shutdown()
        server.server_close()
