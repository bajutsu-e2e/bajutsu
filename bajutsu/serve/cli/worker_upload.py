"""Uploading a run's output through presigned URLs, so the worker holds no cloud credentials."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import typer

from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR
from bajutsu.common.run_meta.object_store import content_type_for
from bajutsu.serve.cli import worker_http
from bajutsu.serve.cli.worker_http import _UPLOAD_HTTP_TIMEOUT, _UploadRedirectedError
from bajutsu.serve.cli.worker_workspace import _download_baselines

_logger = logging.getLogger("bajutsu.worker")


# Asking for evidence URLs comes out of that same window, ahead of the post. It is best-effort, so a
# stall costs seconds rather than a share of the lease.
_EVIDENCE_SIGN_TIMEOUT = 10.0


def _evidence_files(run_dir: Path) -> list[str]:
    """Relative POSIX paths of every real file under *run_dir* (the keys an upload endpoint signs).

    Shared by the artifact and evidence uploads. Symlinks and non-files are skipped, and each
    resolved path must stay under the run dir, so nothing outside the tree is offered for upload.
    """
    base = run_dir.resolve()
    files: list[str] = []
    for path in sorted(run_dir.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        resolved = path.resolve()
        if not resolved.is_relative_to(base):
            continue
        files.append(resolved.relative_to(base).as_posix())
    return files


def _request_upload_urls(
    url: str,
    endpoint: str,
    body: dict[str, Any],
    auth_token: str | None,
    *,
    timeout: float = _UPLOAD_HTTP_TIMEOUT,
) -> dict[str, Any]:
    """Ask the control plane for a presigned PUT URL per file (BE-0110 evidence, BE-0160 artifacts).

    Returns the ``{rel: url}`` mapping. Raises on a transport/HTTP error or a malformed response, so
    the caller decides whether to swallow it (evidence, uploaded after the verdict) or fail the run
    (artifacts). An empty mapping means the destination isn't configured — nothing to upload.
    """
    code, resp = worker_http.post_json(f"{url}{endpoint}", body, token=auth_token, timeout=timeout)
    if code != 200:
        raise RuntimeError(f"{endpoint} returned {code}")
    urls = resp.get("urls")
    if not isinstance(urls, dict):
        raise RuntimeError(f"{endpoint} returned an unexpected response shape")  # noqa: TRY004  # invalid external payload, not a caller type error
    return urls


def _put_tree_files(run_dir: Path, urls: dict[str, Any], *, best_effort: bool) -> int:
    """PUT each ``rel -> presigned url`` file under *run_dir*, returning how many uploaded.

    Each returned key is confined under *run_dir* and required to be a string URL, so a malformed or
    hostile response can't read files outside the tree. With *best_effort* a bad entry or a failed
    PUT is logged and skipped (evidence, already past the verdict); otherwise it raises — a report
    artifact the control plane can't serve must fail the run loudly, not vanish (BE-0160).
    """
    base = run_dir.resolve()
    uploaded = 0
    for rel, put_url in urls.items():
        # Require a string key + URL and confine the key under the run dir, so a malformed or hostile
        # response can neither crash the loop (a non-string key would blow up the path-join) nor read
        # a file outside the tree. Check the types before the join so a bad key hits this guard.
        ok = isinstance(rel, str) and isinstance(put_url, str)
        src = (run_dir / rel).resolve() if ok else base
        if not ok or not src.is_relative_to(base):
            if not best_effort:
                raise RuntimeError(f"unexpected upload entry {rel!r}")
            _logger.warning("skipping unexpected upload entry %r under %s", rel, run_dir)
            continue
        try:
            worker_http.put_file(put_url, src, content_type_for(rel), timeout=_UPLOAD_HTTP_TIMEOUT)
        except _UploadRedirectedError as e:
            if not best_effort:
                raise
            _logger.warning("upload failed for %s: %s", rel, e.reason)
        except Exception:
            if not best_effort:
                raise
            _logger.warning("upload failed for %s", rel)
        else:
            uploaded += 1
    return uploaded


class PresignedWorkerIO:
    """The worker's object I/O over the control plane's presigned URLs (BE-0160), the `WorkerIO` seam.

    Holds no cloud credentials — only the control-plane URL, the operator token, the leased job id,
    and the signed baseline GET URLs the lease returned. The org is fixed server-side from the leased
    job, so this can never touch another tenant's prefix. Uploads fail loudly (they feed the report),
    unlike the best-effort post-verdict evidence upload.
    """

    def __init__(
        self, *, url: str, auth_token: str | None, job_id: str, worker_id: str, baseline_urls: Any
    ) -> None:
        self._url = url
        self._token = auth_token
        self._job_id = job_id
        self._worker_id = worker_id
        self._baseline_urls = baseline_urls if isinstance(baseline_urls, dict) else {}

    def download_baselines(self, work: Path) -> None:
        _download_baselines(work, self._baseline_urls)

    def upload_run(self, work: Path, run_id: str) -> None:
        run_dir = work / DEFAULT_RUNS_DIR / run_id
        if not run_dir.is_dir():
            return
        files = _evidence_files(run_dir)
        if not files:
            return
        urls = _request_upload_urls(
            self._url,
            "/api/worker/artifact-urls",
            {
                "job_id": self._job_id,
                "worker_id": self._worker_id,
                "run_id": run_id,
                "files": files,
            },
            self._token,
        )
        _put_tree_files(run_dir, urls, best_effort=False)

    def save_scenario(self, work: Path, out_path: str, app: str, ref: str) -> None:
        src = (work / out_path).resolve()
        # Confine to the workspace: a crafted spec with an absolute / `..` out_path must not read &
        # upload a host file outside it (the control plane never builds such a path).
        if work.resolve() not in src.parents:
            return
        # A `record` job that reached here was expected to author a scenario; if the file is missing,
        # fail loudly rather than report success having persisted nothing (BE-0160 / fail loud).
        if not src.is_file():
            raise RuntimeError(f"record job authored no scenario at {out_path!r}")
        code, resp = worker_http.post_json(
            f"{self._url}/api/worker/scenario-url",
            {"job_id": self._job_id, "worker_id": self._worker_id, "app": app, "ref": ref},
            token=self._token,
            timeout=_UPLOAD_HTTP_TIMEOUT,
        )
        if code != 200:
            raise RuntimeError(f"scenario-url returned {code}")
        put_url = resp.get("url")
        if not isinstance(put_url, str):
            raise RuntimeError("scenario-url returned no URL")  # noqa: TRY004  # invalid external payload, not a caller type error
        worker_http.put_file(put_url, src, content_type_for(ref), timeout=_UPLOAD_HTTP_TIMEOUT)


def _sign_evidence(
    work: Path,
    run_id: str,
    *,
    url: str,
    auth_token: str | None,
    job_id: str,
    worker_id: str,
    evidence_prefix: str,
) -> dict[str, Any]:
    """Ask the control plane for a presigned PUT URL per file of this run's evidence.

    Asked while this worker still holds the job's lease, which the endpoint requires, so before the
    result post ends it. Best-effort (BE-0110): a failure is logged and nothing is uploaded, and the
    call is bounded tightly, since heartbeats have stopped and the result is still to be posted. When
    no evidence store is configured the endpoint returns no URLs.
    """
    run_dir = work / DEFAULT_RUNS_DIR / run_id
    if not run_dir.is_dir():
        return {}
    files = _evidence_files(run_dir)
    if not files:
        return {}
    try:
        return _request_upload_urls(
            url,
            f"/api/runs/{run_id}/upload-urls",
            # Sent for an older control plane, which still reads the prefix from the body; a
            # current one takes it from the leased job and ignores this.
            {
                "job_id": job_id,
                "worker_id": worker_id,
                "files": files,
                "evidence_prefix": evidence_prefix,
            },
            auth_token,
            timeout=_EVIDENCE_SIGN_TIMEOUT,
        )
    except Exception as e:  # noqa: BLE001  # evidence upload is best effort, never the verdict
        _logger.warning("evidence upload-urls failed for run %s: %s", run_id, e)
        return {}


def _upload_evidence(work: Path, run_id: str, *, urls: dict[str, Any]) -> None:
    """Upload this run's tree to the URLs `_sign_evidence` got.

    Best-effort by design (BE-0110): the run's result is already posted, so any failure here is
    logged and dropped, never raised, and every PUT is time-bounded so a stall can't strand the
    worker.
    """
    uploaded = _put_tree_files(work / DEFAULT_RUNS_DIR / run_id, urls, best_effort=True)
    if uploaded:
        typer.echo(f"  uploaded {uploaded} evidence file(s) for run {run_id}")
