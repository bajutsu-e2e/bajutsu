"""The deployed version a web run exercised, read once per run for the provenance stamp (BE-0532).

Metadata only: a read that cannot finish is a gap with a coded reason and never changes a verdict.
The one network request goes to the origin of `subject.url`, which the browser already visits, with
a hard bound on time, size, and redirects, and no credentials.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Mapping
from http.client import HTTPException, HTTPMessage
from typing import IO, NoReturn
from urllib.request import HTTPRedirectHandler, Request

from bajutsu.common.config.effective import WebVersionSource
from bajutsu.common.config.schema.platform.web import origin_of
from bajutsu.common.run_identity.gap import Gap, Reason

# The wall-clock bound on the whole read, and the per-operation socket timeout, as two knobs: the
# socket timeout restarts on every byte, so only the first bounds a server that trickles bytes.
TIMEOUT_SECONDS = 10.0
SOCKET_TIMEOUT_SECONDS = 10.0
MAX_BODY_BYTES = 64 * 1024
MAX_REDIRECTS = 5
_CHUNK = 8192

VersionRead = tuple[str | Gap, str | Gap | None]


class _Refused(Exception):
    """A redirect the read does not follow: off the origin, or past the limit."""


class _SameOriginRedirects(HTTPRedirectHandler):
    """Follows at most `MAX_REDIRECTS` redirects, all inside the first request's origin."""

    # The limits below are ours; urllib's own loop guard would otherwise answer first with an
    # HTTPError, which would read as a server status rather than a refused redirect.
    max_redirections = 1000
    max_repeats = 1000

    def __init__(self, origin: tuple[str, str, int | None] | None) -> None:
        self._origin = origin
        self._count = 0

    def redirect_request(
        self,
        req: Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> Request | None:
        self._count += 1
        if self._count > MAX_REDIRECTS or origin_of(newurl) != self._origin:
            raise _Refused
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_unbounded(url: str) -> bytes | Gap:
    opener = urllib.request.build_opener(_SameOriginRedirects(origin_of(url)))
    req = Request(url, headers={"Accept": "application/json"})  # noqa: S310 (config load checks http/https)
    try:
        with opener.open(req, timeout=SOCKET_TIMEOUT_SECONDS) as resp:
            body = bytearray()
            while chunk := resp.read(_CHUNK):
                body += chunk
                if len(body) > MAX_BODY_BYTES:
                    return Gap(Reason.VERSION_BODY_UNPARSABLE)
            return bytes(body)
    except urllib.error.HTTPError:
        return Gap(Reason.VERSION_HTTP_ERROR)
    # Refused redirect, refused connection, timeout, TLS or protocol failure, a malformed URL:
    # every one is a read that did not finish, and the stamp must never stop the run.
    except (_Refused, OSError, HTTPException, ValueError):
        return Gap(Reason.VERSION_FETCH_FAILED)


def _fetch(url: str) -> bytes | Gap:
    """The body at *url*, with the whole read bounded by `TIMEOUT_SECONDS` of wall-clock time.

    A socket timeout restarts on every byte, so a server trickling bytes would hold the run before
    its first lease; the worker thread is abandoned at the deadline instead.
    """
    result: list[bytes | Gap] = []
    worker = threading.Thread(target=lambda: result.append(_fetch_unbounded(url)), daemon=True)
    worker.start()
    worker.join(TIMEOUT_SECONDS)
    return result[0] if result else Gap(Reason.VERSION_FETCH_FAILED)


def _refuse_constant(name: str) -> NoReturn:
    raise ValueError(name)


def _parse(body: bytes) -> object | Gap:
    try:
        # A number stays the text the body wrote, so `1.10` is not rounded to `1.1`.
        parsed: object = json.loads(
            body,
            parse_int=str,
            parse_float=str,
            parse_constant=_refuse_constant,
        )
    # Not UTF-8, not JSON, or nested past the parser's own limit.
    except (ValueError, RecursionError):
        return Gap(Reason.VERSION_BODY_UNPARSABLE)
    return parsed


def _at(doc: object, path: str) -> str | Gap:
    node = doc
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return Gap(Reason.JSON_PATH_MISSING)
        node = node[part]
    if node is None:
        return Gap(Reason.JSON_PATH_MISSING)
    if isinstance(node, bool) or not isinstance(node, str):
        # A parsed number is already text; what is left is a bool, object, or list.
        return Gap(Reason.VERSION_BODY_UNPARSABLE)
    return node.strip() or Gap(Reason.JSON_PATH_MISSING)


def read_url_version(source: WebVersionSource) -> VersionRead:
    """The version (and commit, when configured) the site serves at its version document."""
    assert source.url is not None and source.json_path is not None
    body = _fetch(source.url)
    doc = _parse(body) if not isinstance(body, Gap) else body
    if isinstance(doc, Gap):
        return doc, doc if source.commit_path else None
    commit = _at(doc, source.commit_path) if source.commit_path else None
    return _at(doc, source.json_path), commit


def _output(values: Mapping[str, str], key: str) -> str | Gap:
    return values.get(key, "").strip() or Gap(Reason.HOOK_OUTPUT_MISSING)


def read_hook_version(source: WebVersionSource, values: Mapping[str, str] | None) -> VersionRead:
    """The version (and commit, when configured) a `beforeRun` entry wrote to `$BAJUTSU_OUTPUT`."""
    assert source.key is not None
    written = values or {}
    commit = _output(written, source.commit_key) if source.commit_key else None
    return _output(written, source.key), commit
