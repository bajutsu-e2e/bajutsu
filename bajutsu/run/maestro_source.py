"""`run --maestro`: translate one flow for the resolved target, and report on stderr (BE-0567)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import typer

from bajutsu.common.config import AndroidConfig, Effective, IosConfig, WebConfig
from bajutsu.maestro import DEFAULT_TIMEOUT_S, FlowError, Options, translate_flow


@dataclass(frozen=True)
class MaestroRun:
    """The `--maestro` flags of one invocation."""

    flow: Path
    timeout: float = DEFAULT_TIMEOUT_S
    while_max: int | None = None

    def translate(self, eff: Effective) -> str:
        """The translated scenario as YAML.

        Raises:
            typer.Exit: the flow cannot be read, or holds a command with no faithful translation;
                raised before any device is acquired.
        """
        try:
            translation = translate_flow(self.flow, self._options(eff))
        except FlowError as e:
            typer.echo(f"scenario の読み込みに失敗 ({self.flow}): {e}", err=True)
            raise typer.Exit(2) from None
        for finding in translation.findings:
            typer.echo(finding.render(), err=True)
        if translation.scenario_file is None:
            count = len(translation.unsupported)
            typer.echo(f"{self.flow} has {count} unsupported command(s); nothing was run", err=True)
            raise typer.Exit(2)
        return translation.dump()

    def _options(self, eff: Effective) -> Options:
        config = eff.platform_config
        if isinstance(config, WebConfig):
            return Options(
                "web", base_url=config.base_url, timeout=self.timeout, while_max=self.while_max
            )
        if isinstance(config, AndroidConfig):
            return Options(
                "android", app_id=config.package, timeout=self.timeout, while_max=self.while_max
            )
        app_id = config.bundle_id if isinstance(config, IosConfig) else ""
        return Options("ios", app_id=app_id, timeout=self.timeout, while_max=self.while_max)


def maestro_run_or_exit(
    flow: Path | None,
    *,
    dump: bool,
    timeout: float | None,
    while_max: int | None,
    target_name: str,
    scenario: list[str],
) -> MaestroRun | None:
    """Check the `--maestro*` flags together, returning None for a run without `--maestro`.

    Raises:
        typer.Exit: the flags contradict each other or are out of range.
    """
    problem = None
    if flow is None:
        if dump or timeout is not None or while_max is not None:
            problem = "--maestro-dump, --maestro-timeout and --maestro-while-max need --maestro"
    elif scenario:
        problem = "--maestro and --scenario cannot be combined"
    elif not target_name:
        problem = "--maestro needs --target: a Maestro flow declares no targets"
    elif not flow.is_file():
        problem = f"flow not found: {flow}"
    elif timeout is not None and not (math.isfinite(timeout) and timeout > 0):
        problem = "--maestro-timeout must be positive"
    elif while_max is not None and while_max < 1:
        problem = "--maestro-while-max must be at least 1"
    if problem:
        typer.echo(problem, err=True)
        raise typer.Exit(2)
    if flow is None:
        return None
    return MaestroRun(flow, DEFAULT_TIMEOUT_S if timeout is None else timeout, while_max)
