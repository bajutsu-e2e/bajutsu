"""The resident channel's signed exchange: what the host sends, and what it refuses to read.

Loopback on a device is shared by every app on it, so the host signs each request with a secret it
made for the launch and reads only an answer signed back with it. A stand-in server here keeps the
real server's half of the contract (`ChannelAuth.kt`), and the fixed vectors are the ones
`ChannelAuthTest.kt` checks, so the two sides are pinned to the same bytes.
"""

from __future__ import annotations

import http.server
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from bajutsu.common.backend_cli import adb, adb_resident
from bajutsu.common.devices.runner_protocol import ANDROID_RUNNER_PROTOCOL
from bajutsu.common.drivers.adb import (
    ActRequest,
    AdbActUncertain,
    AdbResidentError,
    AdbResidentUnauthenticated,
)
from bajutsu.common.evidence.network import _hmac_auth

_TOKEN = "this-launch"
_TREE = b'<hierarchy rotation="0"><node package="app"/></hierarchy>'
_IDENTITY = ("app:id/ok", "", "OK", "android.widget.Button")
_ANSWERS = {"/source": _TREE, "/clock": b"1234", "/render-grid": b"\x00\x01"}


@dataclass
class _StandIn:
    """What the stand-in answers with, and what it saw.

    `signs_with` is the secret its answers are signed with (None signs nothing), `checks` the one a
    request must be signed with (None accepts anything, as a process that is not the server would).
    """

    signs_with: str | None = _TOKEN
    checks: str | None = _TOKEN
    protocol: int = ANDROID_RUNNER_PROTOCOL
    replay_nonce: str | None = None
    port: int = 0
    seen: list[tuple[str, str, bool]] = field(default_factory=list)
    wire: list[bytes] = field(default_factory=list)


def _handler(stand_in: _StandIn) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _exchange(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            presented = self.headers.get("Authorization") or ""
            stand_in.wire.append(f"{self.requestline}\n{self.headers}".encode() + body)
            parsed = _hmac_auth.parse_authorization(presented)
            nonce = parsed[0] if parsed else None
            signed = (
                parsed is not None
                and stand_in.checks is not None
                and presented
                == adb_resident.resident_authorization(
                    stand_in.checks, self.command, self.path, body, parsed[0]
                )
            )
            stand_in.seen.append((self.command, self.path, signed))
            path = self.path.split("?")[0]
            if path == "/health":
                status, answer = 200, b'{"status":"ready","protocol":%d}' % stand_in.protocol
            elif stand_in.checks is not None and not signed:
                status, answer, nonce = 401, b"unauthenticated\n", None
            else:
                status, answer = 200, _ANSWERS.get(path, b"ok\n")
            self.send_response(status)
            self.send_header("Content-Length", str(len(answer)))
            if path == "/render-grid":
                for name, value in (("Columns", 2), ("Rows", 1), ("Captured-At", 7)):
                    self.send_header(f"X-Bajutsu-Grid-{name}", str(value))
            if stand_in.signs_with is not None and nonce is not None:
                over = stand_in.replay_nonce or nonce
                self.send_header(
                    _hmac_auth.ANSWER_HEADER,
                    _hmac_auth.sign_answer(stand_in.signs_with, over, status, answer),
                )
            self.end_headers()
            self.wfile.write(answer)

        def do_GET(self) -> None:
            self._exchange()

        def do_POST(self) -> None:
            self._exchange()

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


@pytest.fixture
def stand_in() -> Iterator[Callable[..., _StandIn]]:
    servers: list[http.server.HTTPServer] = []

    def start(**settings: object) -> _StandIn:
        state = _StandIn(**settings)  # type: ignore[arg-type]
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
        threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        ).start()
        servers.append(server)
        state.port = server.server_port
        return state

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _act_request() -> ActRequest:
    return ActRequest("tap", _IDENTITY, 0, 1, since=None, duration_ms=None)


_PAIR = ((10.0, 10.0), (20.0, 20.0))

# Every call the lease makes that a server must authenticate, by the path it reaches.
_CALLS: dict[str, Callable[[int, str | None], object]] = {
    "/source": lambda port, token: adb_resident.fetch_source(port, token=token),
    "/act": lambda port, token: adb_resident.act(port, _act_request(), token=token),
    "/type": lambda port, token: adb_resident.type_text(port, "héllo", None, token=token),
    "/keys": lambda port, token: adb_resident.press_keys(port, "abc", None, token=token),
    "/gesture": lambda port, token: adb_resident.gesture(port, _PAIR, _PAIR, token=token),
    "/setPickerValue": lambda port, token: adb_resident.set_picker_value(
        port, ActRequest("setPickerValue", _IDENTITY, 0, 1, since=None, duration_ms=None), "x",
        token=token,
    ),
    "/render-grid": lambda port, token: adb_resident.fetch_render_grid(port, 11, 4, token=token),
}  # fmt: skip

_READS = {"/source", "/render-grid"}


def test_the_request_signature_matches_the_servers_fixed_vectors() -> None:
    assert adb_resident.resident_authorization(
        "fixture", "POST", "/act?kind=tap&index=0", b"", "AAECAwQFBgcICQoLDA0ODw"
    ) == (
        "Bajutsu-HMAC-SHA256 nonce=AAECAwQFBgcICQoLDA0ODw, "
        "signature=kovT50WXk5q7YBPBUbtyIWuwRvomqeaW0voSCyF2WQM"
    )
    assert adb_resident.resident_authorization(
        "fixture", "POST", "/type?budgetMs=3500", b"aGVsbG8=", "EBESExQVFhcYGRobHB0eHw"
    ).endswith("signature=7ndkORkUkv8fkr3V8Vk0aVZDMhaPAtrIHSjUCqHFL4E")
    assert (
        _hmac_auth.sign_answer("fixture", "AAECAwQFBgcICQoLDA0ODw", 200, b"<hierarchy/>")
        == "P8iLMCAe_Q2IP1eFKqVJNTfDnAhB-aMhIaKD8KMyLIo"
    )
    assert (
        _hmac_auth.sign_answer("fixture", "EBESExQVFhcYGRobHB0eHw", 401, b"unauthenticated\n")
        == "EiMhjaLhYlTnkzKaeVa_bYUpawk15HL_lRzHH2LN_cs"
    )


@pytest.mark.parametrize("path", sorted(_CALLS))
def test_every_call_is_signed_over_its_whole_target_and_body(
    stand_in: Callable[..., _StandIn], path: str
) -> None:
    server = stand_in()
    _CALLS[path](server.port, _TOKEN)
    ((_method, target, signed),) = server.seen
    assert target.split("?")[0] == path
    assert signed
    # The secret signs; it is never itself sent, so nothing listening on the port can collect it.
    assert _TOKEN.encode() not in b"".join(server.wire)


def test_the_clock_probe_is_signed_too(stand_in: Callable[..., _StandIn]) -> None:
    server = stand_in()
    assert adb_resident.fetch_clock(server.port, token=_TOKEN) == 1234.0
    assert server.seen == [("GET", "/clock", True)]


@pytest.mark.parametrize("path", sorted(_CALLS))
@pytest.mark.parametrize(
    "settings",
    [
        # Something that is not the server: it answers whatever it is asked, signing nothing.
        {"signs_with": None, "checks": None},
        # A server from another launch, or anything else that holds a different secret.
        {"signs_with": "another-launch", "checks": None},
        # A genuine answer, but to a different request.
        {"replay_nonce": "AAECAwQFBgcICQoLDA0ODw"},
    ],
    ids=["unsigned", "wrong-secret", "another-requests-answer"],
)
def test_an_answer_this_launch_did_not_sign_is_refused(
    stand_in: Callable[..., _StandIn], path: str, settings: dict[str, object]
) -> None:
    server = stand_in(**settings)
    # A read's unproven answer is a channel fault. An actuation's is "may have landed": the request
    # went out, so the driver must not be told a second touch on coordinates is safe.
    expected = AdbResidentUnauthenticated if path in _READS else AdbActUncertain
    with pytest.raises(AdbResidentError, match="not signed by the server this run") as raised:
        _CALLS[path](server.port, _TOKEN)
    assert type(raised.value) is expected


def test_the_servers_wire_names_are_the_hosts() -> None:
    # Each side hardcodes these, so a rename on either would otherwise surface only on a device.
    source = (
        Path(__file__).parent.parent
        / "BajutsuAndroidUIAutomatorServer/server/src/main/java/dev/bajutsu/android/server"
        / "ChannelAuth.kt"
    ).read_text()
    for name, value in (
        ("TOKEN_ARGUMENT", adb.RESIDENT_TOKEN_ARGUMENT),
        ("SCHEME", _hmac_auth.SCHEME),
        ("ANSWER_HEADER", _hmac_auth.ANSWER_HEADER),
    ):
        assert f'const val {name} = "{value}"' in source


def test_a_server_that_refuses_the_hosts_signature_is_a_clear_error(
    stand_in: Callable[..., _StandIn],
) -> None:
    # The host holds the wrong secret for this server, which answers an unsigned 401.
    server = stand_in()
    with pytest.raises(AdbResidentUnauthenticated, match="HTTP 401"):
        adb_resident.fetch_source(server.port, token="a-stale-secret")
    assert server.seen == [("GET", "/source?budgetMs=3500", False)]


@pytest.mark.parametrize("path", sorted(set(_CALLS) - _READS))
def test_a_refused_actuation_is_a_channel_fault_not_a_gesture_that_may_have_landed(
    stand_in: Callable[..., _StandIn], path: str
) -> None:
    # The server refuses ahead of every handler, so nothing was injected: the driver may take
    # another route, and must not carry on as if the gesture happened.
    server = stand_in()
    with pytest.raises(AdbResidentUnauthenticated, match="HTTP 401") as raised:
        _CALLS[path](server.port, "a-stale-secret")
    assert not isinstance(raised.value, AdbActUncertain)


def test_an_unsigned_request_is_what_a_real_server_refuses(
    stand_in: Callable[..., _StandIn],
) -> None:
    # A caller with no token sends no signature and checks none, so the server's 401 reads as the
    # plain channel fault it is for that caller.
    server = stand_in()
    with pytest.raises(AdbResidentError, match="HTTP 401"):
        adb_resident.fetch_source(server.port)


def test_an_unproven_clock_reads_as_no_clock(stand_in: Callable[..., _StandIn]) -> None:
    # The probe never raises; a clock it cannot trust must not become a mark either.
    server = stand_in(signs_with=None, checks=None)
    assert adb_resident.fetch_clock(server.port, token=_TOKEN) is None


class _FakeProc:
    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass

    def poll(self) -> None:
        return None

    def wait(self, timeout: float | None = None) -> int:
        return 0


def _lease(
    tmp_path: Path, server: _StandIn, calls: list[list[str]], spawned: list[list[str]]
) -> adb_resident.ResidentServer:
    """A lease on its real calls, whose `adb forward` lands on the stand-in."""
    apks = [tmp_path / name for name in ("server-debug.apk", "server-debug-androidTest.apk")]
    for apk in apks:
        apk.write_bytes(b"apk")

    def run(args: list[str]) -> str:
        calls.append(args)
        return f"{server.port}\n" if "forward" in args and "--remove" not in args else ""

    def spawn(argv: list[str]) -> _FakeProc:
        spawned.append(argv)
        # The stand-in learns the launch's secret the way the real server does: from the
        # instrumentation's arguments.
        if server.checks is not None:
            server.checks = server.signs_with = _token_of(argv)
        return _FakeProc()

    return adb_resident.ResidentServer(
        "U", run=run, spawn=spawn, server_apk=apks[0], test_apk=apks[1]
    )


def _token_of(argv: list[str]) -> str:
    return argv[argv.index(adb.RESIDENT_TOKEN_ARGUMENT) + 1]


def test_a_lease_hands_its_server_a_secret_and_signs_with_it(
    tmp_path: Path, stand_in: Callable[..., _StandIn]
) -> None:
    server = stand_in()
    spawned: list[list[str]] = []
    lease = _lease(tmp_path, server, [], spawned)
    assert lease.token is None
    channel = lease.start()
    assert lease.token == _token_of(spawned[0])
    try:
        assert channel.fetch(None).text == _TREE.decode()
        assert channel.clock() == 1234.0
    finally:
        lease.stop()
    assert len(_token_of(spawned[0])) == 64
    assert [signed for _, path, signed in server.seen if path != "/health"] == [True, True, True]


def test_each_launch_gets_a_secret_of_its_own(
    tmp_path: Path, stand_in: Callable[..., _StandIn]
) -> None:
    server = stand_in()
    spawned: list[list[str]] = []
    lease = _lease(tmp_path, server, [], spawned)
    lease.start()
    lease.stop()
    lease.start()
    lease.stop()
    first, second = (_token_of(argv) for argv in spawned)
    assert first != second


def test_a_port_answered_by_something_else_fails_the_start_at_once(
    tmp_path: Path, stand_in: Callable[..., _StandIn], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Whatever holds the device port states the right protocol number but cannot sign. The start
    # fails on the first answer instead of polling out its whole readiness budget.
    monkeypatch.setattr(adb_resident.ResidentServer, "_READY_TIMEOUT_S", 600.0)
    server = stand_in(signs_with=None, checks=None)
    calls: list[list[str]] = []
    with pytest.raises(AdbResidentUnauthenticated):
        _lease(tmp_path, server, calls, []).start()
    assert any("--remove" in call for call in calls)
    assert [path.split("?")[0] for _, path, _ in server.seen] == ["/source", "/health"]


def test_a_server_too_old_to_sign_is_told_to_rebuild(
    tmp_path: Path, stand_in: Callable[..., _StandIn]
) -> None:
    # An older build answers unsigned as well, and what its user can act on is the mismatch.
    server = stand_in(signs_with=None, checks=None, protocol=ANDROID_RUNNER_PROTOCOL - 1)
    with pytest.raises(adb.DeviceError, match=f"expects protocol {ANDROID_RUNNER_PROTOCOL}"):
        _lease(tmp_path, server, [], []).start()
