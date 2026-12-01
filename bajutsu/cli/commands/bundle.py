"""`bajutsu bundle` — zip a config's directory into a reproducible project bundle (BE-0530).

The bundle is what a CI pipeline uploads as a `bundle` artifact and names per request by
`bundleArtifact`. It runs on the pipeline's machine and talks to no server: no device, no AI.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
import yaml

from bajutsu.common.cloud.devicefarm import DeviceFarmError
from bajutsu.common.project_bundle import write_bundle


def bundle(
    config: Annotated[
        Path, typer.Argument(help="the config file whose directory the bundle packs")
    ],
    out: Annotated[Path, typer.Option("--out", help="where to write the zip")],
    no_app: Annotated[
        bool,
        typer.Option(
            "--no-app",
            help="leave out each target's subject.path; send the app as binaryArtifact instead",
        ),
    ] = False,
) -> None:
    """Write a reproducible project bundle for a CI dispatch and print its sha256.

    The same tree always yields the same digest, so a pipeline can probe
    `GET /api/artifacts/exists?kind=bundle` before it uploads.
    """
    try:
        sha256 = write_bundle(config, out, no_app=no_app)
    except (OSError, ValueError, yaml.YAMLError, DeviceFarmError) as e:
        typer.echo(f"could not bundle {config}: {e}", err=True)
        raise typer.Exit(2) from e
    typer.echo(sha256)


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(bundle)
