"""`reinstall: data`: empty an installed app's containers in place (BE-0592).

The files are deleted from the Mac, so every path `simctl` names is checked to be a container of
this Simulator before anything under it is touched. Whatever cannot be checked raises
`WipeUnavailable`, and the caller reinstalls instead: a reset that did not run never passes as one.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from bajutsu.common.backend_cli import simctl

# The container manager's record of which app owns the directory.
_METADATA_FILE = ".com.apple.mobile_container_manager.metadata.plist"
# What a container holds when iOS creates it. An app may write into one without creating it first.
_DATA_LAYOUT = ("Documents", "Library/Caches", "Library/Preferences", "SystemData", "tmp")
_GROUP_LAYOUT = ("Library/Caches", "Library/Preferences")


class WipeUnavailable(Exception):
    """The wipe cannot stand in for a reinstall of this app."""


@dataclass(frozen=True)
class Containers:
    """The directories one app's state lives in."""

    data: Path
    groups: tuple[Path, ...]

    def exist(self) -> bool:
        """Whether every directory is still there; an uninstall removes them."""
        return all(path.is_dir() for path in (self.data, *self.groups))


def _container(raw: str, udid: str) -> Path:
    path = Path(raw.strip()).resolve()
    parts = path.parts
    marker = (udid.casefold(), "data", "containers")
    # `<set>/<udid>/data/Containers/<kind>/…/<uuid>`: at least three levels below `Containers`, so
    # the directory holding every app's container is never one.
    inside = any(
        tuple(part.casefold() for part in parts[i : i + 3]) == marker and len(parts) >= i + 6
        for i in range(len(parts))
    )
    if not raw.strip() or not inside or not path.is_dir():
        raise WipeUnavailable(f"not a container of Simulator {udid}: {raw.strip()!r}")
    return path


def resolve_containers(e: simctl.Env, bundle_id: str) -> Containers:
    """Find *bundle_id*'s data and app-group containers.

    Raises:
        WipeUnavailable: the bundle cannot be read, it embeds an extension, or `simctl` named a
            path that is not one of this Simulator's containers.
    """
    app = e.app_container(bundle_id)
    if app is None or not Path(app).is_dir():
        raise WipeUnavailable(f"could not read {bundle_id}'s installed bundle")
    # An extension keeps its own data container, which the wipe has not been measured against.
    if any(next((Path(app) / sub).glob("*.appex"), None) for sub in ("PlugIns", "Extensions")):
        raise WipeUnavailable("the app embeds an extension")
    # One `<group id>\t<path>` line per group; the path may hold spaces.
    groups = tuple(
        _container(line.split(maxsplit=1)[-1], e.udid)
        for line in e.group_containers(bundle_id).splitlines()
        if line.strip()
    )
    return Containers(_container(e.data_container(bundle_id), e.udid), groups)


def _empty(container: Path, layout: tuple[str, ...]) -> None:
    for child in container.iterdir():
        if child.name == _METADATA_FILE:
            continue
        # A link is removed, never followed out of the container.
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    for sub in layout:
        (container / sub).mkdir(parents=True, exist_ok=True)


def wipe(containers: Containers) -> None:
    """Empty every container, leaving it as iOS creates it.

    Raises:
        OSError: a file could not be removed, so the containers are only partly empty.
    """
    _empty(containers.data, _DATA_LAYOUT)
    for group in containers.groups:
        _empty(group, _GROUP_LAYOUT)
