"""Build a `MaestroDriver` with the transport `BAJUTSU_MAESTRO_TRANSPORT` selects."""

from __future__ import annotations

import os
from collections.abc import Mapping

from .cli_transport import CliTransport
from .errors import MaestroUnavailable
from .maestro_driver import MaestroDriver
from .mcp_transport import McpTransport
from .readiness import require_ready
from .shell import ShellChannel
from .transport import TRANSPORT_ENV, TRANSPORTS, MaestroTransport


def transport_kind(env: Mapping[str, str] | None = None) -> str:
    """The transport to use: `mcp` unless the variable names `cli`.

    Raises:
        MaestroUnavailable: The variable names neither transport.
    """
    raw = (os.environ if env is None else env).get(TRANSPORT_ENV, "").strip().lower() or "mcp"
    if raw not in TRANSPORTS:
        raise MaestroUnavailable(f"{TRANSPORT_ENV}={raw!r}: use one of {', '.join(TRANSPORTS)}")
    return raw


def make_maestro_driver(serial: str, *, package: str) -> MaestroDriver:
    """A driver for `package` on `serial`, after checking Maestro can reach the device at all.

    Raises:
        MaestroUnavailable: `maestro` is missing, the serial is not on the port 5037 adb server, or
            the transport variable names neither transport.
    """
    kind = transport_kind()
    executable = require_ready(serial)
    shell = ShellChannel(serial)
    transport: MaestroTransport = (
        McpTransport(executable, serial, shell)
        if kind == "mcp"
        else CliTransport(executable, serial, shell)
    )
    return MaestroDriver(serial, transport, shell, package=package)
