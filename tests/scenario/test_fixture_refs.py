"""Fixture refs of the `http` step's `bodyFile` and `multipart` (BE-0535 unit 1).

The loader resolves each ref against the file that holds the step, keeps it inside the suite root,
and requires a readable file, all before a run starts. The resolved path stays private, so the
serialized scenario and its fingerprint carry the authored ref alone.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from bajutsu.common.config import load_config_file, resolve
from bajutsu.common.orchestrator.substitution import _interp_step
from bajutsu.common.report.manifest import run_provenance
from bajutsu.common.scenario import (
    HttpRequest,
    Scenario,
    Step,
    dump_scenario_file,
    load_expanded_scenarios,
)
from bajutsu.common.scenario.fixture_refs import (
    copy_fixture_state,
    fixture_digests,
    holds_fixture_ref,
    resolve_step_fixtures,
)

_URL = "https://api.example.test/v1/upload"


def _write(path: Path, text: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


def _scenario(tmp_path: Path, body: str, *, name: str = "s.yaml") -> Path:
    """A scenario file holding the one scenario *body* writes at the top level."""
    lines = body.splitlines()
    item = "\n".join(["- " + lines[0], *("  " + line for line in lines[1:])])
    return _write(tmp_path / "scenarios" / name, item + "\n")


def _load(path: Path) -> list[Scenario]:
    return load_expanded_scenarios(path, root=path.parent, config_dir=path.parent.parent)


def _upload(ref: str) -> str:
    return f"{{ http: {{ method: POST, url: '{_URL}', bodyFile: '{ref}' }} }}"


# --- the model's load checks ---


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"body": "x", "bodyFile": "a.bin"}, "at most one of"),
        ({"bodyFile": "a.bin", "multipart": [{"name": "f", "file": "a.bin"}]}, "at most one of"),
        ({"multipart": [{"name": "f"}]}, "exactly one of value, file"),
        ({"multipart": [{"name": "f", "value": "v", "file": "a.bin"}]}, "exactly one of"),
        ({"multipart": [{"name": "f", "value": "v", "filename": "x.txt"}]}, "value part"),
        (
            {"multipart": [{"name": "f", "value": "v"}], "headers": {"content-TYPE": "text/x"}},
            "own Content-Type",
        ),
        (
            {"method": "GET", "bodyFile": "a.bin", "status": 200, "timeout": 5},
            "upload is sent once",
        ),
        (
            {
                "method": "GET",
                "status": 200,
                "timeout": 5,
                "multipart": [{"name": "a", "value": "b"}],
            },
            "upload is sent once",
        ),
    ],
)
def test_the_model_refuses_a_malformed_upload(data: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        HttpRequest.model_validate({"method": "POST", "url": _URL, **data})


def test_a_body_file_beside_its_own_content_type_header_loads() -> None:
    http = HttpRequest.model_validate(
        {
            "method": "POST",
            "url": _URL,
            "bodyFile": "a.wav",
            "headers": {"Content-Type": "audio/wav"},
        }
    )
    assert http.fixture_refs() == ["a.wav"] and http.sends_files


# --- resolution and containment ---


def test_a_body_file_resolves_beside_the_scenario_and_serializes_as_authored(
    tmp_path: Path,
) -> None:
    fixture = _write(tmp_path / "scenarios" / "fixtures" / "a.bin", b"\x00\x01")
    path = _scenario(tmp_path, f"name: up\nsteps:\n  - {_upload('fixtures/a.bin')}\n")
    [s] = _load(path)
    http = s.steps[0].http
    assert http is not None and http.resolved_body_file == fixture.resolve()
    dumped = dump_scenario_file([s])
    assert "fixtures/a.bin" in dumped and str(tmp_path) not in dumped


@pytest.mark.parametrize("ref", ["../outside.bin", "/etc/hosts"])
def test_a_ref_leaving_the_suite_root_fails_to_load(tmp_path: Path, ref: str) -> None:
    _write(tmp_path / "outside.bin", b"x")
    path = _scenario(tmp_path, f"name: up\nsteps:\n  - {_upload(ref)}\n")
    with pytest.raises(ValueError, match="outside the suite root"):
        _load(path)


def test_a_symlink_out_of_the_root_fails_and_one_inside_loads(tmp_path: Path) -> None:
    outside = _write(tmp_path / "secret.bin", b"x")
    inside = _write(tmp_path / "scenarios" / "real.bin", b"y")
    (tmp_path / "scenarios" / "out.bin").symlink_to(outside)
    (tmp_path / "scenarios" / "in.bin").symlink_to(inside)
    with pytest.raises(ValueError, match="outside the suite root"):
        _load(_scenario(tmp_path, f"name: up\nsteps:\n  - {_upload('out.bin')}\n"))
    [s] = _load(_scenario(tmp_path, f"name: up\nsteps:\n  - {_upload('in.bin')}\n", name="b.yaml"))
    assert s.steps[0].http is not None and s.steps[0].http.resolved_body_file == inside.resolve()


def test_a_missing_fixture_fails_to_load_naming_only_the_ref(tmp_path: Path) -> None:
    path = _scenario(tmp_path, f"name: up\nsteps:\n  - {_upload('nope.bin')}\n")
    with pytest.raises(ValueError, match=r"'nope\.bin' does not name a readable file") as info:
        _load(path)
    assert str(tmp_path) not in str(info.value)


def test_a_directory_is_not_a_fixture(tmp_path: Path) -> None:
    (tmp_path / "scenarios" / "dir").mkdir(parents=True)
    with pytest.raises(ValueError, match="readable file"):
        _load(_scenario(tmp_path, f"name: up\nsteps:\n  - {_upload('dir')}\n"))


def test_a_surviving_token_in_a_ref_fails_to_load(tmp_path: Path) -> None:
    path = _scenario(tmp_path, f"name: up\nsteps:\n  - {_upload('${vars.f}')}\n")
    with pytest.raises(ValueError, match="holds a"):
        _load(path)


def test_a_row_token_substitutes_before_the_ref_resolves(tmp_path: Path) -> None:
    _write(tmp_path / "scenarios" / "a.bin", b"a")
    _write(tmp_path / "scenarios" / "b.bin", b"b")
    path = _scenario(
        tmp_path,
        f"name: up\ndata: [{{ f: a.bin }}, {{ f: b.bin }}]\nsteps:\n  - {_upload('${row.f}')}\n",
    )
    rows = _load(path)
    assert [r.steps[0].http.resolved_body_file.name for r in rows if r.steps[0].http] == [  # type: ignore[union-attr]
        "a.bin",
        "b.bin",
    ]


def test_a_params_token_in_a_use_component_resolves_beside_the_scenario(tmp_path: Path) -> None:
    fixture = _write(tmp_path / "scenarios" / "a.bin", b"a")
    _write(
        tmp_path / "components" / "upload.yaml",
        f"params: [f]\nsteps:\n  - {_upload('${params.f}')}\n",
    )
    path = _scenario(
        tmp_path,
        "name: up\nsteps:\n  - use: { component: ../components/upload.yaml, with: { f: a.bin } }\n",
    )
    [s] = _load(path)
    assert s.steps[0].http is not None and s.steps[0].http.resolved_body_file == fixture.resolve()


def test_refs_in_every_step_list_and_nested_body_are_contained(tmp_path: Path) -> None:
    _write(tmp_path / "scenarios" / "a.bin", b"a")
    good, bad = _upload("a.bin"), _upload("../x.bin")
    _write(tmp_path / "x.bin", b"x")
    shapes = [
        "setup:\n  - {u}\nsteps:\n  - tap: {{ id: a }}\n",
        "steps:\n  - if: {{ condition: {{ exists: {{ id: a }} }}, then: [ {u} ] }}\n",
        "steps:\n  - tap: {{ id: a }}\ncleanup:\n  - on: always\n    steps: [ {u} ]\n",
        (
            "steps:\n  - tap: {{ id: a }}\ninterrupts:\n  - condition: {{ exists: {{ id: b }} }}\n"
            "    steps: [ {u} ]\n"
        ),
    ]
    for i, shape in enumerate(shapes):
        [s] = _load(_scenario(tmp_path, "name: up\n" + shape.format(u=good), name=f"g{i}.yaml"))
        assert fixture_digests([s]) == [("a.bin", "sha256:" + hashlib.sha256(b"a").hexdigest())]
        with pytest.raises(ValueError, match="outside the suite root"):
            _load(_scenario(tmp_path, "name: up\n" + shape.format(u=bad), name=f"b{i}.yaml"))


def test_a_multipart_file_part_resolves_and_a_value_part_needs_no_file(tmp_path: Path) -> None:
    _write(tmp_path / "scenarios" / "doc.pdf", b"%PDF")
    path = _scenario(
        tmp_path,
        "name: up\nsteps:\n  - http:\n      method: POST\n      url: " + _URL + "\n"
        "      multipart:\n        - { name: file, file: doc.pdf }\n"
        "        - { name: title, value: sample }\n",
    )
    [s] = _load(path)
    assert s.steps[0].http is not None and s.steps[0].http.multipart is not None
    file_part, value_part = s.steps[0].http.multipart
    assert file_part.resolved_file is not None and value_part.resolved_file is None


# --- hooks.use component files and config hooks ---


def test_a_scenario_hooks_use_step_resolves_beside_the_component_file(tmp_path: Path) -> None:
    fixture = _write(tmp_path / "scenarios" / "hooks" / "seed.bin", b"s")
    _write(
        tmp_path / "scenarios" / "hooks" / "seed.hook.yaml",
        f"setup:\n  - {_upload('seed.bin')}\n",
    )
    path = _scenario(
        tmp_path,
        "name: up\nhooks:\n  use: [{ hook: ./hooks/seed.hook.yaml }]\nsteps:\n  - tap: { id: a }\n",
    )
    [s] = _load(path)
    http = s.setup[0].http
    assert http is not None and http.resolved_body_file == fixture.resolve()


def test_a_hooks_use_row_token_resolves_beside_the_component_file(tmp_path: Path) -> None:
    _write(tmp_path / "scenarios" / "hooks" / "a.bin", b"a")
    _write(
        tmp_path / "scenarios" / "hooks" / "seed.hook.yaml",
        f"setup:\n  - {_upload('${row.f}')}\n",
    )
    path = _scenario(
        tmp_path,
        "name: up\ndata: [{ f: a.bin }]\nhooks:\n  use: [{ hook: ./hooks/seed.hook.yaml }]\n"
        "steps:\n  - tap: { id: a }\n",
    )
    [row] = _load(path)
    http = row.setup[0].http
    assert http is not None and http.resolved_body_file is not None
    assert http.resolved_body_file.parent.name == "hooks"


def test_a_config_hook_fixture_resolves_beside_the_config(tmp_path: Path) -> None:
    fixture = _write(tmp_path / "seed.bin", b"s")
    config = _write(
        tmp_path / "bajutsu.config.yaml",
        "targets:\n  web:\n    platform: web\n    subject: { url: 'http://127.0.0.1:1/' }\n"
        f"    hooks:\n      setup:\n        - {_upload('seed.bin')}\n",
    )
    eff = resolve(load_config_file(config), "web")
    http = eff.run_defaults.setup[0].http
    assert http is not None and http.resolved_body_file == fixture.resolve()


def test_a_config_hook_fixture_outside_the_config_dir_fails(tmp_path: Path) -> None:
    _write(tmp_path / "seed.bin", b"s")
    config = _write(
        tmp_path / "cfg" / "bajutsu.config.yaml",
        "targets:\n  web:\n    platform: web\n    subject: { url: 'http://127.0.0.1:1/' }\n"
        f"    hooks:\n      setup:\n        - {_upload('../seed.bin')}\n",
    )
    with pytest.raises(ValueError, match="outside the suite root"):
        load_config_file(config)


def test_a_config_hooks_use_fixture_resolves_beside_the_component(tmp_path: Path) -> None:
    fixture = _write(tmp_path / "hooks" / "seed.bin", b"s")
    _write(tmp_path / "hooks" / "seed.hook.yaml", f"setup:\n  - {_upload('seed.bin')}\n")
    config = _write(
        tmp_path / "bajutsu.config.yaml",
        "targets:\n  web:\n    platform: web\n    subject: { url: 'http://127.0.0.1:1/' }\n"
        "    hooks:\n      use: [{ hook: ./hooks/seed.hook.yaml }]\n",
    )
    eff = resolve(load_config_file(config), "web")
    http = eff.run_defaults.setup[0].http
    assert http is not None and http.resolved_body_file == fixture.resolve()


# --- the rebuild a substitution makes ---


def test_a_substitution_keeps_the_resolved_paths_at_every_depth(tmp_path: Path) -> None:
    _write(tmp_path / "scenarios" / "a.bin", b"a")
    path = _scenario(
        tmp_path,
        "name: up\nsteps:\n  - if:\n      condition: { exists: { id: '${vars.x}' } }\n"
        f"      then:\n        - http: {{ method: POST, url: '{_URL}/${{secrets.k}}', "
        "multipart: [{ name: f, file: a.bin }] }\n",
    )
    [s] = _load(path)
    rebuilt = _interp_step(s.steps[0], {"vars.x": "x", "secrets.k": "k"})
    assert rebuilt is not s.steps[0]
    assert rebuilt.if_ is not None
    inner = rebuilt.if_.then[0].http
    assert inner is not None and inner.url.endswith("/k")
    assert inner.multipart is not None and inner.multipart[0].resolved_file is not None


# --- the scenario fingerprint ---


def _hash(scenarios: list[Scenario]) -> object:
    return run_provenance(
        dump_scenario_file(scenarios), git_revision=None, fixtures=fixture_digests(scenarios)
    )["scenarioHash"]


def test_the_hash_matches_across_checkouts_and_follows_the_fixture_bytes(tmp_path: Path) -> None:
    body = f"name: up\nsteps:\n  - {_upload('a.bin')}\n"
    for checkout in ("one", "two"):
        _write(tmp_path / checkout / "scenarios" / "a.bin", b"a")
        _scenario(tmp_path / checkout, body)
    one = _load(tmp_path / "one" / "scenarios" / "s.yaml")
    two = _load(tmp_path / "two" / "scenarios" / "s.yaml")
    assert dump_scenario_file(one) == dump_scenario_file(two)
    assert _hash(one) == _hash(two)
    _write(tmp_path / "two" / "scenarios" / "a.bin", b"changed")
    assert _hash(one) != _hash(two)


def test_a_scenario_with_no_fixture_keeps_its_hash(tmp_path: Path) -> None:
    [s] = _load(_scenario(tmp_path, "name: plain\nsteps:\n  - tap: { id: a }\n"))
    text = dump_scenario_file([s])
    expected = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert _hash([s]) == expected


def test_holds_fixture_ref_names_the_uploading_step() -> None:
    s = Scenario.model_validate(
        {"name": "up", "steps": [Step.model_validate({"http": {"url": _URL, "bodyFile": "a.bin"}})]}
    )
    assert "'a.bin'" in (holds_fixture_ref([s]) or "")
    plain = Scenario.model_validate({"name": "p", "steps": [{"tap": {"id": "a"}}]})
    assert holds_fixture_ref([plain]) is None


def test_the_manifest_hash_follows_the_fixture_bytes_through_the_report_assembler(
    tmp_path: Path,
) -> None:
    # The assembler snapshots each scenario through a model round-trip that drops the private
    # resolved paths, so hashing the snapshot would read every fixture as unresolved.
    import json

    from bajutsu.common.orchestrator import RunResult
    from bajutsu.common.runner.pipeline import _assemble_report

    fixture = _write(tmp_path / "scenarios" / "a.bin", b"one")
    scenarios = _load(_scenario(tmp_path, f"name: up\nsteps:\n  - {_upload('a.bin')}\n"))

    def hashed(run_id: str) -> str:
        run_dir = tmp_path / run_id
        run_dir.mkdir()
        _assemble_report(
            scenarios,
            [RunResult(scenario="up", ok=True, steps=[], expect_results=[], artifacts=[])],
            run_dir,
            run_id,
        )
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        return str(manifest["provenance"]["scenarioHash"])

    before = hashed("r1")
    fixture.write_bytes(b"two")
    assert hashed("r2") != before


def test_config_cleanup_and_interrupt_fixtures_are_contained_too(tmp_path: Path) -> None:
    _write(tmp_path / "seed.bin", b"s")
    head = "targets:\n  web:\n    platform: web\n    subject: { url: 'http://127.0.0.1:1/' }\n"
    cleanup = f"    hooks:\n      cleanup:\n        - on: always\n          steps: [ {_upload('seed.bin')} ]\n"
    interrupts = (
        "    hooks:\n      interrupts:\n        - condition: { exists: { id: b } }\n"
        f"          steps: [ {_upload('seed.bin')} ]\n"
    )
    for name, body in (("cleanup", cleanup), ("interrupts", interrupts)):
        config = _write(tmp_path / name / "bajutsu.config.yaml", head + body)
        _write(tmp_path / name / "seed.bin", b"s")
        resolve(load_config_file(config), "web")
        bad = _write(
            tmp_path / name / "bad" / "bajutsu.config.yaml",
            head + body.replace("seed.bin", "../seed.bin"),
        )
        with pytest.raises(ValueError, match="outside the suite root"):
            load_config_file(bad)


def test_a_multipart_file_part_naming_a_missing_file_fails_naming_the_part(tmp_path: Path) -> None:
    path = _scenario(
        tmp_path,
        "name: up\nsteps:\n  - http:\n      method: POST\n      url: " + _URL + "\n"
        "      multipart:\n        - { name: file, file: missing.pdf }\n",
    )
    with pytest.raises(ValueError, match=r"multipart part 'file': fixture 'missing\.pdf'"):
        _load(path)


def test_the_digest_marks_an_unresolved_or_unreadable_fixture(tmp_path: Path) -> None:
    unresolved = Scenario.model_validate(
        {
            "name": "u",
            "steps": [
                {"http": {"url": _URL, "multipart": [{"name": "f", "file": "a.bin"}]}},
                {"http": {"url": _URL, "multipart": [{"name": "v", "value": "x"}]}},
            ],
        }
    )
    assert fixture_digests([unresolved]) == [("a.bin", "unresolved")]
    assert unresolved.steps[0].http is not None
    assert unresolved.steps[0].http.fixture_refs() == ["a.bin"]
    _write(tmp_path / "scenarios" / "a.bin", b"a")
    [loaded] = _load(
        _scenario(tmp_path, f"name: up\nsteps:\n  - {_upload('a.bin')}\n"),
    )
    (tmp_path / "scenarios" / "a.bin").unlink()
    assert fixture_digests([loaded]) == [("a.bin", "unreadable")]


def test_a_substitution_keeps_a_value_part_beside_a_file_part(tmp_path: Path) -> None:
    _write(tmp_path / "scenarios" / "a.bin", b"a")
    path = _scenario(
        tmp_path,
        "name: up\nsteps:\n  - http:\n      method: POST\n      url: '" + _URL + "/${secrets.k}'\n"
        "      multipart:\n        - { name: v, value: x }\n        - { name: f, file: a.bin }\n",
    )
    [s] = _load(path)
    rebuilt = _interp_step(s.steps[0], {"secrets.k": "k"})
    assert rebuilt.http is not None and rebuilt.http.multipart is not None
    value, file = rebuilt.http.multipart
    assert value.resolved_file is None and file.resolved_file is not None


def test_a_substitution_keeps_a_body_file_path(tmp_path: Path) -> None:
    fixture = _write(tmp_path / "scenarios" / "a.bin", b"a")
    path = _scenario(
        tmp_path,
        "name: up\nsteps:\n  - http: { method: POST, url: '" + _URL + "/${secrets.k}', "
        "bodyFile: a.bin }\n",
    )
    [s] = _load(path)
    rebuilt = _interp_step(s.steps[0], {"secrets.k": "k"})
    assert rebuilt.http is not None and rebuilt.http.resolved_body_file == fixture.resolve()


def test_a_rebuilt_websocket_step_keeps_its_resolved_fixture(tmp_path: Path) -> None:
    fixture = tmp_path / "frame.txt"
    fixture.write_text("hi", encoding="utf-8")
    raw = {
        "websocket": {
            "url": "wss://api.example.test/ws",
            "send": [{"file": "frame.txt"}],
            "until": {"text": {"contains": "ok"}},
            "timeout": 1,
        }
    }
    source = Step.model_validate(raw)
    resolve_step_fixtures([source], root=tmp_path, base=tmp_path)
    rebuilt = Step.model_validate(source.model_dump(by_alias=True, exclude_unset=True))
    copy_fixture_state(source, rebuilt)
    assert rebuilt.websocket is not None and rebuilt.websocket.send is not None
    assert rebuilt.websocket.send[0].resolved_file == fixture.resolve()
