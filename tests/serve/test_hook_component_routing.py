"""BE-0512: a job that applies a `hooks` component routes by the component's own entries, and one
whose files travel as text refuses it rather than reach a worker with no component file."""

from __future__ import annotations

from pathlib import Path

import pytest

from bajutsu.common.capability.command_policy import command_requirement, named_requirement
from bajutsu.common.config import load_config_file
from bajutsu.common.project_bundle import excluded_component, write_bundle
from bajutsu.serve.helpers import applies_hooks_component, scenario_command_needs
from bajutsu.serve.operations.dispatch import _component_shipping_refusal

_SCENARIO = (
    "- name: s\n  hooks: { use: [{ hook: ../hooks/seed.hook.yaml }] }\n"
    "  steps: [{ tap: { id: ok } }]\n"
)


def _suite(tmp_path: Path, component: str) -> tuple[Path, Path]:
    scenarios = tmp_path / "scenarios"
    (tmp_path / "hooks").mkdir()
    scenarios.mkdir()
    (tmp_path / "hooks" / "seed.hook.yaml").write_text(component, encoding="utf-8")
    return scenarios, tmp_path


def test_a_component_with_a_named_command_routes_by_the_named_token(tmp_path: Path) -> None:
    scenarios, config_dir = _suite(tmp_path, "beforeScenario:\n  - use: seed-user\n")
    needs = scenario_command_needs(
        _SCENARIO, "uploaded", directory=scenarios, config_dir=config_dir, config_source="operator"
    )
    assert named_requirement("uploaded") in needs
    assert "named-command:seed-user" in needs
    assert command_requirement("uploaded") not in needs


def test_a_component_outside_the_scenarios_also_needs_the_configs_source(tmp_path: Path) -> None:
    scenarios, config_dir = _suite(tmp_path, "beforeScenario:\n  - cmd: ./seed.sh\n")
    needs = scenario_command_needs(
        _SCENARIO, "uploaded", directory=scenarios, config_dir=config_dir, config_source="operator"
    )
    assert {command_requirement("uploaded"), command_requirement("operator")} <= set(needs)


def test_a_component_among_the_scenario_files_needs_only_their_source(tmp_path: Path) -> None:
    scenarios, config_dir = _suite(tmp_path, "")
    (scenarios / "seed.hook.yaml").write_text(
        "beforeScenario:\n  - cmd: ./seed.sh\n", encoding="utf-8"
    )
    text = _SCENARIO.replace("../hooks/", "./")
    needs = scenario_command_needs(
        text, "uploaded", directory=scenarios, config_dir=config_dir, config_source="operator"
    )
    assert command_requirement("operator") not in needs
    assert command_requirement("uploaded") in needs


def test_an_unreadable_component_falls_back_to_asking_for_command_lines(tmp_path: Path) -> None:
    scenarios, config_dir = _suite(tmp_path, "beforeScenario: [")
    needs = scenario_command_needs(
        _SCENARIO, "uploaded", directory=scenarios, config_dir=config_dir, config_source="operator"
    )
    assert needs == {command_requirement("uploaded"): ["s: hooks.use"]}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("targets:\n  web:\n    hooks:\n      use: [{ hook: ./a.yaml }]\n", True),
        (_SCENARIO, True),
        ("targets:\n  web:\n    hooks:\n      use: []\n", False),
        ("- name: s\n  steps: []\n", False),
        ("- name: [", False),
        (None, False),
    ],
)
def test_applies_hooks_component_reads_the_raw_text(text: str | None, expected: bool) -> None:
    assert applies_hooks_component(text) is expected


def test_text_shipped_jobs_refuse_a_component_but_an_uploaded_bundle_may_carry_it() -> None:
    class _Binding:
        def __init__(self, upload: object) -> None:
            self.upload = upload

    refused = _component_shipping_refusal(_Binding(None), "targets: {}\n", _SCENARIO)  # type: ignore[arg-type]
    assert refused is not None and refused[1] == 400
    assert "hooks.use" in refused[0]["error"]
    assert _component_shipping_refusal(_Binding(object()), "targets: {}\n", _SCENARIO) is None  # type: ignore[arg-type]
    assert _component_shipping_refusal(_Binding(None), "targets: {}\n", "- name: s\n") is None  # type: ignore[arg-type]


def _config(tmp_path: Path, component_dir: str) -> Path:
    comp = tmp_path / component_dir
    comp.mkdir(parents=True)
    (comp / "seed.hook.yaml").write_text("beforeScenario:\n  - cmd: ./seed.sh\n", encoding="utf-8")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  web:\n    platform: web\n    subject: { url: 'http://localhost' }\n"
        f"    hooks:\n      use: [{{ hook: ./{component_dir}/seed.hook.yaml }}]\n",
        encoding="utf-8",
    )
    return cfg


def test_a_component_under_a_directory_the_bundle_leaves_out_is_refused(tmp_path: Path) -> None:
    cfg = _config(tmp_path, "runs/hooks")
    assert excluded_component(load_config_file(cfg), tmp_path) is not None
    with pytest.raises(ValueError, match="hooks component"):
        write_bundle(cfg, tmp_path / "out.zip")


def test_a_component_in_an_ordinary_directory_bundles(tmp_path: Path) -> None:
    cfg = _config(tmp_path, "hooks")
    assert excluded_component(load_config_file(cfg), tmp_path) is None
    write_bundle(cfg, tmp_path / "out.zip")


@pytest.mark.parametrize(
    "component",
    [
        "setup:\n  - tap: { id: a }\n",
        "setup:\n  - when: { tags: [x] }\n    steps: [{ tap: { id: a } }]\n",
    ],
)
def test_a_setup_only_component_under_an_excluded_directory_is_refused_from_any_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, component: str
) -> None:
    root = tmp_path / "project"
    cfg = _config(root, "runs/hooks")
    (root / "runs" / "hooks" / "seed.hook.yaml").write_text(component, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert excluded_component(load_config_file(cfg), root) is not None


def test_a_fan_outs_bundle_refuses_a_component_under_an_excluded_directory(tmp_path: Path) -> None:
    from bajutsu.serve.operations.dispatch import _bundle_refusal

    cfg = _config(tmp_path, "runs/hooks")
    refused = _bundle_refusal(cfg, tmp_path, [])
    assert refused is not None and refused[1] == 400
    assert "hooks component" in refused[0]["error"]


def test_applies_hooks_component_reads_nested_aliases_as_unparseable() -> None:
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x]"]
    lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]" for i in range(1, 40)]
    assert applies_hooks_component("\n".join(lines) + "\n") is False
