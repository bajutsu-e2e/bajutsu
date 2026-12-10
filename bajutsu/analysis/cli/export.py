"""`bajutsu export` — archive a finished run as a single portable zip (BE-0060).

Bundles the whole `runs/<id>/` tree (report.html + its evidence) into one `.zip`, rooted under a
`<id>/` folder so the report's relative links resolve offline. Pure packaging of what the
deterministic run already wrote: no device, no AI, no effect on any verdict.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import typer

from bajutsu.cli._shared import resolve_run_dir
from bajutsu.common.report.archive import archive_run_dir
from bajutsu.common.run_identity.run_signature import sign_run
from bajutsu.common.run_identity.signing import SIGNING_KEY_VARIABLE, parse_signing_key
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR


def export(
    run: str = typer.Argument(..., help="a run id (under runs/) or a path to a run directory"),
    out: str = typer.Option(
        "", "-o", "--output", help="output zip path (default: <id>.zip beside the run dir)"
    ),
    force: bool = typer.Option(False, "--force", help="overwrite the output file if it exists"),
    runs: str = typer.Option(
        DEFAULT_RUNS_DIR, help="runs root (used when <run> is an id, not a path)"
    ),
    sign: bool = typer.Option(
        False,
        "--sign",
        help=f"sign the archive's executor claim with the signing key in ${SIGNING_KEY_VARIABLE}",
    ),
) -> None:
    """Archive an existing run into a single `.zip` for sharing / CI / offline viewing."""
    run_dir = resolve_run_dir(run, runs)
    if not run_dir.is_dir():
        typer.echo(f"run not found: {run}")
        raise typer.Exit(2)
    out_path = Path(out) if out else run_dir.parent / f"{run_dir.name}.zip"
    if out_path.exists() and not force:  # never silently overwrite (mirrors record)
        typer.echo(f"refusing to overwrite {out_path} (pass --force)")
        raise typer.Exit(2)
    replace = _signed_manifest(run_dir) if sign else None
    out_path.write_bytes(archive_run_dir(run_dir, replace=replace))
    typer.echo(f"wrote {out_path}")


def _signed_manifest(run_dir: Path) -> dict[str, bytes]:
    """The run's manifest signed with the key in the environment, never one passed as an argument."""
    token = parse_signing_key(os.environ.get(SIGNING_KEY_VARIABLE, ""))
    if token is None:
        typer.echo(
            f"--sign needs a signing key in ${SIGNING_KEY_VARIABLE} (issued with the API key)"
        )
        raise typer.Exit(2)
    try:
        manifest = sign_run(run_dir, key_id=token[0], seed=token[1])
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from e
    return {"manifest.json": json.dumps(manifest, indent=2, ensure_ascii=False).encode()}


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(export)
