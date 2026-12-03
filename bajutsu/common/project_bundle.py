"""A project bundle: one config's directory as a reproducible zip (BE-0530).

A CI pipeline uploads the bundle as a `bundle` artifact and names it per request by
`bundleArtifact`. Its sha256 is the key the pipeline probes before it uploads, so the same tree zips
to the same bytes whatever its files' times and any mode bit but the executable one (`build_package`). Pure packaging: no server,
no device, no AI.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Sequence
from pathlib import Path

from bajutsu.common.cloud.devicefarm import build_package, is_package_excluded
from bajutsu.common.config import load_config_file, resolve
from bajutsu.common.config.schema import Config
from bajutsu.common.scenario import Step

# The name `find_bundle_config` looks for first, so a server finds the config whatever it was called.
BUNDLE_CONFIG = "bajutsu.config.yaml"


def confinement_error(config: Config) -> str | None:
    """Why a target's path field would leave the bundle once extracted elsewhere, or None.

    The server confines a bundle's config to wherever it extracts it, so this confines against a
    directory that is not the source: an absolute path into the source passes there and escapes here.
    """
    with tempfile.TemporaryDirectory(prefix="bajutsu-bundle-root-") as elsewhere:
        for name in config.targets:
            try:
                resolve(config, name).rebased(Path(elsewhere), confine=True)
            except ValueError as e:
                return f"target '{name}': {e}"
    return None


def write_bundle(config: Path, out: Path, *, no_app: bool = False) -> str:
    """Zip *config*'s directory into *out* and return the archive's sha256.

    The config travels at the root as `bajutsu.config.yaml`. Symlinks and the paths a Device Farm
    package leaves out (`.git`, `.venv`, `.env`, …) stay behind.

    Args:
        no_app: Leave out each target's `subject.path`, so the digest holds across app builds and
            the pipeline sends the app as `binaryArtifact` instead.

    Raises:
        ValueError: A target's path field resolves outside the config's directory, or under a
            directory the bundle leaves out.
        OSError: The config or its directory cannot be read, or *out* cannot be written.
    """
    loaded = load_config_file(config)
    if refusal := confinement_error(loaded):
        raise ValueError(refusal)
    root = config.resolve().parent
    if refusal := _excluded_field(loaded, root, no_app=no_app) or excluded_component(loaded, root):
        raise ValueError(refusal)
    excluded = {config.resolve().relative_to(root).as_posix()}
    if no_app:
        excluded |= _app_files(loaded, root)
    build_package(
        [(root, ".")],
        out,
        extra_texts={BUNDLE_CONFIG: config.read_text(encoding="utf-8")},
        exclude_arcnames=excluded | {BUNDLE_CONFIG},
    )
    return hashlib.sha256(out.read_bytes()).hexdigest()


def _excluded_field(config: Config, root: Path, *, no_app: bool) -> str | None:
    """Which target's path field lies under a directory `build_package` leaves out, or None."""
    for name in config.targets:
        eff = resolve(config, name).rebased(root, confine=True)
        dirs = eff.evidence_dirs
        app = None if no_app else getattr(eff.platform_config, "app_path", None)
        xcuitest = getattr(eff.platform_config, "xcuitest", None)
        for value in (
            dirs.scenarios,
            dirs.baselines,
            dirs.schemas,
            dirs.goldens,
            app,
            getattr(eff.platform_config, "source_root", None),
            xcuitest.test_runner if xcuitest is not None else None,
            *eff.seed_photos,
        ):
            rel = Path(value).resolve().relative_to(root) if value else None
            if rel is not None and is_package_excluded(rel.parts):
                return f"target '{name}': the bundle leaves out {rel.as_posix()}"
    return None


def hook_component_files(config: Config, root: Path) -> dict[str, list[str]]:
    """Each target's `hooks` component files, as the config load recorded them (BE-0512).

    Read from the entries the load expanded a target's `hooks.use` into: a command entry or cleanup
    rule carries its component (an absolute path), and so does a setup step, with a path relative
    to *root*; a conditional block records it on its children.
    """

    def steps_of(steps: Sequence[Step]) -> set[str]:
        found = {str((root / st.component).resolve()) for st in steps if st.component is not None}
        for st in steps:
            found |= steps_of(st.steps or [])
        return found

    found: dict[str, list[str]] = {}
    for name in config.targets:
        eff = resolve(config, name)
        files = {
            e.origin.component
            for entries in eff.hooks.lists.values()
            for e in entries
            if e.origin is not None
        }
        files |= {r.origin.component for r in eff.run_defaults.cleanup if r.origin is not None}
        files |= steps_of(eff.run_defaults.setup)
        if files:
            found[name] = sorted(files)
    return found


def excluded_component(config: Config, root: Path) -> str | None:
    """The first `hooks` component file under a directory the bundle leaves out, or None.

    Such a file would be missing on the worker, which then fails far from the cause.
    """
    for name, files in hook_component_files(config, root).items():
        for file in files:
            try:
                rel = Path(file).resolve().relative_to(root.resolve())
            except ValueError:
                continue  # outside the bundle: the containment rule refuses it elsewhere
            if is_package_excluded(rel.parts):
                return (
                    f"target '{name}': the bundle leaves out the hooks component {rel.as_posix()}"
                )
    return None


def _app_files(config: Config, root: Path) -> set[str]:
    """The arcnames of every target's `subject.path`: the file, or each file a `.app` holds."""
    names: set[str] = set()
    for name in config.targets:
        app = getattr(
            resolve(config, name).rebased(root, confine=True).platform_config, "app_path", None
        )
        if not app:
            continue
        path = Path(app)
        found = [p for p in path.rglob("*") if p.is_file()] if path.is_dir() else [path]
        names.update(p.relative_to(root).as_posix() for p in found)
    return names
