"""The component boundary: the config file's directory, hidden paths, and quiet errors (BE-0549).

The marker ``TOPSECRET`` stands for whatever a wrongly named file holds, so each error test can
assert that nothing from the file reached the message.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from bajutsu.cli import _shared, app
from bajutsu.cli._shared import LoadedConfig, component_config_dir
from bajutsu.common.config import load_config_file
from bajutsu.common.scenario import Scenario, load_expanded_scenarios, load_scenarios_dir
from bajutsu.common.scenario.component_file import MissingConfig


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _calling(path: Path, ref: str) -> Path:
    return _write(path, f"- name: s\n  steps:\n    - use: {{ component: {ref} }}\n")


def _tap(ident: str) -> str:
    return f"steps:\n  - tap: {{ id: {ident} }}\n"


def _ids(scenario: Scenario) -> list[str]:
    return [str(step.tap.id) for step in scenario.steps if step.tap is not None]


# --- the boundary -------------------------------------------------------------------------------


def test_a_component_beside_the_scenarios_dir_loads(tmp_path: Path) -> None:
    # The suite root (`scenarios/`) no longer bounds components: the config directory does.
    _write(tmp_path / "shared" / "login.yaml", _tap("login"))
    _calling(tmp_path / "scenarios" / "s.yaml", "../shared/login.yaml")
    [s] = load_scenarios_dir(tmp_path / "scenarios", config_dir=tmp_path)
    assert _ids(s) == ["login"]


def test_a_component_outside_the_config_dir_is_rejected(tmp_path: Path) -> None:
    _write(tmp_path / "outside.yaml", _tap("TOPSECRET"))
    scenario = _calling(tmp_path / "suite" / "s.yaml", "../outside.yaml")
    with pytest.raises(ValueError, match="outside the config directory") as ei:
        load_expanded_scenarios(scenario, config_dir=tmp_path / "suite")
    assert "TOPSECRET" not in str(ei.value)


def test_data_refs_keep_the_suite_root(tmp_path: Path) -> None:
    _write(tmp_path / "cases.csv", "col\nTOPSECRET\n")
    scenario = _write(
        tmp_path / "scenarios" / "s.yaml",
        '- name: s\n  dataFile: ../cases.csv\n  steps:\n    - tap: { id: "${row.col}" }\n',
    )
    with pytest.raises(ValueError, match="outside the suite root"):
        load_expanded_scenarios(scenario, config_dir=tmp_path)


def test_without_a_config_a_component_file_ref_asks_for_one(tmp_path: Path) -> None:
    _write(tmp_path / "login.yaml", _tap("login"))
    scenario = _calling(tmp_path / "s.yaml", "./login.yaml")
    missing = component_config_dir(str(tmp_path / "nope.config.yaml"))
    assert isinstance(missing, MissingConfig)
    with pytest.raises(ValueError, match=r"nope\.config\.yaml.*pass --config"):
        load_expanded_scenarios(scenario, config_dir=missing)


def test_a_git_config_bounds_refs_by_its_own_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The checkout holds more above the config file; the boundary is the config's own directory.
    config = _write(tmp_path / "checkout" / "e2e" / "bajutsu.config.yaml", "targets: {}\n")
    loaded = LoadedConfig(
        config=load_config_file(config), path=config, source=None, root=config.parent.parent
    )
    monkeypatch.setattr(_shared, "_load_config_with_source", lambda _spec: loaded)
    assert component_config_dir("github:acme/tests@v1:e2e/bajutsu.config.yaml") == config.parent


def test_without_a_config_other_scenarios_still_load(tmp_path: Path) -> None:
    scenario = _write(tmp_path / "s.yaml", "- name: s\n  steps:\n    - tap: { id: a }\n")
    [s] = load_expanded_scenarios(scenario)
    assert _ids(s) == ["a"]


def test_a_config_hooks_component_stays_below_a_git_configs_directory(tmp_path: Path) -> None:
    # `root` is the checkout of a Git source; it no longer widens what a hooks component reaches.
    _write(tmp_path / "above.yaml", _tap("TOPSECRET"))
    cfg = _write(
        tmp_path / "e2e" / "bajutsu.config.yaml",
        "targets:\n  t:\n    platform: ios\n    subject: { id: com.x }\n"
        "    hooks: { setup: [{ use: { component: ../above.yaml } }] }\n",
    )
    with pytest.raises(ValueError, match="outside the config directory"):
        load_config_file(cfg, root=tmp_path)


# --- hidden paths -------------------------------------------------------------------------------


@pytest.mark.parametrize("ref", [".env.yaml", ".ssh/key.yaml", "parts/.hidden/x.yaml"])
def test_a_hidden_path_is_refused(tmp_path: Path, ref: str) -> None:
    _write(tmp_path / ref, _tap("TOPSECRET"))
    scenario = _calling(tmp_path / "s.yaml", f"./{ref}")
    with pytest.raises(ValueError, match="hidden path"):
        load_expanded_scenarios(scenario, config_dir=tmp_path)


def test_a_plain_symlink_to_a_hidden_file_is_refused(tmp_path: Path) -> None:
    _write(tmp_path / ".env", "TOKEN=TOPSECRET\n")
    (tmp_path / "plain.yaml").symlink_to(tmp_path / ".env")
    scenario = _calling(tmp_path / "s.yaml", "./plain.yaml")
    with pytest.raises(ValueError, match="hidden path") as ei:
        load_expanded_scenarios(scenario, config_dir=tmp_path)
    assert "TOPSECRET" not in str(ei.value)


def test_a_project_under_a_hidden_directory_keeps_working(tmp_path: Path) -> None:
    project = tmp_path / ".work" / "project"
    _write(project / "login.yaml", _tap("login"))
    scenario = _calling(project / "s.yaml", "./login.yaml")
    [s] = load_expanded_scenarios(scenario, config_dir=project)
    assert _ids(s) == ["login"]


def test_a_hooks_component_in_a_hidden_directory_is_refused(tmp_path: Path) -> None:
    _write(tmp_path / ".hooks" / "u.yaml", "beforeScenario:\n  - { cmd: ./x.sh }\n")
    scenario = _write(
        tmp_path / "s.yaml",
        "- name: s\n  hooks: { use: [{ hook: .hooks/u.yaml }] }\n  steps:\n    - tap: { id: a }\n",
    )
    with pytest.raises(ValueError, match="hidden path"):
        load_expanded_scenarios(scenario, config_dir=tmp_path)


# --- errors that carry no file contents ---------------------------------------------------------


def _load_error(tmp_path: Path, content: bytes) -> str:
    (tmp_path / "c.yaml").write_bytes(content)
    scenario = _calling(tmp_path / "s.yaml", "./c.yaml")
    with pytest.raises(ValueError, match=r"c\.yaml") as ei:
        load_expanded_scenarios(scenario, config_dir=tmp_path)
    return str(ei.value)


@pytest.mark.parametrize(
    ("content", "where"),
    [
        (b"steps:\n  - TOPSECRET: [unclosed\n", "line 3, column 1"),
        (b"key: 1\nTOPSECRET\x00\n", "line 2, column 10"),
        (b"key: 1\nTOPSECRET \xff\n", "line 2, column 11"),
    ],
    ids=["syntax", "control-character", "not-utf-8"],
)
def test_a_file_that_is_not_yaml_text_reports_only_a_position(
    tmp_path: Path, content: bytes, where: str
) -> None:
    message = _load_error(tmp_path, content)
    assert "c.yaml" in message and where in message
    assert "TOPSECRET" not in message and "unclosed" not in message


@pytest.mark.parametrize("content", [b"when: !!timestamp TOPSECRET\n", b"flag: !!bool TOPSECRET\n"])
def test_a_malformed_tagged_value_is_not_quoted(tmp_path: Path, content: bytes) -> None:
    message = _load_error(tmp_path, content)
    assert "invalid YAML" in message and "TOPSECRET" not in message


@pytest.mark.parametrize("content", [b"password: TOPSECRET\n", b"- TOPSECRET\n", b"TOPSECRET\n"])
def test_a_file_with_no_component_shape_is_not_described(tmp_path: Path, content: bytes) -> None:
    message = _load_error(tmp_path, content)
    assert message.endswith("c.yaml is not a component file")
    assert "password" not in message and "TOPSECRET" not in message


def test_an_invalid_component_names_the_field_without_the_value(tmp_path: Path) -> None:
    message = _load_error(tmp_path, b"params: TOPSECRET\nsteps:\n  - tap: { id: a }\n")
    assert "params:" in message and "TOPSECRET" not in message


def test_a_validator_message_loses_the_value_it_quotes(tmp_path: Path) -> None:
    # `random.int` quotes both bounds in its own message; the explanation stays, the values go.
    message = _load_error(
        tmp_path,
        b"steps:\n  - generate: { random: { int: { min: 8675309, max: 1234567 } }, into: { var: n } }\n",
    )
    assert "min must not exceed max" in message
    assert "8675309" not in message and "1234567" not in message


def test_a_hooks_component_error_carries_no_contents(tmp_path: Path) -> None:
    _write(tmp_path / "u.yaml", "beforeScenario:\n  - { cmd: x, TOKEN: TOPSECRET }\n")
    scenario = _write(
        tmp_path / "s.yaml",
        "- name: s\n  hooks: { use: [{ hook: ./u.yaml }] }\n  steps:\n    - tap: { id: a }\n",
    )
    with pytest.raises(ValueError, match="beforeScenario") as ei:
        load_expanded_scenarios(scenario, config_dir=tmp_path)
    assert "TOPSECRET" not in str(ei.value)


# --- nested refs --------------------------------------------------------------------------------


def test_a_nested_ref_resolves_beside_its_component(tmp_path: Path) -> None:
    # Two files each say `./inner.yaml` and mean different files; neither means the scenario's.
    for side in ("a", "b"):
        _write(tmp_path / side / "outer.yaml", "steps:\n  - use: { component: ./inner.yaml }\n")
        _write(tmp_path / side / "inner.yaml", _tap(f"{side}.inner"))
    _write(tmp_path / "scenarios" / "inner.yaml", _tap("wrong"))
    scenario = _write(
        tmp_path / "scenarios" / "s.yaml",
        "- name: s\n  steps:\n    - use: { component: ../a/outer.yaml }\n"
        "    - use: { component: ../b/outer.yaml }\n",
    )
    [s] = load_expanded_scenarios(scenario, config_dir=tmp_path)
    assert _ids(s) == ["a.inner", "b.inner"]


def test_a_nested_ref_never_falls_back_to_the_scenario_dir(tmp_path: Path) -> None:
    _write(tmp_path / "parts" / "outer.yaml", "steps:\n  - use: { component: ./inner.yaml }\n")
    _write(tmp_path / "scenarios" / "inner.yaml", _tap("old.location"))
    scenario = _calling(tmp_path / "scenarios" / "s.yaml", "../parts/outer.yaml")
    with pytest.raises(OSError, match=r"parts/inner\.yaml"):
        load_expanded_scenarios(scenario, config_dir=tmp_path)


def test_one_spelling_in_two_directories_is_not_a_cycle(tmp_path: Path) -> None:
    _write(tmp_path / "x.yaml", "steps:\n  - use: { component: sub/x.yaml }\n")
    _write(tmp_path / "sub" / "x.yaml", "steps:\n  - use: { component: sub/x.yaml }\n")
    _write(tmp_path / "sub" / "sub" / "x.yaml", _tap("deep"))
    scenario = _calling(tmp_path / "s.yaml", "sub/x.yaml")
    [s] = load_expanded_scenarios(scenario, config_dir=tmp_path)
    assert _ids(s) == ["deep"]


def test_a_cycle_spelled_two_ways_is_caught(tmp_path: Path) -> None:
    _write(tmp_path / "a" / "one.yaml", "steps:\n  - use: { component: ../b/two.yaml }\n")
    _write(tmp_path / "b" / "two.yaml", "steps:\n  - use: { component: ../a/one.yaml }\n")
    scenario = _calling(tmp_path / "s.yaml", "a/one.yaml")
    with pytest.raises(ValueError, match="cycle detected"):
        load_expanded_scenarios(scenario, config_dir=tmp_path)


# --- callers ------------------------------------------------------------------------------------


def _project(tmp_path: Path) -> Path:
    _write(tmp_path / "shared" / "login.yaml", _tap("login"))
    _write(tmp_path / "bajutsu.config.yaml", "targets: {}\n")
    return _calling(tmp_path / "scenarios" / "s.yaml", "../shared/login.yaml")


@pytest.mark.parametrize("command", [["audit"], ["trace", "--explain"]], ids=["audit", "trace"])
def test_audit_and_trace_read_the_named_config(tmp_path: Path, command: list[str]) -> None:
    scenario = _project(tmp_path)
    config = str(tmp_path / "bajutsu.config.yaml")
    ok = CliRunner().invoke(app, [*command, str(scenario), "--config", config])
    assert ok.exit_code == 0, ok.output
    missing = CliRunner().invoke(app, [*command, str(scenario), "--config", "nope.yaml"])
    assert missing.exit_code == 2
    assert "pass --config" in missing.output


def test_run_expands_against_the_config_dir(tmp_path: Path) -> None:
    from bajutsu.run.cli import _expand_file

    scenario = _project(tmp_path)
    scenarios, _desc, _plans = _expand_file(scenario, scenario.parent, config_dir=tmp_path)
    assert _ids(scenarios[0]) == ["login"]
    with pytest.raises(typer.Exit):
        _expand_file(scenario, scenario.parent)
