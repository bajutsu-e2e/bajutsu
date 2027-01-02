"""The directories a job runs from: workspaces, uploaded bundles, overrides, and baselines."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR
from bajutsu.serve.cli import worker_http
from bajutsu.serve.cli.worker_http import _UPLOAD_HTTP_TIMEOUT
from bajutsu.serve.helpers import valid_sha256
from bajutsu.serve.operations.composition import materialize_composition, place_overrides
from bajutsu.serve.server.worker_job import (
    _materialize,
)
from bajutsu.serve.upload_artifacts import ARTIFACT_KINDS, OVERRIDE_KINDS, ArtifactOverrides
from bajutsu.serve.uploads import find_bundle_config, materialize_bundle, validate_bundle_config

_logger = logging.getLogger("bajutsu.worker")


# Where `_bundle_workspace` keeps one rebuilt tree per uploaded bundle, under the worker's own
# working directory. Dot-prefixed so it is never mistaken for a run's own output, nor picked up by a
# glob over the workspace. Trees nest one level deeper, per org (see `_bundle_workspace`).
_BUNDLE_CACHE_DIR = ".bundles"

# Where a job carrying per-job artifact overrides (BE-0431) gets a tree of its own, beside the bundle
# cache rather than inside it, so a bundle's tree is still fetched once whatever overrides reuse it.
_OVERRIDE_CACHE_DIR = ".overrides"

# Where a cloud-batch job that ships no bundle gets a workspace of its own (BE-0448): the provider
# packages that directory, so it must hold this job's config and scenarios and no other job's, nor
# the bundle cache beside it. Removed once the job's evidence is uploaded.
_BATCH_JOBS_DIR = ".batch"

# A job id the worker turns into a directory name: one plain path segment.
_SAFE_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

# The parts a lease may sign for one bundle: the whole tree as a zip (a single-zip bind, BE-0073), or
# one object per artifact kind (a composed triple, BE-0268). A name outside this set is a broken or
# hostile lease response, never a path segment to fetch into.
_BUNDLE_PART_NAMES = frozenset({"bundle", *ARTIFACT_KINDS})

# Read the fetched bytes back in blocks to hash them, so verifying a part never loads an app binary
# into memory (the same reason `get_file` streams to disk in the first place).
_HASH_CHUNK = 1024 * 1024

# HTTP statuses on a presigned GET that mean the object is not there and never will be, so no retry
# can help. 403 is deliberately absent: S3 answers an expired signature with 403 too, so that one is
# genuinely ambiguous and is better retried than reported.
_GONE_STATUSES = frozenset({404, 410})


class _TransientFetch(Exception):
    """A bundle part could not be *downloaded*, for a reason another attempt may well get past.

    Raised only around the transfer itself (`get_file` plus the digest check that proves it
    arrived whole), never around building the tree from bytes already on disk. That boundary is the
    classification: a download is at the mercy of the network, while extracting, placing, and
    validating are deterministic over verified bytes, so a failure there is permanent and belongs in
    a reported result. Keying off the exception *type* instead would misfile both directions — an
    `HTTPError` is an `OSError`, and so is the `FileExistsError` a bad tree raises.
    """


# Where a slot worker keeps one workspace per slot under its own working directory (BE-0448). The
# numbered directories are reused, so a slot's bundle cache outlives the job that filled it.
_SLOTS_DIR = ".slots"


class _SlotDirs:
    """The workspace directories of a slot worker: each job gets one no other live job holds.

    A directory goes back to the pool only after its job has uploaded its evidence, so a job still
    uploading never shares its tree with the next lease, even though it no longer counts as in flight.
    """

    def __init__(self, work: Path) -> None:
        self._root = work / _SLOTS_DIR
        self._lock = threading.Lock()
        self._free: set[int] = set()
        self._next = 0

    def acquire(self) -> Path:
        """The lowest-numbered free directory, created when it is new."""
        with self._lock:
            if self._free:
                index = min(self._free)
                self._free.discard(index)
            else:
                index = self._next
                self._next += 1
        path = self._root / str(index)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def release(self, path: Path) -> None:
        """Give *path* back to the pool once its job is entirely done."""
        with self._lock:
            self._free.add(int(path.name))


# Where a slot worker stages the files a `run-set` group's jobs ship, one directory per group
# (BE-0484). Kept apart from `.slots`, which each hold one job's run output.
_GROUP_DIRS = ".batch-groups"


class _GroupDir:
    """One group's staging directory, and how many slots hold a job of the group."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.holders = 0


class _GroupDirs:
    """The staging directories of a slot worker, one per `run-set` group whose jobs it holds.

    The jobs of a group that ship their files stage them in one directory, so a package built for one
    job holds the scenarios of the others (BE-0484). The directory lives while a slot holds a job of
    the group, and goes once the last of them is done.
    """

    def __init__(self, work: Path) -> None:
        self._root = work / _GROUP_DIRS
        self._lock = threading.Lock()
        self._held: dict[str, _GroupDir] = {}

    def acquire(self, group_id: str) -> _GroupDir:
        """The group's directory, created empty when no slot holds the group yet."""
        if not _SAFE_SEGMENT.fullmatch(group_id):
            raise RuntimeError(f"job carries a group that cannot name a directory: {group_id!r}")
        with self._lock:
            group = self._held.get(group_id)
            if group is None:
                group = _GroupDir(self._root / group_id)
                # A worker killed outright may have left the directory; its files may be partial.
                shutil.rmtree(group.path, ignore_errors=True)
                group.path.mkdir(parents=True)
                self._held[group_id] = group
            group.holders += 1
        return group

    def release(self, group: _GroupDir) -> None:
        """Let go of *group*, removing its directory once no slot holds it."""
        with self._lock:
            group.holders -= 1
            if group.holders > 0:
                return
            self._held.pop(group.path.name, None)
            shutil.rmtree(group.path, ignore_errors=True)


# The prefix of a temporary workspace, and the file in it naming the process that owns it: a
# workspace whose owner is gone is left over from a worker killed outright, and the next worker
# removes it (BE-0449). `scripts/serve.sh` writes the same file into the workspace it hands over.
WORKSPACE_PREFIX = "bajutsu-worker-"

OWNER_PID_FILE = ".owner-pid"

# The file in the workspace naming the process group of the job running now, so a supervisor that
# must kill this worker outright (`scripts/serve.sh` past its wait) can end the run as well; the
# run lives in a session of its own and would otherwise outlive the worker.
JOB_PGID_FILE = ".job-pgid"


def _workspace(workdir: Path | None) -> tuple[Path, bool]:
    """The directory leased jobs run in, and whether it is a temporary one to remove at exit.

    Not the current directory: a worker started in a project would otherwise extract bundles into
    it, and upload a run tree it wrote there onto the same files (BE-0449). A temporary one records
    this process as its owner, after workspaces whose owners are gone are swept.
    """
    if workdir is not None:
        workdir.mkdir(parents=True, exist_ok=True)
        return workdir.resolve(), False
    root = Path(tempfile.gettempdir())
    _sweep_stale_workspaces(root)
    work = Path(tempfile.mkdtemp(prefix=WORKSPACE_PREFIX, dir=root))
    (work / OWNER_PID_FILE).write_text(f"{os.getpid()}\n", encoding="utf-8")
    return work, True


def _sweep_stale_workspaces(root: Path) -> None:
    """Remove the temporary workspaces under *root* whose owning process has exited.

    Only a real directory of this account, named with `WORKSPACE_PREFIX`, whose owner file names
    one or more processes (one per line) that have all exited, is removed. Anything else is left
    alone, a workspace with no owner file included, since nothing says it is abandoned. Skipped on
    Windows, where `os.kill(pid, 0)` sends a console control event rather than probing.
    """
    if os.name == "nt":
        return
    uid = os.getuid()
    for path in root.glob(f"{WORKSPACE_PREFIX}*"):
        try:
            if path.is_symlink() or not path.is_dir() or path.stat().st_uid != uid:
                continue
            text = (path / OWNER_PID_FILE).read_text(encoding="utf-8")
            pids = [int(line) for line in text.split() if line]
        except (OSError, ValueError):
            continue
        if pids and not any(_process_alive(pid) for pid in pids):
            shutil.rmtree(path, ignore_errors=True)


def _group_alive(pgid: int) -> bool:
    """Whether the process group *pgid* still has a member (POSIX; assumed alive elsewhere)."""
    if os.name == "nt":
        return True
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _process_alive(pid: int) -> bool:
    """Whether a process with *pid* exists (one of another account counts as alive)."""
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _safe_org(org: Any) -> str:
    """*org* reduced to one safe path segment for the bundle cache, or ``default`` when unusable.

    The org travels in the job spec, so it is server-authored — but it becomes a directory name here,
    and a leased spec is still remote input. An allowlist of the characters an org id may hold keeps
    a separator or a `..` out of the path rather than trusting the value's provenance.

    An org id is operator-authored (`orgs:` or the database) and already reaches object-store keys
    unsanitized through `org_prefix`, so a space, a non-ASCII character, or a 70-character id is legal
    upstream — and stripping it down here can't be allowed to collide two such ids onto one directory.
    An id returns as-is only when it is already a safe segment: nothing stripped, at most 64
    characters, and lowercase. Anything else — a stripped character, an over-long id, or any
    uppercase — is disambiguated by a digest of the *raw* value instead, so two ids that would
    otherwise share one segment (`"acme corp"` / `"acmecorp"`, two ids agreeing on their first 64
    characters, or `"Acme"` / `"acme"` on a case-insensitive filesystem, which is the default on a
    macOS worker) never share the mutable tree underneath — the isolation this cache exists to give
    each tenant.

    The digest encodes with ``surrogatepass`` because a lone surrogate survives `json.loads` into a
    `str` that strict UTF-8 refuses: without it this sanitizer would raise, and
    `_workspace_or_failure` would classify that as a permanent failure and post a red run for a
    scenario that never executed. Surrogates are the only strs strict UTF-8 rejects, and the
    error handler is injective over them, so collision resistance is unchanged.
    """
    raw = org if isinstance(org, str) else ""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "", raw).strip(".")
    if cleaned == raw and cleaned == cleaned.lower() and len(cleaned) <= 64:
        return cleaned or "default"
    digest = hashlib.sha256(raw.encode("utf-8", "surrogatepass")).hexdigest()
    return f"{cleaned[:51] or 'org'}-{digest[:12]}"


def _workspace_or_failure(
    work: Path,
    spec: dict[str, Any],
    bundle_urls: Any,
    override_urls: dict[str, str] | None = None,
    *,
    app_url: Any = None,
    group: _GroupDir | None = None,
    bundle_workspace: Callable[[Path, dict[str, Any], Any], Path] | None = None,
) -> tuple[Path, dict[str, Any] | None]:
    """The workspace to run this job from, or the failed result to post when none can be prepared.

    A job whose bundle cannot be fetched for a reason no worker can ever get past — an invalid
    bundle id, a lease that signed no url, a bundle that fails validation — is reported as failed
    rather than left to crash the poll loop: the control plane would otherwise keep re-leasing a job
    this worker can never start, and the user would wait on a run that never returns a verdict. The
    returned path is meaningless when a failure comes back with it.

    Raises `_TransientFetch` instead when the *download* failed — a reset connection, a stalled
    socket, a body that arrived truncated: another worker, or this one a minute later, would likely
    succeed, so the caller lets the lease lapse rather than turning one network blip into a
    permanent failed job. Everything after the download is deterministic over verified bytes, so it
    keeps the permanent classification.

    With a *group*, the job's materials and application are staged in the group's directory
    (`_stage_in_group`), which the provider packages in place of the returned workspace. That
    workspace still receives the materials `execute_job_spec` writes, and the run's output.
    """
    try:
        base = (bundle_workspace or _bundle_workspace)(work, spec, bundle_urls)
        if group is None:
            _place_batch_app(base, spec, app_url)
        else:
            _stage_in_group(group, spec, app_url)
    except _TransientFetch:
        raise
    except Exception as e:
        _logger.exception("could not materialize the job's bundle")
        return work, {"ok": False, "error": f"bundle unavailable: {e}"}
    try:
        return _override_workspace(work, base, spec, override_urls or {}), None
    except _TransientFetch:
        raise
    except Exception as e:
        _logger.exception("could not place the job's artifact overrides")
        return work, {"ok": False, "error": f"artifact override unavailable: {e}"}


def _job_overrides(spec: dict[str, Any]) -> ArtifactOverrides | None:
    """The job's per-job artifact overrides (BE-0431), re-validated, or None when it names none.

    Server-authored, but each sha becomes a directory key and is checked against a download, and a
    leased spec is still remote input.
    """
    raw = spec.get("overrides")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        # The spec's provenance still names the overrides, so running the binding would misreport it.
        raise RuntimeError(f"job carries malformed overrides: {raw!r}")  # noqa: TRY004  # invalid external payload, not a caller type error
    shas = {kind: raw.get(kind) for kind in OVERRIDE_KINDS if raw.get(kind) is not None}
    if not shas:
        return None
    for kind, sha in shas.items():
        if not valid_sha256(sha):
            raise RuntimeError(f"job carries an invalid {kind} override: {sha!r}")
    target = raw.get("target")
    if not isinstance(target, str) or not target:
        raise RuntimeError("job carries artifact overrides but names no target")
    return ArtifactOverrides(target, binary=shas.get("binary"), scenarios=shas.get("scenarios"))


def _override_workspace(work: Path, base: Path, spec: dict[str, Any], urls: dict[str, str]) -> Path:
    """The tree a job carrying artifact overrides runs from, or *base* when it carries none.

    The overrides are placed into a tree of the job's own — a copy of the cached bundle's, or a
    fresh directory for a materials-based job — never into *base*: *base* is shared with every
    later job off the same bundle, or is the worker's own working directory, and an override left
    there would reach the next job with nothing announcing it. The tree is keyed by what it was built
    from, the target, and the overrides' identity, so an identical job reuses it and two jobs that
    differ in any of them never share one. Built aside and renamed into place, so a failed fetch or
    placement leaves nothing a later job could mistake for a finished tree.
    """
    overrides = _job_overrides(spec)
    if overrides is None:
        return base
    bundle = spec.get("bundle")
    raw_materials = spec.get("materials")
    materials: dict[str, str] = raw_materials if isinstance(raw_materials, dict) else {}
    source = (
        bundle["id"]
        if isinstance(bundle, dict)
        # Only the config decides where the overrides land; every other material is re-written into
        # the tree by `execute_job_spec` on each run, so keying on them would re-fetch the binary
        # once per scenario of a single CI fan-out.
        else hashlib.sha256(materials.get("bajutsu.config.yaml", "").encode()).hexdigest()
    )
    key = hashlib.sha256(f"{source}:{overrides.target}:{overrides.identity}".encode()).hexdigest()
    cache = work / _OVERRIDE_CACHE_DIR / _safe_org(spec.get("org"))
    tree = cache / key
    if tree.exists():
        return tree
    for kind, sha in overrides.shas.items():
        if kind not in urls:
            raise RuntimeError(
                f"job needs {kind} artifact {sha}, but the lease signed no url for it"
            )
    cache.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=cache, prefix=f".{key}.tmp-"))
    try:
        if isinstance(bundle, dict):
            # Copy the config's tree without the runs earlier jobs wrote into it: an override is a
            # local copy of the cached bundle, never a second download of it.
            shutil.copytree(
                base,
                tmp,
                dirs_exist_ok=True,
                ignore=lambda d, _names: [DEFAULT_RUNS_DIR] if Path(d) == base else [],
            )
        else:
            # Only the config material is keyed (see `source` above); writing the rest here too
            # would let one job's scenario text leak into a tree a later, differently-scenario'd
            # job reuses, since nothing else refreshes it once the tree exists.
            _materialize(tmp, {"bajutsu.config.yaml": materials.get("bajutsu.config.yaml", "")})
        with tempfile.TemporaryDirectory(dir=cache, prefix=".fetch-") as raw:
            parts: dict[str, Path] = {}
            for kind, sha in overrides.shas.items():
                parts[kind] = Path(raw) / kind
                _fetch_part(urls[kind], parts[kind], sha)
            place_overrides(
                tmp, overrides.target, binary=parts.get("binary"), scenarios=parts.get("scenarios")
            )
        try:
            tmp.rename(tree)
        except OSError:
            # A concurrent build of the same key won the rename; its tree is equivalent, so drop ours.
            if not tree.exists():
                raise
            shutil.rmtree(tmp, ignore_errors=True)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return tree


def _bundle_workspace(work: Path, spec: dict[str, Any], bundle_urls: Any) -> Path:
    """The directory to run this job from: the uploaded bundle's root, or *work* when it ships none.

    A hosted `serve` binds an uploaded zip (or a composed triple) whose config names its `appPath`
    binary, its scenarios, and its baselines relative to the bundle root. The worker holds no project
    on disk, so it fetches what the lease signed and rebuilds that tree here. Running the job *from
    the bundle root* is what makes every one of those relative paths resolve, with no rewriting on
    either side.

    The tree is keyed by the bundle id, so a second job off the same bundle reuses it and fetches
    nothing. One tree therefore serves every job off one bundle, and each run writes its `runs/` and
    console log inside it — the worker already shares one working directory across jobs, and this
    keeps that property rather than paying a copy of an app binary per job.

    A cloud-batch or run-intent job that ships no bundle gets a fresh tree of its own instead
    (BE-0448, BE-0484).

    Raises rather than falling back to *work*: a run started against a missing binary fails opaquely
    at install time, far from this cause (directive 2).
    """
    bundle = spec.get("bundle")
    if not isinstance(bundle, dict):
        return _batch_workspace(work, spec) if spec.get("batch") or spec.get("intent") else work
    bundle_id = bundle.get("id")
    if not valid_sha256(bundle_id):
        # Server-authored, so this is purely defensive — but the id becomes a directory name below,
        # and a leased job spec is still remote input.
        raise RuntimeError(f"job carries an invalid bundle id: {bundle_id!r}")
    urls = bundle_urls if isinstance(bundle_urls, dict) else {}
    # Scoped per org, mirroring the control plane's own `_org_uploads_dir` / `_org_compositions_dir`.
    # A content-derived id makes a cross-org hit imply identical bytes, so what this buys is not
    # isolation of the bundle: the tree is *mutable* — each run writes its `runs/` inside it — and one
    # tenant's run evidence has no business landing in another tenant's directory.
    cache = work / _BUNDLE_CACHE_DIR / _safe_org(spec.get("org"))
    tree = cache / bundle_id
    if not tree.exists():
        if not urls:
            # The lease signed nothing: a control plane with no object store configured has nowhere
            # to have stored this bundle, so no worker can ever run the job. Say that here.
            raise RuntimeError(f"job needs bundle {bundle_id}, but the lease signed no url for it")
        tree = _fetch_bundle(cache, bundle_id, bundle, urls)
    config = find_bundle_config(tree)
    if config is None:
        raise RuntimeError(f"bundle {bundle_id} holds no bajutsu.config.yaml")
    return config.parent


def _batch_workspace(work: Path, spec: dict[str, Any]) -> Path:
    """A fresh directory of this cloud-batch job's own under *work* (see `_BATCH_JOBS_DIR`)."""
    job_id = str(spec.get("job_id") or "")
    if not _SAFE_SEGMENT.fullmatch(job_id):
        raise RuntimeError(f"job carries an id that cannot name a directory: {job_id!r}")
    tree = work / _BATCH_JOBS_DIR / job_id
    # A re-leased job may find the tree of its earlier attempt; a stale material would ride along.
    shutil.rmtree(tree, ignore_errors=True)
    tree.mkdir(parents=True)
    return tree


def _place_batch_app(tree: Path, spec: dict[str, Any], app_url: Any) -> None:
    """Fetch the stored application a cloud-batch or run-intent job names into *tree* (BE-0448).

    The job ships its config and scenario as materials and no bundle, so the lease's signed URL is
    the only way its binary reaches this worker. The `appPath` comes from a leased spec, so it must
    name a place strictly inside *tree*; the bytes must hash to the sha the job names, as a bundle
    part must. A job naming no stored application, or carrying a bundle, is left alone, so *tree* is
    always the job's own fresh workspace (`_batch_workspace`).

    Raises:
        RuntimeError: The job names an invalid sha or an `appPath` outside *tree*, or the lease
            signed no URL for it; no worker can get past any of these.
        _TransientFetch: The download failed or arrived corrupted; another attempt may succeed.
    """
    sha = spec.get("batch_app")
    # A bundle's tree is shared with every later job off it, so nothing is placed into one.
    if sha is None or spec.get("bundle") is not None:
        return
    if not valid_sha256(sha):
        raise RuntimeError(f"job carries an invalid application sha: {sha!r}")
    named = spec.get("batch") or spec.get("intent")
    rel = named.get("app_path") if isinstance(named, dict) else None
    if not isinstance(rel, str) or not rel:
        raise RuntimeError("job names a stored application but no app_path to place it at")
    dest = tree / rel
    if Path(rel).is_absolute() or tree.resolve() not in dest.resolve().parents:
        raise RuntimeError(f"application path {rel!r} is outside this job's workspace")
    if not isinstance(app_url, str) or not app_url:
        raise RuntimeError(f"job needs application {sha}, but the lease signed no url for it")
    dest.parent.mkdir(parents=True, exist_ok=True)
    _fetch_part(app_url, dest, sha)


def _stage_in_group(group: _GroupDir, spec: dict[str, Any], app_url: Any) -> None:
    """Add a group job's materials and application to its group's staging directory (BE-0484).

    Another slot may be packaging the directory meanwhile, so each file appears whole or not at all:
    it is written aside and renamed into place. A file already there with the same content stays,
    and the application is fetched once per group; its digest is the group's, fixed at registration.

    Raises:
        RuntimeError: A material names a path outside the directory, or another job of the group
            staged different content there; or as `_place_batch_app` does.
        _TransientFetch: As `_place_batch_app` does; nothing partial is left behind.
    """
    with group.lock:
        base = group.path.resolve()
        for rel, content in (spec.get("materials") or {}).items():
            dest = (group.path / rel).resolve()
            # Unlike a workspace's skipped material, a missing one here leaves a shared package short.
            if base not in dest.parents:
                raise RuntimeError(f"material {rel!r} names a path outside its group's directory")
            if dest.is_file():
                # One group ships one config and distinct scenarios, so a difference is a defect.
                if dest.read_text(encoding="utf-8") != content:
                    raise RuntimeError(f"jobs of group {group.path.name} ship different {rel!r}")
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(dir=group.path.parent)
            aside = Path(name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as tmp:
                    tmp.write(content)
                aside.replace(dest)
            except BaseException:
                aside.unlink(missing_ok=True)
                raise
        named = spec.get("batch") or spec.get("intent")
        rel = named.get("app_path") if isinstance(named, dict) else None
        if isinstance(rel, str) and rel and not Path(rel).is_absolute() and (base / rel).is_file():
            return
        with tempfile.TemporaryDirectory(dir=group.path.parent) as fetched:
            _place_batch_app(Path(fetched), spec, app_url)
            if isinstance(rel, str) and (Path(fetched) / rel).is_file():
                (base / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(fetched) / rel).replace(base / rel)


def _discard_batch_workspace(work: Path, job_work: Path) -> None:
    """Remove a cloud-batch job's own directory once its result and evidence are posted."""
    if job_work.parent == work / _BATCH_JOBS_DIR:
        shutil.rmtree(job_work, ignore_errors=True)


def _expected_digest(bundle: dict[str, Any], name: str) -> str | None:
    """The sha256 the fetched *name* part must hash to, or None when the job names none for it.

    Both bind kinds hand over a real content digest: a single-zip bind's `id` *is* its zip's sha256,
    and a composed triple names one per leg. A composed bind's own `id` is a derived composition key
    with no single file behind it, so it is deliberately not used as a part digest here.
    """
    artifacts = bundle.get("artifacts")
    if artifacts is None:
        return bundle["id"] if name == "bundle" else None
    return artifacts.get(name) if isinstance(artifacts, dict) else None


def _fetch_part(url: str, dest: Path, expected_sha256: str | None) -> None:
    """Download one bundle part and prove it arrived whole, or raise `_TransientFetch`.

    The digest check is what makes a truncated download visible at all: a short body is *not* an
    error to `http.client`, which drops `IncompleteRead` on a `Content-Length` mismatch rather than
    raising, so `get_file` returns happily with a partial file. Left unchecked, a truncated zip
    surfaces as a permanent "invalid bundle" — the network blip landing in the verdict by the other
    door — and a truncated raw binary (an `.ipa`, an `.apk`) is worse still: nothing downstream reads
    its bytes, so the corrupt tree is committed to the cache and every later job off that bundle
    reuses it without re-downloading.

    A `404`/`410` is re-raised untouched, so the caller reports it: the object is not there and no
    retry will conjure it.
    """
    try:
        worker_http.get_file(url, dest, timeout=_UPLOAD_HTTP_TIMEOUT)
    except HTTPError as e:
        if e.code in _GONE_STATUSES:
            raise
        raise _TransientFetch(f"HTTP {e.code} fetching {dest.name}") from e
    except (URLError, OSError) as e:
        raise _TransientFetch(f"could not fetch {dest.name}: {e}") from e
    if expected_sha256 is None:
        return
    digest = hashlib.sha256()
    with dest.open("rb") as f:
        while chunk := f.read(_HASH_CHUNK):
            digest.update(chunk)
    if digest.hexdigest() != expected_sha256:
        raise _TransientFetch(
            f"{dest.name} did not match its digest (truncated or corrupted in transit)"
        )


def _fetch_bundle(
    cache: Path, bundle_id: str, bundle: dict[str, Any], urls: dict[str, Any]
) -> Path:
    """Download the bundle's stored objects and rebuild its tree at ``cache/<bundle_id>``.

    A single-zip bind arrives as one ``bundle`` zip and goes through `materialize_bundle`; a composed
    triple arrives as its legs and goes through `materialize_composition`. Both are the control
    plane's own functions, so the worker reproduces its tree by running that code rather than
    re-implementing it, and both apply `validate_bundle_config` — the check that confines every
    target's paths to the tree (BE-0051).

    The downloads land in a temporary directory that is removed either way: the rebuilt tree is what
    persists, and a half-fetched set of parts must not look like a cache entry.
    """
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache, prefix=".fetch-") as raw:
        parts: dict[str, Path] = {}
        for name, url in urls.items():
            # Control-plane-authored names, re-checked because a lease response is remote input and
            # each one is joined onto a path below.
            if name not in _BUNDLE_PART_NAMES or not isinstance(url, str):
                raise RuntimeError(f"unexpected bundle part {name!r} in the lease response")
            parts[name] = Path(raw) / name
            _fetch_part(url, parts[name], _expected_digest(bundle, name))
        if bundle.get("artifacts") is None:
            if "bundle" not in parts:
                raise RuntimeError(f"bundle {bundle_id} was signed with no zip to fetch")
            return materialize_bundle(
                parts["bundle"], cache, bundle_id, validate=validate_bundle_config
            )
        if "config" not in parts:
            raise RuntimeError(f"composed bundle {bundle_id} was signed with no config artifact")
        return materialize_composition(
            parts["config"],
            parts.get("scenarios"),
            parts.get("binary"),
            compositions_dir=cache,
            composition_id=bundle_id,
            scenarios_filename=bundle.get("scenarios_filename"),
        )


def _download_baselines(work: Path, baseline_urls: dict[str, Any]) -> None:
    """Download each ``name -> presigned GET url`` baseline into ``work/baselines`` before the run.

    The dir is cleared first — the workspace is reused across jobs, so a baseline renamed/removed in
    storage must not linger and skew the comparison — and each name is confined under it. A download
    failure raises: a run that silently dropped its visual baselines would compare against nothing.
    """
    baselines = work / "baselines"
    if baselines.exists():
        shutil.rmtree(baselines, ignore_errors=True)
    if not baseline_urls:
        return
    base = baselines.resolve()
    for name, get_url in baseline_urls.items():
        # The control plane signs only safe baseline names, so a non-string name/URL or an escaping
        # name is a broken/hostile lease: fail loudly rather than silently drop a baseline (which
        # would leave the run comparing against nothing). Validate the types before the path-join so
        # a bad name raises this RuntimeError, not a TypeError, and never place a file outside the dir.
        if not isinstance(name, str) or not isinstance(get_url, str):
            raise RuntimeError(f"baseline {name!r} has a non-string name or URL")  # noqa: TRY004  # invalid external payload, not a caller type error
        dest = (baselines / name).resolve()
        if base not in dest.parents:
            raise RuntimeError(f"baseline {name!r} escapes the baselines dir")
        dest.parent.mkdir(parents=True, exist_ok=True)
        worker_http.get_file(get_url, dest, timeout=_UPLOAD_HTTP_TIMEOUT)
