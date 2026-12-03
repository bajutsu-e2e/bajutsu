"""The one seam every Maestro call goes through, so the driver never learns which entry point runs.

Two transports implement it: the CLI (`maestro hierarchy`, `maestro test`) and the MCP server
(`inspect_screen`, `run`). Swapping or deleting one touches nothing above this protocol.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Protocol

# Maestro makes two network calls on every start, for analytics and for the update check. Turning
# both off keeps a run from depending on either.
MAESTRO_ENV: Mapping[str, str] = {
    "MAESTRO_CLI_NO_ANALYTICS": "1",
    "MAESTRO_DISABLE_UPDATE_CHECK": "true",
}

# Which transport `BAJUTSU_MAESTRO_TRANSPORT` selects. An environment variable, not a config field:
# the switch serves an experiment rather than a per-app need, and a schema field would make a
# removal need a config migration.
TRANSPORT_ENV = "BAJUTSU_MAESTRO_TRANSPORT"
TRANSPORTS = ("mcp", "cli")


def maestro_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment every Maestro process starts with: the caller's, plus the two switches."""
    env = dict(os.environ if base_env is None else base_env)
    env.update(MAESTRO_ENV)
    return env


class MaestroTransport(Protocol):
    """Read the screen and run one-command flows on one device.

    Every method names the device itself; the caller never passes a serial per call.
    """

    def hierarchy(self) -> str:
        """The raw view hierarchy, as the entry point prints it (`hierarchy.parse` reads both).

        Raises:
            MaestroTransportError: The request never reached Maestro.
            MaestroActUncertain: The request left and no reply came.
        """
        ...

    def run_flow(self, yaml: str, timeout: float) -> None:
        """Run one flow and return once Maestro reports it complete.

        Raises:
            MaestroTransportError: The request never reached Maestro; safe to retry.
            MaestroActUncertain: The request left and no reply came; never resend.
            MaestroFlowFailed: Maestro replied that the flow failed.
        """
        ...

    def describe(self) -> str:
        """The Maestro version string the server or CLI reports."""
        ...

    def close(self) -> None:
        """Release the process and leave no Maestro driver holding the device's UI automation."""
        ...
