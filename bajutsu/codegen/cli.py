"""`bajutsu codegen` — generate a native test from a scenario (no AI; structural mapping)."""

from __future__ import annotations

from pathlib import Path

import typer

from bajutsu.cli._shared import DEFAULT_CONFIG, _load_effective
from bajutsu.cli.options import ConfigOption, TargetOption
from bajutsu.codegen import EMIT_TARGETS, CodegenError, generate_test
from bajutsu.common.scenario import (
    _scenarios_declaring_targets,
    load_scenarios,
    parse_yaml_named,
)


def codegen(
    scenario: str,
    target_name: TargetOption,
    emit: str = typer.Option(
        "xcuitest", "--emit", help="output format (xcuitest | playwright | uiautomator)"
    ),
    out: str = typer.Option("-", "--out", "-o", help="output file, or - for stdout"),
    config: ConfigOption = DEFAULT_CONFIG,
) -> None:
    """Generate a native test from a scenario (no AI; structural mapping)."""
    if emit not in EMIT_TARGETS:
        typer.echo(f"unsupported --emit: {emit} (one of {', '.join(EMIT_TARGETS)})")
        raise typer.Exit(2)
    eff = _load_effective(config, target_name)
    scenario_path = Path(scenario)
    if not scenario_path.exists():
        typer.echo(f"scenario not found: {scenario}")
        raise typer.Exit(2)
    try:
        scenarios = parse_yaml_named(scenario_path, load_scenarios)
    except (OSError, ValueError) as e:
        # pydantic's ValidationError is a ValueError, and `parse_yaml_named` normalizes a YAML syntax
        # error into one (BE-0150); one clean line beats a traceback, as in `run`.
        typer.echo(f"failed to load scenario ({scenario_path}): {e}")
        raise typer.Exit(2) from None
    # Every generator emits against this run's single --target: a multi-target scenario's step
    # would silently lose which target it names, emitting a plausible-looking test that acts on
    # the wrong app with no error or marker (BE-0428) — refuse it instead, until a later unit
    # teaches codegen to emit per target.
    affected = _scenarios_declaring_targets(scenarios)
    if affected:
        typer.echo(
            "codegen cannot emit a multi-target scenario (targets:) yet (BE-0428); "
            f"affected scenario(s): {', '.join(affected)}"
        )
        raise typer.Exit(2)
    stem = Path(out).stem if out != "-" else scenario_path.stem
    try:
        code, _filename = generate_test(
            emit,
            scenarios,
            stem,
            eff,
            config_dir=Path(config).resolve().parent,
            base=scenario_path.parent,
        )
    except CodegenError as exc:
        # The cause is always printed; the CLI adds the config key to set for the two target causes.
        typer.echo(str(exc))
        if str(exc).startswith("playwright codegen needs a web target"):
            typer.echo(f"--emit playwright needs targets.{target_name}.subject.url (a web target)")
        elif str(exc).startswith("uiautomator codegen needs an Android target"):
            typer.echo(
                f"--emit uiautomator needs targets.{target_name}.subject.id (an Android target)"
            )
        raise typer.Exit(2) from exc
    if out == "-":
        typer.echo(code)
    else:
        Path(out).write_text(code, encoding="utf-8")
        typer.echo(f"wrote {len(scenarios)} scenario(s) -> {out}")


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(codegen)
