"""The Android environment with Maestro in place of the resident server.

Launch, permissions, device control, and evidence stay the adb environment's, unchanged. Two things
differ. Bajutsu's resident server is never started, because it would contend with Maestro's own
on-device driver for the one UI automation connection. And teardown releases the transport first,
so no Maestro driver outlives the lease holding that connection.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from bajutsu.common.config import Effective
from bajutsu.common.drivers import base
from bajutsu.common.platform_lifecycle.environments.android import AndroidEnvironment

if TYPE_CHECKING:
    # Type-only: a runtime import would place this runtime-checkable protocol under `drivers/`,
    # where the tracing proxy's protocol inventory test walks.
    from bajutsu.common.platform_lifecycle.environments.android import ResidentServerLike

from .maestro_driver import MaestroDriver


class MaestroEnvironment(AndroidEnvironment):
    """`AndroidEnvironment` without the resident server, releasing Maestro at teardown."""

    def _make_resident(
        self,
        *,
        apk_dir: str | None = None,  # noqa: ARG002  # parent signature
        native_z: bool = False,  # noqa: ARG002  # parent signature
        read_retries: int = 1,  # noqa: ARG002  # parent signature
        restart: bool = True,  # noqa: ARG002  # parent signature
    ) -> ResidentServerLike | None:
        return None

    def teardown(self, driver: base.Driver, eff: Effective) -> None:
        # The drivers this environment built, not `driver`: the run may hand back a wrapping proxy.
        built = [*self._drivers.values(), self._primary_driver]
        try:
            made = [d for d in dict.fromkeys(built) if isinstance(d, MaestroDriver)]
            for maestro_driver in made:
                maestro_driver.close()
        finally:
            super().teardown(driver, eff)
