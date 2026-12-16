"""Report a run's step hashes straight to serve from a CI job that runs `bajutsu run` itself (BE-0581).

A dispatched worker relays the hashes its run prints. A CI job has no worker beside it, so the run
posts them under the machine session the job obtained from the OIDC exchange. Serve keeps them as
a second holder, and compares a run's manifest with them when the job later uploads the run.

Best effort and off the run's path: a post that fails for a transient reason is kept in order and
sent again at the next flush, because losing a restart marker would leave a retried scenario's
stale hashes and make the import refuse a sound run. A post serve refuses for good is dropped, and
a refused session ends the reporting. Nothing here reads a clock a step waits on or changes a verdict.
"""

from __future__ import annotations

import atexit
import http.client
import json
import logging
import os
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, Final
from urllib.parse import urlsplit

_logger = logging.getLogger(__name__)

# Where the job's serve is, and the machine session it got from the exchange. Both come from the
# environment, never an argument, so the session stays out of shell history and process listings.
SERVER_ENV: Final = "BAJUTSU_CHAIN_SERVER"
COOKIE_ENV: Final = "BAJUTSU_CHAIN_COOKIE"

CHAIN_PATH: Final = "/api/runs/chain"
_BATCH: Final = 200
_MAX_PENDING: Final = 20_000
_INTERVAL_S: Final = 2.0
_TIMEOUT_S: Final = 10.0


def _trim(pending: list[tuple[str, dict[str, Any]]]) -> None:
    """Cut the queue to its cap by dropping ordinary records, never a restart marker.

    An index nobody reported is not compared, while a lost marker leaves the last attempt's stale
    hashes and makes the import refuse a sound run.
    """
    while len(pending) > _MAX_PENDING:
        spare = next((i for i, (_, rec) in enumerate(pending) if rec["i"] >= 0), None)
        if spare is None:
            return
        del pending[spare]


class HttpChainReporter:
    """Queues the hashes of the runs a process executes and posts them to serve in order."""

    def __init__(self, server: str, cookie: str, *, interval: float = _INTERVAL_S) -> None:
        self._url = server.rstrip("/") + CHAIN_PATH
        self._cookie = cookie
        self._interval = interval
        self._lock = threading.Lock()
        self._flushing = threading.Lock()
        self._pending: list[tuple[str, dict[str, Any]]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._dead = False

    def bind(self, run_id: str) -> Callable[[str, int, str], None]:
        """The sender for the run *run_id*, which `ScenarioChainEmitter` calls for each record."""

        def send(key: str, index: int, digest: str) -> None:
            self._offer(run_id, {"key": key, "i": index, "h": digest})

        return send

    def _offer(self, run_id: str, record: dict[str, Any]) -> None:
        if self._dead:
            return
        with self._lock:
            self._pending.append((run_id, record))
            _trim(self._pending)
        self._ensure_thread()

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        atexit.register(self.close)

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.flush()
            except Exception:  # noqa: BLE001  # the background reporter must outlive one failed flush
                # An error `_post` does not name must not end the reporting for the process.
                _logger.warning("could not post step hashes", exc_info=True)

    def close(self) -> None:
        """Stop the background flushes and post what is still queued."""
        self._stop.set()
        self.flush()

    def flush(self) -> None:
        """Post every queued record, in order, one run at a time."""
        with self._flushing:
            with self._lock:
                batch, self._pending = self._pending, []
            index = 0
            while index < len(batch) and not self._dead:
                run_id = batch[index][0]
                end = index
                while end < len(batch) and batch[end][0] == run_id and end - index < _BATCH:
                    end += 1
                if not self._post(run_id, [rec for _, rec in batch[index:end]]):
                    # A transient failure: keep this batch and the rest in order for the next flush,
                    # because a lost restart marker would leave a retried scenario's stale hashes.
                    self._requeue(batch[index:])
                    return
                index = end

    def _requeue(self, batch: list[tuple[str, dict[str, Any]]]) -> None:
        with self._lock:
            self._pending = [*batch, *self._pending]
            _trim(self._pending)

    def _post(self, run_id: str, records: list[dict[str, Any]]) -> bool:
        """Whether the batch is settled: taken, or refused for good. False means try it again."""
        body = json.dumps({"runId": run_id, "records": records}).encode()
        request = urllib.request.Request(  # noqa: S310 - scheme checked in `from_env`
            self._url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "Cookie": self._cookie},
        )
        try:
            with urllib.request.urlopen(request, timeout=_TIMEOUT_S):  # noqa: S310
                return True
        except urllib.error.HTTPError as e:
            _logger.warning("serve did not take %d step hashes (HTTP %s)", len(records), e.code)
            if e.code in (401, 403, 404, 405):
                # The session expired or serve lacks the route: later posts would meet the same answer.
                self._dead = True
                return True
            return e.code < 500 and e.code not in (408, 429)
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            _logger.warning("could not post %d step hashes: %s", len(records), e)
            return False
        except ValueError as e:
            _logger.warning("could not post %d step hashes: %s", len(records), e)
        return True


def from_env() -> HttpChainReporter | None:
    """The reporter a CI job asks for through `SERVER_ENV` and `COOKIE_ENV`, else None."""
    server = os.environ.get(SERVER_ENV, "").strip()
    cookie = os.environ.get(COOKIE_ENV, "").strip()
    if not server or not cookie:
        return None
    if urlsplit(server).scheme not in ("http", "https"):
        _logger.warning("$%s is not an http(s) URL, so step hashes are not reported", SERVER_ENV)
        return None
    return HttpChainReporter(server, cookie)
