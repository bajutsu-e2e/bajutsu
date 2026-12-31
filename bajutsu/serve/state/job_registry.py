"""The control-plane job registry: the in-flight jobs and their monotonic ids (BE-0198)."""

from __future__ import annotations

import threading
from collections import Counter, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from bajutsu.serve.capabilities import can_serve
from bajutsu.serve.logbus import LogBus

from .job import Job

# How many finished jobs stay readable beside the live ones. Beyond it the oldest finished job is
# evicted, so a long-running server's memory and per-dispatch cap scans track the active jobs rather
# than every job ever run. On the hosted path the jobs table row is the durable record.
DEFAULT_FINISHED_RETENTION = 1000


class HoldQueueFull(Exception):
    """An org's queue of held jobs is at its bound, so one more is refused (BE-0170)."""

    def __init__(self, org: str, limit: int, admitted: list[Job] | None = None) -> None:
        super().__init__(f"org {org!r} already has {limit} jobs waiting for a slot")
        self.org = org
        self.limit = limit
        # Jobs the refused call's drain admitted for other orgs: the caller must still dispatch them.
        self.admitted = admitted or []


@dataclass
class JobRegistry:
    """The control-plane job registry (BE-0198): the in-flight ``jobs`` dict, the monotonic id
    sequence, and the concurrency-cap enforcement, carved out of `ServeState` so the atomic
    "count-then-insert under one lock" invariant is expressed by this type's boundary rather than by
    prose on a docstring of the shared state. The registry owns its lock, and
    numbers jobs itself only when no store does (`draw_ids`). ``logbus`` is the live-log channel
    wired onto each registered job (BE-0015). The concurrency caps are configuration, not registry state, so
    `submit` and `drain` receive them per call rather than holding them."""

    logbus: LogBus
    # Which of the given job ids finished off this process, asked before every count so a cap check
    # can never read a stale one (see `_release_finished`). None where nothing runs off-process.
    finished_ids: Callable[[list[str]], set[str]] | None = None
    # How many `run-set` group jobs are leased, by org and actor (BE-0484). A group job holds no slot
    # here while queued, since its caps apply at lease time; once leased, this read counts it. None
    # where no job runs off-process.
    leased_groups: Callable[[], dict[tuple[str, str | None], int]] | None = None
    # Draws `count` consecutive ids from the store every replica shares and returns the first
    # (BE-0521), or None where there is no store, which leaves the counter below in charge.
    draw_ids: Callable[[int], int | None] | None = None
    jobs: dict[str, Job] = field(default_factory=dict)
    # Each live worker's tokens, or None where there is no queue for workers to serve.
    live_capabilities: Callable[[], list[list[str]] | None] | None = None
    # Which of the given job ids wait in the queue with no live worker to serve them.
    unroutable_ids: Callable[[list[str]], set[str]] | None = None
    # Finished jobs kept resident, oldest evicted first (<= 0 keeps none beyond the one registering).
    finished_retention: int = DEFAULT_FINISHED_RETENTION
    # The jobs `submit` holds until the caps admit them, one FIFO per org (BE-0170). Insertion order
    # is the order orgs first had work waiting, which breaks the weighted round-robin's ties.
    _pending: dict[str, deque[Job]] = field(default_factory=dict)
    # Each waiting org's smooth weighted round-robin credit (BE-0170, see `_pick`). Dropped when its
    # queue empties, so an org returning later carries neither a debt nor a hoard.
    _credit: dict[str, int] = field(default_factory=dict)
    # When each org last took a turn, by admission count, kept after its queue empties: the credit
    # forgets that an org just went, and a tie must not hand it the next turn as well.
    _last_turn: dict[str, int] = field(default_factory=dict)
    _turns: int = 0
    _seq: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def active_jobs(self) -> int:
        """How many spawned jobs are still running (not yet finished)."""
        self._release_finished()
        leased = self._leased_groups()
        with self._lock:
            return len(self._running()) + sum(leased.values())

    def unfinished(self) -> list[Job]:
        """The jobs that may still be working: held, dispatched, or running."""
        self._release_finished()
        with self._lock:
            return [j for j in self.jobs.values() if j.status != "done" and not j.released]

    def in_flight_by_org(self) -> dict[str, int]:
        """Running jobs grouped by org, for the ``/metrics`` endpoint (BE-0169). Counted under the
        lock, like `active_jobs`, so a concurrent register/finish can't corrupt the snapshot."""
        self._release_finished()
        leased = self._leased_groups()
        with self._lock:
            counts = Counter(j.org for j in self._running())
        for (org, _), count in leased.items():
            counts[org] += count
        return dict(counts)

    def _running(self) -> list[Job]:
        """The jobs still holding a concurrency-cap slot — the one definition every count and cap
        check reads, so a released job can't be running for one of them and finished for another.
        A group job is counted through `_leased_groups` instead (BE-0484). Caller must hold
        ``self._lock``."""
        return [
            j
            for j in self.jobs.values()
            if j.status == "running" and not j.released and j.group_id is None
        ]

    def _leased_groups(self) -> dict[tuple[str, str | None], int]:
        """The leased group jobs by org and actor, read outside the lock like the finish probe.

        A lease landing after the read is the in-flight overshoot the lease-time caps already
        bound. A read that fails raises rather than count nothing, which would err past the cap.
        """
        return self.leased_groups() if self.leased_groups is not None else {}

    def _release_finished(self) -> None:
        """Release the cap slot of every job `finished_ids` reports as finished elsewhere.

        The registry observes only an end written to its own `Job` (a job failed at dispatch). A job
        dispatched to a remote worker finishes in the jobs table instead — on the worker's result,
        or on a lease reclaim that no worker ever reports — and nothing writes that back to the
        control plane's `Job` (BE-0015 W2), so its slot would be held until serve restarts.

        Run by the counting entry points themselves rather than asked of their callers, the way
        `_freeze_binding` sits inside `register`/`submit`: a count a caller had to remember to
        precede with a sweep is a count a later caller answers stale — this bug rediscovered.

        The probe runs outside the lock: it is a database read, and holding the registry lock across
        it would block every dispatch on the database. A job registered mid-sweep is simply not
        probed this round and stays counted, which errs toward the cap rather than past it.
        """
        if self.finished_ids is None:
            return
        with self._lock:
            # A group job holds no slot here (`_running` skips it) but is probed too, so one that
            # ended becomes evictable instead of staying resident for the life of the process.
            live = [j.id for j in self._running()] + [
                j.id for j in self.jobs.values() if j.group_id is not None and not j.released
            ]
        if not live:
            return
        for job_id in self.finished_ids(live):
            job = self.jobs.get(job_id)
            if job is not None:
                job.released = True

    def register(self, job: Job) -> Job:
        # Probed where the dict grows, so a server fed only by `admit` still sees jobs finish.
        self._release_finished()
        job_id = self._new_id(job)
        with self._lock:
            return self._register(job, job_id)

    def submit(
        self,
        job: Job,
        *,
        max_concurrent: int = 0,
        max_concurrent_per_user: int = 0,
        max_concurrent_per_org: int = 0,
        max_pending_per_org: int = 0,
        weights: Mapping[str, int] | None = None,
    ) -> list[Job]:
        """Register *job* as ``queued`` in its org's pending queue, then admit what the caps allow.

        A job over a cap is held rather than refused (BE-0170), and every job enters through the
        queue, so a new arrival can never overtake one already waiting. Returns the jobs this call
        admitted, which may include other orgs' held jobs and need not include *job*: the caller
        dispatches each of them.

        Raises:
            HoldQueueFull: *job*'s org already has *max_pending_per_org* jobs held (``<= 0`` is
                unlimited) after the drain, so a job still held beyond the bound is refused. The queue
                holds each job's request text, so without a bound a caller looping submissions
                would grow the server without limit. A job the caps start on the spot is never
                refused. The refusal withdraws the job and its entry, and carries in `admitted`
                the other jobs the drain started, which the caller must still dispatch.
        """
        job_id = self._new_id(job)
        with self._lock:
            self._register(job, job_id)
            job.status = "queued"
            self._pending.setdefault(job.org, deque()).append(job)
        admitted = self.drain(
            max_concurrent=max_concurrent,
            max_concurrent_per_user=max_concurrent_per_user,
            max_concurrent_per_org=max_concurrent_per_org,
            weights=weights,
        )
        # Bounded after the drain, so a job the caps start on the spot is never refused for the
        # queue's sake: one user filling the queue cannot lock a colleague under their cap out.
        if 0 < max_pending_per_org < len(self._pending.get(job.org, ())) and self.withdraw(job):
            with self._lock:
                self.jobs.pop(job.id, None)
            job.id = ""
            raise HoldQueueFull(job.org, max_pending_per_org, admitted)
        return admitted

    def drain(
        self,
        *,
        max_concurrent: int = 0,
        max_concurrent_per_user: int = 0,
        max_concurrent_per_org: int = 0,
        weights: Mapping[str, int] | None = None,
    ) -> list[Job]:
        """Admit held jobs while the caps leave room, choosing the org by weighted round-robin.

        Each round considers the orgs holding a job no cap blocks, and an org at its cap sits the
        round out. Within an org, jobs keep their submission order, except that a job held back by
        its user's own cap lets a colleague's later job go first (BE-0170). Counting and
        admitting share one hold of the lock, as `submit` does, so concurrent drains cannot
        overshoot a cap. Returns the admitted jobs, now ``running``, in admission order.

        A job queued for tokens no live worker advertises holds no slot against a job some worker
        can serve, as at lease time, but still counts against another such job, so the caps keep
        bounding what waits for a worker that is not there. Once that worker joins, the admissions
        can total more than a cap, so the lease checks the caps again (`lease_jobs`).

        Args:
            weights: Each org's share of the rounds; an org not named, or named with a weight below
                1, has weight 1.
        """
        with self._lock:
            if not self._pending:
                return []
        self._release_finished()
        leased = self._leased_groups()
        live = self.live_capabilities() if self.live_capabilities is not None else None

        # A held job has no row for the store to judge, so its own tokens stand in.
        def servable(job: Job) -> bool:
            return live is None or any(can_serve(job.capabilities, tokens) for tokens in live)

        stranded = self._stranded()
        admitted: list[Job] = []
        with self._lock:
            every = Counter((j.org, j.actor) for j in self._running()) + Counter(leased)
            served = Counter(
                (j.org, j.actor) for j in self._running() if j.id not in stranded
            ) + Counter(leased)
            while True:
                # Each org offers its oldest job no cap blocks, so a user at their own cap does not
                # keep a colleague's job behind it; FIFO holds among the jobs that can run.
                offers = {
                    org: job
                    for org, queue in self._pending.items()
                    if (
                        job := next(
                            (
                                j
                                for j in queue
                                if not _blocked(
                                    j,
                                    served if servable(j) else every,
                                    total=max_concurrent,
                                    per_user=max_concurrent_per_user,
                                    per_org=max_concurrent_per_org,
                                )
                            ),
                            None,
                        )
                    )
                    is not None
                }
                if not offers:
                    break
                org = self._pick(list(offers), weights or {})
                job = offers[org]
                self._pending[org].remove(job)
                self._forget_if_empty(org)
                job.status = "running"
                every[job.org, job.actor] += 1
                if servable(job):
                    served[job.org, job.actor] += 1
                admitted.append(job)
        return admitted

    def _stranded(self) -> set[str]:
        """The queued jobs no live worker serves, read outside the lock like the finish probe."""
        if self.unroutable_ids is None:
            return set()
        with self._lock:
            running = [j.id for j in self._running()]
        return self.unroutable_ids(running) if running else set()

    def withdraw(self, job: Job) -> bool:
        """Take a held *job* out of its queue, or return False once it was admitted.

        A cancel of a held job lands here: no row exists for it yet, so nothing but its removal
        from the queue would stop a later drain from dispatching it. The caller ends the job.
        """
        with self._lock:
            queue = self._pending.get(job.org)
            if queue is None or job not in queue:
                return False
            queue.remove(job)
            self._forget_if_empty(job.org)
            return True

    def pending_by_org(self) -> dict[str, int]:
        """How many jobs each org has held, waiting for the caps to admit them (BE-0170)."""
        with self._lock:
            return {org: len(queue) for org, queue in self._pending.items()}

    def _pick(self, ready: list[str], weights: Mapping[str, int]) -> str:
        """The org whose turn it is among *ready*, by smooth weighted round-robin.

        Every ready org earns its weight, the richest takes the turn and pays the round's total. An
        org of weight 3 beside one of weight 1 thus goes three times in every four, interleaved
        rather than in a burst, and equal weights alternate. Only a ready org earns, so an org
        sitting out at its cap does not bank turns to spend all at once when a slot frees. Caller
        must hold ``self._lock``.
        """
        total = 0
        for org in ready:
            weight = max(1, weights.get(org, 1))
            self._credit[org] = self._credit.get(org, 0) + weight
            total += weight
        # A tie goes to the org whose last turn is oldest, then to the one that began waiting first.
        chosen = max(ready, key=lambda org: (self._credit[org], -self._last_turn.get(org, -1)))
        self._credit[chosen] -= total
        self._turns += 1
        self._last_turn[chosen] = self._turns
        return chosen

    def _forget_if_empty(self, org: str) -> None:
        """Drop *org*'s queue and credit once it holds nothing. Caller must hold ``self._lock``."""
        if not self._pending[org]:
            del self._pending[org]
            self._credit.pop(org, None)

    def reserve_ids(self, count: int) -> list[str]:
        """Draw *count* ids for jobs that enter later through `admit` (BE-0484).

        A group's jobs are written to the store in one transaction under ids it must know first,
        and none may enter the registry before that write commits.
        """
        first = self._draw(count)
        return [str(i) for i in range(first, first + count)]

    def admit(self, job: Job) -> Job:
        """Store *job* under the id `reserve_ids` gave it, with no cap check: a group job is capped
        when a worker leases it (BE-0484)."""
        self._release_finished()
        with self._lock:
            return self._store(job)

    def _draw(self, count: int) -> int:
        """The first of *count* fresh consecutive ids. Called without ``self._lock``, since the
        store's draw is a database write."""
        if self.draw_ids is not None and (first := self.draw_ids(count)) is not None:
            return first
        with self._lock:
            first = self._seq + 1
            self._seq += count
            return first

    def _new_id(self, job: Job) -> str:
        """An id for the unregistered *job*. Registering is single-use: a job that already has an id
        is a programming error (it would orphan the earlier ``jobs`` entry)."""
        if job.id:
            raise ValueError(f"job {job.id!r} is already registered")
        return str(self._draw(1))

    def _register(self, job: Job, job_id: str) -> Job:
        """Give *job* its id and store it. Caller must hold ``self._lock``. The caller builds a
        fresh `Job` (the dataclass is the single source of truth for its fields), so adding a field
        never touches this layer."""
        job.id = job_id
        return self._store(job)

    def _store(self, job: Job) -> Job:
        """Wire *job*, which already has its id, to the live-log bus and store it. Caller must hold
        ``self._lock``."""
        job.bus = self.logbus
        # Don't alias caller-owned collections (preserves the prior new_job semantics): a later edit
        # to the list/dict the caller passed must not mutate the registered job.
        job.udids = list(job.udids)
        job.materials = dict(job.materials)
        self.jobs[job.id] = job
        self._evict_finished()
        return job

    def _evict_finished(self) -> None:
        """Drop the oldest finished jobs beyond `finished_retention`, releasing their output and env.

        Run at registration, the one place the dict grows, so no separate sweeper is needed. A job is
        finished once it ended on this process's `Job` or gave up its slot to a remote worker's end.
        The dict keeps registration order, so the earliest-registered finished jobs go first,
        which is not always the earliest to finish. Caller must
        hold ``self._lock``.
        """
        finished = [j for j in self.jobs.values() if j.status == "done" or j.released]
        for job in finished[: max(0, len(finished) - max(0, self.finished_retention))]:
            del self.jobs[job.id]
            job.lines.clear()
            # The bus holds its own copy of every line, unreachable once the entry is gone.
            self.logbus.discard(job.id)
            job.materials.clear()
            job.env_overlay.clear()
            job.secret_env.clear()
            job.lease_env.clear()


def _blocked(
    job: Job, holding: Counter[tuple[str, str | None]], *, total: int, per_user: int, per_org: int
) -> bool:
    """Whether a cap keeps *job* from a slot, given who holds slots now.

    The per-user cap binds only a job with an actor (BE-0015 7c-3); each cap ``<= 0`` is unlimited.
    """
    if total > 0 and holding.total() >= total:
        return True
    mine = sum(n for (_, actor), n in holding.items() if actor == job.actor)
    if job.actor and per_user > 0 and mine >= per_user:
        return True
    return per_org > 0 and sum(n for (org, _), n in holding.items() if org == job.org) >= per_org
