"""The persistence seam the control plane reads and writes through."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Protocol, runtime_checkable

from bajutsu.common.run_meta.hold import RunHold

from ._shared import DEFAULT_LEASE_MAX_ATTEMPTS, DEFAULT_RUN_LIMIT
from .api_key_record import ApiKeyRecord
from .concurrency_caps import ConcurrencyCaps
from .group_event_claim import GroupEventClaim
from .job_metrics import JobMetrics
from .leased_job import LeasedJob
from .live_worker import LiveWorker
from .org_record import OrgRecord
from .queued_job import QueuedJob
from .quota_snapshot import QuotaSnapshot
from .run_executor_record import RunExecutorRecord
from .run_record import RunRecord


class RunStore(Protocol):
    """The run records and their import, trash, and hold states."""

    def record_run(self, run: RunRecord) -> None:
        """Insert *run*, or update it in place when its id already exists (e.g. a status change).

        Raises:
            RunOrgConflictError: The id already names a row of another org. That row is left as
                it was: a run id is one namespace across orgs, and a write never moves a run.
        """

    def record_run_if_absent(self, run: RunRecord) -> bool:
        """Insert *run* when no row has its id yet; True when it was inserted.

        Never updates an existing row, so indexing a run tree from disk (BE-0449) cannot overwrite
        the row a completing job wrote with its actor and label, whichever of the two lands first.
        """

    def get_run(self, run_id: str) -> RunRecord | None:
        """The run with *run_id*, or None if there is none."""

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
        """An org's runs, newest first, capped at *limit*; ``None`` means unbounded.

        *executor* keeps the runs whose executor, or whose original executor, has that id (BE-0576).

        A run still being imported (`IMPORTING_STATUS`) is not history yet and is never listed.

        *label* and *target* narrow the result to that partition and that target when given
        (BE-0404 units 2 and 4); an unlabeled run matches every *label*, since it belongs to no
        partition. *app_version* keeps the runs where any web target exercised that deployed
        version (BE-0532). Soft-deleted runs are excluded unless *include_deleted* (BE-0239).
        """

    def finish_import(self, run_id: str, *, org_id: str, reserved_at: datetime) -> bool:
        """Flip the org's import reservation of *run_id* to ``done`` (BE-0510).

        A compare-and-set: it lands only while the row is still ``importing`` with the
        ``created_at`` the caller reserved it with. True when it landed.
        """

    def release_import(self, run_id: str, *, org_id: str, reserved_at: datetime) -> bool:
        """Delete the org's import reservation of *run_id* (BE-0510), by the same compare as
        `finish_import`, so a row another writer put there since is never removed. True when it
        was deleted."""

    def claim_import(
        self, run_id: str, *, org_id: str, reserved_at: datetime, claimed_at: datetime
    ) -> bool:
        """Take over a stale import reservation (BE-0510) by moving its ``created_at`` to
        *claimed_at*, by the same compare as `finish_import`. Of two purges of one row, True for
        the one that may remove its files."""

    def list_stale_imports(self, *, before: datetime) -> list[RunRecord]:
        """Every org's import reservations made at or before *before* (BE-0510), for the sweep a
        server start runs over the leftovers of a crash."""

    def soft_delete_run(
        self, run_id: str, *, org_id: str, deleted_by: str | None, at: datetime
    ) -> bool:
        """Mark the org's run *run_id* trashed at *at* by *deleted_by* (BE-0239). True when a live
        run was trashed, False when there was none or it was already trashed (org-scoped, so another
        org's run is untouched — a not-found)."""

    def restore_run(self, run_id: str, *, org_id: str) -> bool:
        """Clear the org's run *run_id*'s soft-delete marker (BE-0239). True when a trashed run was
        restored, False otherwise."""

    def purge_run(self, run_id: str, *, org_id: str) -> bool:
        """Delete the org's run *run_id* row outright (BE-0239). True when a row was removed. The
        audit-log entry keyed on the run id survives, so "who purged run X, when" stays answerable
        without this row."""

    def hold_run(self, run_id: str, *, org_id: str, hold: RunHold) -> bool:
        """Write *hold* onto the org's run *run_id*, live or trashed, replacing any earlier one
        (BE-0594). False when the org has no such row."""

    def release_run(self, run_id: str, *, org_id: str) -> bool:
        """Clear the org's run *run_id*'s hold (BE-0594). True when it held one."""

    def run_hold(self, run_id: str, *, org_id: str) -> RunHold | None:
        """The org's run *run_id*'s hold (BE-0594), or None: no row, or a row with no hold."""

    def held_runs(self, *, org_id: str) -> dict[str, RunHold]:
        """The org's held runs' holds by run id (BE-0594), in one query for a listing."""

    def list_deleted_runs(self, *, org_id: str, before: datetime) -> list[RunRecord]:
        """The org's soft-deleted runs trashed at or before *before* — the retention sweep's DB-side
        eligibility scan (BE-0239). Reaches a run trashed only in the DB (soft-deleted before any
        evidence upload, so it never got a store tombstone) that the store-side scan misses."""

    def run_id_taken(self, run_id: str, *, job_id: str | None = None) -> bool:
        """Whether *run_id* names a recorded run, or belongs to an unfinished job other than *job_id*.

        An unfinished job holds the id of its latest lease attempt, and a crawl job the run
        directory its command writes into.
        """

    def mint_run_id(self) -> str:
        """A timestamp run id for the current second that no recorded run or unfinished job holds."""


class OrgStore(Protocol):
    """Orgs, their membership, and the configuration each last bound."""

    def ensure_org(self, org_id: str, *, slug: str, name: str) -> None:
        """Create the org if it does not exist yet (idempotent) — 7c-1's single default org.

        Deliberately still create-only (BE-0375): sign-in and job completion call it on every
        request with no membership to pass, so widening it into a create-or-update would let the
        next sign-in clear membership an admin set. `seed_org_membership` writes membership instead.
        """

    def list_orgs(self, *, include_deleted: bool = False) -> list[OrgRecord]:
        """Every org, ordered by slug; soft-deleted ones only with *include_deleted* (BE-0375)."""

    def get_org(self, org_id: str, *, include_deleted: bool = False) -> OrgRecord | None:
        """The org with *org_id*, or None — a soft-deleted one only with *include_deleted*."""

    def create_org(self, *, slug: str, name: str) -> bool:
        """Create an admin-managed org with empty membership, marked seeded (BE-0375).

        The row's id is its slug, matching what every existing writer already carries as `org_id`.
        Marked seeded at creation so no later `orgs:` entry for the same slug can overwrite the
        membership an admin sets. False when the slug is already taken — including by a soft-deleted
        row, which still occupies the UNIQUE constraint; reactivating one is a separate operation
        this seam does not offer.
        """

    def set_org_config_source(self, org_id: str, source: dict[str, Any]) -> bool:
        """Remember *source* as the configuration this org last bound. False when there is no such
        live org.

        One record per org, overwritten by each bind — a second bind replaces the first locator
        rather than accumulating a named list, which is the project layer returning under another
        name. Every bind writes it, not only an upload one; `Org.config_source` records why.
        """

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
        """Replace a live org's membership as one unit (BE-0375). False when there is no such org.

        Stamps `membership_seeded_at` when it is not yet set: an API write is a cutover event just
        as creation is, so no later `orgs:` entry can seed over what an admin set here.

        *allowed_repositories* is the exception to "as one unit": None leaves the machine roster
        (BE-0414 unit 2) untouched, and only an explicit list — `[]` included — replaces it. The
        human roster is safe to replace wholesale because every caller predating a field sends the
        others; a caller predating *this* field would otherwise revoke every pipeline's access and
        get a 200 back saying so, the failure `editorTeam`'s loud refusal exists to prevent.
        """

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
        """Seed an org's membership from a bound config's `orgs:` entry, once (BE-0375).

        Creates the row when it does not exist, or fills in one `ensure_org` left holding nothing
        but an id, a slug, and a name; either way it stamps `membership_seeded_at`, after which the
        database owns that org's membership and this is a no-op. Returns whether it seeded. A row
        already marked seeded, and a soft-deleted one, are both left alone — retired, not unseeded.
        """

    def soft_delete_org(self, org_id: str, *, at: datetime) -> bool:
        """Mark the org deleted at *at* (BE-0375). False when there is none, or it already was.

        A soft delete, not a row removal: `users`, `runs`, `secrets`, `provider_settings`, and
        `audit_log` still hold foreign keys on this id — including the delete's own audit entry.
        """


class OidcTokenStore(Protocol):
    """The OIDC token ids already spent."""

    def spend_oidc_jti(self, jti: str, *, expires_at: datetime) -> bool:
        """Claim *jti* as spent, returning False when it already was (BE-0414 unit 1).

        The single-use rule behind the OIDC exchange, in the shared system of record rather than
        in a process: a hosted control plane runs several replicas over one database, and a
        per-process cache would let a captured token be replayed against a second replica. A row is
        swept only once it is past *expires_at* by more than the clock skew the lifetime checks
        allow, since a token inside that window is still acceptable and must still be refused here
        — so the table stays bounded with no schedule of its own.
        """


class UserStore(Protocol):
    """Users and the orgs each may act as."""

    def list_org_user_ids(self, org_id: str) -> list[str]:
        """Every user id recorded under *org_id* — whose sessions retiring the org revokes (BE-0375).

        Read before the soft delete, not after: the delete leaves `users.org_id` pointing at the
        retired slug, so the set is the same either way, but reading first keeps the caller from
        depending on that.
        """

    def upsert_user(
        self, user_id: str, *, org_id: str, github_login: str, email: str, role: str = "editor"
    ) -> None:
        """Insert the user, or update it in place when its id already exists (an OAuth re-login),
        setting its *role* (recomputed from policy each login, BE-0015 7c-2).

        A re-login that lands the user in a *different* org also clears the marker saying they picked
        their active org themselves: the pick was for the org they have left.
        """

    def user_role(self, user_id: str) -> str | None:
        """The user's role (viewer/editor/admin), or None if there is no such user."""

    def user_org(self, user_id: str) -> str | None:
        """The user's org id, or None if there is no such user (BE-0015 multi-tenancy)."""

    def set_user_orgs(self, user_id: str, memberships: dict[str, str]) -> None:
        """Replace the set of orgs *user_id* may act as, mapping each org id to its role.

        A wholesale replacement rather than a merge, so losing a GitHub organization or Team takes
        effect on the next sign-in with no data migration — the same self-healing rule the role
        itself follows (BE-0313). An empty mapping clears the set.
        """

    def list_user_orgs(self, user_id: str) -> dict[str, str]:
        """The orgs *user_id* may act as, each mapped to the role held there. Empty for an unknown
        user, and for one whose only admission came from the admin-Team bypass (BE-0352), which no
        org's membership records."""

    def user_selected_org(self, user_id: str) -> str | None:
        """The org *user_id* picked themselves, or None when the active org was merely resolved for
        them at sign-in. Sign-in preserves a picked org and re-resolves an unpicked one, so the two
        cases must stay distinguishable."""

    def select_active_org(self, user_id: str, org_id: str, *, role: str) -> bool:
        """Make *org_id* the user's active org with *role*, and mark the choice as theirs.

        False when there is no such user. Authorization is the caller's: this writes the choice it
        is given, the way `upsert_user` writes the role it is given.
        """


class ApiKeyStore(Protocol):
    """Org and personal API keys."""

    def create_api_key(self, key: ApiKeyRecord) -> None:
        """Insert a new API key (BE-0509)."""

    def list_api_keys(self, org_id: str) -> list[ApiKeyRecord]:
        """The org's unrevoked API keys, oldest first. Expired ones stay listed."""

    def list_user_api_keys(self, user_id: str) -> list[ApiKeyRecord]:
        """The unrevoked personal keys *user_id* holds, across every org, oldest first."""

    def revoke_user_api_key(self, key_id: str, *, user_id: str, at: datetime) -> bool:
        """Revoke *user_id*'s own personal key *key_id*. False when they hold no unrevoked key by
        that identifier, so an org key or another user's key is untouched."""

    def get_api_key(self, key_id: str) -> ApiKeyRecord | None:
        """The key with identifier *key_id*, revoked ones included, or None if there is none."""

    def revoke_api_key(self, key_id: str, *, org_id: str, at: datetime) -> bool:
        """Revoke the org's key *key_id* at *at*. False when the org has no unrevoked key by that
        identifier, so another org's key is untouched."""

    def revoke_org_keys(self, org_id: str, *, at: datetime) -> int:
        """Revoke every unrevoked key of *org_id*; returns how many were."""

    def touch_api_key(self, key_id: str, *, at: datetime, min_interval: timedelta) -> bool:
        """Record *at* as the key's last use, unless one less than *min_interval* older is already
        recorded. Returns whether it wrote."""


class RunExecutorStore(Protocol):
    """Registered execution environments and the step hashes their runs report (BE-0581)."""

    def create_run_executor(self, executor: RunExecutorRecord) -> None:
        """Register an execution environment (BE-0581)."""

    def list_run_executors(self, org_id: str) -> list[RunExecutorRecord]:
        """The org's unrevoked executors, oldest first."""

    def get_run_executor(self, executor_id: str) -> RunExecutorRecord | None:
        """The executor with identifier *executor_id*, revoked ones included, or None."""

    def revoke_run_executor(self, executor_id: str, *, org_id: str, at: datetime) -> bool:
        """Revoke the org's executor. False when the org has no unrevoked one by that identifier."""

    def put_run_chain_hashes(self, job_id: str, records: list[tuple[str, int, str]]) -> None:
        """Store the ``(scenario key, index, hash)`` records a supervised run reported (BE-0581).

        A negative index marks a new attempt of the scenario, as a crash retry starts, and drops the
        records the key already held for the job.
        """

    def link_run_chain(self, job_id: str, run_id: str, org_id: str) -> None:
        """Record which run, in which org, the job's reported hashes belong to once the run ends."""

    def prune_unlinked_chain_hashes(self, before: datetime) -> int:
        """Drop the reported hashes no run was linked to that were reported before *before*.

        Returns how many rows went. A row stays unlinked when no run ever claims it: a CI job that
        uploads nothing, or a worker job that is cancelled or ends without a run.
        Linked rows are never touched.
        """

    def get_run_chain_hashes(self, run_id: str, org_id: str) -> dict[str, dict[int, str]]:
        """The hashes reported for *run_id* of *org_id*, by scenario key then index; empty when none were."""


class AuditLog(Protocol):
    """The append-only record of who did what."""

    def record_audit(
        self, *, org_id: str, actor_id: str | None, action: str, target: str, detail: dict[str, Any]
    ) -> None:
        """Append an audit-log entry — who did what to which target, and when (server clock)."""


class JobStore(Protocol):
    """The jobs table as a queue: enqueueing, grouping, reading, and cancelling jobs."""

    def enqueue_job(
        self,
        job_id: str,
        org_id: str,
        spec: dict[str, Any],
        capabilities: Iterable[str] = (),
        *,
        actor: str | None = None,
    ) -> None:
        """Insert a job with status ``queued`` and its required-capability routing key (BE-0166).

        Args:
            actor: Who started the job, kept for a per-user count.
        """

    def unfinished_jobs(self, actor: str | None) -> list[dict[str, Any]]:
        """The jobs *actor* started that have not finished (None: those started with no identity),
        oldest first, as ``id``, ``org_id``, ``status``, ``group_id``, and ``spec``."""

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
        """Write one `run-set` group and every job of it in one transaction (BE-0484).

        Each job also stores the route and base keys of its capabilities, which pair it with its
        group's other jobs in the lease scan. A store error rolls the whole write back and raises.

        Args:
            key: The group key, unique within *org_id*.
            digest: What the request asked to run, which tells a retry from a different request.
            compat_key: What a worker may share between the group's jobs: config, binary, platform,
                and target.
            fail_fast: Whether the group's first failing job cancels its unfinished jobs (BE-0499).
            notify: The sinks the request selected, its target, and the repository its machine
                session verified (BE-0500). Each selected sink is owed a `queued` event in the same
                transaction, then `started` with the group's first lease and `completed` with the
                change that leaves no job of it unfinished.

        Returns:
            The id of the group holding *key*: *group_id* once written, or the existing group's id,
            with no job written, when an earlier request with the same *digest* holds the key. None
            when the key is held under a different digest.
        """

    def get_job_group(self, group_id: str) -> dict[str, Any] | None:
        """The group's ``id``, ``org_id``, ``key``, and ``fail_fast``, or None when no group has that id."""

    def group_jobs(self, group_id: str, *, include_spec: bool = False) -> list[dict[str, Any]]:
        """Each job of the group, oldest first, as its ``id``, ``status``, ``result``, and
        ``cancel_reason`` (BE-0499), plus its ``spec`` when *include_spec* (BE-0500)."""

    def reserve_job_ids(self, count: int) -> int:
        """Draw *count* consecutive job ids and return the first (BE-0521).

        Every replica over this database draws from the same counter, so no two get one id.
        """

    def seed_job_ids(self) -> None:
        """Raise the job-id counter to the highest id already in ``jobs``, never lowering it.

        Run at startup, so ids written before the counter existed are not handed out again. Does
        nothing on a database with no schema yet.

        Raises:
            ServeStartupError: ``jobs`` exists without the counter, so the database needs
                migrating.
        """

    def max_job_id(self) -> int:
        """The highest numeric job id persisted so far, or 0 if the table is empty."""

    def unfinished_job_commands(self, org_id: str) -> list[list[str]]:
        """The ``cmd`` of each of the org's jobs that is still queued or leased."""

    def quota_snapshot(self, caps: ConcurrencyCaps) -> QuotaSnapshot:
        """Which queued plain jobs *caps* hold, and who holds the slots (BE-0521)."""

    def held_by_caps(self, job_id: str, caps: ConcurrencyCaps) -> bool:
        """Whether *job_id* is a queued plain job *caps* hold back (BE-0521)."""

    def leased_group_counts(self) -> dict[tuple[str, str | None], int]:
        """How many `run-set` group jobs are leased, by org and actor (BE-0484).

        The registry leaves a queued group job out of its concurrency count, so this is how a
        leased one enters it.
        """

    def cancel_job(self, job_id: str) -> tuple[str, bool] | None:
        """Cancel a job wherever it is in the queue, returning its status afterwards (BE-0449).

        A ``queued`` job becomes ``cancelled`` with `cancelled_job_result` as its terminal payload,
        so no worker ever leases it. A ``leased`` job stays leased and gets its cancel-requested flag
        set, which the heartbeat hands to the worker; the worker's cancelled result then finishes it.
        A job already ``done``, ``failed``, or ``cancelled`` is left alone, and its status returned.
        Either cancel records the reason ``user`` unless the job already holds one (BE-0499).

        Returns:
            The job's status after the call and whether this call cancelled it, or None when no
            such job exists. ``("cancelled", True)`` is a queued job cancelled now, ``("leased",
            True)`` a job whose worker now has a cancel to honor, and ``(<terminal status>,
            False)`` a job that had already finished.
        """

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Return the job's status, result, org_id, current lease holder (``leased_by``), ``spec``,
        ``awaiting_human`` (whether a leased `record` waits on a person), and ``cancel_requested``
        (whether a cancel reached the row, which every replica reads, BE-0521), or None if it does
        not exist.

        The spec rides along because a worker's result carries no `actor` / `label` of its own:
        `worker_result` records the finished run under the identity and run-history partition the
        control plane resolved at enqueue. The row is loaded whole either way, so it costs a dict
        copy — unlike a per-id `get_job` in a loop, which `finished_job_ids` exists to avoid."""

    def job_status(self, job_id: str) -> str | None:
        """Return only the job's status, or None if it does not exist.

        For a loop that polls until a job ends: `get_job` loads the whole row, spec and result
        included."""

    def finished_job_ids(self, job_ids: Iterable[str]) -> set[str]:
        """Which of *job_ids* have reached a terminal state (``done`` / ``failed`` / ``cancelled``).

        The control plane asks this on every dispatch and every metrics scrape to release the
        concurrency-cap slots of jobs that finished on a worker, so it is one narrow read for the
        whole set rather than a row per id: `spec` carries a run's materials (its scenario and config
        text), which a `get_job` per id would ship every time — the same reason `metrics_snapshot`
        selects the columns it needs. An id with no row is simply absent from the answer.
        """

    def metrics_snapshot(self) -> JobMetrics:
        """A one-pass aggregate of the jobs table for the ``/metrics`` endpoint (BE-0169)."""


class ConfigBindingStore(Protocol):
    """The configuration bound to each slot, shared across replicas (BE-0521)."""

    def get_config_binding(self, session_id: str, org_id: str) -> dict[str, Any] | None:
        """The slot's ``version``, ``source``, ``origin``, and ``launch``, or None (BE-0521)."""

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
        """Write the slot under a fresh version and return it.

        With *if_absent*, an existing row is left as it is and None is returned.
        """

    def delete_config_binding(self, session_id: str, org_id: str) -> None:
        """Drop the slot's row, if it has one."""


class WorkerRegistry(Protocol):
    """Which workers are live and what they can serve."""

    def register_worker(self, worker_id: str, capabilities: Iterable[str]) -> None:
        """Record what *worker_id* can serve and that it is live now (BE-0166 routing).

        Called on every lease poll — including an empty-queue poll — so an idle worker still refreshes
        its liveness and keeps counting toward what the pool can route (else its jobs would look
        unroutable). Idempotent upsert keyed by *worker_id*.
        """

    def touch_worker(self, worker_id: str) -> None:
        """Refresh *worker_id*'s liveness without changing its capabilities (BE-0166 routing).

        A worker polls `lease` only between jobs, so a worker busy on a run longer than the lease
        timeout would otherwise age out of the live set and make its capability's queued jobs look
        unroutable. The heartbeat calls this so a busy worker stays counted as live. A no-op if the
        worker has no registry row yet (it registers on its first lease before any heartbeat).
        """

    def live_worker_capabilities(self) -> list[list[str]]:
        """The advertised capability set of every live worker (BE-0467, the submission refusal).

        Live means seen within the lease timeout, as for `lacks_live_worker`.
        """

    @property
    def lease_timeout_seconds(self) -> float:
        """How long after its last poll a worker still counts as live."""

    def unroutable_job_ids(self, job_ids: Iterable[str]) -> set[str]:
        """Which of *job_ids* wait in the queue with no live worker to serve them.

        The batch form of `lacks_live_worker`.
        """

    def list_live_workers(self) -> list[LiveWorker]:
        """Every live worker with the ids of the jobs it holds, in no order (BE-0558).

        Live means seen within the lease timeout, as for `lacks_live_worker`, so a row the sweep
        has not deleted yet stays out. No job's `spec` or `result` is read.
        """

    def retire_stale_route_jobs(self) -> list[str]:
        """Fail every queued job that waits on an Android route token no worker advertises (BE-0518).

        An upgrade replaces the one `android` route with `android-emulator` and `android-device`, so
        a job a server from before it queued holds tokens that match no upgraded worker. It would sit
        in the queue with no error; this ends it with a message that names the upgrade.

        Returns:
            The ids it failed.
        """

    def live_environments(self) -> dict[str, int]:
        """Live workers per advertised `environment:<name>` capability (BE-0465).

        Live means seen within the lease timeout, the same window `lacks_live_worker` uses, and a
        worker counts once per name it advertises. The UI lists these so an operator picks only an
        environment a worker could actually serve.
        """

    def lacks_live_worker(self, job_id: str) -> bool:
        """Whether *job_id* is queued and no live worker can serve it (BE-0449, the no-worker notice).

        Live means seen within the lease timeout, the window `metrics_snapshot` counts unroutable
        jobs by, and a worker can serve the job when it advertises every capability the job
        requires (`can_serve`, the lease's own test). False for a job that is leased, finished, or
        not in the table, so the notice clears as soon as a worker takes the job.
        """


class LeaseStore(Protocol):
    """A worker's hold on a job: taking it, renewing it, and ending it."""

    def lease_job(self, worker_id: str, capabilities: Iterable[str] = ()) -> LeasedJob | None:
        """`lease_jobs` with one slot and no caps: the oldest queued job *worker_id* can serve."""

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
        """Atomically lease the oldest queued job *worker_id* can serve, with its group's followers.

        A job is a candidate only when its required-capability set is a subset of *capabilities*
        (BE-0166) — so a worker never leases a job it cannot run. A job no live worker can serve
        simply stays queued (surfaced as unroutable via `metrics_snapshot`). When the oldest
        servable job belongs to a `run-set` group, the lease also takes that group's next queued
        jobs that share its verdict, so one worker shares their uploads (BE-0484).

        Args:
            max_jobs: The worker's free slots, which bound the bundle.
            caps: The server's concurrency caps, counted here against leased jobs. A plain job is
                checked even when it was capped at registration, since one admitted while no worker
                served it took no slot from the others. None is unlimited.
            on_stopped: Called with the queued jobs the lease's sweep cancelled (see
                `reclaim_expired_leases`).
            environment: The worker's `worker.yaml` environment; a job that environment declined
                stays out of the scan until its `not_before` (BE-0511).
            cap_plain: Plain jobs are capped here alone, so a queued one holds no slot against a
                group until leased (BE-0521).
            weights: Each org's share of the deployment cap: the org running the fewest jobs per
                unit of weight goes first. None keeps arrival order.

        Returns:
            The leased jobs, oldest first. A group a cap holds back stays queued, and the lease
            moves on to the next servable job; empty when no servable job fits within the caps.
        """

    def sweep_expired_leases(
        self, *, on_stopped: Callable[[list[str]], None] | None = None
    ) -> None:
        """Reclaim every lapsed lease with this repository's own timeout and attempt cap.

        The sweep `lease_jobs` runs on every poll, for a caller with no poll to ride on.
        """

    def heartbeat_job(self, job_id: str, worker_id: str) -> bool:
        """Renew a lease's timer, returning False when *worker_id* no longer owns the live lease.

        The worker calls this on an interval during a run so a legitimately long run is not
        reclaimed; a False answer tells the worker its lease was reclaimed (or the job finished) and
        it should stop.
        """

    def holds_lease(self, job_id: str, worker_id: str) -> bool:
        """Whether *worker_id* holds the live lease on *job_id*, without renewing it (BE-0449).

        The same owner test as `heartbeat_job`, as a read: the worker log route asks it on every
        batch, and a write per batch would contend for SQLite's single writer for no gain, since the
        heartbeat already renews the lease.
        """

    def cancel_requested(self, job_id: str, worker_id: str) -> bool:
        """Whether a cancel has reached the job *worker_id* holds the lease on (BE-0449).

        The heartbeat reads this after renewing the lease, and the log route reads it on every
        batch, so the worker learns of a cancel within a few seconds rather than on its next beat.
        False once the worker no longer holds the lease.
        """

    def open_handoff(self, job_id: str, worker_id: str) -> bool:
        """Mark the job *worker_id* holds as waiting on a person, dropping any earlier answer.

        The worker calls this when its `record` asks for a person (BE-0449 unit 8). False once the
        worker no longer holds the lease, so a stale worker cannot open a handoff on the job's next
        attempt, and while an earlier request still waits on a person.
        """

    def answer_handoff(self, job_id: str, token: str) -> bool:
        """Store a person's answer, as an encrypted *token*, for the worker to take.

        Accepted only while the job is leased, waits on a person, and has no cancel pending, so an
        answer never lands on a finished job or one whose handoff already closed. Clears the wait.
        """

    def take_handoff_response(self, job_id: str, worker_id: str) -> str | None:
        """The stored answer of the job *worker_id* holds, removed as it is read; None when none.

        One conditional update decides the read, so the answer reaches one poll alone, and only
        the lease holder takes it.
        """

    def decline_job(
        self,
        job_id: str,
        worker_id: str,
        *,
        reason: str,
        environment: str,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> str | None:
        """Give back a leased job whose devices *worker_id* could not borrow (BE-0511).

        The job returns to the queue as if nobody had claimed it, consuming no lease attempt, and
        waits out a growing delay for workers of *environment*. Once its first decline is older than
        the decline window, it fails instead.

        Returns:
            The job's status after the call — ``queued``, ``failed``, or ``cancelled`` for one a
            cancel had reached — or None when *worker_id* does not hold its lease.
        """

    def reclaim_expired_leases(
        self,
        timeout: timedelta,
        *,
        max_attempts: int = DEFAULT_LEASE_MAX_ATTEMPTS,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> list[str]:
        """Re-queue leases with no heartbeat within *timeout*; fail the ones past *max_attempts*.

        Returns the ids re-queued (available again). A worker that dies mid-run stops heart-beating,
        so its lease ages past the timeout and returns to ``queued`` for another worker — but a
        poison job that keeps killing its worker is failed once it hits the attempt cap, and one a
        cancel already reached is marked ``cancelled`` rather than run again.

        A job failed this way stops its fail-fast group (BE-0499): its queued siblings are
        cancelled, and *on_stopped* is called with their ids after the commit, so the caller closes
        their log streams. Its leased siblings are flagged for their workers.
        """

    def complete_job(
        self,
        job_id: str,
        result: dict[str, Any],
        *,
        worker_id: str | None = None,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> bool:
        """Mark a still-leased job ``done`` with its *result*; False if it is no longer leasable.

        A reclaimed, re-leased, or already-finished job rejects the write (when *worker_id* is
        given, only that leaseholder may complete it), so a stale worker never overwrites the winner.

        An exit code other than 0, none reported included, on a job not cancelled stops its
        fail-fast group, as for `reclaim_expired_leases`, and calls *on_stopped* with the queued
        ids it cancelled.
        """

    def fail_job(
        self,
        job_id: str,
        error: str,
        *,
        worker_id: str | None = None,
        on_stopped: Callable[[list[str]], None] | None = None,
    ) -> bool:
        """Mark a still-leased job ``failed`` with *error*; False if it is no longer leasable.

        Stops a fail-fast group and calls *on_stopped* as `complete_job` does.
        """

    def cancel_leased_job(self, job_id: str, result: dict[str, Any], *, worker_id: str) -> bool:
        """Mark a job ``cancelled`` with the result its lease holder posted; False if it may not.

        Only *worker_id*, while it still holds the lease, may record the cancelled outcome, so a
        stale worker cannot turn a re-leased job's run into a cancel (see `complete_job`).
        """

    def save_batch_run_arn(self, job_id: str, run_arn: str, *, worker_id: str) -> bool:
        """Persist the scheduled Device Farm run ARN for *job_id*, if *worker_id* holds its lease.

        A worker records the ARN the moment the cloud-batch run is scheduled (BE-0336 Unit 5), so a
        worker that re-leases the job after a restart resumes polling that run rather than
        resubmitting. Checked against the lease owner in the same statement, as the heartbeat is
        (BE-0448): False when the job is not leased to *worker_id*, or gone, and nothing is written.
        """

    def load_batch_run_arn(self, job_id: str) -> str | None:
        """The scheduled Device Farm run ARN persisted for *job_id*, or None (BE-0336 Unit 5).

        None when the run is not yet scheduled, or the job does not exist — the caller then submits a
        fresh run rather than resuming.
        """


class GroupEventStore(Protocol):
    """The delivery state of job-group events (BE-0500)."""

    def claim_group_events(
        self, sinks: Collection[str], *, now: datetime, hold: timedelta, limit: int = 20
    ) -> list[GroupEventClaim]:
        """Claim the group events of *sinks* due at *now*, each until *hold* from now (BE-0500).

        A row is due once its next attempt time has passed and no live claim holds it. One group
        and sink's events deliver in order, so a row waits while an earlier event of the same group
        and sink is pending. A `queued` row also waits while another of the same repository, commit,
        and sink is claimed, since both may adopt or take over the same check run.

        Returns:
            The claims, each carrying the reference the latest earlier event of its group and sink
            returned.
        """

    def save_group_event_snapshot(
        self, event_id: str, token: str, snapshot: dict[str, Any]
    ) -> bool:
        """Store a `completed` event's *snapshot* on its row; False when the claim *token* lapsed."""

    def settle_group_event(
        self,
        event_id: str,
        token: str,
        *,
        state: str,
        reference: str | None = None,
        next_attempt_at: datetime | None = None,
    ) -> bool:
        """End a claim: ``delivered``, ``abandoned``, or back to ``pending`` at *next_attempt_at*.

        Counts the attempt and keeps *reference* when given. False when the claim *token* lapsed and
        another process may hold the row, which then decides it.
        """

    def abandon_orphan_group_events(self, sinks: Collection[str], *, before: datetime) -> list[str]:
        """Abandon pending rows whose sink is not among *sinks* and that happened before *before*.

        Returns:
            The sink of each row abandoned, one entry per row.
        """


@runtime_checkable
class Repository(
    RunStore,
    OrgStore,
    OidcTokenStore,
    UserStore,
    ApiKeyStore,
    RunExecutorStore,
    AuditLog,
    JobStore,
    ConfigBindingStore,
    WorkerRegistry,
    LeaseStore,
    GroupEventStore,
    Protocol,
):
    """Persistence for the control plane, composed of one Protocol per concern.

    Depend on the narrow Protocol where a caller needs only one concern.
    """
