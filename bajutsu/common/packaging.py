"""A reproducible zip of a directory tree, shared by every route that ships one.

Three routes package a tree: a Device Farm test package (BE-0235), the config-directory bundle a
run-set ships to a worker (BE-0465), and the project bundle a CI pipeline uploads (BE-0530). The last
two are keyed by the archive's sha256, so what enters the archive and how its bytes are laid out live
here, apart from any one provider.
"""

from __future__ import annotations

import shutil
import stat
import zipfile
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

# Every package entry's timestamp, so the archive does not change with the files' own (BE-0530).
_PINNED_TIME = (1980, 1, 1, 0, 0, 0)
# One deflate level for every entry, so two builds of one tree compress alike.
_COMPRESS_LEVEL = 6
_COPY_CHUNK = 1024 * 1024

# Noise directories to keep out of the upload. `--package .=.` walks the whole checked-out
# repo root, which already holds `.git/` and the `uv`-created `.venv/` plus build/test caches and
# scratch output; zipping them would bloat (and could break) every upload. Matched on any path
# component during the walk.
_PACKAGE_EXCLUDES = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".coverage",
        "node_modules",
        "runs",
        "tmp",
        ".DS_Store",
        # A Bajutsu process's own state, which a bundle directory may hold when it is a project or a
        # worker's workspace: the local start's keys and queue (`.bajutsu`), the worker's bundle,
        # override, batch, group staging, and slot directories, and its owner and process-group files
        # (BE-0448, BE-0484).
        ".bajutsu",
        ".bundles",
        ".overrides",
        ".batch",
        ".batch-groups",
        ".slots",
        ".owner-pid",
        ".job-pgid",
        # A source checkout's Simulator runner build (BE-0292), useless on Device Farm's real devices,
        # and its .app directories make an XCTEST_UI package fail Device Farm's single-.app check.
        "_xcuitest_runner",
    }
)

# Path component *strings* that must never enter the package even if they are not in _PACKAGE_EXCLUDES
# (which is an exact-match set). Any component whose string starts with one of these prefixes is
# excluded — e.g. `.env`, `.env.local`, and `.aws`. A `.env` at the checkout root holds live API
# keys; `.aws` holds credentials. Neither belongs in any archive that leaves this machine: a shared
# Device Farm host, an object store, or a worker's workspace.
_PACKAGE_EXCLUDE_PREFIXES = (".env", ".aws")


class MissingPackageSource(FileNotFoundError):
    """A source named for the package does not exist."""


def is_package_excluded(rel_parts: tuple[str, ...]) -> bool:
    """Return True if *rel_parts* names a path that must not enter the package.

    A component matches `_PACKAGE_EXCLUDES` exactly (e.g. `.git`) or starts with one of
    `_PACKAGE_EXCLUDE_PREFIXES` (e.g. `.env`, `.env.local`, `.aws`).
    """
    return any(
        part in _PACKAGE_EXCLUDES or part.startswith(_PACKAGE_EXCLUDE_PREFIXES)
        for part in rel_parts
    )


def build_package(
    entries: Sequence[tuple[Path, str]],
    out_zip: Path,
    *,
    extra_texts: Mapping[str, str] | None = None,
    exclude_arcnames: Collection[str] = (),
) -> Path:
    """Bundle the Bajutsu payload into `out_zip` for upload, one `(source, arcname)` pair per entry.

    A directory source is added recursively under its arcname; the arcname `.` packs the directory
    *at the zip root* (no prefix). A file source is added at its arcname. Paths under a
    `_PACKAGE_EXCLUDES` component (VCS/build/cache/scratch noise such as `.git` and `.venv`),
    symlinks, and the output archive itself are skipped. `extra_texts` maps an arcname to text
    content written verbatim into the archive — used to synthesize files Device Farm's validation
    requires but the repo does not carry (a root `requirements.txt`). `exclude_arcnames` lists
    arcnames to skip during the walk so `extra_texts` can overlay them without creating duplicate
    zip entries. Returns `out_zip`.

    Raises:
        MissingPackageSource: If any source path does not exist — an incomplete package would fail
            opaquely wherever it is unpacked, so fail here instead.
    """
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    # `--out` commonly lands inside a packaged source (its default sits in the repo root that
    # `--package .=.` walks). Skip the archive by resolved path so it never zips itself —
    # doing so reads back its own growing bytes and balloons the upload without bound.
    out_resolved = out_zip.resolve()
    excluded = set(exclude_arcnames)
    files: dict[str, Path] = {}
    for source, arcname in entries:
        if not source.exists():
            raise MissingPackageSource(f"package source not found: {source}")
        if source.is_dir():
            # `.` packs the directory at the zip root (no prefix); any other arcname nests
            # under it. Device Farm's APPIUM_PYTHON_TEST_PACKAGE validation needs the repo's
            # tests/ (and pyproject.toml for `pip install`) at the root, hence `--package .=.`.
            prefix = "" if arcname == "." else f"{arcname}/"
            for path in source.rglob("*"):
                rel = path.relative_to(source)
                # Skip noise dirs, credential files (`.env`, `.aws`), and symlinks — so
                # `--package .=.` on the checkout root neither bloats the upload nor leaks a
                # secret to the shared Device Farm host (mirrors `archive_run_dir`).
                if is_package_excluded(rel.parts):
                    continue
                if path.resolve() == out_resolved:
                    continue
                if path.is_file() and not path.is_symlink():
                    files[f"{prefix}{rel.as_posix()}"] = path
        else:
            files[arcname] = source
    texts = dict(extra_texts or {})
    # A bundle's sha256 is the key a pipeline probes before it uploads (BE-0530), and a run-set's
    # compat key reads it (BE-0484), so the bytes depend on the content alone: one sorted order, and
    # no file time, owner mode, or host-specific field.
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=_COMPRESS_LEVEL) as zf:
        for arc in sorted({*(a for a in files if a not in excluded), *texts}):
            if arc in texts:
                zf.writestr(_pinned_info(arc, 0o644), texts[arc])
                continue
            path = files[arc]
            info = _pinned_info(arc, 0o755 if path.stat().st_mode & 0o111 else 0o644)
            # Known up front, so whether the entry needs a zip64 field never depends on the stream.
            info.file_size = path.stat().st_size
            with path.open("rb") as src, zf.open(info, "w") as dst:
                shutil.copyfileobj(src, dst, _COPY_CHUNK)
    return out_zip


def _pinned_info(arc: str, mode: int) -> zipfile.ZipInfo:
    """A zip entry whose header carries nothing but *arc* and *mode* (see `build_package`)."""
    info = zipfile.ZipInfo(arc, date_time=_PINNED_TIME)
    # Unix, so the mode bits read the same whichever host built the archive.
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | mode) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    info.compress_level = _COMPRESS_LEVEL
    return info
