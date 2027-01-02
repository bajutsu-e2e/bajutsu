"""The worker's HTTP transport: control-plane POSTs and presigned object GETs and PUTs."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

# Per-request timeout for the presigned upload/download paths (BE-0110/BE-0160), so a stalled
# connection can't hang the worker on a single file (evidence upload runs after heartbeats stop).
_UPLOAD_HTTP_TIMEOUT = 60.0

# Name the client instead of leaving urllib's default `Python-urllib/<x.y>`: a control plane behind
# Cloudflare answers that signature with a 403 `error code: 1010` (Browser Integrity Check) before
# the request ever reaches the auth gate, so a correctly-tokened worker leases nothing forever.
_USER_AGENT = "bajutsu-worker"


def _without_query(url: str) -> str:
    """A URL's scheme, host, and path only, for a message: the rest can carry a secret.

    A presigned URL's query is its signature, a login redirect's query is opaque state, and userinfo
    before the host is a credential.
    """
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"


class _RefuseRedirect(HTTPRedirectHandler):
    """Fail a control-plane POST that is answered with a redirect, instead of following it.

    On 301, 302, and 303 the stdlib handler replays the request headers at the redirect target, so
    a proxy in front of the server that redirects to another host would be handed the worker's
    bearer token; following could not have worked either, because the stdlib turns a redirected
    POST into a bodyless GET that no worker route answers. On 307 and 308 the stdlib already
    refuses a POST, but as an `HTTPError` that `post_json` hands back as a status, which reads
    like an answer from the control plane. Refusing here reports all five as the transport error
    every caller already handles, and names the target so the operator can fix `--server-url`.
    """

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        del fp, msg, headers  # the stdlib calls this positionally with the full signature
        raise URLError(
            f"{req.full_url} answered with a redirect ({code}) to {_without_query(newurl)}; "
            "refusing to follow it with the worker token — point --server-url at the control plane's final URL"
        )


# Built once: an opener carries no per-request state.
_post_opener = build_opener(_RefuseRedirect)


def post_json(
    url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
) -> tuple[int, Any]:
    data = json.dumps(body).encode()
    headers: dict[str, str] = {"Content-Type": "application/json", "User-Agent": _USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, headers=headers)  # noqa: S310
    try:
        with _post_opener.open(req, timeout=timeout) as r:
            raw = r.read()
            if not raw:
                return r.status, {}
            try:
                return r.status, json.loads(raw)
            except json.JSONDecodeError as e:
                # A 2xx that isn't JSON came from in front of the control plane, not from it — a proxy
                # interstitial, or a login page served in place.
                # Raise it as the transport error every caller already handles: returning the text
                # would hand a `str` to callers that read the body as a mapping.
                raise URLError(f"non-JSON response from {url}: {raw[:200]!r}") from e
    except HTTPError as e:
        raw = e.read() if e.fp is not None else b""
        if not raw:
            return e.code, {}
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            # An error page from something in front of the control plane (a proxy, Cloudflare) isn't
            # JSON. Hand back its text with the status rather than raising a decode error that buries
            # the status the caller needs to report.
            return e.code, raw.decode(errors="replace")


class _UploadRedirectedError(URLError):
    """The object store answered a presigned PUT with a redirect.

    Its own type so `_put_tree_files` can log the reason on the best-effort path: this message is
    built without either URL's query, while another upload error's text may quote the signed URL.
    """


class _RefuseUploadRedirect(HTTPRedirectHandler):
    """Fail a presigned PUT that is answered with a redirect, naming the cause and the target.

    The stdlib follows no redirected PUT; left alone it raises a bare `HTTPError` with the redirect's
    status, which reads like a rejection by the store. Replaying the PUT at the target is not done
    either: the signature binds the host and region the server signed for, so a store that redirects
    (a bucket addressed through the wrong endpoint or region) would reject the replay, and the fix
    is in the server's storage settings, not in the worker.
    """

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        del fp, msg, headers  # the stdlib calls this positionally with the full signature
        raise _UploadRedirectedError(
            f"the object store answered the presigned upload to {_without_query(req.full_url)} "
            f"with a redirect ({code}) to {_without_query(newurl)}; refusing to follow it — the server's "
            "object-store endpoint or region likely does not match the bucket"
        )


# Built once: an opener carries no per-request state.
_put_opener = build_opener(_RefuseUploadRedirect)


def put_file(url: str, path: Path, content_type: str, *, timeout: float | None = None) -> None:
    """Upload one file to a presigned PUT *url*, streaming it from disk.

    The Content-Type must match what the control plane signed into the URL (the presigned signature
    covers it), so send the same value. *timeout* bounds a stalled connection. The file is streamed
    (``http.client`` reads the open handle in blocks) with an explicit Content-Length, so a large run
    artifact like a video never loads wholly into memory. A redirect is refused with an error that
    names its target (`_RefuseUploadRedirect`).
    """
    headers = {"Content-Length": str(path.stat().st_size), "User-Agent": _USER_AGENT}
    if content_type:
        headers["Content-Type"] = content_type
    with path.open("rb") as body:
        req = Request(url, data=body, method="PUT", headers=headers)  # noqa: S310
        with _put_opener.open(req, timeout=timeout):
            pass


def get_file(url: str, dest: Path, *, timeout: float | None = None) -> None:
    """Download a presigned GET *url* into *dest*, streaming it to disk.

    Streamed rather than read whole: a baseline is a small image, but a bundle zip carries a built
    app binary and would otherwise sit in memory in full.
    """
    req = Request(url, method="GET", headers={"User-Agent": _USER_AGENT})  # noqa: S310
    with urlopen(req, timeout=timeout) as r, dest.open("wb") as out:  # noqa: S310
        shutil.copyfileobj(r, out)
