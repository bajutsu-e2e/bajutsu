"""A config alone binds, and a job that reads a missing leg is refused (BE-0552).

The bind records no readiness: `missing` is derived from the config on each request, so the compose
reply, `/api/compose/current`, `/api/targets`, and the dispatch gate read one source. Direct
operation calls; no Simulator.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from _fakes.stores import FakeObjectStore

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.operations.composition import materialize_composition, place_overrides
from bajutsu.serve.upload_artifacts import artifact_store_key

_CONFIG = (
    b"targets:\n"
    b"  ios:\n"
    b"    platform: ios\n"
    b"    subject: {id: com.example.demo, path: ./build/Demo.app}\n"
    b"    paths: {scenarios: ./scenarios}\n"
)
_BUILT_CONFIG = (
    b"targets:\n"
    b"  ios:\n"
    b"    platform: ios\n"
    b"    subject: {id: com.example.demo, path: ./build/Demo.app, build: 'make app'}\n"
    b"    paths: {scenarios: ./scenarios}\n"
)
_SCENARIO = b"- name: a\n  steps: []\n"


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _state(tmp_path: Path, *, hosted: bool = False) -> srv.ServeState:
    state = srv.ServeState(
        runs_dir=tmp_path / "runs",
        cwd=tmp_path,
        root=tmp_path,
        uploads_dir=tmp_path / "uploads",
    )
    if hosted:
        state.repository = MagicMock()
        state.object_store = FakeObjectStore()
    return state


def _store(state: srv.ServeState, tmp_path: Path, kind: str, blob: bytes) -> str:
    sha = hashlib.sha256(blob).hexdigest()
    src = tmp_path / f"{kind}.blob"
    src.write_bytes(blob)
    ops.bind_artifact(state, kind, src, sha256=sha)  # type: ignore[arg-type]
    return sha


def _bind(state: srv.ServeState, tmp_path: Path, config: bytes = _CONFIG, **legs: str) -> Any:
    sha = _store(state, tmp_path, "config", config)
    payload, status = ops.bind_composition(state, {"config": sha, **legs})
    assert status == 200, payload
    return payload


def test_compose_binds_a_config_alone_and_lists_the_missing_legs(tmp_path: Path) -> None:
    payload = _bind(_state(tmp_path), tmp_path)
    assert payload["targets"] == ["ios"]
    assert payload["missing"] == [
        {"target": "ios", "leg": "scenarios"},
        {"target": "ios", "leg": "binary"},
    ]


def test_a_complete_composition_reports_nothing_missing(tmp_path: Path) -> None:
    state = _state(tmp_path)
    scenarios = _store(state, tmp_path, "scenarios", _zip({"scenarios/a.yaml": _SCENARIO}))
    binary = _store(state, tmp_path, "binary", _zip({"Info.plist": b"x"}))
    assert _bind(state, tmp_path, scenarios=scenarios, binary=binary)["missing"] == []


def test_supplying_a_leg_later_is_a_new_composition_and_the_old_one_stays(tmp_path: Path) -> None:
    state = _state(tmp_path)
    _bind(state, tmp_path)
    first = state.binding.upload
    assert first is not None
    scenarios = _store(state, tmp_path, "scenarios", _zip({"scenarios/a.yaml": _SCENARIO}))
    later = _bind(state, tmp_path, scenarios=scenarios)
    assert later["missing"] == [{"target": "ios", "leg": "binary"}]
    assert state.binding.upload is not None and state.binding.upload.sha256 != first.sha256
    assert first.dir.is_dir()


def test_compose_current_and_targets_report_the_gap(tmp_path: Path) -> None:
    state = _state(tmp_path)
    _bind(state, tmp_path)
    current, _ = ops.compose_current(state)
    assert [row["leg"] for row in current["missing"]] == ["scenarios", "binary"]
    targets, _ = ops.list_targets_payload(state)
    assert targets[0]["missing"] == ["scenarios", "binary"]
    assert (
        targets[0]["blocked"]["run"]
        == "target 'ios' needs a scenarios artifact and a binary artifact"
    )
    assert targets[0]["blocked"]["triage"] == "target 'ios' needs a scenarios artifact"
    assert targets[0]["blocked"]["record"] == "target 'ios' needs a binary artifact"
    assert "digest" not in str(targets) and "sha" not in str(targets)


def test_targets_carry_no_gap_keys_for_a_complete_bind(tmp_path: Path) -> None:
    state = _state(tmp_path)
    scenarios = _store(state, tmp_path, "scenarios", _zip({"scenarios/a.yaml": _SCENARIO}))
    binary = _store(state, tmp_path, "binary", _zip({"Info.plist": b"x"}))
    _bind(state, tmp_path, scenarios=scenarios, binary=binary)
    assert ops.list_targets_payload(state)[0] == [{"name": "ios", "backend": "ios"}]


def test_run_is_refused_naming_the_missing_legs(tmp_path: Path) -> None:
    state = _state(tmp_path)
    _bind(state, tmp_path)
    payload, status = ops.start_run(state, {"target": "ios", "scenario": "a.yaml"})
    assert status == 400
    assert payload["error"] == "target 'ios' needs a scenarios artifact and a binary artifact"
    assert not state.jobs


def test_record_and_crawl_need_the_binary_alone(tmp_path: Path) -> None:
    state = _state(tmp_path)
    _bind(state, tmp_path)
    for start, body in (
        (ops.start_record, {"target": "ios", "goal": "log in"}),
        (ops.start_crawl, {"target": "ios"}),
    ):
        payload, status = start(state, body)
        assert (status, payload["error"]) == (400, "target 'ios' needs a binary artifact")
    assert not state.jobs


def test_triage_needs_scenarios_and_never_a_binary(tmp_path: Path) -> None:
    state = _state(tmp_path)
    binary = _store(state, tmp_path, "binary", _zip({"Info.plist": b"x"}))
    _bind(state, tmp_path, binary=binary)
    payload, status = ops.start_triage(
        state, {"target": "ios", "scenario": "a.yaml", "runId": "r1"}
    )
    assert (status, payload["error"]) == (400, "target 'ios' needs a scenarios artifact")


def test_triage_passes_the_gate_when_only_the_binary_is_missing(tmp_path: Path) -> None:
    state = _state(tmp_path)
    scenarios = _store(state, tmp_path, "scenarios", _zip({"scenarios/a.yaml": _SCENARIO}))
    _bind(state, tmp_path, scenarios=scenarios)
    payload, _ = ops.start_triage(state, {"target": "ios", "scenario": "a.yaml", "runId": "r1"})
    assert "needs a" not in str(payload.get("error", ""))


def test_run_set_is_refused_and_the_build_exemption_does_not_reach_it(tmp_path: Path) -> None:
    state = _state(tmp_path, hosted=True)
    scenarios = _store(state, tmp_path, "scenarios", _zip({"scenarios/a.yaml": _SCENARIO}))
    _bind(state, tmp_path, _BUILT_CONFIG, scenarios=scenarios)
    payload, status = ops.start_run_set(state, {"target": "ios"})
    assert (status, payload["error"]) == (400, "target 'ios' needs a binary artifact")


def test_subject_build_waives_the_binary_for_a_single_run_record_and_crawl(tmp_path: Path) -> None:
    state = _state(tmp_path)
    scenarios = _store(state, tmp_path, "scenarios", _zip({"scenarios/a.yaml": _SCENARIO}))
    _bind(state, tmp_path, _BUILT_CONFIG, scenarios=scenarios)
    for start, body in (
        (ops.start_run, {"target": "ios", "scenario": "a.yaml"}),
        (ops.start_record, {"target": "ios", "goal": "log in"}),
        (ops.start_crawl, {"target": "ios"}),
    ):
        payload, status = start(state, body)
        assert status == 200, payload


def test_a_job_scoped_override_fills_the_missing_leg(tmp_path: Path) -> None:
    state = _state(tmp_path, hosted=True)
    binary = _zip({"Info.plist": b"x"})
    scenarios = _zip({"scenarios/a.yaml": _SCENARIO})
    store = state.object_store
    assert isinstance(store, FakeObjectStore)
    shas = {}
    for kind, blob in (("binary", binary), ("scenarios", scenarios)):
        shas[kind] = hashlib.sha256(blob).hexdigest()
        store.objects[artifact_store_key("", "default", kind, shas[kind])] = blob  # type: ignore[arg-type]
    _bind(state, tmp_path)
    body = {
        "target": "ios",
        "scenario": "a.yaml",
        "binaryArtifact": shas["binary"],
        "scenariosArtifact": shas["scenarios"],
    }
    payload, status = ops.start_run(state, body)
    assert "needs a" not in str(payload.get("error", "")), payload
    # One override alone leaves the other leg missing.
    payload, status = ops.start_run(state, {**body, "scenariosArtifact": None})
    assert (status, payload["error"]) == (400, "target 'ios' needs a scenarios artifact")


def test_overrides_place_into_directories_a_config_only_tree_never_created(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_bytes(_CONFIG)
    root = materialize_composition(
        config, None, None, compositions_dir=tmp_path / "compositions", composition_id="c1"
    )
    assert not (root / "scenarios").exists() and not (root / "build").exists()
    binary = tmp_path / "app.zip"
    binary.write_bytes(_zip({"Info.plist": b"x"}))
    scenarios = tmp_path / "scn.zip"
    scenarios.write_bytes(_zip({"scenarios/a.yaml": _SCENARIO}))
    place_overrides(root, "ios", binary=binary, scenarios=scenarios)
    assert (root / "scenarios" / "a.yaml").is_file()
    assert (root / "build" / "Demo.app" / "Info.plist").is_file()


@pytest.mark.parametrize("kind", ["run", "record", "crawl", "run-set", "triage"])
def test_a_bundle_or_file_bind_never_reports_a_gap(tmp_path: Path, kind: str) -> None:
    from bajutsu.serve.operations.missing_legs import refusal

    (tmp_path / "bajutsu.config.yaml").write_bytes(_CONFIG)
    state = srv.ServeState(
        runs_dir=tmp_path / "runs", config=tmp_path / "bajutsu.config.yaml", cwd=tmp_path
    )
    assert refusal(state.binding, "ios", kind) is None


def test_an_unreadable_bound_config_refuses_instead_of_passing_the_gate(tmp_path: Path) -> None:
    state = _state(tmp_path)
    _bind(state, tmp_path)
    assert state.binding.config is not None
    state.binding.config.write_text("targets: [not, a, mapping", encoding="utf-8")
    payload, status = ops.start_crawl(state, {"target": "ios"})
    assert status == 400
    assert "unreadable" in payload["error"]


def test_a_scenario_authored_into_the_dir_fills_the_scenarios_leg(tmp_path: Path) -> None:
    # `record` passes the gate with no scenarios artifact and writes into the target's dir; the run
    # that follows must read that file instead of being refused forever.
    state = _state(tmp_path)
    binary = _store(state, tmp_path, "binary", _zip({"Info.plist": b"x"}))
    _bind(state, tmp_path, binary=binary)
    assert state.binding.upload is not None
    assert ops.list_targets_payload(state)[0][0]["missing"] == ["scenarios"]
    scenarios = state.binding.upload.dir / "scenarios"
    scenarios.mkdir()
    (scenarios / "authored.yaml").write_bytes(_SCENARIO)
    payload, _ = ops.start_run(state, {"target": "ios", "scenario": "authored.yaml"})
    assert "needs a" not in str(payload.get("error", "")), payload
    assert ops.list_targets_payload(state)[0] == [{"name": "ios", "backend": "ios"}]


def test_the_report_and_the_gate_agree_on_an_unreadable_config(tmp_path: Path) -> None:
    from bajutsu.serve.operations.missing_legs import JOB_LEGS, read_gaps, refusal, target_report

    state = _state(tmp_path)
    _bind(state, tmp_path)
    assert state.binding.config is not None
    state.binding.config.write_text("targets: [not, a, mapping", encoding="utf-8")
    # An unparseable config lists no target at all, so no control has a job to offer.
    assert ops.list_targets_payload(state)[0] == []
    report = target_report(state.binding, "ios", read_gaps(state.binding))
    assert "missing" not in report
    assert report["blocked"] == {kind: refusal(state.binding, "ios", kind) for kind in JOB_LEGS}
