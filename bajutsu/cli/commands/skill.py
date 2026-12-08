"""`bajutsu skill install` — copy the bundled scenario-authoring skill into a project (BE-0330)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated

import typer

from bajutsu import __version__

skill_app = typer.Typer(help="Install Bajutsu's Claude Code skill.", no_args_is_help=True)

# Shipped as ordinary package data next to the code, so the copy always matches this version.
BUNDLE = Path(__file__).resolve().parent.parent.parent / "scenario_author_skill"
DEFAULT_DEST = Path(".claude/skills/bajutsu-scenario-author")
# Written into every install so a later run can tell its own output from a directory it must not
# overwrite: a re-run after a `bajutsu` upgrade refreshes the former without `--force`.
MARKER = ".bajutsu-skill-install"


class ProtectedDestinationError(Exception):
    """The destination is a directory that replacing would wipe out far more than a skill."""


def protected_reason(dest: Path) -> str | None:
    """Name why *dest* must never be replaced, or return None when replacing it is safe."""
    # A symlink is unlinked rather than emptied, so only a real directory can take its tree with it.
    if not dest.is_dir() or dest.is_symlink():
        return None
    target = dest.resolve()
    cwd = Path.cwd().resolve()
    if target.parent == target:
        return "a filesystem root"
    try:
        if target == Path.home().resolve():
            return "the home directory"
    except RuntimeError:
        pass  # No resolvable home means no home directory to protect.
    if target == cwd:
        return "the current directory"
    if target in cwd.parents:
        return "an ancestor of the current directory"
    return None


def install_bundle(dest: Path, *, force: bool = False) -> None:
    """Copy the skill bundle to *dest*, replacing a prior install of it.

    Args:
        dest: The skill directory to create, e.g. `.claude/skills/bajutsu-scenario-author`.
        force: Replace *dest* even when no prior install produced it.

    Raises:
        ProtectedDestinationError: *dest* is a root, the home directory, the current directory, or
            an ancestor of it. Even *force* does not override this.
        FileExistsError: *dest* exists, no prior install produced it, and *force* is not set.
    """
    # Checked before the marker too: a planted marker file must not make `$HOME` look replaceable.
    reason = protected_reason(dest)
    if reason is not None:
        raise ProtectedDestinationError(reason)
    # `exists()` follows links, so a dangling one needs its own test to be replaceable.
    if dest.exists() or dest.is_symlink():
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
    dest: Annotated[
        Path, typer.Option("--dest", help="Where to put the skill directory.")
    ] = DEFAULT_DEST,
    force: Annotated[
        bool, typer.Option("--force", help="Replace a directory not made by install.")
    ] = False,
) -> None:
    """Copy the scenario-authoring skill into this project's `.claude/skills/`.

    The skill drafts a target and scenarios from the project's source and checks them with
    Bajutsu's device-free tools. This command only copies files; it calls no model. A destination a
    previous install produced is refreshed in place; any other existing path exits 1 unless
    `--force` is given. The current directory, its ancestors, the home directory, and a filesystem
    root are refused even with `--force`.
    """
    try:
        install_bundle(dest, force=force)
    except ProtectedDestinationError as exc:
        typer.echo(f"refusing to replace {dest}: it is {exc}, even with --force")
        raise typer.Exit(1) from None
    except FileExistsError:
        typer.echo(f"{dest} already exists and was not made by `bajutsu skill install`;")
        typer.echo("pass --force to replace it")
        raise typer.Exit(1) from None
    typer.echo(f"installed the bajutsu-scenario-author skill ({__version__}) into {dest}")


def register(app: typer.Typer) -> None:
    """Register the `skill` command group on the Typer app."""
    app.add_typer(skill_app, name="skill")
