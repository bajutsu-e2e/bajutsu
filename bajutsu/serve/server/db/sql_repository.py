"""The SQLAlchemy repository, against SQLite on the gate and Postgres in production."""

from __future__ import annotations

import logging
import uuid
import zlib
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from bajutsu.common.run_meta.hold import RunHold

from ._functions import (
    _age_seconds,
    _as_utc,
    _rowcount,
    _to_api_key,
    _to_org,
    _to_record,
    _to_run_executor,
)
from ._shared import (
    DEFAULT_LEASE_MAX_ATTEMPTS,
    DEFAULT_RUN_LIMIT,
    IMPORTING_STATUS,
    LEASE_EXPIRED,
    TERMINAL_JOB_STATUSES,
    RunOrgConflictError,
    cancelled_job_result,
    job_failed,
)
from .api_key_record import ApiKeyRecord
from .concurrency_caps import ConcurrencyCaps
from .group_event_claim import GroupEventClaim
from .job_metrics import JobMetrics
from .leased_job import LeasedJob
from .live_worker import LiveWorker
from .org_record import OrgRecord
from .queued_job import QueuedJob
from .quota_snapshot import QuotaSnapshot, Slots
from .run_executor_record import RunExecutorRecord
from .run_record import RunRecord

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import InstrumentedAttribute, Session
    from sqlalchemy.sql.elements import ColumnElement

    from bajutsu.serve.server.models import GroupEvent, JobGroup, JobRecord

# The delivery loop's logger, so a yielded claim reads beside the retries and abandonments (BE-0500).
_contended_log = logging.getLogger("bajutsu.serve.group_notify")
_retire_log = logging.getLogger("bajutsu.serve.route_retirement")

# The order one group and sink's events deliver in (BE-0500).
_RANKS = {"queued": 0, "started": 1, "completed": 2}

# A lease with no heartbeat for this long is treated as a dead worker and reclaimed; a job that is
# reclaimed this many times is failed rather than re-queued forever (BE-0016 worker liveness). The
# worker's heartbeat interval must stay well under the timeout so a live long run is never reclaimed.
DEFAULT_LEASE_TIMEOUT_SECONDS = 120.0
# How long a job may keep being declined for want of a device before it fails (BE-0511).
DEFAULT_DECLINE_WINDOW_SECONDS = 3600.0
# A declined job hides from the declining environment this long, doubling per decline up to the cap.
# The first delay is the worker's default poll interval.
_DECLINE_DELAY_SECONDS, _DECLINE_DELAY_CAP_SECONDS = 2.0, 60.0

# How many times `cancel_job` retries its queued-then-leased pair when the row moves between the two
# updates. Each retry needs a lease or a reclaim to land in a window of one statement, so a handful
# is far past what a real race produces.
_CANCEL_ATTEMPTS = 5

# The clock skew a spent-`jti` row must outlive, matching `bajutsu.serve.oidc`'s own allowance —
# duplicated as a constant rather than imported so this module stays free of the OIDC one.
_REPLAY_SKEW_SECONDS = 60

# Why a job was cancelled (BE-0499): a cancel route, or a fail-fast group's stop.
_USER_CANCEL = "user"
_FAIL_FAST_CANCEL = "failFast"


def _executor_id(block: dict[str, Any] | None) -> str | None:
    ident = block.get("id") if block else None
    return ident if isinstance(ident, str) else None


def _run_fields(run: RunRecord) -> dict[str, Any]:
    """The `Run` row's columns for *run*; `created_at` is left to the server default unless given."""
    fields: dict[str, Any] = {
        "id": run.id,
        "org_id": run.org_id,
        "status": run.status,
        "created_by": run.created_by,
        "ok": run.ok,
        "summary": run.summary,
        "scenario_hash": run.scenario_hash,
        "tool_version": run.tool_version,
        "git_revision": run.git_revision,
        "device_runtime": run.device_runtime,
        "label": run.label,
        "target": run.target,
        "run_coordinates": run.run_coordinates,
        "rerun_of": run.rerun_of,
        "uploaded_via_key": run.uploaded_via_key,
        "executor": run.executor,
        "original_executor": run.original_executor,
        "executor_id": _executor_id(run.executor),
        "original_executor_id": _executor_id(run.original_executor),
    }
    if run.created_at is not None:
        fields["created_at"] = run.created_at
    return fields


def _upsert_run(session: Any, run: RunRecord, fields: dict[str, Any]) -> None:
    """Stage *run* as an insert, or as an update of the row its org already holds.

    Run ids are one namespace across orgs (the table keys on the id alone), so an upsert by id
    alone would move another org's row, and with it the run's history, to the writer's org.

    Raises:
        RunOrgConflictError: The id names a row of another org.
    """
    from bajutsu.serve.server.models import Run

    held = session.get(Run, run.id)
    if held is None:
        # Insert-only while nothing is held: a concurrent insert then fails the commit, and the
        # caller's retry checks the org again. `merge` would re-read, find that row, and update it.
        session.add(Run(**fields))
        return
    if held.org_id != run.org_id:
        raise RunOrgConflictError(run.id)
    session.merge(Run(**fields))


def _write_app_versions(session: Any, run: RunRecord) -> None:
    """Replace *run*'s per-target version rows with those it names (BE-0532)."""
    from sqlalchemy import delete

    from bajutsu.serve.server.models import RunAppVersion

    session.execute(delete(RunAppVersion).where(RunAppVersion.run_id == run.id))
    session.add_all(
        RunAppVersion(run_id=run.id, target=target, version=version)
        for target, version in run.app_versions.items()
    )


def _reclaimed_outcome(
    job_id: str, attempts: int, *, exhausted: bool, cancelling: bool
) -> dict[str, Any]:
    """The status (and terminal result, if any) a reclaimed lease moves its job to."""
    if cancelling:
        return {"status": "cancelled", "result": cancelled_job_result(job_id)}
    if exhausted:
        # `reason` lets a reader tell a lost worker from a reported error without parsing `error`.
        return {
            "status": "failed",
            "result": {
                "error": f"lease expired after {attempts} attempts",
                "reason": LEASE_EXPIRED,
                "attempts": attempts,
            },
        }
    return {"status": "queued"}


# The Android route was one before BE-0518, so a job queued by an older server holds `cap:android:` or
# `setting:android:` tokens, which no worker advertises any more. `android-emulator:` and
# `android-device:` differ at the colon, so they are not matched.
_RETIRED_ROUTE_PREFIXES = ("cap:android:", "setting:android:")
_RETIRED_ROUTE_ERROR = (
    "this job was queued before the Android route was split into android-emulator and "
    "android-device (BE-0518), and no worker advertises the old tokens it waits on; "
    "submit it again after the upgrade"
)


_JOB_ID_ROW = 1  # the counter is a single row


class SqlRepository:
    """A SQLAlchemy-backed `Repository`. Works against any engine SQLAlchemy supports — SQLite on
    the gate, Postgres in production — since the models pick JSONB only on Postgres."""

    def __init__(
        self,
        engine: Engine,
        *,
        lease_timeout: timedelta | None = None,
        max_attempts: int = DEFAULT_LEASE_MAX_ATTEMPTS,
        decline_window: timedelta | None = None,
    ) -> None:
        self._engine = engine
        self._decline_window = decline_window or timedelta(seconds=DEFAULT_DECLINE_WINDOW_SECONDS)
        self._lease_timeout = lease_timeout or timedelta(seconds=DEFAULT_LEASE_TIMEOUT_SECONDS)
        self._max_attempts = max_attempts

    def record_run(self, run: RunRecord) -> None:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        # An upsert by primary key, so re-recording a run (e.g. a status change) updates it rather
        # than colliding.
        fields = _run_fields(run)
        with Session(self._engine) as session:
            _upsert_run(session, run, fields)
            try:
                session.commit()
            except IntegrityError:
                # Another writer (a rescan, BE-0449) landed the same id between the read and the
                # insert. Retry once; the row now exists, so this write updates it and its actor
                # and label still win, unless that writer was another org.
                session.rollback()
                _upsert_run(session, run, fields)
                session.commit()
            # A status-only re-record carries no versions and must not erase the ones a completed
            # run wrote, so rows change only when this record names some (BE-0532).
            if run.app_versions:
                _write_app_versions(session, run)
                session.commit()

    def record_run_if_absent(self, run: RunRecord) -> bool:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        fields = _run_fields(run)
        with Session(self._engine) as session:
            if session.get(Run, run.id) is not None:
                return False
            session.add(Run(**fields))
            try:
                session.commit()
            except IntegrityError:
                # Another writer inserted the same id between the read and the commit; the primary
                # key turned that race into a no-op, which is the outcome this method promises. Any
                # other constraint (a foreign key) is a real failure, so it is raised, not hidden.
                session.rollback()
                if session.get(Run, run.id) is not None:
                    return False
                raise
            if run.app_versions:
                _write_app_versions(session, run)
                session.commit()
        return True

    def get_run(self, run_id: str) -> RunRecord | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        with Session(self._engine) as session:
            row = session.get(Run, run_id)
            return _to_record(row) if row is not None else None

    def list_runs(
        self,
        *,
        org_id: str,
        label: str | None = None,
        target: str | None = None,
        app_version: str | None = None,
        executor: str | None = None,
        limit: int | None = DEFAULT_RUN_LIMIT,
        include_deleted: bool = False,
    ) -> list[RunRecord]:
        from sqlalchemy import exists, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run, RunAppVersion

        stmt = select(Run).where(Run.org_id == org_id, Run.status != IMPORTING_STATUS)
        if app_version is not None:
            # Any of a run's web targets may have exercised the version (BE-0532).
            stmt = stmt.where(
                exists().where(RunAppVersion.run_id == Run.id, RunAppVersion.version == app_version)
            )
        if label is not None:
            # An unlabeled run matches every label filter (BE-0404 unit 4): a run recorded before
            # the column existed, or one enqueued with no config bound, belongs to no partition, and
            # hiding it would make a deployment's pre-upgrade history vanish the moment its first
            # labeled run lands.
            stmt = stmt.where((Run.label == label) | Run.label.is_(None))
        if target is not None:
            stmt = stmt.where(Run.target == target)
        if executor is not None:
            # Either identity, so "the runs this key started" also finds the runs it signed (BE-0576).
            stmt = stmt.where(
                (Run.executor_id == executor) | (Run.original_executor_id == executor)
            )
        if not include_deleted:
            stmt = stmt.where(
                Run.deleted_at.is_(None)
            )  # trashed runs drop out of history (BE-0239)
        stmt = stmt.order_by(Run.created_at.desc()).limit(limit)
        with Session(self._engine) as session:
            return [_to_record(row) for row in session.scalars(stmt)]

    def finish_import(self, run_id: str, *, org_id: str, reserved_at: datetime) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        stmt = (
            update(Run)
            .where(
                Run.id == run_id,
                Run.org_id == org_id,
                Run.status == IMPORTING_STATUS,
                Run.created_at == reserved_at,
            )
            .values(status="done")
        )
        with Session(self._engine) as session:
            result = session.execute(stmt)
            session.commit()
            return _rowcount(result) == 1

    def release_import(self, run_id: str, *, org_id: str, reserved_at: datetime) -> bool:
        from sqlalchemy import delete
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run, RunAppVersion

        stmt = delete(Run).where(
            Run.id == run_id,
            Run.org_id == org_id,
            Run.status == IMPORTING_STATUS,
            Run.created_at == reserved_at,
        )
        with Session(self._engine) as session:
            result = session.execute(stmt)
            if _rowcount(result) == 1:
                session.execute(delete(RunAppVersion).where(RunAppVersion.run_id == run_id))
            session.commit()
            return _rowcount(result) == 1

    def claim_import(
        self, run_id: str, *, org_id: str, reserved_at: datetime, claimed_at: datetime
    ) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        stmt = (
            update(Run)
            .where(
                Run.id == run_id,
                Run.org_id == org_id,
                Run.status == IMPORTING_STATUS,
                Run.created_at == reserved_at,
            )
            .values(created_at=claimed_at)
        )
        with Session(self._engine) as session:
            result = session.execute(stmt)
            session.commit()
            return _rowcount(result) == 1

    def list_stale_imports(self, *, before: datetime) -> list[RunRecord]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        stmt = select(Run).where(Run.status == IMPORTING_STATUS, Run.created_at <= before)
        with Session(self._engine) as session:
            return [_to_record(row) for row in session.scalars(stmt)]

    def soft_delete_run(
        self, run_id: str, *, org_id: str, deleted_by: str | None, at: datetime
    ) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        # Org-scoped and "was live": a cross-org id or an already-trashed run is a clean not-found
        # (False). The in-place update mirrors `upsert_user`, so no ambiguous `rowcount` is needed.
        with Session(self._engine) as session:
            run = session.get(Run, run_id)
            if run is None or run.org_id != org_id or run.deleted_at is not None:
                return False
            run.deleted_at, run.deleted_by = at, deleted_by
            session.commit()
            return True

    def restore_run(self, run_id: str, *, org_id: str) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        with Session(self._engine) as session:
            run = session.get(Run, run_id)
            if run is None or run.org_id != org_id or run.deleted_at is None:
                return False
            run.deleted_at, run.deleted_by = None, None
            session.commit()
            return True

    def purge_run(self, run_id: str, *, org_id: str) -> bool:
        from sqlalchemy import delete
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run, RunAppVersion, RunChainHash

        with Session(self._engine) as session:
            run = session.get(Run, run_id)
            if run is None or run.org_id != org_id:
                return False
            # Explicitly, since SQLite does not enforce the cascade without its foreign-key pragma.
            session.execute(delete(RunAppVersion).where(RunAppVersion.run_id == run_id))
            session.execute(delete(RunChainHash).where(RunChainHash.run_id == run_id))
            session.delete(run)
            session.commit()
            return True

    def hold_run(self, run_id: str, *, org_id: str, hold: RunHold) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        with Session(self._engine) as session:
            run = session.get(Run, run_id)
            if run is None or run.org_id != org_id:
                return False
            run.hold_by, run.hold_reason = hold.by, hold.reason
            try:
                run.hold_at = datetime.fromisoformat(hold.at)
            except ValueError:  # an adopted `.hold` that did not parse carries no usable time
                run.hold_at = datetime.now(UTC)
            session.commit()
            return True

    def release_run(self, run_id: str, *, org_id: str) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        with Session(self._engine) as session:
            run = session.get(Run, run_id)
            if run is None or run.org_id != org_id or run.hold_at is None:
                return False
            run.hold_by, run.hold_at, run.hold_reason = None, None, None
            session.commit()
            return True

    def run_hold(self, run_id: str, *, org_id: str) -> RunHold | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        with Session(self._engine) as session:
            run = session.get(Run, run_id)
            if run is None or run.org_id != org_id:
                return None
            return _to_record(run).hold

    def held_runs(self, *, org_id: str) -> dict[str, RunHold]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        stmt = select(Run).where(Run.org_id == org_id, Run.hold_at.is_not(None))
        with Session(self._engine) as session:
            return {row.id: hold for row in session.scalars(stmt) if (hold := _to_record(row).hold)}

    def list_deleted_runs(self, *, org_id: str, before: datetime) -> list[RunRecord]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        stmt = select(Run).where(
            Run.org_id == org_id, Run.deleted_at.is_not(None), Run.deleted_at <= before
        )
        with Session(self._engine) as session:
            return [_to_record(row) for row in session.scalars(stmt)]

    def ensure_org(self, org_id: str, *, slug: str, name: str) -> None:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org

        with Session(self._engine) as session:
            if session.get(Org, org_id) is not None:
                return
            session.add(Org(id=org_id, slug=slug, name=name))  # leave created_at to the default
            try:
                session.commit()
            except IntegrityError:
                # A concurrent login inserted it between the check and the commit — that's the
                # idempotent outcome we wanted, so swallow it.
                session.rollback()

    def list_orgs(self, *, include_deleted: bool = False) -> list[OrgRecord]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org

        stmt = select(Org)
        if not include_deleted:
            stmt = stmt.where(Org.deleted_at.is_(None))
        stmt = stmt.order_by(Org.slug)
        with Session(self._engine) as session:
            return [_to_org(row) for row in session.scalars(stmt)]

    def get_org(self, org_id: str, *, include_deleted: bool = False) -> OrgRecord | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org

        with Session(self._engine) as session:
            row = session.get(Org, org_id)
            if row is None or (row.deleted_at is not None and not include_deleted):
                return None
            return _to_org(row)

    def create_org(self, *, slug: str, name: str) -> bool:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org

        with Session(self._engine) as session:
            if session.get(Org, slug) is not None:
                return False
            session.add(
                Org(
                    id=slug,
                    slug=slug,
                    name=name,
                    members=[],
                    github_orgs=[],
                    github_teams=[],
                    # Seeded at creation, so a later `orgs:` entry for this slug never seeds over
                    # the membership an admin sets through the API (BE-0375).
                    membership_seeded_at=datetime.now(UTC),
                )
            )
            try:
                session.commit()
            except IntegrityError:
                # A concurrent create (or a soft-deleted row still holding the UNIQUE slug that the
                # `get` above raced) — either way the slug is taken, which is this method's False.
                session.rollback()
                return False
            return True

    def set_org_config_source(self, org_id: str, source: dict[str, Any]) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org

        with Session(self._engine) as session:
            row = session.get(Org, org_id)
            if row is None or row.deleted_at is not None:
                return False
            row.config_source = source
            session.commit()
            return True

    def set_org_membership(
        self,
        org_id: str,
        *,
        members: list[str],
        github_orgs: list[str],
        github_teams: list[str],
        editor_teams: list[str],
        allowed_repositories: list[dict[str, Any]] | None = None,
    ) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org

        with Session(self._engine) as session:
            row = session.get(Org, org_id)
            if row is None or row.deleted_at is not None:
                return False
            row.members, row.github_orgs = members, github_orgs
            row.github_teams, row.editor_teams = github_teams, editor_teams
            if allowed_repositories is not None:  # None = leave the machine roster alone
                row.allowed_repositories = allowed_repositories
            if row.membership_seeded_at is None:
                # An admin can reach a row the backfill never marked — one `ensure_org` created at
                # sign-in, one predating the migration, or one left unseeded because the config
                # failed to load at boot. Mark it now, or the next startup or rebind would find it
                # unseeded and replace this roster with the `orgs:` entry's: exactly the overwrite
                # the per-row marker exists to prevent, arriving through the admin's own edit.
                row.membership_seeded_at = datetime.now(UTC)
            session.commit()
            return True

    def seed_org_membership(
        self,
        org_id: str,
        *,
        slug: str,
        name: str,
        members: list[str],
        github_orgs: list[str],
        github_teams: list[str],
        editor_teams: list[str],
        allowed_repositories: list[dict[str, Any]] | None = None,
    ) -> bool:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org

        with Session(self._engine) as session:
            row = session.get(Org, org_id)
            if row is not None and (
                row.membership_seeded_at is not None or row.deleted_at is not None
            ):
                return False  # past cutover, or retired — either way config no longer decides it
            seeded_at = datetime.now(UTC)
            if row is None:
                session.add(
                    Org(
                        id=org_id,
                        slug=slug,
                        name=name,
                        members=members,
                        github_orgs=github_orgs,
                        github_teams=github_teams,
                        editor_teams=editor_teams,
                        allowed_repositories=allowed_repositories,
                        membership_seeded_at=seeded_at,
                    )
                )
                try:
                    session.commit()
                except IntegrityError:
                    # A concurrent sign-in inserted the passive row first; fall through and fill it.
                    session.rollback()
                    row = session.get(Org, org_id)
                    # The same "seeded or retired" guard the check above applies: the row that won
                    # the race may have been soft-deleted since, and a retired org is not unseeded.
                    if (
                        row is None
                        or row.membership_seeded_at is not None
                        or row.deleted_at is not None
                    ):
                        return False
                else:
                    return True
            row.members, row.github_orgs = members, github_orgs
            row.github_teams, row.editor_teams = github_teams, editor_teams
            if allowed_repositories is not None:  # None leaves it alone, as `set_org_membership`
                row.allowed_repositories = allowed_repositories
            row.membership_seeded_at = seeded_at
            session.commit()
            return True

    def spend_oidc_jti(self, jti: str, *, expires_at: datetime) -> bool:
        from sqlalchemy import delete
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import OidcJti

        # Swept behind the same clock-skew allowance the lifetime checks grant (`oidc`'s
        # `_CLOCK_SKEW_SECONDS`), not behind `now`. A token stays acceptable while `exp >= now -
        # skew`, so sweeping at `now` would drop a row while the token it names could still be
        # presented — leaving single-use resting on the exchange's separate born-dead guard
        # instead of on this table. Keeping the row for the whole window the token is live makes
        # the table sufficient on its own.
        swept_before = datetime.now(UTC) - timedelta(seconds=_REPLAY_SKEW_SECONDS)
        with Session(self._engine) as session:
            # Swept here rather than on a schedule: an exchange is the only writer, so the table
            # cannot grow between two of them, and this keeps the mechanism in one place. It
            # commits on its own, ahead of the insert: sharing the insert's transaction would let
            # the rollback below discard the sweep too, and under a replay flood — where every
            # call conflicts — the table would then never shrink at all.
            session.execute(delete(OidcJti).where(OidcJti.expires_at < swept_before))
            session.commit()
            session.add(OidcJti(id=jti, expires_at=expires_at))
            try:
                session.commit()
            except IntegrityError:
                # The primary key is the whole single-use rule: whoever inserted first spent the
                # token, and this caller — a replay, or the losing side of a race between two
                # replicas — is refused. The table carries no other constraint that could reject
                # an insert, so a duplicate key is the only thing this can mean.
                session.rollback()
                return False
            return True

    def soft_delete_org(self, org_id: str, *, at: datetime) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org

        with Session(self._engine) as session:
            row = session.get(Org, org_id)
            if row is None or row.deleted_at is not None:
                return False
            row.deleted_at = at
            session.commit()
            return True

    def list_org_user_ids(self, org_id: str) -> list[str]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import User

        stmt = select(User.id).where(User.org_id == org_id)
        with Session(self._engine) as session:
            return list(session.scalars(stmt))

    def list_org_member_ids(self, org_id: str) -> list[str]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import User, UserOrg

        stmt = select(User.id).where(User.org_id == org_id)
        eligible = select(UserOrg.user_id).where(UserOrg.org_id == org_id)
        with Session(self._engine) as session:
            return sorted({*session.scalars(stmt), *session.scalars(eligible)})

    def upsert_user(
        self, user_id: str, *, org_id: str, github_login: str, email: str, role: str = "editor"
    ) -> None:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import User

        with Session(self._engine) as session:
            user = session.get(User, user_id)
            if user is None:
                session.add(
                    User(
                        id=user_id,
                        org_id=org_id,
                        github_login=github_login,
                        email=email,
                        role=role,
                    )
                )
                try:
                    session.commit()
                except IntegrityError:
                    # A concurrent OAuth callback inserted the same user first; fall through to
                    # update the now-existing row instead of failing the login.
                    session.rollback()
                    user = session.get(User, user_id)
                else:
                    return
            if user is not None:  # update in place (a re-login) without disturbing created_at
                if user.org_id != org_id:
                    # This sign-in moved the user to a different org, so any org they had picked
                    # themselves is no longer the one they are in — the marker would otherwise
                    # claim the new org as their choice and pin them to it on every later sign-in.
                    user.org_selected_at = None
                user.org_id, user.github_login, user.email, user.role = (
                    org_id,
                    github_login,
                    email,
                    role,
                )
                session.commit()

    def user_role(self, user_id: str) -> str | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import User

        with Session(self._engine) as session:
            user = session.get(User, user_id)
            return user.role if user is not None else None

    def user_org(self, user_id: str) -> str | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import User

        with Session(self._engine) as session:
            user = session.get(User, user_id)
            return user.org_id if user is not None else None

    def set_user_orgs(self, user_id: str, memberships: dict[str, str]) -> None:
        from sqlalchemy import delete
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import UserOrg

        with Session(self._engine) as session:
            session.execute(delete(UserOrg).where(UserOrg.user_id == user_id))
            session.add_all(
                UserOrg(user_id=user_id, org_id=org_id, role=role)
                for org_id, role in memberships.items()
            )
            # One transaction, so a concurrent read never sees the gap between the clear and the
            # rewrite — which would be an empty eligible set, and so a refused switch.
            try:
                session.commit()
            except IntegrityError:
                # A concurrent sign-in for the same login committed the same rows first (two tabs,
                # or two replicas over one database). They come from the same GitHub identity
                # moments apart, so letting theirs stand is the idempotent outcome — the same race
                # `ensure_org` and `upsert_user` already swallow on this path.
                session.rollback()

    def list_user_orgs(self, user_id: str) -> dict[str, str]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Org, UserOrg

        # Joined against `orgs` so a retired tenant drops out of the eligible set the same way it
        # drops out of sign-in resolution, and ordered by slug so the selector's order is stable.
        stmt = (
            select(UserOrg.org_id, UserOrg.role)
            .join(Org, Org.id == UserOrg.org_id)
            .where(UserOrg.user_id == user_id, Org.deleted_at.is_(None))
            .order_by(Org.slug)
        )
        with Session(self._engine) as session:
            return {row.org_id: row.role for row in session.execute(stmt).all()}

    def user_selected_org(self, user_id: str) -> str | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import User

        with Session(self._engine) as session:
            user = session.get(User, user_id)
            if user is None or user.org_selected_at is None:
                return None
            return user.org_id

    def select_active_org(self, user_id: str, org_id: str, *, role: str) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import User

        with Session(self._engine) as session:
            user = session.get(User, user_id)
            if user is None:
                return False
            user.org_id, user.role, user.org_selected_at = org_id, role, datetime.now(UTC)
            session.commit()
            return True

    def create_api_key(self, key: ApiKeyRecord) -> None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ApiKey

        fields: dict[str, Any] = {
            "id": key.id,
            "org_id": key.org_id,
            "name": key.name,
            "role": key.role,
            "secret_hash": key.secret_hash,
            "created_by": key.created_by,
            "user_id": key.user_id,
            "expires_at": key.expires_at,
            "public_key": key.public_key,
        }
        if key.created_at is not None:
            fields["created_at"] = key.created_at
        with Session(self._engine) as session:
            session.add(ApiKey(**fields))
            session.commit()

    def list_api_keys(self, org_id: str) -> list[ApiKeyRecord]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ApiKey

        stmt = (
            select(ApiKey)
            .where(ApiKey.org_id == org_id, ApiKey.revoked_at.is_(None))
            .order_by(ApiKey.created_at, ApiKey.id)
        )
        with Session(self._engine) as session:
            return [_to_api_key(row) for row in session.scalars(stmt)]

    def list_user_api_keys(self, user_id: str) -> list[ApiKeyRecord]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ApiKey

        stmt = (
            select(ApiKey)
            .where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
            .order_by(ApiKey.created_at, ApiKey.id)
        )
        with Session(self._engine) as session:
            return [_to_api_key(row) for row in session.scalars(stmt)]

    def revoke_user_api_key(self, key_id: str, *, user_id: str, at: datetime) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ApiKey

        stmt = (
            update(ApiKey)
            .where(ApiKey.id == key_id, ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
            .values(revoked_at=at)
        )
        with Session(self._engine) as session:
            revoked = _rowcount(session.execute(stmt))
            session.commit()
        return revoked == 1

    def get_api_key(self, key_id: str) -> ApiKeyRecord | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ApiKey

        with Session(self._engine) as session:
            row = session.get(ApiKey, key_id)
            return None if row is None else _to_api_key(row)

    def revoke_api_key(self, key_id: str, *, org_id: str, at: datetime) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ApiKey

        stmt = (
            update(ApiKey)
            .where(ApiKey.id == key_id, ApiKey.org_id == org_id, ApiKey.revoked_at.is_(None))
            .values(revoked_at=at)
        )
        with Session(self._engine) as session:
            revoked = _rowcount(session.execute(stmt))
            session.commit()
        return revoked == 1

    def put_run_chain_hashes(self, job_id: str, records: list[tuple[str, int, str]]) -> None:
        from sqlalchemy import delete
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import RunChainHash

        with Session(self._engine) as session:
            for key, index, digest in records:
                if index < 0:  # a new attempt of the scenario: drop what the last one reported
                    session.execute(
                        delete(RunChainHash).where(
                            RunChainHash.job_id == job_id, RunChainHash.scenario_key == key
                        )
                    )
                    session.flush()
                    continue
                session.merge(
                    RunChainHash(job_id=job_id, scenario_key=key, idx=index, digest=digest)
                )
            session.commit()

    def link_run_chain(self, job_id: str, run_id: str, org_id: str) -> None:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import RunChainHash

        with Session(self._engine) as session:
            session.execute(
                update(RunChainHash)
                .where(RunChainHash.job_id == job_id)
                .values(run_id=run_id, org_id=org_id)
            )
            session.commit()

    def prune_unlinked_chain_hashes(self, before: datetime) -> int:
        from sqlalchemy import delete
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import RunChainHash

        stmt = delete(RunChainHash).where(
            RunChainHash.run_id.is_(None),
            RunChainHash.reported_at < before,
        )
        with Session(self._engine) as session:
            removed = _rowcount(session.execute(stmt))
            session.commit()
        return removed

    def get_run_chain_hashes(self, run_id: str, org_id: str) -> dict[str, dict[int, str]]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import RunChainHash

        held: dict[str, dict[int, str]] = {}
        with Session(self._engine) as session:
            for row in session.scalars(
                select(RunChainHash).where(
                    RunChainHash.run_id == run_id, RunChainHash.org_id == org_id
                )
            ):
                held.setdefault(row.scenario_key, {})[row.idx] = row.digest
        return held

    def create_run_executor(self, executor: RunExecutorRecord) -> None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import RunExecutor

        fields: dict[str, Any] = {
            "id": executor.id,
            "org_id": executor.org_id,
            "name": executor.name,
            "kind": executor.kind,
            "public_key": executor.public_key,
            "created_by": executor.created_by,
        }
        if executor.created_at is not None:
            fields["created_at"] = executor.created_at
        with Session(self._engine) as session:
            session.add(RunExecutor(**fields))
            session.commit()

    def list_run_executors(self, org_id: str) -> list[RunExecutorRecord]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import RunExecutor

        stmt = (
            select(RunExecutor)
            .where(RunExecutor.org_id == org_id, RunExecutor.revoked_at.is_(None))
            .order_by(RunExecutor.created_at, RunExecutor.id)
        )
        with Session(self._engine) as session:
            return [_to_run_executor(row) for row in session.scalars(stmt)]

    def get_run_executor(self, executor_id: str) -> RunExecutorRecord | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import RunExecutor

        with Session(self._engine) as session:
            row = session.get(RunExecutor, executor_id)
            return None if row is None else _to_run_executor(row)

    def revoke_run_executor(self, executor_id: str, *, org_id: str, at: datetime) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import RunExecutor

        stmt = (
            update(RunExecutor)
            .where(
                RunExecutor.id == executor_id,
                RunExecutor.org_id == org_id,
                RunExecutor.revoked_at.is_(None),
            )
            .values(revoked_at=at)
        )
        with Session(self._engine) as session:
            revoked = _rowcount(session.execute(stmt))
            session.commit()
        return revoked == 1

    def revoke_org_keys(self, org_id: str, *, at: datetime) -> int:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ApiKey

        stmt = (
            update(ApiKey)
            .where(ApiKey.org_id == org_id, ApiKey.revoked_at.is_(None))
            .values(revoked_at=at)
        )
        with Session(self._engine) as session:
            revoked = _rowcount(session.execute(stmt))
            session.commit()
        return revoked

    def touch_api_key(self, key_id: str, *, at: datetime, min_interval: timedelta) -> bool:
        from sqlalchemy import or_, update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ApiKey

        # One conditional UPDATE, so replicas serving the same key share the throttle.
        stmt = (
            update(ApiKey)
            .where(
                ApiKey.id == key_id,
                or_(ApiKey.last_used_at.is_(None), ApiKey.last_used_at <= at - min_interval),
            )
            .values(last_used_at=at)
            # The comparison above is the database's alone: nothing is loaded here to re-evaluate
            # it against, and SQLite hands back naive datetimes an in-Python one would choke on.
            .execution_options(synchronize_session=False)
        )
        with Session(self._engine) as session:
            touched = _rowcount(session.execute(stmt))
            session.commit()
        return touched == 1

    def record_audit(
        self, *, org_id: str, actor_id: str | None, action: str, target: str, detail: dict[str, Any]
    ) -> None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import AuditLog

        with Session(self._engine) as session:
            session.add(
                AuditLog(
                    id=uuid.uuid4().hex,
                    org_id=org_id,
                    actor_id=actor_id,
                    action=action,
                    target=target,
                    detail=detail,
                )
            )
            session.commit()

    def enqueue_job(
        self,
        job_id: str,
        org_id: str,
        spec: dict[str, Any],
        capabilities: Iterable[str] = (),
        *,
        actor: str | None = None,
    ) -> None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            session.add(
                JobRecord(
                    id=job_id,
                    org_id=org_id,
                    spec=spec,
                    capabilities=list(capabilities),
                    actor=actor,
                )
            )
            session.commit()

    def register_job_group(
        self,
        group_id: str,
        *,
        org_id: str,
        key: str,
        digest: str,
        compat_key: str | None,
        jobs: Sequence[QueuedJob],
        fail_fast: bool = False,
        notify: dict[str, Any] | None = None,
    ) -> str | None:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.capabilities import base_key, route_key
        from bajutsu.serve.server.models import JobGroup, JobRecord

        with Session(self._engine) as session:
            held = self._group_by_key(session, org_id, key)
            if held is not None:
                return held.id if held.digest == digest else None
            session.add(
                JobGroup(
                    id=group_id,
                    org_id=org_id,
                    key=key,
                    digest=digest,
                    fail_fast=fail_fast,
                    notify=notify,
                )
            )
            if notify:
                session.add_all(_group_event_rows(group_id, notify, "queued"))
            session.add_all(
                JobRecord(
                    id=job.id,
                    org_id=org_id,
                    spec=job.spec,
                    capabilities=list(job.capabilities),
                    actor=job.actor,
                    group_id=group_id,
                    compat_key=compat_key,
                    route_key=route_key(job.capabilities),
                    base_key=base_key(job.capabilities),
                )
                for job in jobs
            )
            try:
                session.commit()
            except IntegrityError:
                # A concurrent request took the key between the read and the commit; any other
                # integrity error leaves no group under the key and is the caller's to see.
                session.rollback()
                held = self._group_by_key(session, org_id, key)
                if held is None:
                    raise
                return held.id if held.digest == digest else None
        return group_id

    @staticmethod
    def _group_by_key(session: Session, org_id: str, key: str) -> JobGroup | None:
        from sqlalchemy import select

        from bajutsu.serve.server.models import JobGroup

        return session.scalars(
            select(JobGroup).where(JobGroup.org_id == org_id, JobGroup.key == key)
        ).first()

    def get_job_group(self, group_id: str) -> dict[str, Any] | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobGroup

        with Session(self._engine) as session:
            row = session.get(JobGroup, group_id)
            if row is None:
                return None
            return {
                "id": row.id,
                "org_id": row.org_id,
                "key": row.key,
                "fail_fast": row.fail_fast,
                "notify": row.notify,
            }

    def group_jobs(self, group_id: str, *, include_spec: bool = False) -> list[dict[str, Any]]:
        from sqlalchemy import func, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        # Jobs of one request often share a `created_at` second on SQLite; ids are the registry's
        # counter, so ordering by length then text keeps "9" ahead of "10".
        columns = [JobRecord.id, JobRecord.status, JobRecord.result, JobRecord.cancel_reason]
        keys = ("id", "status", "result", "cancel_reason") + (("spec",) if include_spec else ())
        if include_spec:
            columns.append(JobRecord.spec)
        query = (
            select(*columns)
            .where(JobRecord.group_id == group_id)
            .order_by(JobRecord.created_at, func.length(JobRecord.id), JobRecord.id)
        )
        with Session(self._engine) as session:
            return [dict(zip(keys, row, strict=True)) for row in session.execute(query)]

    def get_config_binding(self, session_id: str, org_id: str) -> dict[str, Any] | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ConfigBindingRow

        with Session(self._engine) as session:
            row = session.get(ConfigBindingRow, (session_id, org_id))
            if row is None:
                return None
            return {
                "version": row.version,
                "source": None if row.source is None else dict(row.source),
                "origin": row.origin,
                "launch": row.launch,
            }

    def put_config_binding(
        self,
        session_id: str,
        org_id: str,
        *,
        source: dict[str, Any] | None,
        origin: str,
        launch: str = "",
        if_absent: bool = False,
    ) -> str | None:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ConfigBindingRow

        values = {"source": source, "origin": origin, "launch": launch}
        version = uuid.uuid4().hex
        with Session(self._engine) as session:
            row = session.get(ConfigBindingRow, (session_id, org_id))
            if row is not None:
                if if_absent:
                    return None
                for name, value in {**values, "version": version}.items():
                    setattr(row, name, value)
                session.commit()
                return version
            session.add(
                ConfigBindingRow(session_id=session_id, org_id=org_id, version=version, **values)
            )
            try:
                session.commit()
            except IntegrityError:
                session.rollback()  # another replica inserted the slot first
            else:
                return version
        if if_absent:
            return None
        return self.put_config_binding(
            session_id, org_id, source=source, origin=origin, launch=launch
        )

    def delete_config_binding(self, session_id: str, org_id: str) -> None:
        from sqlalchemy import delete
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import ConfigBindingRow

        with Session(self._engine) as session:
            session.execute(
                delete(ConfigBindingRow).where(
                    ConfigBindingRow.session_id == session_id, ConfigBindingRow.org_id == org_id
                )
            )
            session.commit()

    def reserve_job_ids(self, count: int) -> int:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobIdCounter

        draw = (
            update(JobIdCounter)
            .where(JobIdCounter.id == _JOB_ID_ROW)
            .values(last=JobIdCounter.last + count)
            .returning(JobIdCounter.last)
        )
        with Session(self._engine) as session:
            last = session.execute(draw).scalar_one_or_none()
            if last is None:
                # No replica has seeded the row yet, or the database was emptied under us.
                session.rollback()
                self.seed_job_ids()
                last = session.execute(draw).scalar_one()
            session.commit()
            return last - count + 1

    def seed_job_ids(self) -> None:
        from sqlalchemy import inspect, update
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.helpers import ServeStartupError
        from bajutsu.serve.server.models import JobIdCounter, JobRecord

        inspector = inspect(self._engine)
        if not inspector.has_table(JobIdCounter.__tablename__):
            # `jobs` without the counter is a database behind 0042, where every dispatch would
            # fail: say so at startup rather than on the first run.
            if inspector.has_table(JobRecord.__tablename__):
                raise ServeStartupError(
                    "the database is behind revision 0042 (no job_id_counter table): run "
                    "`alembic upgrade head` before starting the server"
                )
            return
        floor = self.max_job_id()
        with Session(self._engine) as session:
            if session.get(JobIdCounter, _JOB_ID_ROW) is None:
                session.add(JobIdCounter(id=_JOB_ID_ROW, last=floor))
                try:
                    session.commit()
                except IntegrityError:
                    session.rollback()  # another replica seeded it first
            session.execute(
                update(JobIdCounter)
                .where(JobIdCounter.id == _JOB_ID_ROW, JobIdCounter.last < floor)
                .values(last=floor)
            )
            session.commit()

    def max_job_id(self) -> int:
        # Pulls every job id into Python to find the max — fine for the startup seed and for the
        # re-seed a draw falls back to when the counter row is missing, but would need SQL-side
        # MAX(CAST(id AS INTEGER)) if `jobs` ever grows large enough for
        # that to matter (it has no retention sweep of its own today).
        from sqlalchemy import inspect, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        # Called from server-backend startup, before this process is guaranteed the migration
        # that creates `jobs` has run against this database yet — the id counter then simply starts
        # at 0, same as before this seeding existed. Checking existence directly (rather than
        # catching the query's error) means a database that's merely unreachable at boot still
        # raises here instead of silently seeding 0 and reintroducing the same duplicate-key
        # collision once it comes back — `has_table` itself raises when the connection fails.
        if not inspect(self._engine).has_table(JobRecord.__tablename__):
            return 0
        with Session(self._engine) as session:
            ids = session.scalars(select(JobRecord.id)).all()
        # `id` is a str column (non-numeric ids existed before BE-0166 routing); skip any that
        # aren't a plain int rather than letting one bad row crash the whole startup seed.
        numeric = [int(i) for i in ids if i.isdigit()]
        return max(numeric, default=0)

    def register_worker(self, worker_id: str, capabilities: Iterable[str]) -> None:
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import WorkerRecord

        caps = list(capabilities)
        now = datetime.now(UTC)
        # Insert-or-update keyed by worker_id (same pattern as `upsert_user`): a plain
        # `SELECT ... FOR UPDATE` can't serialize two *first-ever* polls for the same id — it takes
        # no gap lock — so a concurrent insert (a client retry, or two replicas briefly sharing an
        # explicit --worker-id) would make the second commit raise. Catch that and fall through to
        # the update branch instead of crashing the lease poll.
        with Session(self._engine) as session:
            row = session.get(WorkerRecord, worker_id)
            if row is None:
                session.add(WorkerRecord(id=worker_id, capabilities=caps, last_seen=now))
                try:
                    session.commit()
                except IntegrityError:
                    session.rollback()
                    row = session.get(WorkerRecord, worker_id)
                else:
                    return
            if row is not None:  # update in place (last-writer-wins on caps + last_seen)
                row.capabilities = caps
                row.last_seen = now
                session.commit()

    def lease_job(self, worker_id: str, capabilities: Iterable[str] = ()) -> LeasedJob | None:
        leased = self.lease_jobs(worker_id, capabilities)
        return leased[0] if leased else None

    def lease_jobs(
        self,
        worker_id: str,
        capabilities: Iterable[str] = (),
        *,
        max_jobs: int = 1,
        caps: ConcurrencyCaps | None = None,
        on_stopped: Callable[[list[str]], None] | None = None,
        environment: str | None = None,
        cap_plain: bool = False,
        weights: Mapping[str, int] | None = None,
    ) -> list[LeasedJob]:
        from bajutsu.serve.capabilities import can_serve, checks_routes
        from bajutsu.serve.server.models import JobRecord

        # Sweep dead workers' leases back into the queue before serving, so a stuck job is picked up
        # on the next poll without a separate reaper process.
        self.sweep_expired_leases(on_stopped=on_stopped)
        advertised = set(capabilities)
        # A worker that checks no routes drops the route tokens from every verdict, so jobs that
        # differ in those tokens alone share its verdict and pair by base key (BE-0484).
        pair = JobRecord.route_key if checks_routes(advertised) else JobRecord.base_key
        caps = caps or ConcurrencyCaps()
        # Scopes a count in this call found full: a later group in one stays queued without taking
        # the lock and counting again, which on SQLite would hold the database's write lock per group.
        full: set[tuple[int, str]] = set()
        # A plain claim counts leased jobs alone, fewer than a group counts without *cap_plain*, so a
        # group's verdict cannot bar it then; its own verdict holds for both.
        plain_full: set[tuple[int, str]] = set()
        candidates = self._lease_candidates(pair, environment)
        if weights is not None and caps.total > 0:
            candidates = self._by_fair_share(candidates, weights)
        for candidate in candidates:
            if not can_serve(candidate.capabilities or [], advertised):
                continue
            if candidate.group_id is None:
                scopes = _capped_scopes(caps, candidate.org_id, candidate.actor)
                if plain_full.intersection(scopes) or (cap_plain and full.intersection(scopes)):
                    continue
                leased = self._claim_plain(
                    worker_id, candidate.id, advertised, scopes=scopes, caps=caps, full=plain_full
                )
            else:
                scopes = _capped_scopes(caps, candidate.org_id, candidate.actor)
                if (full | plain_full).intersection(scopes):
                    continue
                leased = self._claim_bundle(
                    worker_id,
                    advertised,
                    group=(candidate.group_id, pair, candidate.pair),
                    scopes=scopes,
                    limit=max(1, max_jobs),
                    caps=caps,
                    full=full,
                    environment=environment,
                    cap_plain=cap_plain,
                )
            if leased:
                return leased
        return []

    def _lease_candidates(
        self, pair: InstrumentedAttribute[str | None], environment: str | None = None
    ) -> list[Any]:
        """Every queued plain job, and the oldest queued job of each group and *pair* key, oldest
        first; read with no lock, as each claim re-checks its row.

        One job stands for its pair because the pair key digests every per-job input of
        `can_serve` (BE-0484), so the scan's `can_serve` calls follow the groups, not their size.
        The plain scan stays unbounded: an unroutable backlog piles up at the head, so a fixed
        window would hide a servable younger job (BE-0166); `bajutsu_unroutable_jobs` surfaces it.
        A job *environment* declined is left out until its `not_before` (BE-0511).
        """
        from sqlalchemy import and_, func, literal, null, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        # Ids are the registry's counter, and one `run-set` shares a `created_at`, so they break ties.
        order = (JobRecord.created_at, func.length(JobRecord.id), JobRecord.id)
        queued = and_(JobRecord.status == "queued", _not_declined(environment))
        columns = (
            JobRecord.id,
            JobRecord.capabilities,
            JobRecord.created_at,
            JobRecord.org_id,
            JobRecord.actor,
        )
        ranked = (
            select(
                *columns,
                JobRecord.group_id,
                pair.label("pair"),
                func.row_number()
                .over(partition_by=(JobRecord.group_id, pair), order_by=order)
                .label("rank"),
            )
            .where(queued, JobRecord.group_id.is_not(None))
            .subquery()
        )
        with Session(self._engine) as session:
            plain = session.execute(
                select(*columns, null().label("group_id"), literal(None).label("pair"))
                .where(queued, JobRecord.group_id.is_(None))
                .order_by(*order)
            ).all()
            grouped = session.execute(
                select(ranked.c.id, ranked.c.capabilities, ranked.c.created_at)
                .add_columns(ranked.c.org_id, ranked.c.actor, ranked.c.group_id, ranked.c.pair)
                .where(ranked.c.rank == 1)
                .order_by(ranked.c.created_at, func.length(ranked.c.id), ranked.c.id)
            ).all()
        # Stable, so a plain job keeps its place ahead of a group registered in the same instant.
        return sorted([*plain, *grouped], key=lambda row: _as_utc(row.created_at))

    def _by_fair_share(self, candidates: list[Any], weights: Mapping[str, int]) -> list[Any]:
        """*candidates* with the org running the fewest jobs per unit of weight first (BE-0521).

        Read from the table rather than kept as turns, so every replica orders them alike. The sort
        is stable: orgs that tie, and one org's own jobs, keep arrival order.
        """
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            running = Counter(
                session.scalars(select(JobRecord.org_id).where(JobRecord.status == "leased"))
            )
        return sorted(
            candidates,
            key=lambda row: running[row.org_id] / max(1, weights.get(row.org_id, 1)),
        )

    def _claim_plain(
        self,
        worker_id: str,
        job_id: str,
        advertised: set[str],
        *,
        scopes: list[tuple[int, str]] | None = None,
        caps: ConcurrencyCaps | None = None,
        full: set[tuple[int, str]] | None = None,
    ) -> list[LeasedJob]:
        """Lease the plain job *job_id*, or nothing when another worker took it since the scan, or
        when a cap in *scopes* has no room, which then joins *full*."""
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            if scopes and caps is not None and full is not None:
                # Counted and claimed under one lock, as a group's jobs are.
                self._lock_scopes(session, scopes)
                room = self._headroom(session, caps, scopes, cap_plain=True)
                full.update(scope for scope, left in room.items() if left <= 0)
                if min(room.values()) <= 0:
                    session.rollback()
                    return []
            if self._skip_locked:
                # PostgreSQL takes the row with `FOR UPDATE SKIP LOCKED`, so a row another leaser is
                # mid-claim on is skipped at once instead of waited on — without it every leaser
                # would convoy on the oldest candidate behind one stalled claimant.
                locked = session.execute(
                    select(JobRecord.id)
                    .where(JobRecord.id == job_id, JobRecord.status == "queued")
                    .with_for_update(skip_locked=True)
                ).first()
                if locked is None:
                    return []
            row = session.get(JobRecord, job_id)
            leased = [] if row is None else self._claim_row(session, row, worker_id, advertised)
            session.commit()
            return leased

    def _claim_bundle(
        self,
        worker_id: str,
        advertised: set[str],
        *,
        group: tuple[str, InstrumentedAttribute[str | None], str | None],
        scopes: list[tuple[int, str]],
        limit: int,
        caps: ConcurrencyCaps,
        full: set[tuple[int, str]],
        environment: str | None = None,
        cap_plain: bool = False,
    ) -> list[LeasedJob]:
        """Lease up to *limit* queued jobs of one group and pair key, oldest first, within the
        headroom the caps leave in *scopes* (BE-0484); a scope found full joins *full*.

        The count and the claim share one transaction under a lock taken before the count, so two
        leasers never overshoot a cap together: SQLite's write lock, or PostgreSQL's
        transaction-scoped advisory lock per capped scope. Each lease holds one candidate's locks.
        """
        from sqlalchemy import func, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        group_id, pair, key = group
        with Session(self._engine) as session:
            if scopes:
                self._lock_scopes(session, scopes)
                room = self._headroom(session, caps, scopes, cap_plain=cap_plain)
                full.update(scope for scope, left in room.items() if left <= 0)
                limit = min(limit, *room.values())
                if limit <= 0:
                    session.rollback()
                    return []
            query = (
                select(JobRecord)
                .where(
                    JobRecord.status == "queued",
                    JobRecord.group_id == group_id,
                    pair == key,
                    _not_declined(environment),
                )
                .order_by(JobRecord.created_at, func.length(JobRecord.id), JobRecord.id)
                .limit(limit)
            )
            if self._skip_locked:
                # Workers that chose the same pair spread across its jobs instead of racing for one.
                query = query.with_for_update(skip_locked=True)
            leased = [
                claimed
                for row in session.scalars(query).all()
                for claimed in self._claim_row(session, row, worker_id, advertised)
            ]
            if leased:
                # One `started` per lease transaction rather than per row (BE-0500): the event is
                # per group, and the unique index still absorbs a later lease of the same group. A
                # plain job (`_claim_plain`) belongs to no group, so it records none.
                _record_group_event(session, group_id, "started")
            session.commit()
            return leased

    @property
    def _skip_locked(self) -> bool:
        return self._engine.dialect.name != "sqlite"

    def _lock_scopes(self, session: Session, scopes: list[tuple[int, str]]) -> None:
        """Serialize the cap count of every scope in *scopes*, until the transaction ends."""
        from sqlalchemy import func, select

        if not self._skip_locked:
            # Must be the connection's first statement: pysqlite then opens no implicit transaction
            # of its own, so the write lock holds until the commit. `isolation_level=None` would do
            # the same but change every other path on the shared engine.
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return
        # One lock per scope, always in the same order, so two leasers cannot deadlock; the two-key
        # form keeps keys of different scopes apart.
        for kind, name in scopes:
            session.execute(select(func.pg_advisory_xact_lock(kind, _lock_key(name))))

    def _headroom(
        self,
        session: Session,
        caps: ConcurrencyCaps,
        scopes: list[tuple[int, str]],
        *,
        cap_plain: bool = False,
    ) -> dict[tuple[int, str], int]:
        """How many more jobs each capped scope in *scopes* admits now (BE-0484).

        A slot is held by every leased job, and by every queued plain job some live worker can
        serve: the registry admitted it against the caps already, and a worker may take it next. A
        queued plain job no live worker serves holds none, or it would block its org indefinitely.
        With *cap_plain* only leased jobs count, as for a plain job's own claim.
        """
        from sqlalchemy import or_, select

        from bajutsu.serve.capabilities import can_serve, route_key
        from bajutsu.serve.server.models import JobRecord

        rows = session.execute(
            select(
                JobRecord.status, JobRecord.org_id, JobRecord.actor, JobRecord.capabilities
            ).where(
                JobRecord.status == "leased"
                if cap_plain
                else or_(
                    JobRecord.status == "leased",
                    (JobRecord.status == "queued") & JobRecord.group_id.is_(None),
                )
            )
        ).all()
        live = self._live_capabilities(session)
        servable: dict[str, bool] = {}
        holding: list[tuple[str, str | None]] = []
        for status, row_org, row_actor, required in rows:
            if status == "queued":
                key = route_key(required or [])
                if key not in servable:
                    servable[key] = any(can_serve(required or [], adv) for adv in live)
                if not servable[key]:
                    continue
            holding.append((row_org, row_actor))
        room: dict[tuple[int, str], int] = {}
        for kind, name in scopes:
            if kind == _DEPLOYMENT_SCOPE:
                room[kind, name] = caps.total - len(holding)
            elif kind == _ORG_SCOPE:
                room[kind, name] = caps.per_org - sum(1 for o, _ in holding if o == name)
            else:
                room[kind, name] = caps.per_user - sum(1 for _, a in holding if a == name)
        return room

    def _claim_row(
        self, session: Session, row: JobRecord, worker_id: str, advertised: set[str]
    ) -> list[LeasedJob]:
        """Move *row* from queued to leased, or nothing when another worker took it first.

        One conditional UPDATE both checks and writes, so two leasers can never both take a row —
        on SQLite, which has no `FOR UPDATE SKIP LOCKED`, as on PostgreSQL (BE-0449).
        """
        from sqlalchemy import update

        from bajutsu.serve.capabilities import UNCHECKED_PROVENANCE, unchecked_lease
        from bajutsu.serve.server.models import JobRecord

        claimed = session.execute(
            update(JobRecord)
            .where(JobRecord.id == row.id, JobRecord.status == "queued")
            .values(status="leased", leased_at=datetime.now(UTC), leased_by=worker_id)
            .execution_options(synchronize_session=False)
        )
        if _rowcount(claimed) != 1:
            return []
        caps = list(row.capabilities or [])
        spec = self._assign_run_id(session, row.id, dict(row.spec), advertised)
        # A worker from before BE-0467 serves the job on today's tokens alone, so the job carries
        # that on to its report. Set or cleared on every lease: a job re-queued after such a worker
        # died, then run by a checking one, reports no stale note. Judged by the job's own list,
        # not its bundle anchor's.
        provenance = {
            k: v for k, v in (spec.get("provenance") or {}).items() if k not in UNCHECKED_PROVENANCE
        }
        if unchecked_lease(caps, advertised):
            provenance.update(UNCHECKED_PROVENANCE)
        if provenance != (spec.get("provenance") or {}):
            spec["provenance"] = provenance or None
        if spec != row.spec:
            row.spec = spec
        return [
            LeasedJob(
                id=row.id,
                org_id=row.org_id,
                spec=spec,
                capabilities=caps,
                group_id=row.group_id,
                compat_key=row.compat_key,
            )
        ]

    def _assign_run_id(
        self, session: Session, job_id: str, spec: dict[str, Any], advertised: set[str]
    ) -> dict[str, Any]:
        """*spec* carrying the run id of this lease attempt, or none for a job that takes none.

        Runs inside the claim's transaction, so two leasers never mint one id: SQLite's write lock
        is already held by the claim, and PostgreSQL takes an advisory lock until the commit.
        """
        from sqlalchemy import func, select

        from bajutsu.serve.run_assignment import ASSIGNED_RUN_ID_KEY, assigns_run_id

        earlier = spec.pop(ASSIGNED_RUN_ID_KEY, None)
        if not assigns_run_id(spec, advertised):
            return spec
        if self._skip_locked:
            session.execute(select(func.pg_advisory_xact_lock(_RUN_ID_SCOPE, 0)))
        spec[ASSIGNED_RUN_ID_KEY] = self._mint_run_id(session, job_id=job_id, also=earlier)
        return spec

    def mint_run_id(self) -> str:
        from sqlalchemy.orm import Session

        with Session(self._engine) as session:
            return self._mint_run_id(session)

    def _mint_run_id(
        self, session: Session, *, job_id: str | None = None, also: str | None = None
    ) -> str:
        """An id for the current second that no run, no job other than *job_id*, nor *also* holds."""
        from bajutsu.common.run_meta.id import unused_run_id
        from bajutsu.serve.server.models import Run

        # The job scan is read once: nothing changes it between one candidate and the next.
        held = self._held_run_ids(session, job_id)
        return unused_run_id(
            lambda run_id: run_id == also or run_id in held or session.get(Run, run_id) is not None
        )

    def run_id_taken(self, run_id: str, *, job_id: str | None = None) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import Run

        with Session(self._engine) as session:
            if session.get(Run, run_id) is not None:
                return True
            return run_id in self._held_run_ids(session, job_id)

    def _held_run_ids(self, session: Session, job_id: str | None) -> set[str]:
        """The ids the unfinished jobs other than *job_id* hold."""
        from sqlalchemy import select

        from bajutsu.serve.run_assignment import ASSIGNED_RUN_ID_KEY, crawl_run_id
        from bajutsu.serve.server.models import JobRecord

        # Only the two keys that name an id are read, never the whole spec with its materials.
        query = select(
            JobRecord.spec[ASSIGNED_RUN_ID_KEY].as_string(), JobRecord.spec["cmd"]
        ).where(JobRecord.status.not_in(TERMINAL_JOB_STATUSES))
        if job_id is not None:
            query = query.where(JobRecord.id != job_id)
        return {
            run_id
            for assigned, cmd in session.execute(query)
            for run_id in (assigned, crawl_run_id(list(cmd or [])))
            if run_id
        }

    def unfinished_job_commands(self, org_id: str) -> list[list[str]]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        stmt = select(JobRecord.spec).where(
            JobRecord.org_id == org_id, JobRecord.status.not_in(TERMINAL_JOB_STATUSES)
        )
        with Session(self._engine) as session:
            return [list(spec.get("cmd") or []) for spec in session.scalars(stmt)]

    def unfinished_jobs(self, actor: str | None) -> list[dict[str, Any]]:
        from sqlalchemy import func, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        keys = ("id", "org_id", "status", "group_id", "spec")
        stmt = (
            select(*(getattr(JobRecord, key) for key in keys))
            .where(
                JobRecord.actor == actor,  # `== None` renders as IS NULL
                JobRecord.status.not_in(TERMINAL_JOB_STATUSES),
            )
            .order_by(JobRecord.created_at, func.length(JobRecord.id), JobRecord.id)
        )
        with Session(self._engine) as session:
            return [dict(zip(keys, row, strict=True)) for row in session.execute(stmt)]

    def quota_snapshot(self, caps: ConcurrencyCaps) -> QuotaSnapshot:
        from sqlalchemy import func, or_, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.capabilities import can_serve
        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            rows = session.execute(
                select(
                    JobRecord.id,
                    JobRecord.status,
                    JobRecord.org_id,
                    JobRecord.actor,
                    JobRecord.capabilities,
                )
                .where(
                    or_(
                        JobRecord.status == "leased",
                        (JobRecord.status == "queued") & JobRecord.group_id.is_(None),
                    )
                )
                .order_by(JobRecord.created_at, func.length(JobRecord.id), JobRecord.id)
            ).all()
            live = self._live_capabilities(session)
        leased = [(row.org_id, row.actor) for row in rows if row.status == "leased"]
        slots = Slots.of(leased)
        in_flight = Counter(org for org, _ in leased)
        held: dict[str, str] = {}
        unserved: dict[str, str] = {}
        # One verdict per capability set, as the lease scan takes one per route (BE-0484).
        servable: dict[tuple[str, ...], bool] = {}
        # Leased jobs are all counted first; the queued ones then take what is left in arrival order.
        for row in rows:
            if row.status != "queued":
                continue
            required = tuple(row.capabilities or ())
            if required not in servable:
                servable[required] = any(can_serve(list(required), adv) for adv in live)
            # A job no live worker serves takes no slot, or it would block its org indefinitely. It
            # waits for a worker rather than for a slot, so no cap holds it.
            if not servable[required]:
                in_flight[row.org_id] += 1
                unserved[row.id] = row.org_id
                continue
            if slots.blocks(caps, row.org_id, row.actor):
                held[row.id] = row.org_id
                continue
            in_flight[row.org_id] += 1
            slots.take(row.org_id, row.actor)
        return QuotaSnapshot(
            slots=slots,
            held=held,
            unserved=unserved,
            in_flight=in_flight,
            live=tuple(tuple(adv) for adv in live),
        )

    def held_by_caps(self, job_id: str, caps: ConcurrencyCaps) -> bool:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        if max(caps.total, caps.per_org, caps.per_user) <= 0:
            return False
        # The job's own row first: every read of an unfinished job asks, and only a queued plain
        # one can be held, so the queue is scanned for no other.
        with Session(self._engine) as session:
            row = session.get(JobRecord, job_id)
            if row is None or row.status != "queued" or row.group_id is not None:
                return False
        return job_id in self.quota_snapshot(caps).held

    def leased_group_counts(self) -> dict[tuple[str, str | None], int]:
        from sqlalchemy import func, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        query = (
            select(JobRecord.org_id, JobRecord.actor, func.count())
            .where(JobRecord.status == "leased", JobRecord.group_id.is_not(None))
            .group_by(JobRecord.org_id, JobRecord.actor)
        )
        with Session(self._engine) as session:
            return {(org, actor): count for org, actor, count in session.execute(query)}

    def _live_capabilities(self, session: Session) -> list[list[str]]:
        from sqlalchemy import select

        from bajutsu.serve.server.models import WorkerRecord

        cutoff = datetime.now(UTC) - self._lease_timeout
        live = session.scalars(
            select(WorkerRecord.capabilities).where(WorkerRecord.last_seen >= cutoff)
        ).all()
        return [list(caps or []) for caps in live]

    def live_worker_capabilities(self) -> list[list[str]]:
        from sqlalchemy.orm import Session

        with Session(self._engine) as session:
            return self._live_capabilities(session)

    @property
    def lease_timeout_seconds(self) -> float:
        return self._lease_timeout.total_seconds()

    def sweep_expired_leases(
        self, *, on_stopped: Callable[[list[str]], None] | None = None
    ) -> None:
        self.reclaim_expired_leases(
            self._lease_timeout, max_attempts=self._max_attempts, on_stopped=on_stopped
        )

    def list_live_workers(self) -> list[LiveWorker]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord, WorkerRecord

        now = datetime.now(UTC)
        with Session(self._engine) as session:
            workers = session.execute(
                select(WorkerRecord.id, WorkerRecord.capabilities, WorkerRecord.last_seen).where(
                    WorkerRecord.last_seen >= now - self._lease_timeout
                )
            ).all()
            # Only the holder is read, never `spec` or `result`, which carry the run's materials.
            leased = session.execute(
                select(JobRecord.id, JobRecord.leased_by)
                .where(JobRecord.status == "leased")
                .order_by(JobRecord.created_at, JobRecord.id)
            ).all()
        held: dict[str, list[str]] = {}
        for job_id, worker_id in leased:
            held.setdefault(worker_id, []).append(job_id)
        return [
            LiveWorker(
                id=worker_id,
                capabilities=list(caps or []),
                last_seen_seconds_ago=_age_seconds(now, last_seen),
                leased_jobs=held.get(worker_id, []),
            )
            for worker_id, caps, last_seen in workers
        ]

    def retire_stale_route_jobs(self) -> list[str]:
        from sqlalchemy import select, update
        from sqlalchemy.exc import OperationalError, ProgrammingError
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        try:
            with Session(self._engine) as session:
                queued = session.execute(
                    select(JobRecord.id, JobRecord.capabilities).where(JobRecord.status == "queued")
                ).all()
        except (OperationalError, ProgrammingError):
            # The operator migrates a configured database, and a start may precede that: no jobs
            # table means no queued job to retire.
            return []
        stale = [
            job_id
            for job_id, caps in queued
            if any(str(t).startswith(_RETIRED_ROUTE_PREFIXES) for t in caps or [])
        ]
        retired: list[str] = []
        for job_id in stale:
            try:
                with Session(self._engine) as session:
                    locked = self._lock_group(session, job_id)
                    done = session.execute(
                        update(JobRecord)
                        .where(JobRecord.id == job_id, JobRecord.status == "queued")
                        .values(status="failed", result={"error": _RETIRED_ROUTE_ERROR})
                    )
                    if _rowcount(done) == 1:
                        retired.append(job_id)
                        if locked is not None:
                            group_id, fail_fast = locked
                            if fail_fast:
                                _stop_group(session, group_id, job_id)
                            _note_group_completion(session, group_id)
                    session.commit()
            except (OperationalError, ProgrammingError):
                # A group table the old schema lacks: leave the rest to the operator's migration,
                # but never in silence, since those jobs wait on a token no worker advertises.
                _retire_log.warning(
                    "could not retire %d queued Android job(s) from before the route split "
                    "(BE-0518): migrate the database, then restart the server",
                    len(stale) - len(retired),
                )
                break
        return retired

    def lacks_live_worker(self, job_id: str) -> bool:
        return job_id in self.unroutable_job_ids([job_id])

    def unroutable_job_ids(self, job_ids: Iterable[str]) -> set[str]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.capabilities import can_serve
        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            # Only the routing key is read, never `spec`, which carries the run's materials.
            rows = session.execute(
                select(JobRecord.id, JobRecord.capabilities).where(
                    JobRecord.id.in_(list(job_ids)), JobRecord.status == "queued"
                )
            ).all()
            if not rows:
                return set()
            live = self._live_capabilities(session)
        return {
            row.id
            for row in rows
            if not any(can_serve(list(row.capabilities or []), adv) for adv in live)
        }

    def live_environments(self) -> dict[str, int]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.common.capability.worker_capability import ENVIRONMENT_ROUTING_PREFIX
        from bajutsu.serve.server.models import WorkerRecord

        cutoff = datetime.now(UTC) - self._lease_timeout
        with Session(self._engine) as session:
            live = session.scalars(
                select(WorkerRecord.capabilities).where(WorkerRecord.last_seen >= cutoff)
            ).all()
        counts: dict[str, int] = {}
        for caps in live:
            # A set, so a worker advertising one name twice still counts once.
            names = {
                cap.removeprefix(ENVIRONMENT_ROUTING_PREFIX)
                for cap in caps or []
                if cap.startswith(ENVIRONMENT_ROUTING_PREFIX)
            }
            for name in names:
                counts[name] = counts.get(name, 0) + 1
        return counts

    def touch_worker(self, worker_id: str) -> None:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import WorkerRecord

        with Session(self._engine) as session:
            session.execute(
                update(WorkerRecord)
                .where(WorkerRecord.id == worker_id)
                .values(last_seen=datetime.now(UTC))
            )
            session.commit()

    def heartbeat_job(self, job_id: str, worker_id: str) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            # One conditional UPDATE checks ownership and renews in the same statement, so a
            # heartbeat that lands after a reclaim matches no row (the job is `queued` again) and
            # returns False rather than resurrecting `leased_at` on a re-queued job (BE-0449).
            renewed = session.execute(
                update(JobRecord)
                .where(
                    JobRecord.id == job_id,
                    JobRecord.status == "leased",
                    JobRecord.leased_by == worker_id,
                )
                .values(leased_at=datetime.now(UTC))
            )
            session.commit()
            return _rowcount(renewed) == 1

    def holds_lease(self, job_id: str, worker_id: str) -> bool:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            held = session.scalar(
                select(JobRecord.id).where(
                    JobRecord.id == job_id,
                    JobRecord.status == "leased",
                    JobRecord.leased_by == worker_id,
                )
            )
            return held is not None

    def cancel_requested(self, job_id: str, worker_id: str) -> bool:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            flag = session.scalar(
                select(JobRecord.cancel_requested).where(
                    JobRecord.id == job_id,
                    JobRecord.status == "leased",
                    JobRecord.leased_by == worker_id,
                )
            )
            return bool(flag)

    def open_handoff(self, job_id: str, worker_id: str) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            # An answer left from an earlier request is dropped, so the worker takes only an answer
            # to the request it just made. A request still waiting on a person keeps the handoff:
            # one at a time, so a looping worker cannot stack prompts on the page.
            opened = session.execute(
                update(JobRecord)
                .where(
                    JobRecord.id == job_id,
                    JobRecord.status == "leased",
                    JobRecord.leased_by == worker_id,
                    JobRecord.handoff_pending.is_(False),
                )
                .values(handoff_pending=True, handoff_response=None)
            )
            session.commit()
            return _rowcount(opened) == 1

    def answer_handoff(self, job_id: str, token: str) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            answered = session.execute(
                update(JobRecord)
                .where(
                    JobRecord.id == job_id,
                    JobRecord.status == "leased",
                    JobRecord.handoff_pending.is_(True),
                    JobRecord.cancel_requested.is_(False),
                )
                .values(handoff_pending=False, handoff_response=token)
            )
            session.commit()
            return _rowcount(answered) == 1

    def take_handoff_response(self, job_id: str, worker_id: str) -> str | None:
        from sqlalchemy import select, update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        owned = (
            JobRecord.id == job_id,
            JobRecord.status == "leased",
            JobRecord.leased_by == worker_id,
        )
        with Session(self._engine) as session:
            token = session.scalar(select(JobRecord.handoff_response).where(*owned))
            if token is None:
                return None
            # Cleared on the value read, so two polls racing for one answer cannot both take it.
            taken = session.execute(
                update(JobRecord)
                .where(*owned, JobRecord.handoff_response == token)
                .values(handoff_response=None)
            )
            session.commit()
            return token if _rowcount(taken) == 1 else None

    def reclaim_expired_leases(
        self,
        timeout: timedelta,
        *,
        max_attempts: int = DEFAULT_LEASE_MAX_ATTEMPTS,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> list[str]:
        from sqlalchemy import delete, or_, select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobGroup, JobRecord, WorkerRecord

        cutoff = datetime.now(UTC) - timeout
        requeued: list[str] = []
        deferred: list[tuple[str, int]] = []
        with Session(self._engine) as session:
            # Prune dead workers in the same sweep the leases use — a worker not seen within the
            # timeout is dead by the same definition, so its registry row stops counting toward
            # routability and the table stays bounded to the live pool (BE-0166), never leaking a row
            # per restarted `worker-<pid>`.
            session.execute(delete(WorkerRecord).where(WorkerRecord.last_seen < cutoff))
            scan = (
                select(JobRecord.id, JobRecord.attempts, JobRecord.cancel_requested)
                .where(JobRecord.status == "leased", JobRecord.leased_at < cutoff)
                # One lock order for every reclaimer, so two sweeps running at once (each lease
                # poll runs one) never deadlock on PostgreSQL.
                .order_by(JobRecord.id)
            )
            if self._engine.dialect.name != "sqlite":
                # Skip a row a heartbeat (or another sweep) holds rather than wait on it: that
                # worker is alive, and since every lease poll runs this sweep, waiting would let
                # one delayed heartbeat stall queue service for every worker.
                scan = scan.with_for_update(skip_locked=True)
            expired = session.execute(scan).all()
            ending = [
                job_id
                for job_id, attempts, cancelling in expired
                if attempts + 1 >= max_attempts or cancelling
            ]
            locking = (
                set(
                    session.scalars(
                        select(JobRecord.id)
                        .join(JobGroup, JobGroup.id == JobRecord.group_id)
                        .where(
                            JobRecord.id.in_(ending),
                            or_(JobGroup.fail_fast.is_(True), JobGroup.notify.is_not(None)),
                        )
                    )
                )
                if ending
                else set()
            )
            for job_id, previous_attempts, cancelling in expired:
                if job_id in locking:
                    # Its end may stop the group (BE-0499) or complete it (BE-0500), and both take
                    # the group's lock before any job row; this transaction already holds every
                    # scanned row.
                    deferred.append((job_id, previous_attempts))
                    continue
                status = _reclaim_row(
                    session, job_id, previous_attempts, cancelling, cutoff, max_attempts
                )
                if status == "queued":
                    requeued.append(job_id)
            session.commit()
        stopped: list[str] = []
        for job_id, previous_attempts in deferred:
            with Session(self._engine) as session:
                locked = self._lock_group(session, job_id)
                # Re-read: an earlier deferred job's stop may have flagged this one, a bundle-mate.
                cancelling = bool(
                    session.scalar(select(JobRecord.cancel_requested).where(JobRecord.id == job_id))
                )
                status = _reclaim_row(
                    session, job_id, previous_attempts, cancelling, cutoff, max_attempts
                )
                if locked is not None and status in TERMINAL_JOB_STATUSES:
                    group_id, fail_fast = locked
                    if status == "failed" and fail_fast:
                        stopped += _stop_group(session, group_id, job_id)
                    _note_group_completion(session, group_id)
                session.commit()
        if stopped and on_stopped is not None:
            on_stopped(stopped)
        return requeued

    def complete_job(
        self,
        job_id: str,
        result: dict[str, Any],
        *,
        worker_id: str | None = None,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> bool:
        return self._finish_job(
            job_id, status="done", payload=result, worker_id=worker_id, on_stopped=on_stopped
        )

    def fail_job(
        self,
        job_id: str,
        error: str,
        *,
        worker_id: str | None = None,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> bool:
        return self._finish_job(
            job_id,
            status="failed",
            payload={"error": error},
            worker_id=worker_id,
            on_stopped=on_stopped,
        )

    def decline_job(
        self,
        job_id: str,
        worker_id: str,
        *,
        reason: str,
        environment: str,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> str | None:
        from sqlalchemy import select, update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        owned = (
            JobRecord.id == job_id,
            JobRecord.status == "leased",
            JobRecord.leased_by == worker_id,
        )
        with Session(self._engine) as session:
            row = session.execute(
                select(
                    JobRecord.decline_count,
                    JobRecord.first_declined_at,
                    JobRecord.cancel_requested,
                ).where(*owned)
            ).first()
        if row is None:
            return None
        count, first, cancelling = row
        now = datetime.now(UTC)
        if cancelling:
            # The requester asked for it to stop, so it ends there rather than waiting for a device.
            cancelled = self.cancel_leased_job(
                job_id, cancelled_job_result(job_id), worker_id=worker_id
            )
            return "cancelled" if cancelled else None
        if first is not None and now - _as_utc(first) >= self._decline_window:
            waited = self._decline_window.total_seconds()
            failed = self.fail_job(
                job_id,
                error=f"no device was lent within {waited:g} seconds: {reason}",
                worker_id=worker_id,
                on_stopped=on_stopped,
            )
            return "failed" if failed else None
        delay = min(_DECLINE_DELAY_SECONDS * 2 ** min(count, 10), _DECLINE_DELAY_CAP_SECONDS)
        with Session(self._engine) as session:
            # `attempts` is left alone: the scenario never ran. A cancel that landed since the read
            # keeps the lease, so the worker's next decline ends the job.
            declined = session.execute(
                update(JobRecord)
                .where(*owned, JobRecord.cancel_requested.is_(False))
                .values(
                    status="queued",
                    leased_by=None,
                    leased_at=None,
                    decline_count=count + 1,
                    first_declined_at=first or now,
                    decline_reason=reason,
                    not_before=now + timedelta(seconds=delay),
                    declined_environment=environment,
                )
            )
            session.commit()
            if _rowcount(declined) == 1:
                return "queued"
        if not self.cancel_requested(job_id, worker_id):
            return None
        cancelled = self.cancel_leased_job(
            job_id, cancelled_job_result(job_id), worker_id=worker_id
        )
        return "cancelled" if cancelled else None

    def _finish_job(
        self,
        job_id: str,
        *,
        status: str,
        payload: dict[str, Any],
        worker_id: str | None,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> bool:
        """Transition a still-leased job to a terminal *status*, returning False when it may not.

        Only a job still ``leased`` (by *worker_id*, when given) accepts its result; a reclaimed,
        re-leased, or already-finished job rejects the stale write so the winning run is never
        overwritten. One conditional UPDATE checks and writes, so it is atomic against a reclaim on
        every dialect (BE-0449)."""
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        conditions = [JobRecord.id == job_id, JobRecord.status == "leased"]
        if worker_id is not None:
            conditions.append(JobRecord.leased_by == worker_id)
        with Session(self._engine) as session:
            locked = self._lock_group(session, job_id, failing=job_failed(status, payload))
            finished = session.execute(
                update(JobRecord)
                .where(*conditions)
                # A finished job keeps no handoff answer: it may hold a one-time password.
                .values(status=status, result=payload, handoff_pending=False, handoff_response=None)
            )
            applied = _rowcount(finished) == 1
            stopped: list[str] = []
            if applied and locked is not None:
                group_id, fail_fast = locked
                if fail_fast and job_failed(status, payload):
                    stopped = _stop_group(session, group_id, job_id)
                _note_group_completion(session, group_id)
            session.commit()
        if stopped and on_stopped is not None:
            on_stopped(stopped)
        return applied

    def _lock_group(
        self, session: Session, job_id: str, *, failing: bool = True
    ) -> tuple[str, bool] | None:
        """The group *job_id* belongs to and its fail-fast flag, locked, or None when nothing the
        group does at this finish needs the lock.

        Every stop and every completion check takes the group's lock before any job row, so two
        failures of one group stop it one after the other rather than each holding a row the other's
        stop waits on, and the last two jobs to finish never both read the other as unfinished.
        A fail-fast flag matters only to a *failing* finish, so a clean finish of a group that
        notifies nobody takes no lock and serializes behind nothing (BE-0499 took none).

        Args:
            failing: Whether this finish is a failure. Pass the default where the job is cancelled
                or reclaimed, which can complete a group whether or not it failed.
        """
        from sqlalchemy import or_, select

        from bajutsu.serve.server.models import JobGroup, JobRecord

        query = (
            select(JobGroup.id, JobGroup.fail_fast)
            .join(JobRecord, JobRecord.group_id == JobGroup.id)
            .where(
                JobRecord.id == job_id,
                or_(JobGroup.fail_fast.is_(True), JobGroup.notify.is_not(None))
                if failing
                else JobGroup.notify.is_not(None),
            )
        )
        if self._engine.dialect.name != "sqlite":
            query = query.with_for_update(of=JobGroup)
        row = session.execute(query).first()
        return None if row is None else (row[0], bool(row[1]))

    def cancel_job(self, job_id: str) -> tuple[str, bool] | None:
        from sqlalchemy import func, update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            # Each step is one conditional UPDATE, like every other transition (BE-0449). A row can
            # move between them — leased by a worker after the first missed, or reclaimed back to
            # the queue after the second — so the pair is retried a bounded number of times; a
            # terminal status ends it at once.
            status = "queued"
            for _ in range(_CANCEL_ATTEMPTS):
                locked = self._lock_group(session, job_id)
                queued = session.execute(
                    update(JobRecord)
                    .where(JobRecord.id == job_id, JobRecord.status == "queued")
                    .values(
                        status="cancelled",
                        result=cancelled_job_result(job_id),
                        cancel_reason=func.coalesce(JobRecord.cancel_reason, _USER_CANCEL),
                    )
                )
                if _rowcount(queued) == 1:
                    if locked is not None:
                        _note_group_completion(session, locked[0])
                    session.commit()
                    return "cancelled", True
                # A lapsed lease has no worker left to hear the flag, so it ends here.
                lapsed = session.execute(
                    update(JobRecord)
                    .where(
                        JobRecord.id == job_id,
                        JobRecord.status == "leased",
                        JobRecord.leased_at < datetime.now(UTC) - self._lease_timeout,
                    )
                    .values(
                        status="cancelled",
                        result=cancelled_job_result(job_id),
                        cancel_requested=True,
                        cancel_reason=func.coalesce(JobRecord.cancel_reason, _USER_CANCEL),
                        handoff_pending=False,
                        handoff_response=None,
                    )
                )
                if _rowcount(lapsed) == 1:
                    if locked is not None:
                        _note_group_completion(session, locked[0])
                    session.commit()
                    return "cancelled", True
                leased = session.execute(
                    update(JobRecord)
                    .where(JobRecord.id == job_id, JobRecord.status == "leased")
                    .values(
                        cancel_requested=True,
                        cancel_reason=func.coalesce(JobRecord.cancel_reason, _USER_CANCEL),
                    )
                )
                session.commit()
                if _rowcount(leased) == 1:
                    return "leased", True
                row = session.get(JobRecord, job_id)
                if row is None:
                    return None
                status = row.status
                if status in TERMINAL_JOB_STATUSES:
                    return status, False
                session.expire_all()
            return status, False

    def cancel_leased_job(self, job_id: str, result: dict[str, Any], *, worker_id: str) -> bool:
        return self._finish_job(job_id, status="cancelled", payload=result, worker_id=worker_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            row = session.get(JobRecord, job_id)
            if row is None:
                return None
            return {
                "status": row.status,
                "result": dict(row.result),
                "org_id": row.org_id,
                "leased_by": row.leased_by,
                "spec": dict(row.spec),
                "awaiting_human": bool(row.handoff_pending),
                "cancel_requested": bool(row.cancel_requested),
            }

    def job_status(self, job_id: str) -> str | None:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            return session.scalar(select(JobRecord.status).where(JobRecord.id == job_id))

    def finished_job_ids(self, job_ids: Iterable[str]) -> set[str]:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        ids = list(job_ids)
        if not ids:
            return set()
        stmt = select(JobRecord.id).where(
            JobRecord.id.in_(ids), JobRecord.status.in_(TERMINAL_JOB_STATUSES)
        )
        with Session(self._engine) as session:
            return set(session.scalars(stmt))

    def save_batch_run_arn(self, job_id: str, run_arn: str, *, worker_id: str) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            # One conditional UPDATE, as `heartbeat_job` does: a save landing after a reclaim matches
            # no row, so a stale worker never overwrites the run the job's next attempt resumes.
            saved = session.execute(
                update(JobRecord)
                .where(
                    JobRecord.id == job_id,
                    JobRecord.status == "leased",
                    JobRecord.leased_by == worker_id,
                )
                .values(batch_state={"run_arn": run_arn})
            )
            session.commit()
            return _rowcount(saved) == 1

    def load_batch_run_arn(self, job_id: str) -> str | None:
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import JobRecord

        with Session(self._engine) as session:
            row = session.get(JobRecord, job_id)
            if row is None:
                return None
            run_arn = (row.batch_state or {}).get("run_arn")
            return str(run_arn) if run_arn is not None else None

    def claim_group_events(
        self, sinks: Collection[str], *, now: datetime, hold: timedelta, limit: int = 20
    ) -> list[GroupEventClaim]:
        if not sinks:
            return []
        claimed, yielded = self._claim_due_events(sinks, now, hold, limit)
        if yielded and not claimed:
            # Every claim yielded to another pass's. Look again, now that its commit is visible,
            # rather than end the pass with other groups' events still due.
            claimed, _ = self._claim_due_events(sinks, now, hold, limit)
        return claimed

    def _claim_due_events(
        self, sinks: Collection[str], now: datetime, hold: timedelta, limit: int
    ) -> tuple[list[GroupEventClaim], bool]:
        """One scan-and-claim round of `claim_group_events`, and whether a claim yielded in it."""
        from sqlalchemy import select, update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import GroupEvent, JobGroup

        # ponytail: reads every pending row of the known sinks, up to twice per claim (once more when
        # every claim yielded) rather than once per pass (`deliver_once` claims with `limit=1`);
        # filter in SQL if a backlog makes this heavy.
        scan = (
            select(GroupEvent, JobGroup.notify, JobGroup.org_id)
            .join(JobGroup, JobGroup.id == GroupEvent.group_id)
            .where(GroupEvent.state == "pending", GroupEvent.sink.in_(list(sinks)))
            .order_by(GroupEvent.occurred_at, GroupEvent.id)
        )
        claimed: list[GroupEventClaim] = []
        with Session(self._engine) as session:
            pending = [(row, notify or {}, org) for row, notify, org in session.execute(scan)]
            first = _first_pending_rank(row for row, _, _ in pending)
            # A queued row waits while another of the same commit and sink is claimed, since both
            # may adopt or take over the same check run (BE-0500).
            busy = {
                _queued_key(row, notify)
                for row, notify, _ in pending
                if row.event == "queued" and _held(row, now)
            }
            for row, notify, org in pending:
                if len(claimed) >= limit:
                    break
                if _RANKS[row.event] != first[(row.group_id, row.sink)] or _held(row, now):
                    continue
                if _as_utc(row.next_attempt_at) > now:
                    continue
                if row.event == "queued":
                    key = _queued_key(row, notify)
                    if key in busy:
                        continue
                    busy.add(key)
                token = uuid.uuid4().hex
                taken = session.execute(
                    update(GroupEvent)
                    .where(
                        GroupEvent.id == row.id,
                        GroupEvent.state == "pending",
                        GroupEvent.claim_token.is_(None)
                        if row.claim_token is None
                        else GroupEvent.claim_token == row.claim_token,
                    )
                    .values(claimed_until=now + hold, claim_token=token)
                    .execution_options(synchronize_session=False)
                )
                if _rowcount(taken) == 1:
                    claimed.append(_claim(row, token, org, notify))
            session.commit()
            taken_count = len(claimed)
            claimed = self._yield_contended(session, claimed, now)
            references = _latest_references(session, claimed)
        return (
            [
                replace(c, reference=references.get((c.group_id, c.sink), c.reference))
                for c in claimed
            ],
            len(claimed) < taken_count,
        )

    @staticmethod
    def _yield_contended(
        session: Session, claimed: list[GroupEventClaim], now: datetime
    ) -> list[GroupEventClaim]:
        """Release each queued claim that sees another live claim on the same commit and sink.

        Two passes can each see the other's row unclaimed and claim both. Each yields on seeing the
        other, whatever the order: yielding by row order alone lets a pass that checks before the
        other commits keep its row while the other keeps one too. When both yield, a later pass
        retries, so at most one delivery per commit and sink adopts or takes over a check run.
        """
        from sqlalchemy import select, update

        from bajutsu.serve import oplog
        from bajutsu.serve.server.models import GroupEvent, JobGroup

        queued = [c for c in claimed if c.event == "queued"]
        if not queued:
            return claimed
        held = session.execute(
            select(GroupEvent, JobGroup.notify)
            .join(JobGroup, JobGroup.id == GroupEvent.group_id)
            .where(
                GroupEvent.state == "pending",
                GroupEvent.event == "queued",
                GroupEvent.claimed_until > now,
            )
        ).all()
        order = {
            row.id: (_as_utc(row.occurred_at), row.id, _queued_key(row, notify or {}))
            for row, notify in held
        }
        released: set[str] = set()
        for claim in queued:
            mine = order.get(claim.id)
            if mine is None:
                continue
            if any(key != claim.id and other[2] == mine[2] for key, other in order.items()):
                session.execute(
                    update(GroupEvent)
                    .where(GroupEvent.id == claim.id, GroupEvent.claim_token == claim.token)
                    .values(claimed_until=None, claim_token=None)
                )
                released.add(claim.id)
                # A release leaves no attempt count and no retry time, so without this line a pair
                # of replicas that keeps colliding would stall a check with a clean log.
                oplog.log_event(
                    _contended_log,
                    "group_event.contended",
                    f"yielded {claim.event} of group {claim.group_id} to another delivery",
                    sink=claim.sink,
                    group=claim.group_id,
                )
        session.commit()
        return [c for c in claimed if c.id not in released]

    def save_group_event_snapshot(
        self, event_id: str, token: str, snapshot: dict[str, Any]
    ) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import GroupEvent

        with Session(self._engine) as session:
            saved = session.execute(
                update(GroupEvent)
                .where(GroupEvent.id == event_id, GroupEvent.claim_token == token)
                .values(snapshot=snapshot)
            )
            session.commit()
            return _rowcount(saved) == 1

    def settle_group_event(
        self,
        event_id: str,
        token: str,
        *,
        state: str,
        reference: str | None = None,
        next_attempt_at: datetime | None = None,
    ) -> bool:
        from sqlalchemy import update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import GroupEvent

        values: dict[str, Any] = {
            "state": state,
            "attempts": GroupEvent.attempts + 1,
            "claimed_until": None,
            "claim_token": None,
        }
        if reference is not None:
            values["reference"] = reference
        if next_attempt_at is not None:
            values["next_attempt_at"] = next_attempt_at
        with Session(self._engine) as session:
            settled = session.execute(
                update(GroupEvent)
                .where(
                    GroupEvent.id == event_id,
                    GroupEvent.claim_token == token,
                    GroupEvent.state == "pending",
                )
                .values(**values)
            )
            session.commit()
            return _rowcount(settled) == 1

    def abandon_orphan_group_events(self, sinks: Collection[str], *, before: datetime) -> list[str]:
        from sqlalchemy import select, update
        from sqlalchemy.orm import Session

        from bajutsu.serve.server.models import GroupEvent

        if not sinks:
            # An empty `not_in` renders always-true, which would abandon every pending row.
            return []
        with Session(self._engine) as session:
            orphans = session.execute(
                select(GroupEvent.id, GroupEvent.sink).where(
                    GroupEvent.state == "pending",
                    GroupEvent.sink.not_in(list(sinks)),
                    GroupEvent.occurred_at < before,
                )
            ).all()
            abandoned = [
                sink
                for event_id, sink in orphans
                if _rowcount(
                    session.execute(
                        update(GroupEvent)
                        .where(GroupEvent.id == event_id, GroupEvent.state == "pending")
                        .values(state="abandoned", claimed_until=None, claim_token=None)
                    )
                )
                == 1
            ]
            session.commit()
        return abandoned

    def metrics_snapshot(self) -> JobMetrics:
        from collections import defaultdict

        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from bajutsu.serve.capabilities import can_serve, route_key
        from bajutsu.serve.server.models import JobRecord, WorkerRecord

        now = datetime.now(UTC)
        queued: dict[str, int] = defaultdict(int)
        leased: dict[str, int] = defaultdict(int)
        # Per worker, keep its freshest lease renewal (max leased_at) — that is its last heartbeat.
        latest_heartbeat: dict[str, datetime] = {}
        oldest_in_flight = 0.0
        # Queued jobs by route key: one `can_serve` verdict per key, weighted by its job count, so a
        # scrape costs per key rather than per scenario of a large group (BE-0484).
        queued_caps: dict[str, list[str]] = {}
        queued_weight: dict[str, int] = defaultdict(int)
        # Read only the columns the aggregate needs — never `spec`/`result`, which can carry
        # secrets. `capabilities` is the routing key (no secret), needed for the unroutable count.
        # Filtering to the two live states keeps the read off finished rows.
        stmt = select(
            JobRecord.status,
            JobRecord.org_id,
            JobRecord.leased_by,
            JobRecord.leased_at,
            JobRecord.created_at,
            JobRecord.capabilities,
            JobRecord.route_key,
        ).where(JobRecord.status.in_(("queued", "leased")))
        cutoff = now - self._lease_timeout
        with Session(self._engine) as session:
            for status, org_id, leased_by, leased_at, created_at, caps, key in session.execute(
                stmt
            ):
                if status == "queued":
                    queued[org_id] += 1
                    pair = key or route_key(caps or [])
                    queued_caps.setdefault(pair, list(caps or []))
                    queued_weight[pair] += 1
                    continue
                leased[org_id] += 1
                oldest_in_flight = max(oldest_in_flight, _age_seconds(now, created_at))
                if leased_by is not None and leased_at is not None:
                    fresh = latest_heartbeat.get(leased_by)
                    renewed = _as_utc(leased_at)
                    if fresh is None or renewed > fresh:
                        latest_heartbeat[leased_by] = renewed
            # What the *live* pool can serve: a worker seen within the lease timeout is alive (the
            # same freshness window the reclaim path uses; the heartbeat refreshes `last_seen` so a
            # worker busy on a long run still counts). A queued job is unroutable when no single live
            # worker advertises all of its required capabilities — the same `can_serve` test (a subset
            # test, with an `anyof:` group met by any one member) the lease filter uses, so
            # "unroutable" means exactly "no worker would lease it".
            live = [
                list(w.capabilities or [])
                for w in session.scalars(
                    select(WorkerRecord).where(WorkerRecord.last_seen >= cutoff)
                )
            ]
        unroutable = sum(
            weight
            for key, weight in queued_weight.items()
            if not any(can_serve(queued_caps[key], adv) for adv in live)
        )
        return JobMetrics(
            queued_by_org=dict(queued),
            leased_by_org=dict(leased),
            heartbeat_age_by_worker={
                worker: (now - renewed).total_seconds()
                for worker, renewed in latest_heartbeat.items()
            },
            oldest_in_flight_seconds=oldest_in_flight,
            unroutable_queued=unroutable,
        )


# The advisory-lock namespaces of the three capped scopes, in the order a lease takes them.
_DEPLOYMENT_SCOPE, _ORG_SCOPE, _USER_SCOPE = 1, 2, 3
# The advisory-lock namespace under which a lease mints its run id.
_RUN_ID_SCOPE = 4


def _not_declined(environment: str | None) -> ColumnElement[bool]:
    """Whether a worker of *environment* may see a queued job yet (BE-0511).

    Only the environment that declined it waits for `not_before`: a local worker with the device
    free still takes the job at once.
    """
    from sqlalchemy import or_

    from bajutsu.serve.server.models import JobRecord

    return or_(
        JobRecord.not_before.is_(None),
        JobRecord.not_before <= datetime.now(UTC),
        JobRecord.declined_environment != environment,
    )


def _reclaim_row(
    session: Session,
    job_id: str,
    previous_attempts: int,
    cancelling: bool,
    cutoff: datetime,
    max_attempts: int,
) -> str | None:
    """Reclaim one expired lease, returning the job's new status, or None when the row moved."""
    from sqlalchemy import update

    from bajutsu.serve.server.models import JobRecord

    attempts = previous_attempts + 1
    # A job a cancel already reached is not run again when its worker dies: it ends
    # `cancelled`, the outcome its requester asked for (BE-0449).
    outcome = _reclaimed_outcome(
        job_id, attempts, exhausted=attempts >= max_attempts, cancelling=cancelling
    )
    # Re-checked in the UPDATE itself: a heartbeat that renewed the lease since the scan moved
    # `leased_at` past the cutoff, so that live worker's job matches no row and is left alone rather
    # than reclaimed out from under it (BE-0449). `attempts` must still read what the scan saw, so a
    # count from before a concurrent reclaim never overwrites the newer one, whatever the replicas'
    # clocks say. The cancel flag must too, so a cancel landing after the scan is never re-queued
    # with the flag still set.
    reclaimed = session.execute(
        update(JobRecord)
        .where(
            JobRecord.id == job_id,
            JobRecord.status == "leased",
            JobRecord.leased_at < cutoff,
            JobRecord.attempts == previous_attempts,
            JobRecord.cancel_requested == cancelling,
        )
        .values(
            attempts=attempts,
            leased_by=None,
            leased_at=None,
            # The paused `record` died with the lease, so its handoff ends too.
            handoff_pending=False,
            handoff_response=None,
            **outcome,
        )
    )
    return str(outcome["status"]) if _rowcount(reclaimed) == 1 else None


def _stop_group(session: Session, group_id: str, job_id: str) -> list[str]:
    """Cancel the unfinished siblings of the failed *job_id* in its fail-fast *group_id* (BE-0499).

    The caller holds the group's lock. A finishing job stops the group in the transaction that
    records the failure, so no worker leases a sibling after it. A queued sibling ends ``cancelled``
    at once; a leased one is flagged for its worker's heartbeat, as `cancel_job` does. Returns the
    queued ids it cancelled, whose log streams the caller closes.
    """
    from sqlalchemy import func, select, update

    from bajutsu.serve.server.models import JobRecord

    siblings = (JobRecord.group_id == group_id, JobRecord.id != job_id)

    def cancel_queued() -> list[str]:
        queued = session.scalars(
            select(JobRecord.id)
            .where(*siblings, JobRecord.status == "queued")
            .order_by(JobRecord.created_at, func.length(JobRecord.id), JobRecord.id)
        ).all()
        return [
            sibling
            for sibling in queued
            if _rowcount(
                session.execute(
                    update(JobRecord)
                    .where(JobRecord.id == sibling, JobRecord.status == "queued")
                    .values(
                        status="cancelled",
                        result=cancelled_job_result(sibling),
                        cancel_reason=func.coalesce(JobRecord.cancel_reason, _FAIL_FAST_CANCEL),
                    )
                )
            )
            == 1
        ]

    stopped = cancel_queued()
    session.execute(
        update(JobRecord)
        .where(*siblings, JobRecord.status == "leased")
        .values(
            cancel_requested=True,
            cancel_reason=func.coalesce(JobRecord.cancel_reason, _FAIL_FAST_CANCEL),
        )
    )
    # A reclaim may have re-queued a sibling between the two passes, out of both; the leased pass
    # waited out any reclaim still holding a row, so this pass sees it.
    return stopped + cancel_queued()


def _record_group_event(session: Session, group_id: str, event: str) -> None:
    """Owe each sink *group_id* selected its *event*, in the caller's transaction (BE-0500).

    An event a sink is already owed is left as it is, so a repeated call records nothing new.
    """
    from sqlalchemy import select

    from bajutsu.serve.server.models import GroupEvent, JobGroup

    notify = session.scalar(select(JobGroup.notify).where(JobGroup.id == group_id))
    if not notify:
        return
    rows = [
        {column: getattr(row, column) for column in _EVENT_COLUMNS}
        for row in _group_event_rows(group_id, notify, event)
    ]
    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert  # type: ignore[assignment]
    session.execute(
        insert(GroupEvent)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["group_id", "sink", "event"])
    )


_EVENT_COLUMNS = (
    "id",
    "group_id",
    "sink",
    "event",
    "occurred_at",
    "state",
    "attempts",
    "next_attempt_at",
)


def _group_event_rows(group_id: str, notify: dict[str, Any], event: str) -> list[GroupEvent]:
    """One pending *event* row per sink *notify* selects, due at once."""
    from bajutsu.serve.server.models import GroupEvent

    now = datetime.now(UTC)
    return [
        GroupEvent(
            id=uuid.uuid4().hex,
            group_id=group_id,
            sink=selection["sink"],
            event=event,
            occurred_at=now,
            state="pending",
            attempts=0,
            next_attempt_at=now,
        )
        for selection in notify["sinks"]
    ]


def _first_pending_rank(rows: Iterator[GroupEvent]) -> dict[tuple[str, str], int]:
    """The earliest event still pending for each group and sink, which alone may deliver."""
    first: dict[tuple[str, str], int] = {}
    for row in rows:
        key = (row.group_id, row.sink)
        first[key] = min(first.get(key, _RANKS[row.event]), _RANKS[row.event])
    return first


def _held(row: GroupEvent, now: datetime) -> bool:
    return row.claimed_until is not None and _as_utc(row.claimed_until) > now


def _queued_key(row: GroupEvent, notify: dict[str, Any]) -> tuple[str, str, str]:
    sha = next((s.get("headSha", "") for s in notify.get("sinks", []) if s["sink"] == row.sink), "")
    return (str(notify.get("repository", "")), sha, row.sink)


def _claim(row: GroupEvent, token: str, org: str, notify: dict[str, Any]) -> GroupEventClaim:
    return GroupEventClaim(
        id=row.id,
        token=token,
        group_id=row.group_id,
        org_id=org,
        sink=row.sink,
        event=row.event,
        occurred_at=_as_utc(row.occurred_at),
        attempts=row.attempts,
        reference=None,
        snapshot=row.snapshot,
        notify=notify,
    )


def _latest_references(
    session: Session, claims: list[GroupEventClaim]
) -> dict[tuple[str, str], str]:
    """What the latest event of each claim's group and sink returned, for the next to address."""
    from sqlalchemy import select

    from bajutsu.serve.server.models import GroupEvent

    if not claims:
        return {}
    rows = session.execute(
        select(GroupEvent.group_id, GroupEvent.sink, GroupEvent.event, GroupEvent.reference).where(
            GroupEvent.group_id.in_({c.group_id for c in claims}),
            GroupEvent.reference.is_not(None),
        )
    ).all()
    latest: dict[tuple[str, str], tuple[int, str]] = {}
    for group_id, sink, event, reference in rows:
        key = (group_id, sink)
        if key not in latest or _RANKS[event] > latest[key][0]:
            latest[key] = (_RANKS[event], reference)
    return {key: ref for key, (_, ref) in latest.items()}


def _note_group_completion(session: Session, group_id: str) -> None:
    """Record `completed` once no job of *group_id* is unfinished; the caller holds its lock."""
    from sqlalchemy import func, select

    from bajutsu.serve.server.models import JobRecord

    unfinished = session.scalar(
        select(func.count())
        .select_from(JobRecord)
        .where(JobRecord.group_id == group_id, JobRecord.status.not_in(TERMINAL_JOB_STATUSES))
    )
    if unfinished == 0:
        _record_group_event(session, group_id, "completed")


def _capped_scopes(caps: ConcurrencyCaps, org_id: str, actor: str | None) -> list[tuple[int, str]]:
    """The scopes whose cap binds a job of *org_id* and *actor*, in lock order."""
    scopes: list[tuple[int, str]] = []
    if caps.total > 0:
        scopes.append((_DEPLOYMENT_SCOPE, ""))
    if caps.per_org > 0:
        scopes.append((_ORG_SCOPE, org_id))
    if caps.per_user > 0 and actor:
        scopes.append((_USER_SCOPE, actor))
    return scopes


def _lock_key(name: str) -> int:
    """*name* as a signed 32-bit advisory-lock key; two names that collide merely serialize."""
    return (zlib.crc32(name.encode()) ^ 0x80000000) - 0x80000000
