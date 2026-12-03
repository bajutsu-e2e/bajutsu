"""How a call into Maestro can end other than cleanly, split by what the driver may do next.

The split mirrors the adb actuator's own (BE-0339): a request that never left may be retried, a
request that left with no reply may have landed and is never resent, and a reply that names an
error fails the step.
"""

from __future__ import annotations

from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers import base


class MaestroTransportError(Exception):
    """The request never reached Maestro: a spawn failure, or a pipe closed before the write.

    Nothing reached the device, so the driver restarts the transport and retries once.
    """


class MaestroActUncertain(Exception):
    """The request left, and no reply came: a timeout, or the process ended mid-call.

    A tap may have landed. The driver logs it and carries on as if it did, and never resends it,
    since an extra gesture can corrupt the rest of a scenario while a missed one fails one wait.
    """


class MaestroFlowFailed(base.SelectorError):
    """Maestro replied that the flow did not complete; the step fails with Maestro's own message."""


class MaestroUnavailable(device_errors.DeviceError):
    """Maestro cannot be started against this device at all (not installed, or the serial unseen).

    Raised before any Maestro process starts, so a missing prerequisite reads as a clear setup error
    rather than as Maestro's own emulator-port probe, which can wait on a console port forever. A
    `DeviceError`, so the CLI reports it and exits 2 as for any other device that cannot be used.
    """
