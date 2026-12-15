"""Raw requests to the resident server a launched driver keeps alive, for the on-device modules.

Those modules speak to the server themselves, past the driver, to read headers the driver does not
surface. The server answers only requests signed with the secret its own launch was given, so the
launch here keeps hold of the environment that knows it.
"""

from __future__ import annotations

import http.client
from collections.abc import Mapping
from dataclasses import dataclass

from bajutsu.common.backend_cli import adb_resident
from bajutsu.common.config import Effective
from bajutsu.common.evidence.network import _hmac_auth
from bajutsu.common.platform_lifecycle.factories import environment_for
from bajutsu.common.runner.launch import launch_driver

# The secret of the server behind each forwarded host port.
_tokens: dict[int, str] = {}


@dataclass(frozen=True)
class Reply:
    status: int
    body: str
    headers: dict[str, str]


def launch(serial: str, eff: Effective, extra_env: Mapping[str, str]) -> str:
    """Launch the app with its resident server, and return the secret that server was started with."""
    environment = environment_for("adb", serial)
    launch_driver(serial, eff, "adb", extra_env=extra_env, environment=environment)
    server = getattr(environment, "_resident", None)
    assert isinstance(server, adb_resident.ResidentServer), "the resident server did not start"
    assert server.token is not None
    return server.token


def bind(port: int, token: str) -> None:
    """Record that `port` forwards to the server holding `token`."""
    _tokens[port] = token


def request(port: int, method: str, path: str, timeout: float) -> Reply:
    """One signed request on a connection of its own; the answer's signature is checked."""
    token = _tokens[port]
    nonce = _hmac_auth.new_nonce()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(
            method,
            path,
            headers={
                "Authorization": adb_resident.resident_authorization(
                    token, method, path, b"", nonce
                )
            },
        )
        resp = conn.getresponse()
        raw = resp.read()
        assert _hmac_auth.signatures_match(
            _hmac_auth.sign_answer(token, nonce, resp.status, raw),
            resp.getheader(_hmac_auth.ANSWER_HEADER) or "",
        ), f"{method} {path} answered {resp.status} without the server's signature"
        return Reply(resp.status, raw.decode("utf-8", "replace"), dict(resp.getheaders()))
    finally:
        conn.close()
