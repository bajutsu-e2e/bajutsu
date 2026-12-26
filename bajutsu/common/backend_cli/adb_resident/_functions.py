"""Install, start, and read from the resident server, and narrow its hierarchy dumps."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import json
import math
import os
import select
import subprocess
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Generator
from pathlib import Path
from typing import TYPE_CHECKING

from bajutsu.common.drivers.adb import (
    ActOutcome,
    ActRequest,
    AdbActUncertain,
    AdbActUnsupported,
    AdbGestureRejected,
    AdbKeysDeclined,
    AdbPickerRefused,
    AdbResidentError,
    AdbResidentTimeout,
    AdbResidentUnauthenticated,
    AdbResidentUnreachable,
    HeadsUpBanner,
    HierarchyRead,
    heads_up_banner,
    slice_hierarchy_root,
)
from bajutsu.common.drivers.base import RenderGrid
from bajutsu.common.evidence.network import _hmac_auth

from ._process import _Process
from ._shared import _SERVER_APK, _TEST_APK, logger
from .budgets import (
    ACTION_TIMEOUT_S,
    KEY_TIMEOUT_S_PER_CHAR,
    PICKER_TIMEOUT_S,
    READ_TIMEOUT_S,
    WAIT_BUDGET_MS,
)

if TYPE_CHECKING:
    from .keepalive import Keepalive

# The response header the resident server stamps `GET /source` with: the device-clock time
# (`SystemClock.uptimeMillis`) of the most recent accessibility event it had observed (BE-0332 Unit 3).
# Carried in a header so the XML body stays byte-identical to `uiautomator dump`'s, keeping
# `parse_hierarchy` and `narrowed_root` unchanged.
_READ_MARK_HEADER = "X-Bajutsu-Read-Mark"

# The response header carrying each opted-in view's own `View.getZ()` (BE-0355 Unit 3), in the same
# header rather than the body and for the same reason as the mark above. Its value is
# `<key>=<z>` pairs joined by `;`, where the key names the node by what the host can recompute from
# the `<node>` it is reading — see `adb.py`'s `_native_z_key`. Absent on a server that does not
# report it and on an app that opted no view in.
_NATIVE_Z_HEADER = "X-Bajutsu-Native-Z"

# The response header saying whether the server's settle closed on the tree it returns (BE-0505),
# `true` or `false`, on `GET /source` and on a confirmed `POST /act`. An older server sends none.
_SETTLED_HEADER = "X-Bajutsu-Settled"

# Beside a `false` settle header, where that unsettled tree moved (BE-0573): `l,t,r,b` rectangles in
# device pixels, joined by `;`. The server omits it whenever the list could be incomplete.
_UNSETTLED_FRAMES_HEADER = "X-Bajutsu-Unsettled-Frames"

# The response header `POST /act` stamps when an accessibility event postdated the injection it just
# made (BE-0339 Unit 5), carrying that event's device-clock time. Absent when the device saw none
# within its budget — and absent from an older server that never waited at all — so its presence, and
# nothing else, is what tells the driver the tree has already caught up with the gesture.
_ACT_PUBLISH_HEADER = "X-Bajutsu-Act-Publish"

# The status the resident server answers when the identity the host sent no longer names the same
# number of nodes on its own dump: the screen moved between the two resolves, so nothing was injected.
_STALE_STATUS = 409

# What the resident server answers a request it could not authenticate, before any handler runs
# (its `401 Unauthorized`): nothing was read and nothing was injected.
_UNAUTHENTICATED_STATUS = 401

# What an older resident server answers for a path it does not serve. Permanent for the lease, unlike a
# socket fault, so the driver latches it instead of probing again on every gesture.
_NO_ENDPOINT_STATUS = 404
# The shape and capture time of a `/render-grid` reply (BE-0547 unit 3).
_GRID_COLUMNS_HEADER = "X-Bajutsu-Grid-Columns"
_GRID_ROWS_HEADER = "X-Bajutsu-Grid-Rows"
_GRID_CAPTURED_AT_HEADER = "X-Bajutsu-Grid-Captured-At"
# What the server answers when the platform rejected an injected event (its `INJECT_FAILED_STATUS`).
_INJECT_FAILED_STATUS = 500

# What `/setPickerValue` answers when it will not, or cannot, land the wheel (BE-0480). The body leads
# with one of `_PICKER_REFUSALS` ahead of a colon, kept in step with the server's reason tokens.
# `/keys` injected nothing because the focused node is not editable (BE-0548).
_NOT_EDITABLE_STATUS = 412
_REFUSED_STATUS = 422
_PICKER_REFUSALS = frozenset(
    {
        "not-a-picker-wheel",
        "picker-value-absent",
        "picker-walk-exhausted",
        "picker-immovable",
        "picker-wheel-ambiguous",
    }
)

# SystemUI owns the status and navigation bars — separate windows that `dumpWindowHierarchy` traverses
# but the platform `uiautomator dump` (active window only) omits. Dropping them is a uniform
# system-chrome filter, not per-app config, so the resident dump yields the same Elements as the dump
# path (prime directive 3, app-agnostic).
_SYSTEM_DECOR_PACKAGES = frozenset({"com.android.systemui"})


# Which one-shot warnings this process has already given. A garbled reply repeats on every gesture,
# so the first is the diagnosis and the rest are noise. Per process rather than per lease — unlike
# `AdbDriver`'s own `_mark_warned` / `_clock_warned` / `_act_warned`, which are per driver — because
# what this reports is a property of the device server's build, not of one lease: a server that
# garbles a reply garbles it for every lease it serves, and repeating the diagnosis per lease of a
# long `serve` session would say nothing new.
_warned: set[str] = set()


def narrowed_root(xml: str) -> tuple[ET.Element | None, bool, HeadsUpBanner | None]:
    """Parse `xml` once and drop its system-decor windows; the tree, whether any were dropped, and
    the heads-up notification those windows showed.

    `dumpWindowHierarchy` emits one top-level `<node>` per window; `uiautomator dump` scopes to the
    active window. Removing the SystemUI status/navigation-bar windows reconciles the two so
    `parse_hierarchy` produces identical Elements. A tree with no system window (the active-window dump
    itself) comes back untouched with False, and unparseable input yields `(None, False, None)` so
    the driver's existing empty-tree handling still applies.

    The heads-up notification is read from those same windows before they go (BE-0496): the read
    already carries them, so the banner guard costs no second read and no endpoint of its own. The
    app's elements stay exactly what they were.

    The tree, not a string: the parse this had to do to strip a window is the same parse the driver
    would otherwise repeat on the string it produced, so handing the tree over is what removes the
    host's second pass over every read (BE-0407 unit 23).

    Scope: this drops only SystemUI decor. The Android e2e lane (BE-0208) exercises the resident path
    across the showcase scenarios, including one that raises the IME (`search`); the `permission`
    scenario does not exercise this — Android pre-grants the permission
    (`demos/showcase/scenarios/permission.yaml`), so no dialog ever appears there. A permission-dialog
    window leaking past this filter is therefore not yet caught by CI; broadening the filter for that
    case is still a design decision deferred rather than guessed at here.
    """
    root = slice_hierarchy_root(xml)
    if root is None:
        return None, False, None
    decor = [window for window in root if window.get("package") in _SYSTEM_DECOR_PACKAGES]
    banner = heads_up_banner(root) if decor else None
    for window in decor:
        root.remove(window)
    return root, bool(decor), banner


def _is_stale(conn: http.client.HTTPConnection) -> bool:
    """Whether `conn` is unfit to carry another request — the peer closed it, or bytes are waiting.

    A zero-timeout `select` answers that *before* any byte of the next request is sent, so the
    ordinary idle close reconnects cleanly instead of surfacing as a half-sent request whose
    delivery is ambiguous — the distinction `act` cannot afford to guess through, since a re-sent
    gesture is a second touch.
    """
    sock = conn.sock
    if sock is None:
        return True
    try:
        readable, _, _ = select.select([sock], [], [], 0)
        # Readable at all, not just readable-and-closed. On a correctly drained idle connection
        # there is nothing to read, so bytes waiting *before* a request goes out mean the two ends
        # disagree about where the last reply ended — and reusing the socket would let the next
        # `getresponse()` parse those bytes as this request's answer.
        return bool(readable)
    except (OSError, ValueError):
        # `ValueError` is the already-closed socket: its descriptor is -1, which `select` refuses
        # outright rather than reporting as unreadable. Either way the answer is the same one this
        # guard exists to give — reconnect, because writing onto a socket whose state cannot be
        # established is exactly the ambiguity a gesture must not be sent through.
        return True


@contextlib.contextmanager
def _channel(
    host_port: int, keepalive: Keepalive | None, timeout: float
) -> Generator[http.client.HTTPConnection]:
    """The connection one call should use, kept or one-shot, retired correctly either way.

    A `keepalive` is retired on any exception and kept on a clean return — including a return down a
    branch that read a non-200 and chose not to raise, which is a complete exchange leaving the
    connection perfectly good (`fetch_clock`'s non-200 and `act`'s `409`). Without one, the
    connection is closed on the way out exactly as it was before this unit.

    Getting the connection can itself fail, and that failure is converted here rather than left to
    each caller. Before the connection was kept, `HTTPConnection` connected lazily inside
    `request()`, so a refused connect surfaced inside the caller's own `try` and became an
    `AdbResidentError`; connecting eagerly moved it outside. `act` is the caller that noticed — a
    raw `OSError` escaped it, escaped `_device_act`'s three-exception catch, and failed the step
    on the one fault class that is provably safe to fall back from, since nothing had been sent.
    """
    if keepalive is None:
        conn = http.client.HTTPConnection("127.0.0.1", host_port, timeout=timeout)
        try:
            yield conn
        finally:
            conn.close()
        return
    try:
        conn = keepalive.connection(host_port, timeout)
    except TimeoutError as exc:
        keepalive.discard()
        raise AdbResidentTimeout(f"resident channel timed out on port {host_port}: {exc}") from exc
    except (OSError, http.client.HTTPException) as exc:
        keepalive.discard()
        raise AdbResidentError(f"resident channel unreachable on port {host_port}: {exc}") from exc
    try:
        yield conn
    except BaseException:
        keepalive.discard()
        raise
    keepalive.succeeded()


def resident_authorization(token: str, method: str, target: str, body: bytes, nonce: str) -> str:
    """The `Authorization` value for one resident-server request.

    The collector's signed scheme (BE-0459), over the whole request target rather than its path
    alone: here the query is the command — which node, which gesture — so it is what must be signed.
    """
    signature = _hmac_auth.sign_request(
        token, method, target, nonce, hashlib.sha256(body).hexdigest()
    )
    return f"{_hmac_auth.SCHEME} nonce={nonce}, signature={signature}"


def _send(
    conn: http.client.HTTPConnection,
    token: str | None,
    method: str,
    target: str,
    body: bytes | None = None,
) -> str | None:
    """Send one request, signed when the caller holds a token; the nonce its answer must carry.

    The token itself never crosses the socket, so a process that took the device port ahead of the
    server learns nothing it could present to the real one. None of either means a caller with no
    launch of its own to authenticate against, which a real server refuses.
    """
    if token is None:
        conn.request(method, target, body=body)
        return None
    nonce = _hmac_auth.new_nonce()
    headers = {"Authorization": resident_authorization(token, method, target, body or b"", nonce)}
    conn.request(method, target, body=body, headers=headers)
    return nonce


def _require_signed(
    token: str | None,
    nonce: str | None,
    resp: http.client.HTTPResponse,
    raw: bytes,
    host_port: int,
) -> None:
    """Refuse an answer that does not carry this launch's signature over this request's nonce.

    Loopback on a device is shared by every app on it, so whatever answers the forwarded port has to
    prove it is the server this run started before anything it says is read.
    """
    if token is None or nonce is None:
        return
    presented = resp.getheader(_hmac_auth.ANSWER_HEADER)
    expected = _hmac_auth.sign_answer(token, nonce, resp.status, raw)
    if presented is None or not _hmac_auth.signatures_match(expected, presented):
        raise AdbResidentUnauthenticated(
            f"the answer on resident port {host_port} (HTTP {resp.status}) is not signed by the "
            "server this run started; another process may hold the device port"
        )


def _require_signed_after_acting(
    token: str | None,
    nonce: str | None,
    resp: http.client.HTTPResponse,
    raw: bytes,
    host_port: int,
) -> None:
    """`_require_signed` for a request that actuates, whose unproven answer is "may have landed".

    The request went out and the device injects before it answers. An answer this run cannot vouch
    for therefore says nothing about whether the gesture happened, and the plain channel fault would
    tell the driver it is safe to actuate again on coordinates.

    A `401` is the exception and stays that channel fault. The server refuses an unsigned request
    ahead of every handler, and anything else answering is not the server that could have injected,
    so nothing landed and reporting the gesture as possibly done would pass a tap that never was.
    """
    try:
        _require_signed(token, nonce, resp, raw, host_port)
    except AdbResidentUnauthenticated as exc:
        if resp.status == _UNAUTHENTICATED_STATUS:
            raise
        raise AdbActUncertain(str(exc)) from exc


# Set to `traverse` to have the resident server read the element tree by walking the accessibility
# nodes instead of calling `UiDevice.dumpWindowHierarchy` (BE-0537). An environment variable rather
# than a `targets.<name>` setting: it is an A/B switch for benchmarking and for maintainers, and the
# dump path it falls back to is slated for removal.
TREE_READ_ENV = "BAJUTSU_ADB_TREE_READ"


def _tree_read_param() -> str | None:
    """`traverse` when the opt-in asks for the direct tree read, else None (the server's own default)."""
    return "traverse" if os.environ.get(TREE_READ_ENV) == "traverse" else None


# Set to `0` to cut every idle wait of a tree read to nothing (BE-0537 unit 1). A diagnostic only:
# paired with the default dump it separates what the waits cost from what the walk costs, and it
# is the one setting that has no place in a run's own configuration.
IDLE_WAIT_ENV = "BAJUTSU_ADB_IDLE_WAIT"


def _idle_wait_param() -> str | None:
    """`0` when the diagnostic asks for no idle waits, else None (the server's own cap)."""
    return "0" if os.environ.get(IDLE_WAIT_ENV) == "0" else None


def fetch_source(
    host_port: int,
    since: float | None = None,
    *,
    timeout: float = READ_TIMEOUT_S,
    native_z: bool = False,
    keepalive: Keepalive | None = None,
    token: str | None = None,
) -> HierarchyRead:
    """GET the resident server's current hierarchy over the forwarded loopback host port.

    Returns the XML plus its read mark (BE-0332 Unit 3): the `X-Bajutsu-Read-Mark` header carries the
    device-clock time of the most recent accessibility event the reader had seen, so the driver can
    trust a read only once it postdates the gesture. A response without the header (an older server)
    yields a None mark, and the driver's barrier falls back to its wall-clock budget — never a failure.

    Args:
        since: The device-clock mark the read must postdate (BE-0332 Unit 4). When given, it rides on
            the request as `?since=`, and the resident server blocks until an accessibility event
            postdates it before dumping once — collapsing the host's re-poll into one round trip. None
            (a read with no gesture pending) requests the current hierarchy with no wait.
        native_z: Ask the device to measure each opted-in view's own `View.getZ()` (BE-0355). Off by
            default because the walk that answers it covers every node on every read and returns
            nothing at all for an app that opted no view in (BE-0407 unit 18); a target turns it on
            in its own config.
        keepalive: The lease's reused connection, when there is one.
        token: The secret this launch handed its server. With it the request is signed and the
            answer must be; without it neither, which only a stand-in server accepts.

    Raises:
        AdbResidentTimeout: no answer inside `timeout`; the server may still be working on the request.
        AdbResidentUnauthenticated: the answer is not signed by this launch's server.
        AdbResidentError: the channel could not be reached or did not answer 200 — an infrastructure
            failure the driver catches to fall back to `uiautomator dump`, never a test outcome.
    """
    query: dict[str, float | str] = {"budgetMs": WAIT_BUDGET_MS}
    if since is not None:
        query["since"] = since
    if native_z:
        query["nativeZ"] = 1
    if (read := _tree_read_param()) is not None:
        query["read"] = read
    if (idle := _idle_wait_param()) is not None:
        query["idle"] = idle
    path = f"/source?{urllib.parse.urlencode(query)}"
    try:
        with _channel(host_port, keepalive, timeout) as conn:
            nonce = _send(conn, token, "GET", path)
            resp = conn.getresponse()
            body = resp.read()
            _require_signed(token, nonce, resp, body, host_port)
            if resp.status != 200:
                raise AdbResidentError(f"resident server returned HTTP {resp.status}")
            # An absent or malformed mark here degrades the driver's barrier to its wall-clock budget
            # rather than failing the read: the mark only ever tightens the wait.
            mark = _parse_mark(resp.getheader(_READ_MARK_HEADER))
            measured_z = _parse_native_z(resp.getheader(_NATIVE_Z_HEADER))
            settled = _parse_settled(resp.getheader(_SETTLED_HEADER))
            moved = _parse_unsettled_frames(resp.getheader(_UNSETTLED_FRAMES_HEADER), settled)
            # A truncated/garbled body (a mid-write device server) must degrade to the dump fallback,
            # not escape past the driver's AdbResidentError-only catch — whether it surfaces as a
            # UnicodeDecodeError (garbled bytes) or an http.client.HTTPException (IncompleteRead from
            # a short body, BadStatusLine/UnknownProtocol from a malformed status line).
            return HierarchyRead(
                body.decode("utf-8"),
                mark,
                native_z=measured_z,
                settled=settled,
                unsettled_frames=moved,
            )
    except TimeoutError as exc:
        raise AdbResidentTimeout(f"resident channel timed out on port {host_port}: {exc}") from exc
    except (OSError, UnicodeDecodeError, http.client.HTTPException) as exc:
        raise AdbResidentError(f"resident channel unreachable on port {host_port}: {exc}") from exc


def act(
    host_port: int,
    request: ActRequest,
    *,
    timeout: float = ACTION_TIMEOUT_S,
    keepalive: Keepalive | None = None,
    token: str | None = None,
    want_tree: bool = True,
) -> ActOutcome:
    """Ask the resident server to perform one gesture on an element the host already resolved.

    The element crosses as its four accessibility fields plus its ordinal among the nodes sharing them,
    never as a coordinate: the device re-finds it in a dump of its own and reads the bounds microseconds
    before injecting, closing the window in which a settling screen moves out from under a coordinate
    the host computed a round trip earlier.

    Returns:
        The device's answer: `acted` False for a `409` — the identity no longer names the same nodes
        there, so the host must re-resolve rather than let a coordinate be guessed — and, when the
        gesture landed, whether an accessibility event postdated it before the server replied
        (`_ACT_PUBLISH_HEADER`). A server that never sends that header reports no confirmation, which
        is what leaves the driver's read-lag barrier armed exactly as it was. A confirmed gesture also
        carries the tree the device dumped after that publish (`read`), which is the host's next read
        already answered (BE-0407 unit 19) — unless `want_tree` is False, which tells the device not
        to take that dump at all, or the dump it took failed.

    Raises:
        AdbActUncertain: the request went out but its reply was lost or unsigned, so the gesture may
            have landed.
        AdbGestureRejected: the platform rejected the injection (`500`). The injector's `false` also
            covers a multi-step gesture that failed partway (a double tap's second tap, a tap whose
            UP was lost) and an injection timeout that dispatches afterwards, so part of it may have
            landed.
        AdbResidentError: the channel could not be reached, or answered anything else — including the
            `404` an older server without the endpoint returns. The driver degrades to its coordinate
            actuators, so a device that cannot serve this is never worse off than before.
    """
    fields = {
        "budgetMs": str(WAIT_BUDGET_MS),
        "tree": "1" if want_tree else "0",
        "kind": request.kind,
        "index": str(request.index),
        "count": str(request.count),
        "rid": request.identity[0],
        "desc": request.identity[1],
        "text": request.identity[2],
        "cls": request.identity[3],
    }
    if request.duration_ms is not None:
        fields["durationMs"] = str(request.duration_ms)
        # The server holds the press before it can answer, so the hold is not part of its budget.
        timeout += request.duration_ms / 1000
    if request.since is not None:
        fields["since"] = str(request.since)
    if (read := _tree_read_param()) is not None:
        fields["read"] = read
    if (idle := _idle_wait_param()) is not None:
        fields["idle"] = idle
    # A longer timeout than a read: the server honors the `since` mark and settles before it injects,
    # and a press-and-hold then holds for its own duration on top of that.
    with _channel(host_port, keepalive, timeout) as conn:
        try:
            nonce = _send(conn, token, "POST", "/act?" + urllib.parse.urlencode(fields))
        except (OSError, http.client.HTTPException) as exc:
            # Nothing left the host, so nothing was injected: the caller may safely take the
            # coordinate path. This is the only fault where that is safe.
            raise AdbResidentError(
                f"resident actuation unreachable on port {host_port}: {exc}"
            ) from exc
        try:
            resp = conn.getresponse()
            raw = resp.read()
        except (OSError, http.client.HTTPException) as exc:
            # The request went out, and the device injects before it answers, so the gesture may
            # already have happened. Re-actuating on the coordinate path would be a second touch.
            raise AdbActUncertain(
                f"resident actuation was sent but its reply was lost on port {host_port}: {exc}"
            ) from exc
        _require_signed_after_acting(token, nonce, resp, raw, host_port)
        body = raw.decode("utf-8", "replace").strip()
        if resp.status == _STALE_STATUS:
            logger.debug("resident actuation reported the target moved: %s", body)
            return ActOutcome(acted=False, published_mark=None)
        if resp.status == _NO_ENDPOINT_STATUS:
            raise AdbActUnsupported(f"resident server has no /act endpoint (HTTP {resp.status})")
        if resp.status == _INJECT_FAILED_STATUS:
            raise AdbGestureRejected(f"resident actuation returned HTTP {resp.status}: {body}")
        if resp.status != 200:
            raise AdbResidentError(f"resident actuation returned HTTP {resp.status}: {body}")
        # `_parse_mark` reads a malformed value as no value, so a garbled header degrades to "the
        # device could not confirm" — the barrier stays armed — rather than failing a gesture that
        # actually landed.
        return ActOutcome(
            acted=True,
            published_mark=_parse_mark(resp.getheader(_ACT_PUBLISH_HEADER)),
            read=_act_read(resp, raw),
        )


def set_picker_value(
    host_port: int,
    request: ActRequest,
    value: str,
    *,
    timeout: float = PICKER_TIMEOUT_S,
    keepalive: Keepalive | None = None,
    token: str | None = None,
    want_tree: bool = True,
) -> ActOutcome:
    """Ask the resident server to walk the wheel the host resolved to the row showing `value` (BE-0480).

    The wheel crosses the way `act`'s target does — its identity, ordinal, and count, never a
    coordinate — and the device steps it one row at a time through accessibility scroll actions,
    reading the row back after each step.

    Returns:
        `acted` False for the `409` stale reply, so the host re-resolves; otherwise the landed
        wheel's publish confirmation and caught-up tree, exactly as `act` reports a landed gesture.

    Raises:
        AdbPickerRefused: the device answered with one of the endpoint's refusals (not a wheel, no
            such row, walk budget spent or a row stalled), or failed mid-walk.
        AdbActUnsupported: the server predates `/setPickerValue`.
        AdbActUncertain: the request went out but its reply was lost or unsigned, so the wheel may have moved.
        AdbResidentError: the channel could not be reached, so nothing was sent.
    """
    fields = {
        "budgetMs": str(WAIT_BUDGET_MS),
        "tree": "1" if want_tree else "0",
        "index": str(request.index),
        "count": str(request.count),
        "rid": request.identity[0],
        "desc": request.identity[1],
        "text": request.identity[2],
        "cls": request.identity[3],
        "value": value,
    }
    if request.since is not None:
        fields["since"] = str(request.since)
    # The reply's tree is written by the same reader as every `/source` and `/act` body in a run,
    # so a divergence between the two writers cannot show up on the picker path alone (BE-0537).
    if (read := _tree_read_param()) is not None:
        fields["read"] = read
    with _channel(host_port, keepalive, timeout) as conn:
        try:
            nonce = _send(conn, token, "POST", "/setPickerValue?" + urllib.parse.urlencode(fields))
        except (OSError, http.client.HTTPException) as exc:
            raise AdbResidentError(
                f"resident picker request unreachable on port {host_port}: {exc}"
            ) from exc
        try:
            resp = conn.getresponse()
            raw = resp.read()
        except (OSError, http.client.HTTPException) as exc:
            raise AdbActUncertain(
                f"resident picker request was sent but its reply was lost on port {host_port}: {exc}"
            ) from exc
        _require_signed_after_acting(token, nonce, resp, raw, host_port)
        if resp.status == 200:
            return ActOutcome(
                acted=True,
                published_mark=_parse_mark(resp.getheader(_ACT_PUBLISH_HEADER)),
                read=_act_read(resp, raw),
            )
    body = raw.decode("utf-8", "replace").strip()
    if resp.status == _STALE_STATUS:
        logger.debug("resident picker request reported the wheel moved: %s", body)
        return ActOutcome(acted=False, published_mark=None)
    if resp.status == _NO_ENDPOINT_STATUS:
        raise AdbActUnsupported(
            f"resident server has no /setPickerValue endpoint (HTTP {resp.status})"
        )
    reason, sep, detail = body.partition(":")
    if resp.status == _REFUSED_STATUS and sep and reason in _PICKER_REFUSALS:
        raise AdbPickerRefused(reason, detail.strip())
    raise AdbPickerRefused("failed", f"HTTP {resp.status}: {body}")


def press_keys(
    host_port: int,
    text: str,
    since: float | None = None,
    *,
    timeout: float = ACTION_TIMEOUT_S,
    keepalive: Keepalive | None = None,
    token: str | None = None,
) -> float | None:
    """Ask the resident server to type `text` into the focused field as key events (BE-0548).

    The text and `since` cross as they do for `type_text`. These are the events `input text` would
    send, so a password field takes them too.

    Returns:
        The device-clock time of the text-change event that followed the last key, or None when the
        server saw none and so cannot confirm the field published the text.

    Raises:
        AdbActUnsupported: the server predates `/keys`. Nothing was injected.
        AdbResidentUnreachable: the request never went out, so nothing was injected.
        AdbKeysDeclined: the focused node is not editable. Nothing was injected.
        AdbActUncertain: the request went out but its reply was lost or unsigned, so the text may be in the field.
        AdbResidentError: the device refused — no focused field, a character with no key, or a key the
            platform rejected partway, which leaves the keys before it typed. Its message never quotes
            the text.
    """
    body = base64.b64encode(text.encode("utf-8"))
    query: dict[str, float] = {"budgetMs": WAIT_BUDGET_MS}
    if since is not None:
        query["since"] = since
    path = "/keys?" + urllib.parse.urlencode(query)
    timeout += len(text) * KEY_TIMEOUT_S_PER_CHAR
    connected = False
    try:
        with _channel(host_port, keepalive, timeout) as conn:
            connected = True
            try:
                nonce = _send(conn, token, "POST", path, body)
            except (OSError, http.client.HTTPException) as exc:
                raise AdbResidentUnreachable(
                    f"resident key entry unreachable on port {host_port}: {exc}"
                ) from exc
            try:
                resp = conn.getresponse()
                raw = resp.read()
            except (OSError, http.client.HTTPException) as exc:
                raise AdbActUncertain(
                    f"resident key entry was sent but its reply was lost on port {host_port}: {exc}"
                ) from exc
            _require_signed_after_acting(token, nonce, resp, raw, host_port)
    except AdbResidentError as exc:
        if connected:
            raise
        # `_channel` failed to hand out a connection at all, so no byte of the request left.
        raise AdbResidentUnreachable(str(exc)) from exc
    if resp.status == _NO_ENDPOINT_STATUS:
        raise AdbActUnsupported(f"resident server has no /keys endpoint (HTTP {resp.status})")
    if resp.status == _NOT_EDITABLE_STATUS:
        # The device's reason names the node's class and package, never the text.
        raise AdbKeysDeclined(raw.decode("utf-8", "replace").strip() or "nothing was typed")
    if resp.status != 200:
        reason = raw.decode("utf-8", "replace").strip()
        raise AdbResidentError(f"resident key entry returned HTTP {resp.status}: {reason}")
    return _parse_mark(resp.getheader(_ACT_PUBLISH_HEADER))


def type_text(
    host_port: int,
    text: str,
    since: float | None = None,
    *,
    timeout: float = ACTION_TIMEOUT_S,
    keepalive: Keepalive | None = None,
    token: str | None = None,
) -> None:
    """Ask the resident server to enter `text` into the field that holds input focus.

    The text crosses in the request body, base64-encoded, because a query string is what a proxy or a
    log would keep and a typed value may be a secret. Encoding also leaves the server's character
    reader counting bytes one-for-one against `Content-Length`. `since` is the device-clock mark the
    server's read of the field must postdate, because it builds the new value from that read.

    Raises:
        AdbActUnsupported: the server predates `/type`, so a rebuilt server is the only remedy.
        AdbActUncertain: the request went out but its reply was lost or unsigned, so the text may already be in
            the field and sending it again could enter it twice.
        AdbResidentError: the channel could not be reached, or the device refused — no focused field,
            a password field, a field without `ACTION_SET_TEXT`. Its message is the device's reason,
            which never quotes the text.
    """
    body = base64.b64encode(text.encode("utf-8"))
    query: dict[str, float] = {"budgetMs": WAIT_BUDGET_MS}
    if since is not None:
        query["since"] = since
    path = "/type?" + urllib.parse.urlencode(query)
    with _channel(host_port, keepalive, timeout) as conn:
        try:
            nonce = _send(conn, token, "POST", path, body)
        except (OSError, http.client.HTTPException) as exc:
            raise AdbResidentError(
                f"resident text entry unreachable on port {host_port}: {exc}"
            ) from exc
        try:
            resp = conn.getresponse()
            raw = resp.read()
        except (OSError, http.client.HTTPException) as exc:
            raise AdbActUncertain(
                f"resident text entry was sent but its reply was lost on port {host_port}: {exc}"
            ) from exc
        _require_signed_after_acting(token, nonce, resp, raw, host_port)
    if resp.status == _NO_ENDPOINT_STATUS:
        raise AdbActUnsupported(f"resident server has no /type endpoint (HTTP {resp.status})")
    if resp.status != 200:
        reason = raw.decode("utf-8", "replace").strip()
        raise AdbResidentError(f"resident text entry returned HTTP {resp.status}: {reason}")


# How a two-finger gesture moves on the device: its length, and the interleaved moves inside it. The
# condition wait on the mirrored value proves the gesture landed, so these shape the motion and never
# the verdict. Enough moves to carry both fingers past the platform's touch slop smoothly, and long
# enough that a scale or rotation detector reads a gesture rather than a jump.
GESTURE_DURATION_MS = 400
GESTURE_STEPS = 10

# One two-finger pose: the first finger's point and the second's, in the dump's pixel space.
Pair = tuple[tuple[float, float], tuple[float, float]]


def gesture(
    host_port: int,
    start: Pair,
    end: Pair,
    *,
    duration_ms: int = GESTURE_DURATION_MS,
    steps: int = GESTURE_STEPS,
    timeout: float = ACTION_TIMEOUT_S,
    keepalive: Keepalive | None = None,
    token: str | None = None,
) -> None:
    """Ask the resident server to inject one two-finger gesture along the paths the host computed.

    Each finger moves in a straight line from its `start` point to its `end` point. The server injects
    through `UiAutomation`, which holds the shell's privilege, so the gesture needs no root.

    Raises:
        AdbActUnsupported: the server predates `/gesture` (`404`). Nothing was injected.
        AdbActUncertain: the request went out but its reply was lost or unsigned, so the gesture may have landed.
        AdbGestureRejected: the platform rejected one of the gesture's events (`500`), so the events
            before it may have landed.
        AdbResidentError: the channel could not be reached before the request went out, so nothing was
            injected, or the device answered anything else.
    """
    (a0, a1), (b0, b1) = start, end
    fields = {
        "x0s": a0[0], "y0s": a0[1], "x0e": b0[0], "y0e": b0[1],
        "x1s": a1[0], "y1s": a1[1], "x1e": b1[0], "y1e": b1[1],
    }  # fmt: skip
    query = {name: str(round(value)) for name, value in fields.items()}
    query["durationMs"] = str(duration_ms)
    query["steps"] = str(steps)
    # The server holds the fingers down for the gesture's whole duration before it can answer.
    timeout += duration_ms / 1000
    with _channel(host_port, keepalive, timeout) as conn:
        try:
            nonce = _send(conn, token, "POST", "/gesture?" + urllib.parse.urlencode(query))
        except (OSError, http.client.HTTPException) as exc:
            raise AdbResidentError(
                f"resident gesture unreachable on port {host_port}: {exc}"
            ) from exc
        try:
            resp = conn.getresponse()
            raw = resp.read()
        except (OSError, http.client.HTTPException) as exc:
            raise AdbActUncertain(
                f"resident gesture was sent but its reply was lost on port {host_port}: {exc}"
            ) from exc
        _require_signed_after_acting(token, nonce, resp, raw, host_port)
    if resp.status == _NO_ENDPOINT_STATUS:
        raise AdbActUnsupported(f"resident server has no /gesture endpoint (HTTP {resp.status})")
    reason = raw.decode("utf-8", "replace").strip()
    if resp.status == _INJECT_FAILED_STATUS:
        raise AdbGestureRejected(f"resident gesture returned HTTP {resp.status}: {reason}")
    if resp.status != 200:
        raise AdbResidentError(f"resident gesture returned HTTP {resp.status}: {reason}")


def _act_read(resp: http.client.HTTPResponse, raw: bytes) -> HierarchyRead | None:
    """The caught-up tree a confirmed gesture's reply carries, or None when it carries none.

    The read mark is what distinguishes the two bodies this endpoint can answer: the post-publish
    dump from a confirmed gesture, and a bare `ok` from an unconfirmed one or from one whose dump
    failed (BE-0407 unit 19). Keyed off the header rather than the content type because that is
    the same signal the driver already trusts to decide the tree is not stale — a body with no mark
    is one the driver could not have used anyway. An older server sends neither, so it needs no
    version negotiation.

    A body that will not decode or will not narrow yields None rather than raising: the gesture itself
    landed, and losing this optimisation only costs the read it would have saved. It is still said out
    loud once per process, because it is the same mid-write-server symptom `fetch_source` tears the
    channel down over — at debug only, a server garbling every reply would present as an unexplained
    slowdown and nothing else.
    """
    mark = _parse_mark(resp.getheader(_READ_MARK_HEADER))
    if mark is None:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _warn_once("resident actuation returned an undecodable tree; reading again instead")
        return None
    root, narrowed, banner = narrowed_root(text)
    if root is None:
        _warn_once("resident actuation returned an unparseable tree; reading again instead")
        return None
    settled = _parse_settled(resp.getheader(_SETTLED_HEADER))
    return HierarchyRead(
        text,
        mark,
        root=root,
        narrowed=narrowed,
        heads_up=banner,
        settled=settled,
        unsettled_frames=_parse_unsettled_frames(resp.getheader(_UNSETTLED_FRAMES_HEADER), settled),
    )


def _warn_once(message: str) -> None:
    if message not in _warned:
        _warned.add(message)
        logger.warning(message)


def _parse_settled(raw: str | None) -> bool | None:
    """The settle header as a bool; None when absent or unrecognized, so an older server reads as before."""
    return {"true": True, "false": False}.get(raw) if raw is not None else None


def _parse_unsettled_frames(
    raw: str | None, settled: bool | None
) -> tuple[tuple[float, float, float, float], ...] | None:
    """Where an unsettled tree moved, as `(x, y, width, height)` frames (BE-0573).

    None unless the tree is unsettled and every rectangle parses: the driver narrows its settle on this
    list, so a header it cannot read in full must count as absent, never as a shorter list.
    """
    if settled is not False or not raw:
        return None
    frames: list[tuple[float, float, float, float]] = []
    for part in raw.split(";"):
        try:
            left, top, right, bottom = (int(n) for n in part.split(","))
        except ValueError:
            return None
        if right < left or bottom < top:
            return None
        frames.append((float(left), float(top), float(right - left), float(bottom - top)))
    return tuple(frames)


def _parse_mark(raw: str | None) -> float | None:
    """A device-clock mark header as a float, or None when the header is absent or unparseable.

    Shared by the two headers that carry one: `X-Bajutsu-Read-Mark` on a read and
    `X-Bajutsu-Act-Publish` on an actuation. What an absent mark *costs* differs between them, so each
    caller states its own consequence; what they share is that a mark is never required — an older
    server sends neither header, and reading None rather than raising is what keeps such a server
    working.
    """
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _parse_native_z(raw: str | None) -> dict[str, float]:
    """The `X-Bajutsu-Native-Z` header as content key to measured position, empty when absent.

    A malformed pair is dropped rather than failing the read: `nativeZ` is diagnostic (BE-0355), so a
    garbled reading costs one element its position and leaves the rest of the tree intact — the same
    honest absence an app that never opted in reports.
    """
    if not raw:
        return {}
    found: dict[str, float] = {}
    for pair in raw.split(";"):
        key, sep, value = pair.rpartition("=")
        if not sep or not key:
            continue
        try:
            z = float(value)
        except ValueError:
            continue
        # `NaN` / `Infinity` parse but name no position, the same reading `native_z_from_json`
        # already refuses for a value read back off an artifact.
        if math.isfinite(z):
            found[key] = z
    return found


def fetch_clock(
    host_port: int,
    *,
    timeout: float = READ_TIMEOUT_S,
    keepalive: Keepalive | None = None,
    token: str | None = None,
) -> float | None:
    """GET the resident server's current device clock (`SystemClock.uptimeMillis`), or None.

    Read just before a gesture (BE-0332 Unit 3) so a later read must postdate it, on the device's own
    clock, to count as caught up. Returns None on any fault or a non-200 rather than raising: the mark
    is an optimisation over the wall-clock budget, so a clock hiccup slows the barrier at worst, never
    fails a read or accepts a stale one.
    """
    try:
        with _channel(host_port, keepalive, timeout) as conn:
            nonce = _send(conn, token, "GET", "/clock")
            resp = conn.getresponse()
            body = resp.read()
            _require_signed(token, nonce, resp, body, host_port)
            if resp.status != 200:
                return None
            return float(body.decode("utf-8").strip())
    # `AdbResidentError` included since `_channel` converts a failed connect into one: this probe is
    # documented never to raise, and `_capture_mark` relies on that — a clock hiccup must slow the
    # barrier, never fail the gesture that was about to take a mark.
    except (OSError, ValueError, UnicodeDecodeError, http.client.HTTPException, AdbResidentError):
        return None


def fetch_protocol(
    host_port: int, *, timeout: float = READ_TIMEOUT_S, keepalive: Keepalive | None = None
) -> int | None:
    """GET the resident server's protocol number (BE-0563), or None when it states none.

    A server older than the route answers 404, which is a server with no number rather than a fault.

    Neither signed nor verified, unlike every other call here: the number has to be readable from a
    server too old to sign, so that it is told to rebuild instead of being taken for an impostor.
    It is only a number; the signed readiness read is what establishes whose server this is.

    Raises:
        AdbResidentError: the channel could not be reached, which says nothing about the number.
    """
    try:
        with _channel(host_port, keepalive, timeout) as conn:
            conn.request("GET", "/health")
            resp = conn.getresponse()
            body = resp.read()
            if resp.status != 200:
                return None
    except (OSError, http.client.HTTPException) as exc:
        raise AdbResidentError(f"resident channel unreachable on port {host_port}: {exc}") from exc
    try:
        reply = json.loads(body)
    except ValueError:
        return None
    number = reply.get("protocol") if isinstance(reply, dict) else None
    # `type(...) is int`, so a `true` is not read as protocol 1.
    return number if type(number) is int else None


def fetch_render_grid(
    host_port: int,
    cell_px: int,
    cell_points: int,
    *,
    timeout: float = READ_TIMEOUT_S,
    keepalive: Keepalive | None = None,
    token: str | None = None,
) -> RenderGrid:
    """GET the resident server's luminance grid of the screen (BE-0547 unit 3).

    Unlike `fetch_clock`, a fault raises: a wait judges the screen by this grid, so a missing one must
    never read as an unchanged screen.

    Args:
        cell_px: The edge of one cell in device pixels, which is what the server works in.
        cell_points: The same edge in dp, recorded on the returned grid.

    Raises:
        AdbResidentTimeout: no answer inside `timeout`.
        AdbResidentError: the channel could not be reached, did not answer 200 (an older server
            answers 404), or answered a grid whose headers and body disagree.
    """
    path = f"/render-grid?{urllib.parse.urlencode({'cell': cell_px})}"
    try:
        with _channel(host_port, keepalive, timeout) as conn:
            nonce = _send(conn, token, "GET", path)
            resp = conn.getresponse()
            body = resp.read()
            _require_signed(token, nonce, resp, body, host_port)
            if resp.status != 200:
                raise AdbResidentError(f"resident server returned HTTP {resp.status} for {path}")
            return RenderGrid(
                cell_points=cell_points,
                columns=int(resp.getheader(_GRID_COLUMNS_HEADER, "")),
                rows=int(resp.getheader(_GRID_ROWS_HEADER, "")),
                luma=body,
                captured_at=int(resp.getheader(_GRID_CAPTURED_AT_HEADER, "")),
            )
    except TimeoutError as exc:
        raise AdbResidentTimeout(f"resident channel timed out on port {host_port}: {exc}") from exc
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise AdbResidentError(f"resident render grid failed on port {host_port}: {exc}") from exc


def _apk_digest(path: Path) -> str:
    """A content digest of one APK, naming the exact bytes a device would be given.

    Read in chunks rather than whole: an instrumentation APK runs to a megabyte, and nothing here
    needs it in memory.
    """
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def server_apks_built(server_apk: Path = _SERVER_APK, test_apk: Path = _TEST_APK) -> bool:
    """True when both resident-server APKs exist, so the resident read channel can start.

    The default-on gate reads this to pick the resident channel over `uiautomator dump` only when
    `make -C BajutsuAndroidUIAutomatorServer build` has produced both outputs; a fresh clone that never built
    them (the build outputs are gitignored) falls back to the dump path untouched.
    """
    return server_apk.exists() and test_apk.exists()


def _default_spawn(argv: list[str]) -> _Process:
    # The instrumentation blocks (serve() never returns), so it runs in the background for the lease;
    # its output is drained to DEVNULL so a full pipe never wedges it.
    return subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _parse_forward_port(stdout: str) -> int:
    """The host port `adb forward tcp:0 …` chose, printed on stdout.

    Read as the last bare-number line rather than the whole output, because adb prepends its own
    chatter whenever the invocation happens to be the one that starts the server ("* daemon not
    running; starting now at tcp:5037", "* daemon started successfully"). Parsing the whole string
    would raise on exactly those runs, and a failed forward takes the resident channel down with it —
    the lease then reads through `uiautomator dump`, which carries no device mark, so every read-lag
    barrier silently falls back to spending its full budget. Tolerating the banner keeps a cosmetic
    line from costing the channel.
    """
    ports = [line.strip() for line in stdout.splitlines() if line.strip().isdigit()]
    if not ports:
        raise AdbResidentError(f"adb forward did not report a host port: {stdout!r}")
    return int(ports[-1])
