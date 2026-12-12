"""`bajutsu verify` — check a finished run's signatures and step chain without serve (BE-0581).

Reads the run directory and the public keys the caller supplies. Nothing here runs a scenario,
calls a model, or recomputes a verdict.
"""

from __future__ import annotations

import typer

from bajutsu.cli._shared import resolve_run_dir
from bajutsu.common.run_identity.verify import verify_run
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR

_MARK = {"pass": "ok  ", "fail": "FAIL", "skipped": "skip", "absent": "none"}


def verify(
    run: str = typer.Argument(..., help="a run id (under --runs) or a run directory path"),
    api_key_public: str = typer.Option(
        "", "--api-key-public", help="the org API key's public key (hex), to check its signature"
    ),
    executor_public: str = typer.Option(
        "", "--executor-public", help="the execution environment's public key (hex)"
    ),
    org: str = typer.Option("", "--org", help="the org an attestation must have been made for"),
    deployment: str = typer.Option(
        "", "--deployment", help="the deployment an attestation must have been made for"
    ),
    runs: str = typer.Option(DEFAULT_RUNS_DIR, help="runs root (used for a bare run id)"),
) -> None:
    """Check a run's content digest, signature, attestation, and step chain.

    Exits 1 when a check fails. A signature whose key was not supplied is reported as skipped,
    not passed. The chain check proves internal consistency only.
    """
    run_dir = resolve_run_dir(run, runs)
    try:
        report = verify_run(
            run_dir,
            api_key_public=api_key_public or None,
            executor_public=executor_public or None,
            org_id=org or None,
            deployment=deployment or None,
        )
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from e
    for check in report.checks:
        line = f"{_MARK[check.status]}  {check.name}"
        typer.echo(f"{line}: {check.detail}" if check.detail else line)
    if not report.ok:
        raise typer.Exit(1)


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(verify)
