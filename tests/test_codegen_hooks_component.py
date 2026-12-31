"""Codegen for a `hooks` component (BE-0512): its steps are emitted like a scenario's own, and a
command it adds, which no native test can run, is refused rather than left out."""

from __future__ import annotations

from pathlib import Path

import pytest

from bajutsu.codegen import CodegenError, generate_test
from bajutsu.common.config import load_config_file, resolve
from bajutsu.common.scenario import load_scenarios

_SCENARIO = "- name: s\n  steps: [{ tap: { id: main-step } }]\n"
_STEPS = "setup:\n  - tap: { id: sign-in }\ncleanup:\n  - on: always\n    steps: [{ tap: { id: sign-out } }]\n"


def _project(tmp_path: Path, component: str, *, target_use: bool = False) -> Path:
    (tmp_path / "hooks").mkdir()
    (tmp_path / "hooks" / "user.hook.yaml").write_text(component, encoding="utf-8")
    hooks = "    hooks:\n      use: [{ hook: ./hooks/user.hook.yaml }]\n" if target_use else ""
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  web:\n    platform: web\n    subject: { url: 'http://localhost:3000' }\n"
        + hooks,
        encoding="utf-8",
    )
    return cfg


def _emit(cfg: Path, text: str = _SCENARIO, **kwargs: object) -> str:
    eff = resolve(load_config_file(cfg), "web")
    code, _ = generate_test("playwright", load_scenarios(text), "s", eff, **kwargs)  # type: ignore[arg-type]
    return code


def test_a_targets_component_steps_wrap_every_emitted_scenario(tmp_path: Path) -> None:
    code = _emit(_project(tmp_path, _STEPS, target_use=True))
    assert code.index("sign-in") < code.index("main-step") < code.index("sign-out")


def test_a_scenarios_component_is_expanded_before_emitting(tmp_path: Path) -> None:
    cfg = _project(tmp_path, _STEPS)
    text = "- name: s\n  hooks: { use: [{ hook: ./hooks/user.hook.yaml }] }\n  steps: [{ tap: { id: main-step } }]\n"
    code = _emit(cfg, text, config_dir=tmp_path, base=tmp_path)
    assert code.index("sign-in") < code.index("main-step") < code.index("sign-out")


def test_a_scenario_that_skips_the_targets_setup_skips_its_component_too(tmp_path: Path) -> None:
    cfg = _project(tmp_path, _STEPS, target_use=True)
    text = _SCENARIO.replace("steps:", "preconditions: { inheritSetup: false }\n  steps:")
    code = _emit(cfg, text)
    assert "sign-in" not in code


def test_a_component_without_the_scenarios_location_is_refused(tmp_path: Path) -> None:
    cfg = _project(tmp_path, _STEPS)
    text = "- name: s\n  hooks: { use: [{ hook: ./hooks/user.hook.yaml }] }\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n"
    with pytest.raises(CodegenError, match="without the scenario file's location"):
        _emit(cfg, text)


def test_a_components_command_is_refused(tmp_path: Path) -> None:
    cfg = _project(tmp_path, "beforeScenario:\n  - cmd: ./seed.sh\n", target_use=True)
    with pytest.raises(CodegenError, match="cannot emit the command of a `hooks` component"):
        _emit(cfg)


def test_a_component_file_that_does_not_load_is_a_codegen_error(tmp_path: Path) -> None:
    cfg = _project(tmp_path, _STEPS)
    text = "- name: s\n  hooks: { use: [{ hook: ./hooks/missing.hook.yaml }] }\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n"
    with pytest.raises(CodegenError):
        _emit(cfg, text, config_dir=tmp_path, base=tmp_path)


def _target_hooks(tmp_path: Path, hooks: str) -> Path:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  web:\n    platform: web\n    subject: { url: 'http://localhost:3000' }\n"
        f"    hooks:\n{hooks}",
        encoding="utf-8",
    )
    return cfg


def test_a_target_block_is_decided_by_the_scenarios_tags(tmp_path: Path) -> None:
    cfg = _target_hooks(
        tmp_path,
        "      setup:\n        - when: { tags: [smoke] }\n          steps: [{ tap: { id: smoke-only } }]\n"
        "      cleanup:\n        - on: always\n          when: { tags: [smoke] }\n"
        "          steps: [{ tap: { id: smoke-after } }]\n",
    )
    tagged = _SCENARIO.replace("steps:", "tags: [smoke]\n  steps:")
    assert "smoke-only" in _emit(cfg, tagged) and "smoke-after" in _emit(cfg, tagged)
    assert "smoke-only" not in _emit(cfg) and "smoke-after" not in _emit(cfg)


def test_a_target_block_that_reads_the_environment_is_refused(tmp_path: Path) -> None:
    cfg = _target_hooks(
        tmp_path,
        "      setup:\n        - when: { env: { CI: '1' } }\n          steps: [{ tap: { id: a } }]\n",
    )
    with pytest.raises(CodegenError, match="only a run knows"):
        _emit(cfg)


def test_a_scenario_that_skips_the_targets_preparation_does_not_meet_its_commands(
    tmp_path: Path,
) -> None:
    cfg = _project(tmp_path, "beforeScenario:\n  - cmd: ./seed.sh\n", target_use=True)
    text = _SCENARIO.replace("steps:", "preconditions: { inheritSetup: false }\n  steps:")
    assert "main-step" in _emit(cfg, text)


def test_the_refusal_names_the_component_relative_to_the_config(tmp_path: Path) -> None:
    cfg = _project(tmp_path, "beforeScenario:\n  - cmd: ./seed.sh\n", target_use=True)
    with pytest.raises(CodegenError) as raised:
        _emit(cfg, config_dir=tmp_path)
    assert "hooks/user.hook.yaml" in str(raised.value)
    assert str(tmp_path.resolve()) not in str(raised.value)


def test_a_scenario_that_skips_the_targets_setup_does_not_meet_its_undecidable_blocks(
    tmp_path: Path,
) -> None:
    cfg = _target_hooks(
        tmp_path,
        "      setup:\n        - when: { env: { CI: '1' } }\n          steps: [{ tap: { id: a } }]\n",
    )
    text = _SCENARIO.replace("steps:", "preconditions: { inheritSetup: false }\n  steps:")
    assert "main-step" in _emit(cfg, text)
