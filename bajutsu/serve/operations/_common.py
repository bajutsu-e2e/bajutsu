"""Cross-cutting private helpers shared by several serve-operation submodules (BE-0127)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from bajutsu.common.backends import backend_override
from bajutsu.common.config import Effective, resolve
from bajutsu.common.config.schema import Config
from bajutsu.common.drivers import base as driver_base
from bajutsu.serve.authz import _target_forbidden
from bajutsu.serve.helpers import (
    valid_backend,
    valid_udid,
)
from bajutsu.serve.orgs import DEFAULT_ORG
from bajutsu.serve.state import Job, ServeState

# A live capture/enrich driver paired with the teardown that releases whatever backs it. Some
# backends leave nothing to release once the driver is dropped (idb was such a backend); XCUITest
# owns an `xcodebuild` runner subprocess that the session must tear down explicitly (BE-0290), so
# the factory returns the teardown alongside the driver rather than relying on drop/`close()`.
DriverSession = tuple[driver_base.Driver, Callable[[], None]]


def _device_args(body: dict[str, Any]) -> tuple[str, str, tuple[Any, int] | None]:
    """Parse + validate the device selectors common to run/record/crawl: ``(backend, udid, error)``.
    *error* is a ``(payload, status)`` tuple when a value is invalid (a free-text backend/udid must
    not reach the spawned argv — BE-0051), else None so the caller proceeds."""
    backend = str(body.get("backend", "") or "")
    if backend and not valid_backend(backend):
        return backend, "", ({"error": f"unknown backend: {backend}"}, 400)
    udid = str(body.get("udid", "") or "")
    if udid and not valid_udid(udid):
        return backend, udid, ({"error": "invalid udid"}, 400)
    return backend, udid, None


def _session_device(
    body: dict[str, Any], platform: str
) -> tuple[list[str], str, tuple[Any, int] | None]:
    """The backends and udid an in-process session (capture, enrich) drives: ``(backends, udid, error)``.

    The body's `backend` is checked like `--backend` (BE-0452): the target's platform, its actuator,
    or `fake`; omitted, the target's own platform drives it. An omitted `udid` is the booted device.
    """
    backend, udid, err = _device_args(body)
    if err:
        return [], udid, err
    try:
        backends = backend_override(backend, [platform])
    except ValueError as e:
        return [], udid, ({"error": str(e)}, 400)
    return backends, udid or "booted", None


def _resolve_org_or_forbid(
    state: ServeState,
    target: str,
    actor: str | None,
    session: str | None,
    machine_org: str | None = None,
) -> tuple[str, tuple[Any, int] | None]:
    """The org resolution + cross-org guard shared by every start_* endpoint: resolve the actor's
    org and deny a target that belongs to another org (BE-0015; single-tenant never forbids).
    Returns ``(org, None)`` when allowed, or ``(org, (error, 403))`` for the caller to return.

    *session* is required rather than defaulted (BE-0393 unit 2): ownership is a property of the
    binding the request is running against, so a guard that silently fell back to the deployment's
    would answer from a partition the rest of the request is not using — and a defaulted parameter
    is how the first eight callers came to omit it.

    *machine_org* is the tenant a machine principal acts as (BE-0414 unit 3), which `org_of` cannot
    answer for: it reads a persisted user row, and a pipeline has none. Every `start_*` endpoint on
    the machine allowlist (`gate._MACHINE_PATHS`) must thread it; the rest leave it None and resolve
    exactly as before.
    """
    org = state.org_for(actor, machine_org)
    if _target_forbidden(state, org, target, session):
        return org, ({"error": "forbidden"}, 403)
    return org, None


def _session_effective(
    state: ServeState, config: Config, target: str, session: str | None = None, org: str = ""
) -> Effective:
    """Effective config for a live capture/enrich session, rebased against the requesting session's
    bound `cwd` like the CLI does for `run`/`record`; `confine=False` since bind already confined this
    config's paths."""
    return resolve(config, target).rebased(state.binding_for(session, org).cwd, confine=False)


def _close_quietly(driver: driver_base.Driver) -> None:
    """Release a driver that owns no separate resource: call its `close()` if it has one."""
    close = getattr(driver, "close", None)
    if callable(close):
        close()


def _default_driver_factory(eff: Effective, backends_list: list[str], udid: str) -> DriverSession:
    """Bring up a live driver for a capture/enrich session, cost-ordered like the run ladder;
    XCUITest needs a short-lived `xcodebuild` runner, so its teardown stops that runner explicitly
    instead of leaking the subprocess, while every other backend just gets an optional `close()`."""
    from bajutsu.common import backends

    actuator = backends.select_actuator_cost_first(backends_list or ["fake"])
    if actuator == "xcuitest":
        from bajutsu.common.platform_lifecycle.read_session import open_ios_read_driver

        driver, env = open_ios_read_driver(udid, eff)
        return driver, lambda: env.teardown(driver, eff)
    driver = backends.make_driver(actuator, udid)
    return driver, lambda: _close_quietly(driver)


# What a queued job says while no worker can take it (BE-0449): the server executes no queued job
# itself, so without this an operator who forgot the worker would wait in silence. The wording names
# no platform, since some kinds (`triage`) require none.
NO_WORKER_NOTICE = (
    "no worker is available to run this job: it stays queued until a worker that can serve it "
    "starts (`bajutsu worker`, with the platform and capabilities the job requires, if any; "
    "`make serve` starts one for you)"
)


HELD_NOTICE = (
    "every slot this job may use is taken (the server's concurrency caps): it waits its org's turn "
    "and starts as soon as one frees"
)


def no_worker_notice(state: ServeState, job: Job) -> str | None:
    """The notice a waiting *job* carries, else None.

    `HELD_NOTICE` while the concurrency caps hold it (BE-0170), `NO_WORKER_NOTICE` while it waits in
    the queue with no live worker to serve it. Both come from state read now, with no timer of its
    own, so the answer is the same on every read, and the job page and its event stream agree.
    """
    if job.status == "queued":
        return HELD_NOTICE
    if state.repository is None or job.status == "done":
        return None
    if (
        state.caps_at_lease
        and job.id in state.repository.quota_snapshot(state.concurrency_caps).held
    ):
        return HELD_NOTICE
    if job.kind is None:
        return None
    return NO_WORKER_NOTICE if state.repository.lacks_live_worker(job.id) else None


def awaiting_human(state: ServeState, job: Job, *, row: Mapping[str, Any] | None = None) -> bool:
    """Whether *job* is paused for a person's handoff answer (BE-0179).

    A job in the jobs table runs on a worker, and its row's flag is the one every replica reads
    (BE-0449): the replica that took the worker's request need not be the one a page asks. A job
    with no row reads the flag on its own `Job`: on a worker, `run_job` sets it there. A caller
    that already read the job's row passes it as *row*.
    """
    if row is None and state.repository is not None:
        row = state.repository.get_job(job.id)
    if row is not None:
        return bool(row.get("awaiting_human"))
    with job.lock:
        return job.awaiting_human


def may_read_org(
    state: ServeState, org: str | None, actor: str | None, machine_org: str | None
) -> bool:
    """Whether the caller may read a job or group of *org* (BE-0425, BE-0484).

    A machine reads its own org alone; a person reads any org they belong to, or their active one,
    so switching orgs never hides a job they started. A deployment with no signed-in caller keeps
    the unscoped read. The membership rule is the one `cancel_job` applies (BE-0449).
    """
    if machine_org is not None:
        return (org or DEFAULT_ORG) == machine_org
    if not actor:
        return True
    org = org or DEFAULT_ORG
    return org in state.eligible_orgs(actor) or org == state.org_of(actor)
