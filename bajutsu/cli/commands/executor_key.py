"""`bajutsu executor-key` — make the signing key of a registered environment (BE-0581).

The private seed is made on the machine that runs scenarios and never leaves it: only the public
half goes to serve at registration. Nothing here touches a run or a verdict.
"""

from __future__ import annotations

import os
from pathlib import Path

import typer

from bajutsu.common.run_identity.attestation import (
    ExecutorCredential,
    format_executor_key,
    parse_seed,
)
from bajutsu.common.run_identity.signing import generate_signing_pair, valid_key_id

executor_key_app = typer.Typer(
    help="Make the signing key of a registered execution environment.", no_args_is_help=True
)


@executor_key_app.command("new")
def new(
    out: str = typer.Option(
        "executor-seed.key", "-o", "--output", help="where to write the private seed"
    ),
    force: bool = typer.Option(False, "--force", help="overwrite the output file if it exists"),
) -> None:
    """Make a key pair: write the seed to a file, and print the public key.

    Send the public key to serve when you register the environment. Only you can read the seed
    file. On native Windows the file instead takes the permissions of its folder, or those of
    the file `--force` overwrites.
    """
    path = Path(out)
    # A symlink would put the seed in a file this command did not name.
    if path.is_symlink():
        typer.echo(f"refusing to write through the symlink {path}")
        raise typer.Exit(2)
    if path.exists() and not force:
        typer.echo(f"refusing to overwrite {path} (pass --force)")
        raise typer.Exit(2)
    seed, public_key = generate_signing_pair()
    # Where the host has it, O_NOFOLLOW also refuses a symlink planted after the check above.
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o600)
        with os.fdopen(fd, "w") as f:
            # `os.open` honours its mode only when it creates the file, so `--force` over an
            # existing one would otherwise keep that file's looser permissions.
            os.fchmod(f.fileno(), 0o600)
            f.write(seed + "\n")
    except OSError as e:
        typer.echo(f"cannot write {path}: {e.strerror}")
        raise typer.Exit(2) from e
    typer.echo(f"wrote the seed to {path}")
    typer.echo(f"public key: {public_key}")


@executor_key_app.command("token")
def token(
    seed_file: str = typer.Argument(..., help="the seed file `executor-key new` wrote"),
    executor_id: str = typer.Option(..., "--id", help="the id serve returned at registration"),
    org: str = typer.Option(..., "--org", help="the org the environment is registered in"),
    deployment: str = typer.Option(..., "--deployment", help="the deployment name serve returned"),
) -> None:
    """Print the token `bajutsu run` reads from $BAJUTSU_EXECUTOR_KEY."""
    try:
        seed = parse_seed(Path(seed_file).read_text(encoding="utf-8"))
    except OSError as e:
        typer.echo(f"cannot read {seed_file}: {e.strerror}")
        raise typer.Exit(2) from e
    except UnicodeDecodeError as e:
        typer.echo(f"cannot read {seed_file}: it is not text")
        raise typer.Exit(2) from e
    if seed is None or not valid_key_id(executor_id):
        typer.echo("the seed file or the executor id is malformed")
        raise typer.Exit(2)
    typer.echo(format_executor_key(ExecutorCredential(executor_id, org, deployment, seed)))


def register(app: typer.Typer) -> None:
    """Register the `executor-key` command group on the Typer app."""
    app.add_typer(executor_key_app, name="executor-key")
