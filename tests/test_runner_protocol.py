"""The protocol number Bajutsu and an on-device runner must share (BE-0563)."""

from __future__ import annotations

import hashlib
import http.server
import json
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from bajutsu.common.backend_cli import adb, adb_resident
from bajutsu.common.config import AndroidConfig, load_config, resolve
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.devices.runner_protocol import ANDROID_RUNNER_PROTOCOL, IOS_RUNNER_PROTOCOL
from bajutsu.common.drivers.adb import AdbResidentError, HierarchyRead
from bajutsu.common.drivers.xcuitest import (
    XcuitestChannelError,
    XcuitestProtocolError,
    _await_health,
    _decode,
    _HealthWait,
)

_ROOT = Path(__file__).resolve().parents[1]
_RUNNER_SOURCES = _ROOT / "BajutsuKit/Sources/BajutsuRunner"
_ANDROID_SERVER = (
    _ROOT / "BajutsuAndroidUIAutomatorServer/server/src/androidTest/java/dev/bajutsu/android/server"
    "/RunnerProtocol.kt"
)

# An edit to the iOS contract has to decide whether `IOS_RUNNER_PROTOCOL` rises. After deciding,
# replace this with the new digest. `/posture` and `/posture/hid` (BE-0582) are additive: an older
# runner answers `unknown endpoint` to them alone, and the driver turns that into a rebuild hint,
# so the number stays. `/orientation` (BE-0585) is additive the same way, and its pre-launch
# reset skips on an older runner, so the number stays for it too. `/scenario` (BE-0409) is additive
# and a driver sends it only under `stepExecution: device`, after `/health` states the `stepExecutor`
# revision it needs: an older runner states none and is refused with a rebuild hint before any step
# is sent, and an older driver never sends `/scenario`, so the number stays. `/health`'s
# `tapSynthesis` and `stepExecutor` (BE-0409) are optional fields an older driver ignores, so the
# number stays for them too. The optional `interfaceOrientation` and `turnsUpsideDown` reply fields
# (#2966) are ignored by an older Bajutsu, and their absence leaves the settle as it was, so the
# number stays. `/scroll`'s length-chosen speed (BE-0587) changes no request or reply: an older
# runner drags every length at 200 points per second and ignores `BAJUTSU_SCROLL_VELOCITY`, so a
# mismatch costs tuning, not a call, and the number stays. Both directions degrade on a device that
# flings at the speed it gets: a target that pins under 200 still gets 200 from an older runner, and
# an older Bajutsu, which has no setting to forward, gets 300 from 150 points up with no way to pin
# it back. No measured device flings at either. The
# bearer token every operation but `health` requires is not additive: a runner from before it would
# serve an open channel, and a Bajutsu from before it would be refused on every call, so the number
# rose to 2. Wording in `info.description` defines no request or reply, so an edit confined to it
# leaves the number.
_PINNED_CONTRACT_DIGEST = "2c698ab5b26639a20ce433d414e9ec17ad80abe77a2274e25ea28892b132abd5"


def _number(path: Path, pattern: str) -> int:
    found = re.search(pattern, path.read_text(encoding="utf-8"))
    assert found, f"no protocol number in {path}"
    return int(found.group(1))


def test_the_ios_numbers_agree() -> None:
    swift = _number(
        _RUNNER_SOURCES / "RunnerProtocol.swift", r"static let version(?:: Int)? = (\d+)"
    )
    assert swift == IOS_RUNNER_PROTOCOL


def test_the_android_numbers_agree() -> None:
    kotlin = _number(_ANDROID_SERVER, r"const val RUNNER_PROTOCOL = (\d+)")
    assert kotlin == ANDROID_RUNNER_PROTOCOL


def test_the_ios_contract_is_the_one_the_number_was_decided_against() -> None:
    digest = hashlib.sha256((_RUNNER_SOURCES / "openapi.yaml").read_bytes()).hexdigest()
    assert digest == _PINNED_CONTRACT_DIGEST, (
        "openapi.yaml changed: raise IOS_RUNNER_PROTOCOL (and RunnerProtocol.swift) if an older "
        "runner or an older Bajutsu would now misbehave, then pin the new digest here"
    )


# --- iOS ---


def _health(body: dict[str, object]) -> _HealthWait:
    return _await_health(
        lambda method, path, _body: _decode(path, 200, json.dumps(body).encode()), timeout=0.0
    )


def test_a_matching_ios_runner_is_ready() -> None:
    assert _health({"status": "ready", "protocol": IOS_RUNNER_PROTOCOL}) is _HealthWait.READY


@pytest.mark.parametrize(
    ("stated", "said"),
    [
        ({"protocol": IOS_RUNNER_PROTOCOL + 1}, f"speaks protocol {IOS_RUNNER_PROTOCOL + 1}"),
        ({}, "states no protocol number"),
        ({"protocol": True}, "states no protocol number"),
    ],
)
def test_a_mismatched_ios_runner_stops_the_wait(stated: dict[str, object], said: str) -> None:
    with pytest.raises(XcuitestProtocolError, match=said) as caught:
        _health({"status": "ready", **stated})
    assert f"expects protocol {IOS_RUNNER_PROTOCOL}" in str(caught.value)
    # Neither the readiness waits nor the warm-reuse probe may swallow it as "not up yet".
    assert not isinstance(caught.value, XcuitestChannelError)
    # The run paths catch the backend-neutral base to report it and exit 2.
    assert isinstance(caught.value, device_errors.DeviceError)


# --- Android ---


class _FakeProc:
    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass

    def poll(self) -> int:
        return 0

    def wait(self, timeout: float | None = None) -> int:
        return 0


def _server(
    tmp_path: Path, calls: list[list[str]], probe: adb_resident.ProtocolProbe
) -> adb_resident.ResidentServer:
    apks = [tmp_path / name for name in ("server-debug.apk", "server-debug-androidTest.apk")]
    for apk in apks:
        apk.write_bytes(b"apk")

    def run(args: list[str]) -> str:
        calls.append(args)
        return "41000\n" if "forward" in args else ""

    return adb_resident.ResidentServer(
        "U",
        run=run,
        spawn=lambda argv: _FakeProc(),
        fetch=lambda port, since: HierarchyRead("<hierarchy/>"),
        protocol_probe=probe,
        server_apk=apks[0],
        test_apk=apks[1],
    )


def _forward_removed(calls: list[list[str]]) -> bool:
    return any("--remove" in call for call in calls)


def test_a_matching_android_server_starts(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    _server(tmp_path, calls, lambda port: ANDROID_RUNNER_PROTOCOL).start()
    assert not _forward_removed(calls)


@pytest.mark.parametrize("found", [ANDROID_RUNNER_PROTOCOL + 1, None])
def test_a_mismatched_android_server_stops_the_run(tmp_path: Path, found: int | None) -> None:
    calls: list[list[str]] = []
    # `DeviceError`, not `AdbResidentError`, which the lease would degrade to `uiautomator dump`.
    with pytest.raises(adb.DeviceError, match=f"expects protocol {ANDROID_RUNNER_PROTOCOL}"):
        _server(tmp_path, calls, lambda port: found).start()
    assert _forward_removed(calls)


def test_an_unreadable_android_number_is_a_channel_fault(tmp_path: Path) -> None:
    def unreachable(port: int) -> int | None:
        raise AdbResidentError("gone")

    calls: list[list[str]] = []
    with pytest.raises(AdbResidentError):
        _server(tmp_path, calls, unreachable).start()
    assert _forward_removed(calls)


@contextmanager
def _answering(status: int, body: bytes) -> Iterator[int]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    ("status", "body", "number"),
    [
        (200, b'{"status":"ready","protocol":3}', 3),
        (200, b'{"status":"ready"}', None),
        (200, b'{"protocol":true}', None),
        (200, b"[1]", None),
        (200, b"not json", None),
        # A server older than the route.
        (404, b"unknown path\n", None),
    ],
)
def test_fetch_protocol_reads_the_servers_answer(
    status: int, body: bytes, number: int | None
) -> None:
    with _answering(status, body) as port:
        assert adb_resident.fetch_protocol(port) == number


def test_fetch_protocol_raises_when_nothing_listens() -> None:
    with _answering(200, b"") as port:
        pass
    with pytest.raises(AdbResidentError):
        adb_resident.fetch_protocol(port, timeout=0.5)


# --- config ---


def test_apk_dir_rebases_against_the_config_file(tmp_path: Path) -> None:
    config = (
        "targets:\n"
        "  app:\n"
        "    platform: android\n"
        "    subject: { id: com.example.app }\n"
        "    driver: { runner: { apkDir: runners/android } }\n"
    )
    android = resolve(load_config(config), "app").rebased(tmp_path).platform_config
    assert isinstance(android, AndroidConfig)
    assert android.resident_apk_dir == str(tmp_path / "runners/android")
