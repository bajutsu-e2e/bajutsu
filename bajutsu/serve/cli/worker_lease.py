"""A job's lease from the worker's side: asking for one, and posting how it ended (BE-0106)."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import URLError

import typer

from bajutsu.serve.cli import worker_http
from bajutsu.serve.cli.worker_upload import _sign_evidence, _upload_evidence
from bajutsu.serve.helpers import unsafe_env_name, warn_unsafe_env_name
from bajutsu.serve.server.worker_job import CancelRelay as _CancelRelay
from bajutsu.serve.upload_artifacts import OVERRIDE_KINDS

_logger = logging.getLogger("bajutsu.worker")


# The key of a result that is not one: the job goes back to the queue (BE-0511).
_DECLINED = "declined"

# Tries of the decline post, together well inside the lease timeout.
_DECLINE_ATTEMPTS, _DECLINE_RETRY_SECONDS, _DECLINE_TIMEOUT_SECONDS = 3, 1.0, 20.0

_LEASE_TIMEOUT_SECONDS = 30.0

# Heartbeats have stopped by the time the result posts, so every try must land well inside the
# control plane's lease timeout (120 s, `DEFAULT_LEASE_TIMEOUT_SECONDS`): 3 tries of 20 s plus 1 s and
# 2 s of backoff come to about 63 s, the same bound as the decline post. A later try would otherwise
# reach a lease already reclaimed and re-run a finished job.
_RESULT_ATTEMPTS, _RESULT_RETRY_SECONDS, _RESULT_TIMEOUT_SECONDS = 3, 1.0, 20.0


def _abandon_run(relay: _CancelRelay | None, lost: threading.Event | None) -> None:
    """Stop a run whose lease another worker may now hold; its result is dropped."""
    # *lost* first: a cloud-batch poll seeing both leaves the remote run to the new holder.
    if lost is not None:
        lost.set()
    if relay is not None:
        relay.request()


def _lease(
    url: str, auth_token: str | None, worker_id: str, caps: list[str], environment: str
) -> dict[str, Any] | None:
    """Ask the control plane for one job; the lease body, or None when there is nothing to run."""
    request = {"worker_id": worker_id, "capabilities": caps, "environment": environment}
    body = _post_lease(url, auth_token, request)
    if not isinstance(body, dict) or not body.get("spec"):
        return None
    return dict(body)


def _lease_bundle(
    url: str, auth_token: str | None, worker_id: str, caps: list[str], free: int, environment: str
) -> list[dict[str, Any]]:
    """Ask for up to *free* jobs at once (BE-0484); the lease bodies, empty when there is none.

    The control plane fills them from one `run-set` group, so the slots that run them can share
    that group's uploads.
    """
    request = {
        "worker_id": worker_id,
        "capabilities": caps,
        "maxJobs": free,
        "environment": environment,
    }
    body = _post_lease(url, auth_token, request)
    if body is None:
        return []
    # A control plane from before BE-0484 ignores `maxJobs` and answers one body. Its job is leased
    # already, so dropping the body would strand the job until its lease lapsed.
    items = body if isinstance(body, list) else [body]
    bodies = [dict(b) for b in items if isinstance(b, dict) and b.get("spec")]
    if len(bodies) != len(items):
        _logger.warning(
            "unexpected lease body, %d item(s) not run: %.200s", len(items) - len(bodies), body
        )
    return bodies


def _post_lease(url: str, auth_token: str | None, request: dict[str, Any]) -> Any:
    """POST a lease request; the decoded body, or None on a refusal, a failure, or an empty queue."""
    try:
        code, body = worker_http.post_json(
            f"{url}/api/worker/lease", request, token=auth_token, timeout=_LEASE_TIMEOUT_SECONDS
        )
    except (URLError, OSError) as e:
        _logger.warning("lease request failed: %s", e)
        return None

    # Say why a lease was refused instead of polling on in silence: a rejected credential or a
    # proxy blocking the request looks exactly like an empty queue otherwise.
    if code >= 400:
        # Truncated: a refusal never self-resolves, so this repeats every poll, and a WAF's
        # error page is kilobytes of HTML — one refusal must stay one readable line.
        _logger.warning("lease refused with HTTP %s: %.200s", code, body)
        return None
    return None if code == 204 else body


_SHARE_FIELDS = ("group_id", "compat_key")


def _finish_job(
    *,
    url: str,
    auth_token: str | None,
    worker_id: str,
    job_id: str,
    spec: dict[str, Any],
    outcome: tuple[dict[str, Any] | None, bool, Path],
    on_posted: Callable[[], None] | None = None,
) -> None:
    """Post a run job's result and upload its evidence, or say why neither happens.

    *on_posted* runs right after the result post, before the evidence upload: a slot worker frees
    the job's place there (BE-0448).
    """
    result, abandoned, job_work = outcome
    if abandoned:
        # The control plane reclaimed and likely re-leased this job to another worker; posting a
        # result would race that worker, so drop it (the re-run is the source of truth).
        typer.echo(f"  lease lost for job {job_id}; abandoning")
        return
    if result is None:
        # The bundle fetch hit a transient failure (a reset connection, an expired signature) —
        # logged already, inside `_run_with_heartbeat`. Posting a failure here would turn one
        # network blip into a red run for a scenario that never executed; leaving the lease to
        # lapse instead gives the queue's own reclaim-and-retry a chance to hand the job to
        # another attempt (directive 2: keep worker-side flakiness out of the verdict).
        typer.echo(
            f"  bundle fetch failed transiently for job {job_id}; leaving it to be re-leased"
        )
        return

    if _DECLINED in result:
        _post_decline(url, job_id, worker_id, result, auth_token)
        return

    run_id = result.get("runId")
    # Evidence goes through presigned URLs the control plane signs (BE-0110): the worker holds no
    # cloud credentials of its own. The URLs are signed against the lease, so they are asked for
    # before the post ends it.
    evidence_urls = (
        _sign_evidence(
            job_work,
            run_id,
            url=url,
            auth_token=auth_token,
            job_id=job_id,
            worker_id=worker_id,
            evidence_prefix=str(spec.get("evidence_prefix") or ""),
        )
        if run_id
        else {}
    )
    posted = _post_result(url, job_id, worker_id, result, auth_token)
    if on_posted is not None:
        on_posted()

    # The upload itself runs *after* the result is posted — heartbeats stop once the run returns,
    # so a slow upload must not delay the post and risk the lease being reclaimed. Best-effort and
    # time-bounded: a failure or stall warns and never affects the run.
    if run_id:
        _upload_evidence(job_work, run_id, urls=evidence_urls)

    # Say which way it went: a run that died on its first line ("No module named bajutsu")
    # otherwise looked exactly like a pass from this console.
    ending = "cancelled" if result.get("cancelled") else "ok" if result.get("ok") else "FAILED"
    note = "" if posted else "; result NOT delivered, the lease will lapse"
    typer.echo(f"  completed job {job_id} ({ending}){note}")


def _post_result(
    url: str, job_id: str, worker_id: str, result: dict[str, Any], auth_token: str | None
) -> bool:
    """Post a finished (or unstartable) job's result; True once the control plane accepted it.

    A transport error or 5xx is retried with a bounded backoff, since losing the verdict makes the
    server re-queue a job that already ran. Any other non-200 (a 409 for a lost lease included) is
    terminal, except that a 409 after a try that got no answer counts as delivered: that try most
    likely committed before its reply was lost. Never raises; a failure is logged and the lease is
    left to lapse.
    """
    body = {"job_id": job_id, "result": result, "worker_id": worker_id}
    failure = ""
    unanswered = False
    for attempt in range(_RESULT_ATTEMPTS):
        if attempt:
            time.sleep(_RESULT_RETRY_SECONDS * 2 ** (attempt - 1))
        try:
            code, resp = worker_http.post_json(
                f"{url}/api/worker/result",
                body,
                token=auth_token,
                timeout=_RESULT_TIMEOUT_SECONDS,
            )
        except (URLError, OSError) as e:
            failure = str(e)
            unanswered = True
            continue
        if code == 200 or (code == 409 and unanswered):
            return True
        unanswered = False
        failure = f"HTTP {code}: {str(resp)[:200]}"
        if code < 500:
            break
    _logger.warning("result post failed for job %s (%s)", job_id, failure)
    return False


def _post_decline(
    url: str, job_id: str, worker_id: str, declined: dict[str, Any], auth_token: str | None
) -> None:
    """Give back a job whose devices could not be borrowed (BE-0511).

    A post that keeps failing, a control plane without the route included, leaves the lease to
    lapse, which returns the job to the queue at the cost of a lease attempt.
    """
    reason = str(declined[_DECLINED])
    typer.echo(f"  declined job {job_id}: {reason}")
    request = {
        "worker_id": worker_id,
        "job_id": job_id,
        "reason": reason,
        "environment": declined["environment"],
    }
    failure = ""
    for attempt in range(_DECLINE_ATTEMPTS):
        if attempt:
            time.sleep(_DECLINE_RETRY_SECONDS)
        try:
            code, body = worker_http.post_json(
                f"{url}/api/worker/decline",
                request,
                token=auth_token,
                timeout=_DECLINE_TIMEOUT_SECONDS,
            )
        except (URLError, OSError) as e:
            failure = str(e)
            continue
        # A 409 after a try that got no answer means that try most likely declined the job already.
        if code == 200 or (code == 409 and failure):
            return
        failure = f"HTTP {code}: {body}"
        if code < 500:  # a refusal a retry cannot change, an older server's 404 included
            break
    _logger.warning(
        "could not decline job %s (%s); its lease will lapse, which spends one of its attempts",
        job_id,
        failure,
    )


def _lease_secret_env(lease: dict[str, Any]) -> dict[str, str]:
    """The environment variables the lease relayed from the org's stored secrets (BE-0449).

    Only string names and values are kept, so a malformed lease cannot put anything but text into
    the child's environment. An older control plane sends none, and the job then runs with the
    worker's own environment alone, as before.
    """
    raw = lease.get("secret_env")
    if not isinstance(raw, dict):
        return {}
    # A control plane is trusted to send values, never to rewrite how this worker's own processes
    # load and run, so a variable on the deny list is dropped whoever sent it.
    kept: dict[str, str] = {}
    for k, v in raw.items():
        if not (isinstance(k, str) and k and isinstance(v, str)):
            continue
        if unsafe_env_name(k):
            warn_unsafe_env_name(k, "the lease's secret_env")
            continue
        kept[k] = v
    return kept


def _override_urls(lease: dict[str, Any]) -> dict[str, str]:
    """The lease's signed override GETs (``binary_url`` / ``scenarios_url``), keyed by kind."""
    return {
        kind: url for kind in OVERRIDE_KINDS if isinstance(url := lease.get(f"{kind}_url"), str)
    }
