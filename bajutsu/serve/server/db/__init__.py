"""The `Repository` seam: the hosted backend's system of record (BE-0015 7a).

Shaped like the other server seams (`object_store.py`): a `Protocol`, a SQLAlchemy implementation,
and an env-driven factory — with SQLAlchemy and the ORM models lazy-imported inside the functions
that need them, so the default `serve`/CLI path never loads them (the import guard locks this).
7a ships the `runs` methods (`RunRecord`); the orgs, users, jobs, and secrets methods extend the
same seam with their own boundary types. ORM rows never leak past the seam — only the boundary
types cross."""

from ._functions import _age_seconds as _age_seconds
from ._functions import _as_utc as _as_utc
from ._functions import _positive_env as _positive_env
from ._functions import _to_api_key as _to_api_key
from ._functions import _to_org as _to_org
from ._functions import _to_record as _to_record
from ._functions import engine_from_url, repository_from_env
from ._shared import (
    DEFAULT_LEASE_MAX_ATTEMPTS,
    DEFAULT_RUN_LIMIT,
    IMPORTING_STATUS,
    LEASE_EXPIRED,
    TERMINAL_JOB_STATUSES,
    RunOrgConflictError,
    cancelled_job_result,
    ended_cancelled,
    group_conclusion,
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
from .repository import Repository
from .run_executor_record import RunExecutorRecord
from .run_record import RunRecord
from .sql_repository import (
    DEFAULT_DECLINE_WINDOW_SECONDS,
    DEFAULT_LEASE_TIMEOUT_SECONDS,
    SqlRepository,
)

__all__ = [
    "DEFAULT_DECLINE_WINDOW_SECONDS",
    "DEFAULT_LEASE_MAX_ATTEMPTS",
    "DEFAULT_LEASE_TIMEOUT_SECONDS",
    "DEFAULT_RUN_LIMIT",
    "IMPORTING_STATUS",
    "LEASE_EXPIRED",
    "TERMINAL_JOB_STATUSES",
    "ApiKeyRecord",
    "ConcurrencyCaps",
    "GroupEventClaim",
    "JobMetrics",
    "LeasedJob",
    "LiveWorker",
    "OrgRecord",
    "QueuedJob",
    "QuotaSnapshot",
    "Repository",
    "RunExecutorRecord",
    "RunOrgConflictError",
    "RunRecord",
    "Slots",
    "SqlRepository",
    "cancelled_job_result",
    "ended_cancelled",
    "engine_from_url",
    "group_conclusion",
    "job_failed",
    "repository_from_env",
]
