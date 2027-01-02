"""CLI options that several commands declare the same way.

An option whose help text differs between commands stays with its command. Each alias carries only
the Typer declaration, so a command still states its own default.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from bajutsu.cli._shared import CONFIG_SOURCE_HELP, WORKER_CONFIG_HELP

TargetOption = Annotated[str, typer.Option("--target")]
"""The one target a command runs against; declare it without a default to make it required."""

ConfigOption = Annotated[str, typer.Option("--config")]
UdidOption = Annotated[str, typer.Option("--udid")]
BackendOption = Annotated[str, typer.Option("--backend")]
WorkerConfigOption = Annotated[
    Path | None, typer.Option("--worker-config", help=WORKER_CONFIG_HELP)
]
ConfigSourceOption = Annotated[
    str, typer.Option("--config-source", hidden=True, help=CONFIG_SOURCE_HELP)
]
EraseOption = Annotated[
    bool,
    typer.Option(
        "--erase/--no-erase",
        help="erase the device before launching (app must be installed); the target's "
        "subject.reinstall: erase "
        "does not apply here (default: erase)",
    ),
]
AlertVisionInstructionOption = Annotated[
    str,
    typer.Option(
        "--alert-vision-instruction",
        help="free text the AI vision guard reads instead of dismissing the prompt",
    ),
]
RunsRootOption = Annotated[str, typer.Option(help="runs root (used when run_dir is omitted)")]
JsonReportFlag = Annotated[
    bool, typer.Option("--json", help="emit the report as JSON instead of text")
]
