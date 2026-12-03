"""The `maestro` actuator: Android driven through Maestro, behind a transport seam built to come out.

An opt-in experiment. `--backend maestro` selects it; `--backend android` never does. Every Maestro
call goes through `MaestroTransport`, implemented by the CLI and by the MCP server, so the driver never
learns which entry point runs. Deleting this package, its tests, its documentation sections, and the
lines the removal ledger test lists (`tests/test_maestro_removal_ledger.py`) removes the actuator.

The environment (`environment.MaestroEnvironment`) is imported from its own module, not from here, so
reading the capability constant never imports the Android environment.
"""

from .errors import (
    MaestroActUncertain,
    MaestroFlowFailed,
    MaestroTransportError,
    MaestroUnavailable,
)
from .factory import make_maestro_driver, transport_kind
from .maestro_driver import MaestroDriver
from .transport import MaestroTransport

__all__ = [
    "MaestroActUncertain",
    "MaestroDriver",
    "MaestroFlowFailed",
    "MaestroTransport",
    "MaestroTransportError",
    "MaestroUnavailable",
    "make_maestro_driver",
    "transport_kind",
]
