"""`bajutsu skill install` — copy the bundled scenario-authoring skill into a project (BE-0330)."""

from __future__ import annotations

import shutil
from pathlib import Path

import typer

from bajutsu import __version__

skill_app = typer.Typer(help="Install Bajutsu's Claude Code skill.", no_args_is_help=True)

# Shipped as ordinary package data next to the code, so the copy always matches this version.
BUNDLE = Path(__file__).resolve().parent.parent.parent / "scenario_author_skill"
DEFAULT_DEST = Path(".claude/skills/bajutsu-scenario-author")
# Written into every install so a later run can tell its own output from a directory it must not
# overwrite: a re-run after a `bajutsu` upgrade refreshes the former without `--force`.
MARKER = ".bajutsu-skill-install"


def install_bundle(dest: Path, *, force: bool = False) -> None:
    """Copy the skill bundle to *dest*, replacing a prior install of it.

    Args:
        dest: The skill directory to create, e.g. `.claude/skills/bajutsu-scenario-author`.
        force: Replace *dest* even when no prior install produced it.

    Raises:
        FileExistsError: *dest* exists, no prior install produced it, and *force* is not set.
    """
    if dest.exists():
        if not (force or (dest / MARKER).is_file()):
            raise FileExistsError(dest)
        if dest.is_dir() and not dest.is_symlink():
            shutil.rmtree(dest)
        else:
            dest.unlink()
    shutil.copytree(BUNDLE, dest, ignore=shutil.ignore_patterns("__pycache__"))
    (dest / MARKER).write_text(f"bajutsu {__version__}\n", encoding="utf-8")


@skill_app.command("install")
def install(
    dest: Path = typer.Option(DEFAULT_DEST, "--dest", help="Where to put the skill directory."),
    force: bool = typer.Option(False, "--force", help="Replace a directory not made by install."),
) -> None:
    """Copy the scenario-authoring skill into this project's `.claude/skills/`.

    The skill drafts a target and scenarios from the project's source and checks them with
    Bajutsu's device-free tools. This command only copies files; it calls no model. A destination a
    previous install produced is refreshed in place; any other existing path exits 1 unless
    `--force` is given.
    """
    try:
        install_bundle(dest, force=force)
    except FileExistsError:
        typer.echo(f"{dest} already exists and was not made by `bajutsu skill install`;")
        typer.echo("pass --force to replace it")
        raise typer.Exit(1) from None
    typer.echo(f"installed the bajutsu-scenario-author skill ({__version__}) into {dest}")


def register(app: typer.Typer) -> None:
    """Register the `skill` command group on the Typer app."""
    app.add_typer(skill_app, name="skill")
