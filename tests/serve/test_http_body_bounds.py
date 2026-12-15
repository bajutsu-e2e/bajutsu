"""Request-body bounds of the stdlib serve handler: the declared length is validated once, a
refused request's body is never buffered, and a silent peer is cut off by the body-read timeout."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from _shared import _serve

from bajutsu import serve as srv
from bajutsu.serve.handler import _parse_content_length
from bajutsu.serve.routes import MAX_JSON_BODY_BYTES
from bajutsu.serve.state import SessionManager

_TOKEN = "s3cret"
_AUTH = f"Authorization: Bearer {_TOKEN}"


@pytest.fixture
def server(tmp_path: Path) -> Iterator[ThreadingHTTPServer]:
    runs = tmp_path / "runs"
    runs.mkdir()
    state = srv.ServeState(
        runs_dir=runs, root=tmp_path, cwd=tmp_path, auth=SessionManager(token=_TOKEN)
    )
    made, _ = _serve(state)
    try:
        yield made
    finally:
        made.shutdown()
        made.server_close()


@pytest.fixture
def port(server: ThreadingHTTPServer) -> int:
    bound = server.server_address[1]
    assert isinstance(bound, int)
    return bound


@pytest.fixture
def short_timeout(server: ThreadingHTTPServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server.RequestHandlerClass, "_body_timeout", 0.2)


def _exchange(port: int, head: list[str], body: bytes = b"") -> tuple[int, dict[str, str], bool]:
    """Send one raw request; return (status, headers, whether the server then closed the socket).

    A raw socket, because the cases here declare lengths no HTTP client library would send.
    """
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall("\r\n".join([*head, "Host: 127.0.0.1", "", ""]).encode() + body)
        reader = sock.makefile("rb")
        status = int(reader.readline().split()[1])
        headers: dict[str, str] = {}
        while (line := reader.readline().strip()) != b"":
            name, _, value = line.decode().partition(":")
            headers[name.lower()] = value.strip()
        reader.read(int(headers.get("content-length", "0")))
        sock.settimeout(2)
        try:
            closed = reader.read(1) == b""
        except TimeoutError:
            closed = False
        return status, headers, closed


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], 0),
        (["0"], 0),
        ([" 42 "], 42),
        (["7", "7"], 7),
        (["7", "8"], None),
        (["-1"], None),
        (["+5"], None),
        (["1_0"], None),
        (["abc"], None),
        ([""], None),
        (["٣"], None),
        (["9" * 19], int("9" * 19)),
        (["9" * 20], None),
        (["9" * 4301], None),
    ],
)
def test_parse_content_length(values: list[str], expected: int | None) -> None:
    assert _parse_content_length(values) == expected


def test_unauthenticated_huge_body_is_refused_unread(port: int) -> None:
    # Only the headers are sent: a server that tried to read the declared body would block until
    # the client timeout instead of answering.
    status, _, closed = _exchange(port, ["POST /api/run HTTP/1.1", "Content-Length: 5000000000"])
    assert status == 401
    assert closed


def test_unauthenticated_small_body_still_gets_its_answer(port: int) -> None:
    assert _exchange(port, ["POST /api/run HTTP/1.1", "Content-Length: 2"], b"{}")[0] == 401


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_cross_origin_body_is_refused(port: int, method: str) -> None:
    head = [f"{method} /api/run HTTP/1.1", "Content-Length: 2", "Origin: http://evil.test", _AUTH]
    assert _exchange(port, head, b"{}")[0] == 403


@pytest.mark.usefixtures("short_timeout")
def test_unauthenticated_small_body_never_sent_times_out(port: int) -> None:
    status, _, closed = _exchange(port, ["POST /api/run HTTP/1.1", "Content-Length: 2"])
    assert status == 401
    assert closed


@pytest.mark.parametrize("declared", ["-1", "abc", "1e3", "+5"])
@pytest.mark.parametrize("auth", [[], [_AUTH]])
@pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
def test_invalid_content_length_is_400(
    port: int, method: str, auth: list[str], declared: str
) -> None:
    status, _, closed = _exchange(
        port, [f"{method} /api/run HTTP/1.1", f"Content-Length: {declared}", *auth]
    )
    assert status == 400
    assert closed


def test_conflicting_content_lengths_are_400(port: int) -> None:
    head = ["POST /api/run HTTP/1.1", "Content-Length: 2", "Content-Length: 3", _AUTH]
    assert _exchange(port, head, b"{}")[0] == 400


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
def test_authenticated_over_limit_body_is_413(port: int, method: str) -> None:
    status, _, closed = _exchange(
        port,
        [f"{method} /api/run HTTP/1.1", f"Content-Length: {MAX_JSON_BODY_BYTES + 1}", _AUTH],
    )
    assert status == 413
    assert closed


@pytest.mark.usefixtures("short_timeout")
def test_authenticated_body_never_sent_is_400_after_the_timeout(port: int) -> None:
    status, _, closed = _exchange(port, ["POST /api/run HTTP/1.1", "Content-Length: 10", _AUTH])
    assert status == 400
    assert closed


def test_authenticated_short_body_is_400(port: int) -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(
            f"POST /api/run HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 10\r\n{_AUTH}\r\n\r\n{{}}".encode()
        )
        sock.shutdown(socket.SHUT_WR)
        assert sock.makefile("rb").readline().split()[1] == b"400"


def test_get_with_a_small_body_is_still_served(port: int) -> None:
    head = ["GET /api/version HTTP/1.1", "Content-Length: 2", _AUTH]
    assert _exchange(port, head, b"{}")[0] == 200


@pytest.mark.usefixtures("short_timeout")
def test_upload_body_never_sent_is_400_after_the_timeout(port: int) -> None:
    head = ["POST /api/upload?name=a.zip HTTP/1.1", "Content-Length: 10", _AUTH]
    status, _, closed = _exchange(port, head)
    assert status == 400
    assert closed
