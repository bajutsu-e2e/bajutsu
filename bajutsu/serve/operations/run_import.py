"""Store a run that a script uploaded, and record it in the run history (BE-0510).

The id is reserved in the history before any file is placed, because a run id has only second
granularity and the history keys it globally. The row stays ``importing``, which no history reader
lists, until every file is in place. Nothing here judges the run: the verdict is the one the
uploaded manifest asserts, and the stored provenance says it was imported.
"""

from __future__ import annotations

import errno
import logging
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from bajutsu.common.run_identity.attestation import (
    attestation_block,
    attestation_executor_id,
    check_attestation,
)
from bajutsu.common.run_identity.executor import (
    ATTESTATION_KEY,
    CHAIN_CHECK_KEY,
    CI_ATTESTATION_KEY,
    EXECUTOR_KEY,
    ORIGINAL_EXECUTOR_KEY,
    UPLOADER_KEY,
    Executor,
    Trust,
    registered_executor,
)
from bajutsu.common.run_identity.run_signature import check_signature, signature_key_id
from bajutsu.common.run_identity.signing import valid_key_id
from bajutsu.common.run_meta.object_store import ObjectStore, upload_tree
from bajutsu.serve import oplog
from bajutsu.serve.authz import _record_audit, api_key_user
from bajutsu.serve.executors import deployment_id, executor_for
from bajutsu.serve.jobs import record_run_row
from bajutsu.serve.operations.run_bound import ci_attestation
from bajutsu.serve.operations.run_chain import chain_mismatch, chain_reported, link_ci_chain
from bajutsu.serve.orgs import DEFAULT_ORG, orgs_from_db
from bajutsu.serve.server.db import RunExecutorRecord
from bajutsu.serve.sessions import api_key_id
from bajutsu.serve.state import ServeState
from bajutsu.serve.uploads import BundleError
from bajutsu.serve.uploads.run_bundle import ImportedRun, unpack_run

_logger = logging.getLogger("bajutsu.serve.operations")

# A reservation, or a staging directory, this old belongs to an import that died.
_STALE_AFTER = timedelta(hours=1)

# The same body whichever organization holds the id, so the answer discloses nothing.
_TAKEN = ({"error": "a run with this id already exists"}, 409)
_NOT_STORED = ({"error": "could not store the run"}, 500)


class _Taken(Exception):
    """Another writer placed the run id first."""


class _Placement(Protocol):
    def taken(self, run_id: str) -> bool:
        """Whether *run_id* already holds anything, a trashed run included."""

    def place(self, run_dir: Path) -> None:
        """Put the run in place. All or nothing: a failure leaves nothing of this call behind,
        unless the cleanup fails too, which raises `_LeftBehind`."""

    def discard(self, run_id: str) -> None:
        """Remove every file of *run_id*."""


class _LeftBehind(Exception):
    """A failed placement whose partial files could not be removed."""


class _RunsTree:
    """The runs directory itself: placement is one rename."""

    def __init__(self, runs_dir: Path) -> None:
        self._runs = runs_dir

    def taken(self, run_id: str) -> bool:
        return (self._runs / run_id).exists() or (self._runs / ".trash" / run_id).exists()

    def place(self, run_dir: Path) -> None:
        self._runs.mkdir(parents=True, exist_ok=True)
        target = self._runs / run_dir.name
        try:
            run_dir.rename(target)
        except OSError as e:
            # The runs directory can be a mounted volume of its own, apart from the staging beside it.
            if e.errno == errno.EXDEV:
                self._copy(run_dir, target)
                return
            # A rename onto a non-empty directory fails, so a concurrent writer is never overwritten.
            if target.exists():
                raise _Taken from e
            raise

    def _copy(self, run_dir: Path, target: Path) -> None:
        # Creating the directory claims the id. The manifest goes last, so a half-copied run never
        # reads as finished.
        try:
            target.mkdir()
        except FileExistsError as e:
            raise _Taken from e
        try:
            shutil.copytree(
                run_dir,
                target,
                ignore=lambda directory, _names: (
                    ["manifest.json"] if Path(directory) == run_dir else []
                ),
                dirs_exist_ok=True,
            )
            shutil.copyfile(run_dir / "manifest.json", target / "manifest.json")
        except Exception:
            try:
                self.discard(target.name)
            except Exception as e:
                raise _LeftBehind from e
            raise

    def discard(self, run_id: str) -> None:
        # Errors are raised, so a reservation is never freed while its files remain.
        if (self._runs / run_id).exists():
            shutil.rmtree(self._runs / run_id)


class _Objects:
    """The organization's artifact prefix in an object store."""

    def __init__(self, store: ObjectStore, prefix: str) -> None:
        self._store = store
        self._prefix = prefix

    def taken(self, run_id: str) -> bool:
        return bool(self._store.list_keys(f"{self._prefix}{run_id}/"))

    def place(self, run_dir: Path) -> None:
        # The manifest goes last, so a half-copied run never reads as finished.
        manifest = run_dir.parent / "manifest.json"
        (run_dir / "manifest.json").rename(manifest)
        try:
            self._upload(run_dir, manifest)
        except Exception:
            try:
                self.discard(run_dir.name)
            except Exception as e:
                raise _LeftBehind from e
            raise

    def _upload(self, run_dir: Path, manifest: Path) -> None:
        summary = upload_tree(self._store, run_dir, self._prefix)
        # `upload_tree` collects its failures instead of raising them.
        if summary.failures:
            key, error = summary.failures[0]
            raise OSError(f"{len(summary.failures)} uploads failed, first {key}: {error}")
        self._store.put_file(
            f"{self._prefix}{run_dir.name}/manifest.json",
            manifest,
            content_type="application/json",
        )

    def discard(self, run_id: str) -> None:
        self._store.delete_keys(self._store.list_keys(f"{self._prefix}{run_id}/"))


def _placement(state: ServeState, org: str) -> _Placement:
    """Where *org*'s runs live. A local start mounts the runs tree for the default org alone."""
    if state.object_store is None or (state.local_file_store and org == DEFAULT_ORG):
        return _RunsTree(state.runs_dir)
    # Lazy: only a server backend has an object store, and the import guard keeps `server` out of
    # the default serve path.
    from bajutsu.serve.server.object_store import artifact_prefix, org_prefix

    return _Objects(state.object_store, artifact_prefix(org_prefix(state.object_store_prefix, org)))


def _staging_root(state: ServeState) -> Path:
    # Beside the runs tree, so the final rename stays on one filesystem, and outside it, so nothing
    # under `/runs/` can serve a run that is not accepted yet.
    return state.runs_dir.parent / f".{state.runs_dir.name}-import"


def import_run(
    state: ServeState,
    zip_path: Path,
    *,
    actor: str | None,
    machine_org: str | None = None,
    ci_job: dict[str, str] | None = None,
) -> tuple[Any, int]:
    """Check the run zip at *zip_path*, store the run, and record it for the caller's organization.

    Returns:
        ``200`` with the run's id, verdict, report and archive paths, and the entries dropped for
        their type; ``400`` for a zip or run that breaks a rule; ``409`` when the run id is taken;
        ``500`` when storing it failed, with nothing left in the history.
    """
    org = state.org_for(actor, machine_org)
    root = _staging_root(state)
    try:
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root, ignore_cleanup_errors=True) as staging:
            try:
                run = unpack_run(
                    zip_path,
                    Path(staging),
                    vet=_executor_vetting(state, org=org, actor=actor, ci_job=ci_job),
                )
            except BundleError as e:
                return {"error": str(e)}, 400
            return _store_run(state, run, org=org, actor=actor)
    except OSError:
        # The server's own fault, such as a full disk: the operator needs the cause, the client
        # does not.
        _logger.warning("failed to stage an imported run under %s", root, exc_info=True)
        return _NOT_STORED


def _executor_vetting(
    state: ServeState, *, org: str, actor: str | None, ci_job: dict[str, str] | None = None
) -> Callable[[Path, dict[str, Any]], dict[str, Any]]:
    """The provenance an import stores for the run's executor (BE-0576), and the refusal of a run
    whose signature cannot be checked.

    A signature that holds from a key of the caller's org stores `verified`. Without one the claim is
    stored as `declared`, whatever trust the upload wrote. A registered executor's attestation (BE-0581)
    stores `attested`, as the executor when nothing else signed, and refuses the run when it does
    not hold. The uploader is always the authenticated
    caller, never what the zip says, and is kept beside an executor it differs from. A CI job's
    upload is compared with the session's verified claims and stores them (BE-0581), and `bound` only
    when the org registered that workflow.
    """

    def vet(run_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
        raw = manifest.get("provenance")
        prov = raw if isinstance(raw, dict) else {}
        executor = Executor.parse(prov.get(EXECUTOR_KEY))
        original = Executor.parse(prov.get(ORIGINAL_EXECUTOR_KEY))
        # Every field is replaced, so a value the upload carried is never kept by default.
        updates: dict[str, Any] = {
            EXECUTOR_KEY: None,
            ORIGINAL_EXECUTOR_KEY: None,
            UPLOADER_KEY: None,
            ATTESTATION_KEY: None,
            CI_ATTESTATION_KEY: None,
            CHAIN_CHECK_KEY: None,
        }
        updates[CI_ATTESTATION_KEY] = _ci_binding(state, org, actor, ci_job, manifest)
        # Against the hashes the runner reported while it ran, which a signer cannot rewrite after
        # the fact. A run with none to compare passes, as an unsupervised run always has.
        updates[CHAIN_CHECK_KEY] = _refuse_chain_mismatch(state, org, actor, run_dir, manifest)
        attested = None
        if attestation_block(manifest) is not None:
            attested, reason = _attestation_check(state, org, manifest, run_dir)
            if reason is not None:
                _audit_refusal(state, org, actor, manifest, reason)
                raise BundleError(reason)
        if executor is not None and executor.signature is not None:
            reason = _signature_refusal(state, org, manifest, run_dir)
            if reason is not None:
                _audit_refusal(state, org, actor, manifest, reason)
                raise BundleError(reason)
            trust: Trust = "attested" if attested is not None else "verified"
            updates[EXECUTOR_KEY] = replace(executor, trust=trust).to_dict()
        elif attested is not None:
            # The registered environment vouches for the run under its own name, and the claim the
            # manifest carried stays on record as the claim it is.
            updates[EXECUTOR_KEY] = registered_executor(attested.id, attested.name).to_dict()
            if executor is not None and original is None:
                original = executor
        elif executor is not None:
            updates[EXECUTOR_KEY] = replace(executor.unsigned(), trust="declared").to_dict()
        if attested is not None:
            block = attestation_block(manifest) or {}
            updates[ATTESTATION_KEY] = {**block, "trust": "attested", "executorName": attested.name}
        if original is not None:
            # The key's holder wrote it, so it is a claim even on a run the key signed.
            updates[ORIGINAL_EXECUTOR_KEY] = replace(
                original.unsigned(), trust="declared"
            ).to_dict()
        uploader = executor_for(state, actor)
        if uploader is not None and (executor is None or uploader["id"] != executor.id):
            updates[UPLOADER_KEY] = uploader
        return updates

    return vet


def _refuse_chain_mismatch(
    state: ServeState, org: str, actor: str | None, run_dir: Path, manifest: dict[str, Any]
) -> dict[str, Any] | None:
    """Refuse a run whose manifest disagrees with the step hashes reported while it ran (BE-0581).

    Returns the note: `compared` with the count when reported hashes agreed, and `compared: false`
    when none were reported, so a vetted run always says which.
    """
    link_ci_chain(state, org, actor, run_dir.name)
    reason = chain_mismatch(state, org, run_dir.name, manifest, run_dir)
    if reason is not None:
        _audit_refusal(state, org, actor, manifest, reason)
        raise BundleError(reason)
    reported = chain_reported(state, org, run_dir.name)
    return {"compared": True, "records": reported} if reported else {"compared": False}


def _ci_binding(
    state: ServeState,
    org: str,
    actor: str | None,
    ci_job: dict[str, str] | None,
    manifest: dict[str, Any],
) -> dict[str, Any] | None:
    """The block that binds the run to the CI job that uploaded it, or a refusal when they disagree."""
    configured = orgs_from_db(state.repository).get(org) if state.repository else None
    block, refusal = ci_attestation(configured, actor, ci_job, manifest)
    if refusal is not None:
        _audit_refusal(state, org, actor, manifest, refusal)
        raise BundleError(refusal)
    return block


def _attestation_check(
    state: ServeState, org: str, manifest: dict[str, Any], run_dir: Path
) -> tuple[RunExecutorRecord | None, str | None]:
    """The registered executor whose attestation holds for this run, or why it is refused (BE-0581).

    An unknown executor, another organization's, and a revoked one share one answer, so the reply
    does not tell a caller which executors exist.
    """
    repo = state.repository
    if repo is None:
        return None, "this server keeps no executors, so it cannot check an attested run"
    ident = attestation_executor_id(manifest)
    record = repo.get_run_executor(ident) if valid_key_id(ident) and ident is not None else None
    if record is None or record.org_id != org or record.revoked_at is not None:
        return None, "the run's executor is not registered for this organization"
    problem = check_attestation(
        manifest, run_dir, record.public_key, org_id=org, deployment=deployment_id()
    )
    if problem is not None:
        return None, problem
    # Like a signed run, an attested one names its own id: the directory name is not signed.
    if manifest.get("runId") != run_dir.name:
        return None, "an attested run must name its own run id in manifest.json"
    return record, None


def _signature_refusal(
    state: ServeState, org: str, manifest: dict[str, Any], run_dir: Path
) -> str | None:
    """Why a signed run is refused, or None when a key of *org* vouches for it.

    An unknown key, another organization's, a revoked one, and an expired one share one answer, so
    the reply does not tell a caller which keys exist.
    """
    repo = state.repository
    if repo is None:
        return "this server keeps no API keys, so it cannot check a signed run"
    key_id = signature_key_id(manifest)
    # A claimed id that is no key's shape never reaches the lookup, which cannot take every string.
    key = repo.get_api_key(key_id) if valid_key_id(key_id) and key_id is not None else None
    if (
        key is None
        or key.org_id != org
        or key.revoked_at is not None
        or key.expires_at <= datetime.now(UTC)
        or key.public_key is None
    ):
        return "the run's signing key is not valid for this organization"
    problem = check_signature(manifest, run_dir, key.public_key)
    if problem is not None:
        return problem
    # The zip's directory name is the stored run id and is not signed, so a signed run must name its
    # id in the manifest, which is: otherwise one signed zip imports under any id.
    if manifest.get("runId") != run_dir.name:
        return "a signed run must name its own run id in manifest.json"
    return None


def _audit_refusal(
    state: ServeState, org: str, actor: str | None, manifest: dict[str, Any], reason: str
) -> None:
    run_id = manifest.get("runId")
    try:
        _record_audit(
            state, actor, org, "run.import.refused", str(run_id or ""), {"reason": reason}
        )
    except Exception:
        # The refusal stands whether or not the entry is written.
        _logger.error("refused a signed import but could not audit it", exc_info=True)


def _store_run(
    state: ServeState, run: ImportedRun, *, org: str, actor: str | None
) -> tuple[Any, int]:
    run_id = run.run_id
    # A run uploaded with a key is recorded as such. A personal key adds the user it acts for as the
    # run's owner; an org key adds nobody, so the run reads as the org's own upload by key.
    via_key = api_key_id(actor)
    owner = api_key_user(state, actor) or actor
    ok = bool(run.manifest["ok"])
    repo = state.repository
    placement = _placement(state, org)
    # Before the collision checks: a leftover of a crashed import would otherwise fail every retry.
    _purge_stale_reservation(state, run_id, org)
    if placement.taken(run_id):
        return _TAKEN
    reserved_at = datetime.now(UTC)
    if repo is not None:
        # Only the insert closes the race between two concurrent imports.
        from bajutsu.serve.server.db import IMPORTING_STATUS

        if not record_run_row(
            repo,
            run_id=run_id,
            org=org,
            actor=owner,
            label=None,
            uploaded_via_key=via_key,
            ok=ok,
            manifest=run.manifest,
            created_at=reserved_at,
            if_absent=True,
            status=IMPORTING_STATUS,
            manifest_vetted=True,
        ):
            return _TAKEN
    try:
        placement.place(run.run_dir)
    except _LeftBehind:
        # The reservation stays, so the stale purge removes both the files and the row later.
        _logger.warning("import of %s left files behind", run_id, exc_info=True)
        return _NOT_STORED
    except _Taken:
        _release(state, run_id, org, reserved_at)
        return _TAKEN
    except Exception:  # noqa: BLE001  # any placement failure must release the reservation
        _logger.warning("failed to store imported run %s", run_id, exc_info=True)
        _release(state, run_id, org, reserved_at)
        return _NOT_STORED
    if repo is not None:
        try:
            finished = repo.finish_import(run_id, org_id=org, reserved_at=reserved_at)
        except Exception:  # noqa: BLE001  # the flip's outcome is unknown whatever the store raises
            # Whether the flip landed is unknown, so the files stay; a row still `importing` is
            # purged with them once stale.
            _logger.warning("failed to finish the import of %s", run_id, exc_info=True)
            return _NOT_STORED
        if not finished:
            _logger.warning("import of %s lost its reservation before it finished", run_id)
            if repo.get_run(run_id) is None:
                placement.discard(run_id)
            return _NOT_STORED
    try:
        _record_audit(state, actor, org, "run.import", run_id, {})
    except Exception:
        # The run is already listed; an error here would tell the caller to retry into a 409.
        _logger.error("imported run %s but could not audit it", run_id, exc_info=True)
    oplog.log_event(_logger, "run.imported", "run imported", run_id=run_id, org=org, actor=actor)
    return {
        "runId": run_id,
        "ok": ok,
        # Paths, not URLs: serve knows only its own origin, and the caller knows the address it used.
        "url": f"/runs/{run_id}/report.html",
        "archive": f"/runs/{run_id}/archive.zip",
        "dropped": run.dropped,
    }, 200


def _release(state: ServeState, run_id: str, org: str, reserved_at: datetime) -> None:
    """Free this request's own reservation. Logged rather than raised, so the caller's answer
    stands; a row left behind is purged once stale."""
    if state.repository is None:
        return
    try:
        state.repository.release_import(run_id, org_id=org, reserved_at=reserved_at)
    except Exception:  # noqa: BLE001  # the caller's answer stands whatever the store raises
        _logger.warning("failed to release the reservation of %s", run_id, exc_info=True)


def _purge_stale_reservation(state: ServeState, run_id: str, org: str) -> None:
    """Free *run_id* when *org*'s own import of it died. `get_run` spans organizations, so another
    organization's row is checked for and left alone."""
    if state.repository is None:
        return
    from bajutsu.serve.server.db import IMPORTING_STATUS

    row = state.repository.get_run(run_id)
    if row is None or row.org_id != org or row.status != IMPORTING_STATUS or row.created_at is None:
        return
    created = row.created_at
    # SQLite hands the timestamp back without its zone; it was written in UTC.
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    if datetime.now(UTC) - created < _STALE_AFTER:
        return
    _drop_reservation(state, run_id, org, created)


def _drop_reservation(state: ServeState, run_id: str, org: str, reserved_at: datetime) -> None:
    assert state.repository is not None  # both callers found the row in it
    # Claim before removing anything: of two purges of one row, only one may touch its files, or the
    # slower would delete what a retry has placed since.
    claimed_at = datetime.now(UTC)
    if not state.repository.claim_import(
        run_id, org_id=org, reserved_at=reserved_at, claimed_at=claimed_at
    ):
        return
    # Files before the row: one that outlives a failed removal is found again once stale.
    _placement(state, org).discard(run_id)
    state.repository.release_import(run_id, org_id=org, reserved_at=claimed_at)
    oplog.log_event(_logger, "run.import_purged", "stale run import purged", run_id=run_id, org=org)


def sweep_stale_imports(state: ServeState) -> None:
    """Clear what crashed imports left: every organization's stale reservations with their files,
    and old staging directories. Run at server start; one failure never stops the rest, nor the
    start."""
    cutoff = datetime.now(UTC) - _STALE_AFTER
    if state.repository is not None:
        try:
            rows = state.repository.list_stale_imports(before=cutoff)
        except Exception:  # noqa: BLE001  # a failed listing must not stop the staging sweep or the start
            _logger.warning("failed to list stale run imports", exc_info=True)
            rows = []
        for row in rows:
            try:
                assert row.created_at is not None  # the query selected on it
                _drop_reservation(state, row.id, row.org_id, row.created_at)
            except Exception:  # noqa: BLE001  # one failed purge must not stop the rest of the sweep
                _logger.warning(
                    "failed to purge the stale import %s of org %s",
                    row.id,
                    row.org_id,
                    exc_info=True,
                )
    root = _staging_root(state)
    try:
        leftovers = list(root.iterdir()) if root.is_dir() else []
    except OSError:
        _logger.warning("failed to list import staging directories in %s", root, exc_info=True)
        return
    for staging in leftovers:
        try:
            if staging.lstat().st_mtime < cutoff.timestamp():
                shutil.rmtree(staging)
        except OSError:
            _logger.warning("failed to remove the import staging %s", staging, exc_info=True)
