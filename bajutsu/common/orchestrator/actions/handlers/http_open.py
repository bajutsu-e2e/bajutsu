"""How the `http` step opens a URL: URI normalisation, the redirect rules, and the errors whose
text must not reach a step's reason. The single-body reader and the stream reader share it."""

from __future__ import annotations

import re
import urllib.request
from http.client import HTTPMessage, InvalidURL
from typing import IO, Any
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request

# What a request the client cannot build or send raises. Each of these quotes the offending URL,
# method, or header value in its message, so a caller reports `invalid_request` instead.
INVALID_REQUEST: tuple[type[Exception], ...] = (ValueError, InvalidURL)
REFUSED_REDIRECT = "http: request failed: refused a redirect to a URL that is not http or https"
_DEFAULT_PORTS = {"http": 80, "https": 443}
# The schemes a request may open. Kept apart from the port table, so adding a port there never
# widens what a redirect reaches.
_SCHEMES = frozenset({"http", "https"})


class RefusedRedirect(Exception):
    """A response redirected to something other than http or https."""


def invalid_request(error: Exception) -> str:
    """The step's message for an `INVALID_REQUEST` error, naming its class and no value."""
    return (
        "http: request failed: the URL, method, a header, or the body cannot be sent over HTTP "
        f"({type(error).__name__})"
    )


def _percent_encode(text: str) -> str:
    return re.sub(r"[^\x00-\x7f]+", lambda m: quote(m.group()), text)


def to_uri(url: str) -> str:
    """An http/https URL with its non-ASCII parts encoded: IDNA for the host, UTF-8 elsewhere.

    ASCII characters stay as written, so an already encoded URL is never encoded twice.
    """
    parts = re.fullmatch(r"(https?://)([^/?#]*)(.*)", url, re.DOTALL)
    if url.isascii() or parts is None:
        return url
    scheme, netloc, rest = parts.groups()
    userinfo, at, hostport = netloc.rpartition("@")
    split = re.fullmatch(r"(.*?)(:[0-9]*)?", hostport, re.DOTALL)
    assert split is not None  # both groups accept any text
    host, port = split.group(1), split.group(2) or ""
    if not host.isascii():
        host = host.encode("idna").decode("ascii")
    return scheme + _percent_encode(userinfo) + at + host + port + _percent_encode(rest)


def _origin(url: str) -> tuple[str, str | None, int | None]:
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or _DEFAULT_PORTS.get(parts.scheme)


class _Redirects(HTTPRedirectHandler):
    """urllib's redirect rules, narrowed: http/https targets alone, and no header crosses origins."""

    def http_error_302(
        self, req: Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage
    ) -> Any:
        # Checked here: urllib itself follows `ftp`, and hands other schemes back as a response.
        target = headers.get("location") or headers.get("uri")
        if target and urlsplit(urljoin(req.full_url, target)).scheme not in _SCHEMES:
            fp.close()
            raise RefusedRedirect
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    def redirect_request(
        self,
        req: Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> Request | None:
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and _origin(new.full_url) != _origin(req.full_url):
            # Every header the step wrote goes, `Authorization` and `Cookie` among them: any of
            # them can carry a credential meant for the first origin alone.
            new.headers.clear()
        return new


def open_url(req: Request, timeout: float) -> Any:
    """`urlopen` with the step's scheme and redirect rules."""
    if req.type not in _SCHEMES:
        raise ValueError("not an http or https URL")
    return urllib.request.build_opener(_Redirects).open(req, timeout=timeout)
