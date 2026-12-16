"""The `parallel` step: send its `http` children at the same time and judge the statuses (BE-0522).

Not a registered handler: the run loop calls it directly, as it does for `sleep`, because it needs
the run's clock and cancel source.
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from dataclasses import dataclass
from urllib.request import Request

from bajutsu.common.cancellation import CancelSource, RunCancelled
from bajutsu.common.orchestrator.actions.handlers.http import (
    _REQUEST_TIMEOUT,
    _fetch,
    _HttpError,
    _prepare,
    _store_response,
)
from bajutsu.common.orchestrator.types import Clock, ParallelExchange
from bajutsu.common.scenario import HttpRequest, Parallel

_logger = logging.getLogger("bajutsu.common.orchestrator.actions.handlers.parallel")

# How long one wait on an unfinished request lasts before the cancel source is read again.
_JOIN_SLICE = 0.1


def _log_failure(position: int, cause: BaseException) -> None:
    # The class alone: it tells a refused connection from a runner bug, while the message and the
    # traceback can quote a URL or a header value.
    _logger.warning("parallel: child %d raised %s", position, type(cause).__name__)


@dataclass
class _Result:
    exchange: ParallelExchange
    body: str = ""


def _send_one(
    req: Request, result: _Result, gate: threading.Event, released: list[float], clock: Clock
) -> None:
    gate.wait()
    exchange = result.exchange
    started = clock.now()
    exchange.start_offset_s = started - released[0]
    try:
        exchange.status, result.body = _fetch(req, _REQUEST_TIMEOUT)
    except _HttpError as e:
        _log_failure(exchange.position, e.__cause__ or e)
        exchange.error = e.kind
    except Exception as e:  # noqa: BLE001  # an escape would only print from the thread, quoting its message
        _log_failure(exchange.position, e)
        exchange.error = "request error"
    exchange.duration_s = clock.now() - started


def _failure(exchanges: list[ParallelExchange], expected: dict[int, int] | None) -> str:
    """Why the step failed, or an empty string. Names statuses and error kinds only."""
    counts = Counter(e.status for e in exchanges if e.status is not None)
    if any(e.status is None for e in exchanges):
        why = "a request got no response"
    elif expected is not None and dict(counts) != expected:
        wanted = ", ".join(f"{status}: {n}" for status, n in sorted(expected.items()))
        why = f"statuses did not match statusCounts ({wanted})"
    else:
        return ""
    children = ", ".join(
        f"child {e.position}: {e.status if e.status is not None else e.error}" for e in exchanges
    )
    responses = ", ".join(f"{status}: {n}" for status, n in sorted(counts.items())) or "none"
    return f"parallel: {why}; {children}; responses by status: {responses}"


def _store_result(http: HttpRequest, result: _Result, bindings: dict[str, str] | None) -> None:
    if result.exchange.status is not None:
        _store_response(http, result.exchange.status, result.body, bindings)
    elif bindings is not None:
        # Unset, not stale: an earlier iteration's value would send a cleanup after the wrong record.
        for name in (http.save_body, http.save_status):
            if name is not None:
                bindings.pop(f"vars.{name}", None)


def _do_parallel(
    parallel: Parallel,
    bindings: dict[str, str] | None,
    clock: Clock,
    cancelled: CancelSource,
    exchanges: list[ParallelExchange],
) -> str:
    """Release every child through one start gate, wait for all, then store and judge the results.

    Variables are stored in the order the scenario lists the children, pass or fail, so a
    `cleanup` rule can delete what the race created and no value depends on which request won.

    Args:
        exchanges: Receives one record per child once every request has finished.

    Returns:
        The failure reason, or an empty string when the step passes.

    Raises:
        RunCancelled: The run was cancelled. No variable is stored and no request is recorded, for
            an answered child too; requests in flight run out on their daemon threads.
    """
    if cancelled():
        raise RunCancelled
    gate = threading.Event()
    results = [_Result(ParallelExchange(position=i)) for i in range(1, len(parallel.steps) + 1)]
    prepared: list[tuple[Request, _Result]] = []
    for child, result in zip(parallel.steps, results, strict=True):
        assert child.http is not None
        try:
            prepared.append((_prepare(child.http), result))
        except _HttpError as e:
            _log_failure(result.exchange.position, e)
            result.exchange.error = e.kind
        except ValueError as e:  # urllib rejects a malformed URL while building the request
            _log_failure(result.exchange.position, e)
            result.exchange.error = "request error"
    released: list[float] = []  # filled just before the gate opens, so no child reads it early
    # Daemon threads, so neither a cancel nor the interpreter's exit waits out a request.
    threads = [
        threading.Thread(
            target=_send_one,
            args=(req, result, gate, released, clock),
            name=f"bajutsu-parallel-http-{result.exchange.position}",
            daemon=True,
        )
        for req, result in prepared
    ]
    for thread in threads:
        thread.start()
    # Read after every thread has started, so no offset carries the cost of starting them.
    released.append(clock.now())
    gate.set()
    for thread in threads:
        while thread.is_alive():
            if cancelled():
                raise RunCancelled
            thread.join(_JOIN_SLICE)
    # Again after the join: requests that all answered at once never entered the loop above.
    if cancelled():
        raise RunCancelled
    for child, result in zip(parallel.steps, results, strict=True):
        assert child.http is not None
        _store_result(child.http, result, bindings)
    exchanges.extend(r.exchange for r in results)
    return _failure([r.exchange for r in results], parallel.status_counts)
