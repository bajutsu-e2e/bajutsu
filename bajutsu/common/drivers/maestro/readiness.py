"""What has to hold before any Maestro process starts against a device."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable

from bajutsu.common.backend_cli import adb

from .errors import MaestroUnavailable
from .shell import MAESTRO_ADB_PORT, default_server_run, serials_on_default_server

MAESTRO_EXECUTABLE = "maestro"


def require_ready(
    serial: str,
    *,
    run: adb.RunFn = default_server_run,
    which: Callable[[str], str | None] = shutil.which,
) -> str:
    """The Maestro executable's path, once `serial` is known to the adb server Maestro reads.

    Maestro looks a serial up on the port 5037 server alone. When the serial is missing there it
    probes emulator ports one by one, and step 0 saw that probe wait on a console port with no
    timeout. Checking first turns that wait into a setup error naming the fix.

    Raises:
        MaestroUnavailable: `maestro` is not on PATH, or `serial` is not on the port 5037 server.
    """
    executable = which(MAESTRO_EXECUTABLE)
    if executable is None:
        raise MaestroUnavailable(
            "the maestro actuator needs the `maestro` CLI on PATH "
            "(install it from Maestro's own Homebrew tap, mobile-dev-inc/tap)"
        )
    try:
        serials = serials_on_default_server(run)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise MaestroUnavailable(
            f"could not list devices on the adb server at port {MAESTRO_ADB_PORT}: {exc}"
        ) from exc
    if serial not in serials:
        raise MaestroUnavailable(
            f"device {serial!r} is not on the adb server at port {MAESTRO_ADB_PORT}, the only one "
            "Maestro reads (it ignores ANDROID_ADB_SERVER_PORT); connect the device to that server"
        )
    return executable
