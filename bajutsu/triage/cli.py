"""`bajutsu triage` — diagnose a failed run and suggest a minimal fix (advisory only)."""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Literal

import typer

from bajutsu.analysis import trace as _trace
from bajutsu.cli._shared import (
    DEFAULT_CONFIG,
    _install_usage_ledger,
    _load_effective,
    _require_ai_credential,
    _warn_onscreen_secrets,
)
from bajutsu.common.agents.ai_redaction import ai_redactor
from bajutsu.common.analytics import usage as _usage
from bajutsu.common.config import Effective, IosConfig
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR, is_soft_deleted
from bajutsu.run import INTERNAL_MODULE as INTERNAL_RUN_MODULE
from bajutsu.triage import heuristic as _triage


def triage(
    run_dir: str = typer.Argument("", help="run directory (default: the latest under runs/)"),
    scenario: str = typer.Option(
        "", "--scenario", help="only the scenario whose name contains this"
    ),
    flaky: bool = typer.Option(
        False,
        "--flaky",
        help="cross-run mode: diagnose why --scenario intermittently passes/fails across --history "
        "(needs --ai)",
    ),
    history: str = typer.Option(
        "",
        "--history",
        help="with --flaky, a dir of past runs (each with a manifest.json) to contrast",
    ),
    runs: str = typer.Option(DEFAULT_RUNS_DIR, help="runs root (used when run_dir is omitted)"),
    ai: bool = typer.Option(
        False,
        "--ai",
        help="diagnose with Claude (needs ANTHROPIC_API_KEY) instead of the rule-based agent; "
        "required by --flaky",
    ),
    apply: str = typer.Option(
        "",
        "--apply",
        help="scenario source file to patch with the suggested fix (shows a dry-run diff)",
    ),
    write: bool = typer.Option(
        False,
        "--write",
        help="with --apply, write the patched file instead of only showing the diff",
    ),
    rerun: bool = typer.Option(
        False,
        "--rerun",
        help="after --write, re-run the patched scenario to verify the fix (needs --target + a device)",
    ),
    json_out: str = typer.Option(
        "",
        "--json",
        help="also write the diagnosis (and, with --apply, the fix diff + patched text) as JSON here",
    ),
    target_name: str = typer.Option("", "--target", help="target key, for --rerun"),
    backend: str = typer.Option("", "--backend", help="actuator backend, for --rerun"),
    udid: str = typer.Option("booted", "--udid", help="simulator udid, for --rerun"),
    config: str = typer.Option(DEFAULT_CONFIG, "--config", help="config path, for --rerun"),
    worker_config: Annotated[
        Path | None,
        typer.Option(
            "--worker-config",
            help="worker capability file for --rerun, passed to the run it starts (BE-0452)",
        ),
    ] = None,
) -> None:
    """Diagnose a failed run and suggest a minimal fix (advisory — never the pass/fail judge)."""
    if flaky:
        _flaky_triage(scenario, history, ai, apply, write, json_out, config, target_name)
        return
    path = Path(run_dir) if run_dir else _trace.latest_run(Path(runs))
    if path is None or not (path / "manifest.json").exists():
        typer.echo(f"no run found{f': {run_dir}' if run_dir else f' under {runs}/'}")
        raise typer.Exit(2)
    context = _triage.assemble(path, scenario or None)
    if context is None:
        typer.echo("no failed scenario to triage in this run")
        raise typer.Exit(0)
    # When patching a source file, diagnose against *its* text (not the run's normalized dump)
    # so a fix's `find` fragment matches the file that --apply edits — otherwise float/flow-style
    # normalization (`timeout: 2.0`, block selectors) makes fragment fixes miss.
    if apply:
        with contextlib.suppress(OSError):
            # _apply_fix reports the read failure below
            context = replace(context, scenario_yaml=Path(apply).read_text(encoding="utf-8"))
    agent: _triage.TriageAgent
    if ai:
        from bajutsu.common.agents.claude_triage import ClaudeTriageAgent

        # Resolve the target's `ai` config + redactor when a target is named, so triage uses the
        # configured provider/endpoint and masks the element tree / failure text it sends (BE-0047).
        # With no target it falls back to env-only provider config and a no-op redactor.
        eff = _ai_effective(config, target_name)
        _require_ai_credential(eff)
        # The failure screenshot, when one is attached, is sent to the AI as-is; on-screen secrets
        # are not redacted (BE-0151).
        _warn_onscreen_secrets(eff)
        agent = ClaudeTriageAgent(ai=eff.ai, redactor=ai_redactor(eff))
        # Attribute the triage agent's AI tokens/cost to the `triage` command (BE-0196).
        _install_usage_ledger(eff, "triage")
    else:
        agent = _triage.HeuristicTriageAgent()
    before = _usage.snapshot()
    result = agent.triage(context)
    typer.echo(_triage.render(context, result))
    # Only `--ai` triage calls the model; the heuristic agent's delta is empty, so this is silent.
    spent = _usage.snapshot() - before
    if spent.calls:
        typer.echo(spent.render(), err=True)
    if json_out:
        # `context.scenario_yaml` is the --apply file's own text (reloaded above), so the fix's
        # `find` fragment matches what a UI writes back — a dry-run preview, never a write here.
        applied = (
            _triage.apply_result(context.scenario_yaml, apply, result.fix)
            if apply and result.fix is not None
            else None
        )
        Path(json_out).write_text(
            json.dumps(
                _triage.result_payload(context, result, applied), ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )
    if not apply:
        return
    outcome = _apply_fix(result, apply, write)
    if rerun:
        blocked = _RERUN_BLOCKED.get(
            outcome, "" if target_name else "--rerun needs --target to run the patched scenario."
        )
        if blocked:
            typer.echo(f"\n{blocked}")
        else:
            _verify_rerun(apply, target_name, backend, udid, config, worker_config)


def _split_flaky_runs(
    runs_dir: Path, scenario_filter: str
) -> tuple[str | None, list[Path], list[Path], str | None]:
    """Split a runs dir into one scenario's passing / failing run dirs (the cross-run inputs).

    The scenario's exact name is resolved from the first run whose scenario name contains
    `scenario_filter`; only runs holding that exact scenario are then classified by its verdict, so a
    substring shared by two scenarios never mixes them. The content fingerprint is adopted from the
    first run that actually carries one, and later runs whose fingerprint differs are dropped:
    `--flaky` contrasts verdict flips at ONE definition, so a run recorded after the scenario was
    edited is a different test, not flaky evidence. Runs with no stamped fingerprint are kept (the
    pre-provenance grace). Returns `(None, [], [], None)` when no run matches.
    """
    name: str | None = None
    scenario_hash: str | None = None
    pass_dirs: list[Path] = []
    fail_dirs: list[Path] = []
    runs = (
        d for d in runs_dir.iterdir() if (d / "manifest.json").is_file() and not is_soft_deleted(d)
    )
    for run_dir in sorted(runs):
        try:
            manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(manifest, dict):
            continue
        scenarios = manifest.get("scenarios") or []
        match = next((s for s in scenarios if scenario_filter in str(s.get("scenario", ""))), None)
        if match is None:
            continue
        provenance = manifest.get("provenance")
        stamped = provenance.get("scenarioHash") if isinstance(provenance, dict) else None
        run_hash = stamped if isinstance(stamped, str) else None
        if name is None:
            name = str(match.get("scenario"))
        if str(match.get("scenario")) != name:
            continue
        if run_hash is not None:
            # Adopt the reference fingerprint from the first run that actually has one — not the
            # literal first match, which may predate provenance stamping. Locking `None` there
            # would disable this guard for every later run and let two definitions mix again.
            if scenario_hash is None:
                scenario_hash = run_hash
            elif run_hash != scenario_hash:
                continue  # a different content fingerprint isn't the same flaky scenario
        (pass_dirs if match.get("ok") else fail_dirs).append(run_dir)
    return name, pass_dirs, fail_dirs, scenario_hash


def _flaky_triage(
    scenario: str,
    history: str,
    ai: bool,
    apply: str,
    write: bool,
    json_out: str,
    config: str,
    target_name: str,
) -> None:
    """Cross-run flaky triage: contrast a scenario's passing/failing runs and propose a fix (BE-0220).

    The Half-2 counterpart to single-run triage. It reasons over the delta between a scenario's
    passing and failing runs, so its only agent is AI-backed (`--ai` required); the output is a
    reviewable proposal diff with any laxer warnings — never a verdict, never an auto-edit.
    """
    if not scenario:
        typer.echo("--flaky needs --scenario <name> to pick the flaky scenario")
        raise typer.Exit(2)
    if not history:
        typer.echo("--flaky needs --history <runs-dir> to contrast passing and failing runs")
        raise typer.Exit(2)
    if not ai:
        typer.echo("--flaky diagnosis needs --ai (cross-run triage has no rule-based agent)")
        raise typer.Exit(2)
    runs_dir = Path(history)
    if not runs_dir.is_dir():
        typer.echo(f"runs directory not found: {history}")
        raise typer.Exit(2)
    name, pass_dirs, fail_dirs, scenario_hash = _split_flaky_runs(runs_dir, scenario)
    if name is None:
        typer.echo(f"no run under {history}/ holds a scenario matching {scenario!r}")
        raise typer.Exit(2)
    context = _triage.assemble_cross_run(
        pass_dirs, fail_dirs, scenario=name, scenario_hash=scenario_hash
    )
    if context is None:
        # assemble_cross_run returns None when either side is empty; name the one that's missing.
        missing = "failing" if not fail_dirs else "passing"
        typer.echo(f"{name}: no {missing} run to contrast — nothing to diagnose as flaky")
        raise typer.Exit(0)
    from bajutsu.common.agents.claude_triage import ClaudeCrossRunTriageAgent

    eff = _ai_effective(config, target_name)
    _require_ai_credential(eff)
    # The representative screenshots, when attached, are sent to the AI as-is (BE-0151).
    _warn_onscreen_secrets(eff)
    agent: _triage.CrossRunTriageAgent = ClaudeCrossRunTriageAgent(
        ai=eff.ai, redactor=ai_redactor(eff)
    )
    _install_usage_ledger(eff, "triage")
    before = _usage.snapshot()
    result = agent.triage_flaky(context)
    typer.echo(_triage.render_cross_run(context, result))
    spent = _usage.snapshot() - before
    if spent.calls:
        typer.echo(spent.render(), err=True)
    if json_out:
        applied = (
            _triage.apply_result(context.scenario_yaml, apply, result.fix)
            if apply and result.fix is not None
            else None
        )
        Path(json_out).write_text(
            json.dumps(
                _triage.cross_run_payload(context, result, applied), ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )
    if apply:
        _apply_fix(result, apply, write)


def _ai_effective(config: str, target_name: str) -> Effective:
    """The effective config for `--ai` triage: the named target's, or an env-only default (BE-0047).

    Triage runs against a saved run dir and may have no `--target` / config — then provider config
    comes from the environment alone and there is nothing to redact. When a target is named it
    carries the target's `ai` block, `redact` keys, and secret names.
    """
    if target_name:
        return _load_effective(config, target_name)
    from bajutsu.common.scenario import Redact

    return Effective(
        target="",
        platform_config=IosConfig(),
        backend=["ios"],
        locale="",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )


type _FixOutcome = Literal["wrote", "refused", "unwritten"]

# Why `--rerun` has nothing to run, per outcome that left the file as it was. A refusal gets its own
# line because pointing it at `--write` would send the user into the exit 2.
_RERUN_BLOCKED: dict[_FixOutcome, str] = {
    "refused": "--rerun skipped: the laxer guard rejected the fix, so nothing was applied.",
    "unwritten": "--rerun needs --write (nothing was applied to re-run).",
}


def _apply_fix(result: _triage.Triage, target: str, write: bool) -> _FixOutcome:
    """Render (and optionally write) the suggested fix, and say what became of it.

    A fix the laxer guard flags, or whose patched text no longer loads as a scenario, is shown but
    never written (BE-0023): `--write` then exits 2 and leaves the file as it was. That refusal is
    told apart from a dry run or a no-op so a caller never hints that `--write` would apply it.
    """
    if result.fix is None:
        typer.echo("\nno applicable structured fix for this failure (advisory only).")
        return "unwritten"
    try:
        src = Path(target).read_text(encoding="utf-8")
    except OSError as exc:
        typer.echo(f"\ncannot read {target}: {exc}")
        raise typer.Exit(2) from None
    patched, count = _triage.apply_fix(src, result.fix)
    if count == 0:
        typer.echo(
            f"\nfix: {result.fix.summary} — `{result.fix.find}` not found in {target} (no-op)"
        )
        return "unwritten"
    typer.echo(
        f"\nfix: {result.fix.summary} ({count} occurrence{'' if count == 1 else 's'} in {target})"
    )
    typer.echo(_triage.diff_fix(src, patched, target))
    warnings = _triage.flag_laxer(src, result.fix)
    if warnings:
        typer.echo("laxer-guard warnings (BE-0023):")
        for warning in warnings:
            typer.echo(f"  ! {warning}")
        typer.echo(f"not writing {target}: the fix would weaken or break the scenario.")
        if write:
            raise typer.Exit(2)
        return "refused"
    if not write:
        typer.echo("dry-run — re-run with --write to apply.")
        return "unwritten"
    Path(target).write_text(patched, encoding="utf-8")
    typer.echo(f"wrote {target}")
    return "wrote"


def _rerun_command(
    target: str,
    target_name: str,
    backend: str,
    udid: str,
    config: str,
    worker_config: Path | None = None,
) -> list[str]:
    """The `bajutsu run` invocation that re-checks a patched scenario.

    Kept `--no-erase` to reuse the current device state: the flag overrides the scenario's
    `preconditions.subject.reinstall: erase` and the target's, so a patched scenario that erases still
    reruns on the device as the failure left it. Built as a list so it is easy to assert in
    tests. The `--worker-config` is forwarded like `--udid`, so a rerun reaches the same `appium`
    grid the failed run did (BE-0452).
    """
    # The internal run module, not the public wrapper: this caller may kill the run, and the kill must
    # reach the run itself, not a wrapper whose child lives on in a session of its own (BE-0449).
    cmd = [
        sys.executable,
        "-m",
        INTERNAL_RUN_MODULE,
        "--scenario",
        target,
        "--target",
        target_name,
        "--config",
        config,
        "--no-erase",
    ]
    if backend:
        cmd += ["--backend", backend]
    if udid:
        cmd += ["--udid", udid]
    if worker_config is not None:
        cmd += ["--worker-config", str(worker_config)]
    return cmd


def _verify_rerun(
    target: str,
    target_name: str,
    backend: str,
    udid: str,
    config: str,
    worker_config: Path | None = None,
) -> None:
    """Run the patched scenario and report whether the fix holds."""
    cmd = _rerun_command(target, target_name, backend, udid, config, worker_config)
    typer.echo(f"\nre-running {target} to verify the fix ...")
    code = subprocess.call(cmd)
    typer.echo(
        "fix verified — the scenario now passes."
        if code == 0
        else "the scenario still fails after the fix; further diagnosis needed."
    )


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(triage)
