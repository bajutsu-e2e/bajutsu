"""Compose a `(config, scenarios, binary)` artifact triple into one materialized tree (BE-0268).

The runner needs a single self-contained tree its config's relative `scenarios`/`appPath`/
`baselines`/`setup` resolve against — exactly what BE-0073's combined bundle already gives it.
This module is the sibling that assembles the same shape from three independently-uploaded,
content-addressed artifacts instead of one zip: the `config` artifact's bytes become
`bajutsu.config.yaml` at the tree root, and the `binary` artifact is placed at each target's
resolved `appPath` — extracted as a directory when the config declares a `.app` bundle, written as a
raw file otherwise (an `.ipa`, an Android `.apk`).

The `scenarios` artifact comes in either of two shapes. A **zip** of the scenario subtree is unzipped
directly at the root (so its entries must already be relative to the root — `scenarios/…`,
`baselines/…`, `setup/…` — with no extra wrapping folder, a stricter contract than the legacy
bundle's "one level down" tolerance). A **single YAML file** is instead written into the directory
each target's `scenarios` field names, so dropping one `smoke.yaml` composes without zipping it first;
the two are told apart by content (`zipfile.is_zipfile`), never by filename.

`validate_bundle_config` (BE-0073/BE-0051's path-confinement + loadable-config check) is reused
unmodified; the new check here is *coherence*: an artifact that lands in the wrong place is rejected.
An artifact the caller did not supply is not an error at bind time (BE-0552): `missing_legs` reports
it and the run gate refuses a job that reads it, so a run on a half-built tree stays refused
(directive 2)."""

from __future__ import annotations

import re
import shutil
import tempfile
import zipfile
from collections.abc import Collection
from pathlib import Path, PurePosixPath

import yaml

from bajutsu.common.config import Effective, WebConfig, load_config_file, resolve
from bajutsu.serve.uploads import extract_bundle, validate_bundle_config

# Everything a single-file `scenarios` artifact's basename may NOT contain. The dropped filename is
# untrusted client input, so its stem is filtered down to this allowlist before it is ever joined
# onto a path — a positive character allowlist (not a blocklist), so no path separator, `..`, NUL, or
# other traversal byte can survive into the write path (defense against CodeQL's "uncontrolled data
# in a path expression", and correct regardless).
_UNSAFE_NAME_CHARS = re.compile(r"[^A-Za-z0-9._-]+")

# Suffixes whose `binary` artifact is a zip of a directory bundle to extract in place, rather than
# a single file to write as-is. An explicit allowlist (not "anything else is raw") so a typo'd or
# novel suffix fails loud here — at bind time — instead of silently producing a corrupt non-zip
# file that only fails opaquely later, at install time.
_ZIP_SUFFIXES = frozenset({".app"})


class CompositionError(ValueError):
    """A triple could not be composed into a coherent tree: a supplied artifact doesn't
    extract/place cleanly. A `ValueError`
    subclass so callers' `except ValueError` covers it, mirroring `BundleError`."""


def _place_binary(binary_path: Path, app_path: Path) -> None:
    """Place the `binary` artifact's bytes at *app_path*: unzip into it if the config declares a
    directory bundle (`.app`), otherwise copy the raw bytes as a single file. `shutil.copyfile`
    streams rather than buffering the whole (up to 1 GiB) binary in memory."""
    if app_path.suffix in _ZIP_SUFFIXES:
        app_path.mkdir(parents=True, exist_ok=True)
        extract_bundle(binary_path, app_path)
    else:
        app_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(binary_path, app_path)


def _safe_scenario_name(name: str | None) -> str:
    """A confined `*.yaml` basename for a single-file `scenarios` artifact dropped into a target's
    scenarios directory. The dropped *name* is untrusted, so its stem is reduced to an allowlist of
    `[A-Za-z0-9._-]` (`_UNSAFE_NAME_CHARS`) — stripping every path separator and traversal byte, so
    the result can only ever be a leaf name inside the directory — then the extension is normalized
    to `.yaml` (the runner's scenario listing globs `*.yaml`, not `*.yml`, so a dropped `login.yml`
    must land as `login.yaml` to be discoverable), falling back to `scenario.yaml` when nothing
    usable remains."""
    stem = _UNSAFE_NAME_CHARS.sub("", Path(name or "").stem)[:100].strip("._-")
    return f"{stem or 'scenario'}.yaml"


def _place_scenarios_and_binaries_and_check_coherence(
    root: Path,
    scenarios_path: Path | None,
    scenarios_is_zip: bool,
    scenarios_filename: str | None,
    binary_path: Path | None,
) -> None:
    """Place the single-file `scenarios` artifact and the `binary` artifact where each target's config
    names them, and reject the triple if a supplied artifact didn't land at the expected path. A zip `scenarios` artifact is already unzipped
    at the root by the caller and only checked for existence here (catching e.g. an extra wrapping
    folder — no "one level down" tolerance, unlike a legacy bundle); a single-YAML artifact is written
    into the config-named directory instead, since the target is unknown until the config loads.
    `resolve(...).rebased(root)` already confines every path to *root*. A supplied-but-unused artifact
    is not an error — one artifact may be composed against several configs that don't all need it."""
    config_path = root / "bajutsu.config.yaml"
    cfg = load_config_file(config_path)
    placed: set[Path] = set()
    for name in cfg.targets:
        eff = resolve(cfg, name).rebased(root)
        # An unsupplied leg stays unfilled (BE-0552): the bind records no readiness, `missing_legs`
        # derives it from the config on each request, and the run gate refuses a job that reads it.
        if eff.evidence_dirs.scenarios is not None and scenarios_path is not None:
            scenarios_dir = Path(eff.evidence_dirs.scenarios)
            if not scenarios_is_zip:
                # A single scenario file: the config names a directory, so create it and drop the
                # file in under a `*.yaml` name the runner's listing will find.
                scenarios_dir.mkdir(parents=True, exist_ok=True)
                (scenarios_dir / _safe_scenario_name(scenarios_filename)).write_bytes(
                    scenarios_path.read_bytes()
                )
            if not scenarios_dir.is_dir():
                raise CompositionError(
                    f"target {name!r}'s scenarios path {eff.evidence_dirs.scenarios!r} was not found after "
                    "extraction — check the scenarios zip has no wrapping folder"
                )
        if binary_path is None or isinstance(eff.platform_config, WebConfig):
            continue
        if eff.platform_config.app_path is None:
            continue
        target = Path(eff.platform_config.app_path)
        if target not in placed:
            _place_binary(binary_path, target)
            placed.add(target)
        if not target.exists():
            raise CompositionError(
                f"target {name!r}'s appPath {target!r} was not found after placement"
            )


# The legs a target's config names, each as the field that must be filled for a job to read it.
MissingLeg = dict[str, str]


def missing_legs(
    config_path: Path, supplied: Collection[str], *, strict: bool = False
) -> list[MissingLeg]:
    """The legs *config_path* names that no *supplied* artifact fills, as `{"target", "leg"}` rows.

    Reads the config and the tree beside it (app-agnostic, BE-0552), so the list cannot drift from
    stored state: a target with a scenarios dir needs `scenarios` until an artifact supplies it or the
    dir holds a scenario already (a `record` job authors into it), and one with an `appPath` needs
    `binary`. An
    unreadable config reports nothing for the report endpoints, since the bind already refused it;
    the run gate passes *strict* so the same failure refuses the job instead of letting it through.
    """
    try:
        cfg = load_config_file(config_path)
        rows = []
        for name in cfg.targets:
            eff = resolve(cfg, name)
            scenarios = eff.rebased(config_path.parent).evidence_dirs.scenarios
            if (
                scenarios is not None
                and "scenarios" not in supplied
                and not any(Path(scenarios).glob("*.yaml"))
            ):
                rows.append({"target": name, "leg": "scenarios"})
            native = eff.platform_config
            if (
                not isinstance(native, WebConfig)
                and native.app_path is not None
                and "binary" not in supplied
            ):
                rows.append({"target": name, "leg": "binary"})
    except (OSError, ValueError, KeyError, yaml.YAMLError):
        if strict:
            raise
        return []
    return rows


def materialize_composition(
    config_path: Path,
    scenarios_path: Path | None,
    binary_path: Path | None,
    *,
    compositions_dir: Path,
    composition_id: str,
    scenarios_filename: str | None = None,
) -> Path:
    """Assemble a `(config, scenarios, binary)` triple into a fresh, content-addressed tree under
    *compositions_dir*, keyed by *composition_id* (a caller-computed digest of the triple) — a
    cache hit returns the existing tree with no re-assembly, mirroring `materialize_bundle`'s trust
    boundary: this replica already proved this exact triple once (BE-0268).

    A `scenarios` artifact is a zip of the scenario subtree or a single YAML file, told apart by
    content (`zipfile.is_zipfile`): a zip is extracted at the root, a single file is written into the
    directory the config names, under *scenarios_filename* normalized to a `*.yaml` basename (default
    `scenario.yaml`). *scenarios_filename* is ignored for a zip.

    Raises `CompositionError` (a supplied artifact did not land where the config names it), `BundleError` (an
    invalid zip, zip-slip, or a resource bound crossed while extracting `scenarios`/`binary`), or a
    `load_config_file`/`rebased` failure (`OSError` / `ValueError` / `yaml.YAMLError`). `OSError` and
    `yaml.YAMLError` are not `ValueError` subclasses, so the call site catches the three explicitly
    (`except (OSError, ValueError, yaml.YAMLError)`) rather than a bare `except ValueError`. A
    failure leaves no partial cache entry.
    """
    compositions_dir.mkdir(parents=True, exist_ok=True)
    dest = compositions_dir / composition_id
    if dest.exists():
        return dest
    tmp = Path(tempfile.mkdtemp(dir=compositions_dir, prefix=f".{composition_id}.tmp-"))
    scenarios_is_zip = scenarios_path is not None and zipfile.is_zipfile(scenarios_path)
    try:
        # Extract a zip scenarios artifact *before* writing the config: it is untrusted content, and
        # `extract_bundle` only guards against zip-slip/zip-bombs, not a top-level entry that
        # happens to be named `bajutsu.config.yaml`. Writing the trusted config bytes last means
        # such an entry is silently overwritten by the real config, never the other way around —
        # composition never binds/validates a config the caller didn't upload as the `config`
        # artifact. A single-YAML scenarios artifact carries no such entry; it is placed later, once
        # the config names its directory.
        if scenarios_path is not None and scenarios_is_zip:
            extract_bundle(scenarios_path, tmp)
        (tmp / "bajutsu.config.yaml").write_bytes(config_path.read_bytes())
        _place_scenarios_and_binaries_and_check_coherence(
            tmp, scenarios_path, scenarios_is_zip, scenarios_filename, binary_path
        )
        # Defense-in-depth: `_place_scenarios_and_binaries_and_check_coherence` already rebased every target
        # against `tmp`, so this mostly re-checks the same paths. It stays as the single reused
        # BE-0073/BE-0051 confinement gate every materialize path funnels through — cheap over one
        # freshly written tree, and keeps this path from silently drifting if that helper's checks
        # ever narrow.
        validate_bundle_config(tmp)
        try:
            tmp.rename(dest)
        except OSError:
            # A concurrent call won the rename; its tree is valid (same composition_id), so drop ours.
            if not dest.exists():
                raise
            shutil.rmtree(tmp, ignore_errors=True)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dest


def scenarios_zip_strays(zip_path: Path, scenarios_rel: PurePosixPath) -> list[str]:
    """The entries of a `scenarios` override zip that sit outside *scenarios_rel* (BE-0431).

    An override replaces one target's scenarios directory and nothing else, so an entry elsewhere —
    an `appPath` binary, a baseline — would overwrite part of the bound tree the job's provenance
    never names. Raises `zipfile.BadZipFile` for an unreadable archive.
    """
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
    return [
        name
        for name in names
        if ".." in (entry := PurePosixPath(name)).parts
        or (entry != scenarios_rel and scenarios_rel not in entry.parents)
    ]


def _check_scenarios_override(
    root: Path, eff: Effective, scenarios_dir: Path, zip_path: Path
) -> None:
    """Refuse a `scenarios` override whose replacement would reach past the scenarios directory.

    Emptying the directory is what makes a branch's deleted scenario disappear, so that directory
    must hold nothing else the job needs: a config naming `scenarios: .`, or one sharing or nesting
    its `appPath` or baselines under it, would have the replacement delete them.
    """
    resolved = scenarios_dir.resolve()
    if resolved == root.resolve():
        raise CompositionError("a scenarios override cannot replace the whole tree (scenarios: .)")
    app_path = None if isinstance(eff.platform_config, WebConfig) else eff.platform_config.app_path
    dirs = eff.evidence_dirs
    for kept in (app_path, dirs.baselines, dirs.schemas, dirs.goldens):
        if kept is not None and resolved in (kept_dir := Path(kept).resolve(), *kept_dir.parents):
            raise CompositionError(f"a scenarios override would delete {kept!r} inside {resolved}")
    rel = PurePosixPath(resolved.relative_to(root.resolve()).as_posix())
    if strays := scenarios_zip_strays(zip_path, rel):
        raise CompositionError(f"scenarios override entries sit outside {rel}/: {strays[:3]}")


def place_overrides(
    root: Path, target: str, *, binary: Path | None, scenarios: Path | None
) -> None:
    """Place a job's per-job artifact overrides (BE-0431) into the tree at *root*, for *target* alone.

    *root* holds the job's `bajutsu.config.yaml` and is the job's own copy, never a shared tree, so
    replacing things in it touches no other job. A `scenarios` zip **replaces** the target's scenarios
    directory rather than merging into it — `extract_bundle` deletes nothing, and a scenario the
    caller's branch removed must not survive to be run — and is extracted at the root as compose
    extracts one, refused when any entry sits outside that directory. The binary goes to *target*'s
    `appPath` only, replacing whatever was there. Every path is confined to *root* (BE-0051).

    Raises `CompositionError` when *target* names no place for a supplied leg, `BundleError` for an
    unextractable zip, or a `load_config_file`/`rebased` failure.
    """
    config = load_config_file(root / "bajutsu.config.yaml")
    eff = resolve(config, target).rebased(root, confine=True)
    if scenarios is not None:
        if eff.evidence_dirs.scenarios is None:
            raise CompositionError(f"target {target!r} names no scenarios dir for the override")
        scenarios_dir = Path(eff.evidence_dirs.scenarios)
        _check_scenarios_override(root, eff, scenarios_dir, scenarios)
        if scenarios_dir.exists():
            shutil.rmtree(scenarios_dir)
        scenarios_dir.mkdir(parents=True)
        extract_bundle(scenarios, root)
    if binary is not None:
        if isinstance(eff.platform_config, WebConfig) or eff.platform_config.app_path is None:
            raise CompositionError(f"target {target!r} names no appPath for the binary override")
        app_path = Path(eff.platform_config.app_path)
        if app_path.is_dir():
            shutil.rmtree(app_path)
        app_path.unlink(missing_ok=True)
        _place_binary(binary, app_path)
    validate_bundle_config(root)


__all__ = [
    "CompositionError",
    "materialize_composition",
    "missing_legs",
    "place_overrides",
    "scenarios_zip_strays",
]
