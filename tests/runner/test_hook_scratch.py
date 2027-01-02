"""The hook scratch directories and the `${hooks.*}` tokens of `subject.context` (BE-0529).

Driven through `run_all` over the fake backend with real shell scripts as the hook commands, so
what the lease receives, the confinement of a token-built `storageState`, and the lifetime of each
scratch directory are checked on the deterministic run path.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import typer
from _runner import _lease

from bajutsu.cli._shared import (
    _decided_body,
    _scenarioless_context_error,
    _start_hooks_or_exit,
    _with_context_hooks_or_exit,
)
from bajutsu.common.config import (
    Effective,
    HookCommand,
    HookPhases,
    WebConfig,
    load_config,
    resolve,
)
from bajutsu.common.config.schema.hook_command import HookSandbox
from bajutsu.common.runner import hook_commands as hc
from bajutsu.common.runner import sandbox, scenario_hooks
from bajutsu.common.runner.hook_scratch import (
    SCRATCH_PREFIX,
    ScratchArea,
    ScratchView,
    remove_scratch,
)
from bajutsu.common.runner.hook_session import HookSession, start_session
from bajutsu.common.runner.options import RunOptions
from bajutsu.common.runner.pipeline import run_all
from bajutsu.common.runner.web_context_tokens import resolve_context_tokens, resolve_state_path
from bajutsu.common.scenario import Scenario
from bajutsu.common.scenario.interp import find_tokens
from bajutsu.common.scenario.models.hook_command import HookOrigin

STATE = "${hooks.login.statePath}"
WRITE_STATE = 'echo {} > "$BAJUTSU_SCRATCH_DIR/s.json"; echo "statePath=$BAJUTSU_SCRATCH_DIR/s.json" >> "$BAJUTSU_OUTPUT"'


def _script(tmp_path: Path, name: str, body: str) -> HookCommand:
    path = tmp_path / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return HookCommand(name="login", cmd=str(path))


def _web_eff(tmp_path: Path, phases: HookPhases, context: str) -> Effective:
    eff = resolve(
        load_config(
            "targets:\n  web:\n    platform: web\n"
            f"    subject: {{url: 'http://127.0.0.1/', context: {context}}}\n"
        ),
        "web",
    )
    return replace(eff, hooks=phases, base_dir=tmp_path, backend=["fake"])


def _context(eff: Effective) -> Any:
    assert isinstance(eff.platform_config, WebConfig)
    return eff.platform_config.context


def _scenario(**kw: object) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": [{"tap": {"id": "ok"}}], **kw})


def _session(tmp_path: Path, eff: Effective) -> HookSession:
    session = start_session(
        {"web": eff}, run_id="r1", runs_dir=tmp_path / "runs", base_dir=tmp_path
    )
    assert session is not None and session.scratch is not None
    assert session.before_run().ok
    return session


def _run(eff: Effective, session: HookSession, *scenarios: Scenario) -> tuple[list[Any], list[Any]]:
    leased: list[Any] = []

    def lease(e: Effective, s: Scenario) -> Any:
        block = _context(e)
        state = block.storage_state
        leased.append((block, state is not None and Path(state).is_file()))
        return _lease(e, s)

    return run_all(
        eff,
        list(scenarios),
        lease,
        options=RunOptions(
            hooks=session,
        ),
    ), leased


def test_a_before_run_state_file_reaches_the_lease_and_is_removed_after(tmp_path: Path) -> None:
    phases = HookPhases(before_run=[_script(tmp_path, "login.sh", WRITE_STATE)])
    eff = _web_eff(tmp_path, phases, f"{{storageState: '{STATE}'}}")
    session = _session(tmp_path, eff)
    assert session.scratch is not None
    root = session.scratch.root
    assert not root.is_relative_to(tmp_path)  # neither the suite nor the run directory

    results, leased = _run(eff, session, _scenario(), _scenario())

    assert [r.ok for r in results] == [True, True]
    assert [(b.storage_state, there) for b, there in leased] == [
        (str(session.scratch.run_dir / "s.json"), True)
    ] * 2
    session.after_run("success")
    assert not root.exists()


def test_each_scenario_gets_its_own_scratch_directory_for_its_lifetime(tmp_path: Path) -> None:
    seen = tmp_path / "seen.txt"
    after = _script(
        tmp_path,
        "check.sh",
        f'test -f "$BAJUTSU_SCRATCH_DIR/s.json" && echo "$BAJUTSU_SCRATCH_DIR" >> {seen}',
    )
    phases = HookPhases(
        before_scenario=[_script(tmp_path, "login.sh", WRITE_STATE)],
        after_scenario=[after.model_copy(update={"name": "check"})],
    )
    eff = _web_eff(tmp_path, phases, f"{{storageState: '{STATE}'}}")
    session = _session(tmp_path, eff)

    results, _ = _run(eff, session, _scenario(), _scenario())

    assert [r.ok for r in results] == [True, True]
    first, second = seen.read_text().split()
    assert first != second
    assert not Path(first).exists() and not Path(second).exists()
    session.after_run("success")


@pytest.mark.parametrize("value", ["state.json", "$BAJUTSU_SCRATCH_DIR/../../s.json"])
def test_a_token_built_path_outside_the_scratch_directories_fails_before_the_lease(
    tmp_path: Path, value: str
) -> None:
    (tmp_path / "state.json").write_text("{}", encoding="utf-8")  # inside the suite, still refused
    phases = HookPhases(
        before_run=[_script(tmp_path, "login.sh", f'echo "statePath={value}" >> "$BAJUTSU_OUTPUT"')]
    )
    eff = _web_eff(tmp_path, phases, f"{{storageState: '{STATE}'}}")
    session = _session(tmp_path, eff)

    [result], leased = _run(eff, session, _scenario())

    assert leased == [] and not result.ok
    assert result.failure is not None and STATE in result.failure
    assert "scratch directories" in result.failure
    session.after_run("failure")


def test_a_key_the_command_never_wrote_fails_before_the_lease(tmp_path: Path) -> None:
    phases = HookPhases(before_run=[_script(tmp_path, "login.sh", "true")])
    eff = _web_eff(tmp_path, phases, "{cookies: [{name: s, value: '${hooks.login.token}'}]}")
    session = _session(tmp_path, eff)

    [result], leased = _run(eff, session, _scenario())

    assert leased == [] and result.failure is not None and "login" in result.failure
    session.after_run("failure")


def test_an_overridden_target_path_needs_no_value(tmp_path: Path) -> None:
    (tmp_path / "own.json").write_text("{}", encoding="utf-8")
    phases = HookPhases(before_run=[_script(tmp_path, "login.sh", "true")])
    eff = _web_eff(tmp_path, phases, f"{{storageState: '{STATE}'}}")
    session = _session(tmp_path, eff)
    s = _scenario(preconditions={"subject": {"context": {"storageState": "own.json"}}})

    results, _ = _run(eff, session, s)

    assert [r.ok for r in results] == [True]
    session.after_run("success")


def test_a_scratch_directory_that_cannot_be_made_fails_that_scenario_alone(
    tmp_path: Path,
) -> None:
    phases = HookPhases(before_run=[_script(tmp_path, "login.sh", "true")])
    eff = _web_eff(tmp_path, phases, "{cookies: [{name: s, value: x}]}")
    session = _session(tmp_path, eff)
    assert session.scratch is not None
    remove_scratch(session.scratch.root)

    results, leased = _run(eff, session, _scenario(), _scenario())

    assert leased == [] and [r.ok for r in results] == [False, False]
    assert all("scratch directory could not be prepared" in (r.failure or "") for r in results)
    session.after_run("failure")


def test_a_losing_target_path_never_reaches_the_lease_unchecked(tmp_path: Path) -> None:
    eff = _web_eff(tmp_path, HookPhases(), f"{{storageState: '{STATE}'}}")
    s = _scenario(preconditions={"subject": {"context": {"storageState": "own.json"}}})
    resolved, _ = resolve_context_tokens(eff, s, {"hooks.login.statePath": "/etc/passwd"})
    assert _context(resolved).storage_state is None


def test_a_component_entry_is_read_by_its_own_targets_block(tmp_path: Path) -> None:
    entry = _script(tmp_path, "login.sh", WRITE_STATE)
    origin = HookOrigin(component="/c/login.hook.yaml")
    phases = HookPhases(before_run=[entry.model_copy(update={"origin": origin})])
    eff = _web_eff(tmp_path, phases, f"{{storageState: '{STATE}'}}")
    assert scenario_hooks.scenario_hook_error(_scenario(), {"web": eff}, "web") is None
    session = _session(tmp_path, eff)

    results, leased = _run(eff, session, _scenario())

    assert [r.ok for r in results] == [True] and leased[0][1] is True
    session.after_run("success")


# --- the load-time check ---


def _load_error(tmp_path: Path, phases: HookPhases, context: str, **scenario: object) -> str | None:
    eff = _web_eff(tmp_path, phases, context)
    return scenario_hooks.scenario_hook_error(_scenario(**scenario), {"web": eff}, "web")


def test_a_target_token_naming_no_entry_fails_the_load(tmp_path: Path) -> None:
    why = _load_error(tmp_path, HookPhases(), "{cookies: [{name: s, value: '${hooks.nobody.t}'}]}")
    assert why is not None and why.startswith("subject.context:") and "nobody" in why


def test_a_token_naming_a_skipped_entry_counts_only_if_it_survives_the_merge(
    tmp_path: Path,
) -> None:
    phases = HookPhases(before_scenario=[HookCommand(name="login", cmd="true")])
    context = "{cookies: [{name: s, value: '${hooks.login.t}'}]}"
    why = _load_error(tmp_path, phases, context, preconditions={"inheritSetup": False})
    assert why is not None and "inheritSetup" in why
    for override in ({"cookies": [{"name": "s", "value": "x"}]}, None):
        pre = {"inheritSetup": False, "subject": {"context": override}}
        assert _load_error(tmp_path, phases, context, preconditions=pre) is None


# --- record / crawl / repl ---


def test_a_command_with_no_scenario_reads_before_run_alone(tmp_path: Path) -> None:
    context = "{cookies: [{name: s, value: '${hooks.login.token}'}]}"
    entry = HookCommand(name="login", cmd="true")
    why = _scenarioless_context_error(
        _web_eff(tmp_path, HookPhases(before_scenario=[entry]), context)
    )
    assert why is not None and "beforeRun" in why

    phases = HookPhases(
        before_run=[_script(tmp_path, "login.sh", 'echo token=abc >> "$BAJUTSU_OUTPUT"')]
    )
    eff = _web_eff(tmp_path, phases, context)
    assert _scenarioless_context_error(eff) is None
    session = _session(tmp_path, eff)
    assert _context(_with_context_hooks_or_exit(eff, session)).cookies[0].value == "abc"
    session.after_run("success")


def test_a_command_with_no_scenario_exits_on_a_path_outside_the_scratch(tmp_path: Path) -> None:
    phases = HookPhases(
        before_run=[_script(tmp_path, "login.sh", 'echo statePath=x.json >> "$BAJUTSU_OUTPUT"')]
    )
    eff = _web_eff(tmp_path, phases, f"{{storageState: '{STATE}'}}")
    session = _session(tmp_path, eff)
    with pytest.raises(typer.Exit):
        _with_context_hooks_or_exit(eff, session)
    session.after_run("failure")


def test_a_command_with_no_scenario_refuses_the_token_before_running_anything(
    tmp_path: Path,
) -> None:
    context = "{cookies: [{name: s, value: '${hooks.nobody.t}'}]}"
    ran = tmp_path / "ran"
    eff = _web_eff(
        tmp_path, HookPhases(before_run=[_script(tmp_path, "l.sh", f"touch {ran}")]), context
    )
    torn_down: list[bool] = []
    with pytest.raises(typer.Exit):
        _start_hooks_or_exit(
            eff, run_id="r1", scenarioless=True, on_error=lambda: torn_down.append(True)
        )
    assert torn_down == [True] and not ran.exists()


def test_a_command_with_no_scenario_exits_on_a_key_never_written(tmp_path: Path) -> None:
    context = "{cookies: [{name: a, value: '${secrets.t}'}, {name: s, value: '${hooks.login.t}'}]}"
    eff = _web_eff(tmp_path, HookPhases(before_run=[_script(tmp_path, "l.sh", "true")]), context)
    assert _scenarioless_context_error(eff) is None
    assert _with_context_hooks_or_exit(eff, None) is eff
    session = _session(tmp_path, eff)
    with pytest.raises(typer.Exit):
        _with_context_hooks_or_exit(eff, session)
    session.after_run("failure")


def test_the_condition_check_reads_the_merged_block(tmp_path: Path) -> None:
    eff = _web_eff(tmp_path, HookPhases(), "{cookies: [{name: s, value: '${hooks.login.t}'}]}")

    def read(s: Scenario) -> set[str]:
        return find_tokens(_decided_body(s, ["web"], {"web": eff}, lambda *_: True))

    assert read(_scenario()) == {"hooks.login.t"}
    override = {"subject": {"context": {"cookies": [{"name": "s", "value": "x"}]}}}
    assert read(_scenario(preconditions=override)) == set()


def test_a_hand_written_target_scope_is_refused_without_a_traceback(tmp_path: Path) -> None:
    eff = _web_eff(tmp_path, HookPhases(), "{cookies: [{name: s, value: '${hooks.web:x.k}'}]}")
    why = _scenarioless_context_error(eff)
    assert why is not None and why.startswith("subject.context:") and "scope" in why
    # The condition check leaves it to the token check, which words it the same way.
    assert find_tokens(_decided_body(_scenario(), ["web"], {"web": eff}, lambda *_: True)) == set()
    assert "scope" in (scenario_hooks.scenario_hook_error(_scenario(), {"web": eff}, "web") or "")


def test_a_template_keeps_a_spaced_hooks_token_as_written(tmp_path: Path) -> None:
    template = tmp_path / "templates" / "web.yaml"
    template.parent.mkdir()
    template.write_text(
        "platform: web\nsubject:\n  url: http://127.0.0.1/\n"
        "  context: {storageState: '${ hooks.login.statePath }'}\n",
        encoding="utf-8",
    )
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text("targets:\n  web:\n    extends: templates/web.yaml\n", encoding="utf-8")
    eff = resolve(load_config(config.read_text(encoding="utf-8"), path=config), "web")
    assert _context(eff).storage_state == "${ hooks.login.statePath }"


# --- confinement, the sandbox, and cleanup ---


@pytest.fixture
def area() -> Iterator[ScratchArea]:
    made = ScratchArea.create()
    yield made
    remove_scratch(made.root)


def test_an_in_container_path_maps_back_only_when_a_container_ran(
    tmp_path: Path, area: ScratchArea
) -> None:
    bindings = {"hooks.login.statePath": f"{sandbox.SCRATCH_MOUNT}/run/s.json"}
    inside = ScratchView((area.run_dir,), area.root)
    assert resolve_state_path(STATE, bindings, base_dir=tmp_path, scratch=inside) == str(
        area.run_dir / "s.json"
    )
    with pytest.raises(ValueError, match="scratch directories"):
        resolve_state_path(STATE, bindings, base_dir=tmp_path, scratch=ScratchView((area.run_dir,)))


def test_a_link_leading_out_of_the_scratch_directory_is_refused(
    tmp_path: Path, area: ScratchArea
) -> None:
    (tmp_path / "secret.json").write_text("{}", encoding="utf-8")
    (area.run_dir / "s.json").symlink_to(tmp_path / "secret.json")
    with pytest.raises(ValueError, match="scratch directories"):
        resolve_state_path(
            STATE,
            {"hooks.login.statePath": str(area.run_dir / "s.json")},
            base_dir=tmp_path,
            scratch=ScratchView((area.run_dir,)),
        )


def test_without_a_context_block_nothing_changes(tmp_path: Path) -> None:
    eff = _web_eff(tmp_path, HookPhases(), "null")
    s = _scenario()
    assert resolve_context_tokens(eff, s, {"hooks.a.b": "c"}) == (eff, s)


def test_the_container_mounts_the_scratch_parent_and_sees_its_own_path(
    tmp_path: Path, area: ScratchArea
) -> None:
    argv = sandbox.build_run_argv(
        HookSandbox.model_validate({"dockerImage": "img"}),
        image="img",
        container_name="c",
        bundle_cwd=str(tmp_path),
        raw_dir=str(tmp_path / "raw"),
        scratch_dir=str(area.root),
    )
    assert f"{area.root}:{sandbox.SCRATCH_MOUNT}" in argv
    runtime = sandbox.SandboxRuntime(
        sandbox=HookSandbox.model_validate({"dockerImage": "img"}),
        bundle_cwd=tmp_path,
        raw_dir=tmp_path,
        scratch_dir=area.root,
    )
    wrapped = runtime.wrap(["x"], {"BAJUTSU_SCRATCH_DIR": str(area.run_dir)}, {}, None)
    assert f"BAJUTSU_SCRATCH_DIR={sandbox.SCRATCH_MOUNT}/run" in wrapped


def test_a_dead_runs_scratch_directories_are_swept(tmp_path: Path) -> None:
    stale = hc.raw_root(tmp_path, "old")
    scratch = ScratchArea.create()
    hc.record_scratch(stale, scratch.root)
    (stale / "owner.pid").write_text("not a pid", encoding="utf-8")

    hc.raw_root(tmp_path, "new")

    assert not scratch.root.exists() and not stale.exists()


def test_the_sweep_deletes_no_directory_bajutsu_did_not_name(tmp_path: Path) -> None:
    stale = hc.raw_root(tmp_path, "old")
    keep = tmp_path / "keep"
    keep.mkdir()
    assert not keep.name.startswith(SCRATCH_PREFIX)
    hc.record_scratch(stale, keep)
    (stale / "owner.pid").write_text("not a pid", encoding="utf-8")

    hc.raw_root(tmp_path, "new")

    assert keep.exists()


def test_a_worker_variable_never_stands_in_for_a_missing_scratch_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BAJUTSU_SCRATCH_DIR", os.fspath(tmp_path))
    out = tmp_path / "env.txt"
    entry = _script(tmp_path, "p.sh", f'echo "[${{BAJUTSU_SCRATCH_DIR:-}}]" > {out}')
    runner = hc.HookRunner(raw_dir=hc.raw_root(tmp_path / "runs", "r1"), base_dir=tmp_path)
    runner.run_list("beforeRun", [entry], hc.HookContext(run_id="r1", target="web"))
    assert out.read_text().strip() == "[]"
