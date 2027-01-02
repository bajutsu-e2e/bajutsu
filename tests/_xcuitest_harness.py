"""The XCUITest realization of the driver conformance contract, shared by the on-device modules.

Importing it needs no Simulator, so each module keeps its own skip; only a harness method reads
`BAJUTSU_CONFORMANCE_UDID`.
"""

from __future__ import annotations

import os
from pathlib import Path

from driver_conformance import OnDeviceConformanceHarness

from bajutsu.common.backend_cli import simctl
from bajutsu.common.drivers import base


class XcuitestConformanceHarness(OnDeviceConformanceHarness):
    """Realizes each conformance screen by writing the spec file the app polls.

    The shared `with_screen` / condition-backed `_await_screen` live in the base
    (`OnDeviceConformanceHarness`); this backend supplies only `_realize` — an atomic write of the
    identifier spec to the app's `conformance-spec.txt`. A file write rather than a relaunch, so the
    resident XCUITest runner survives the whole suite.
    """

    def __init__(self, backend: str, driver: base.Driver, spec_path: Path) -> None:
        super().__init__(backend, driver)
        self._spec_path = spec_path

    def _realize(self, ids: list[str]) -> None:
        # Atomic write (temp + replace): the app polls this file, so a partial read would render a
        # garbled screen. The Documents dir may not exist until first written, hence mkdir.
        self._spec_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._spec_path.with_suffix(".tmp")
        tmp.write_text(",".join(ids))
        tmp.replace(self._spec_path)

    # The `app:` contract enters Settings, not the contract's default Safari. Both ship on every
    # Simulator, but Safari's first launch brings up WebKit's process family, and on CI the runner
    # dropped `POST /app/enter` mid-switch in 3 of 15 red conformance jobs. The tests after it ran up
    # to minutes slower in those jobs. Settings is the same switch without that load, and Android's
    # harness already enters its own Settings.
    other_app = "com.apple.Preferences"

    # `ScrollVelocity.longDragLength` in the runner, in points. `test_scroll_velocity_sync.py` holds
    # the two equal.
    scroll_band_edge = 150.0

    def clipboard_text(self) -> str:
        # The Simulator's pasteboard through `simctl pbpaste`, where XCUITest's copy lands (#2390).
        # `get_clipboard` retries the host's transient pasteboard-sync stall, and the contract waits
        # for the copied token, since the sync can also lag the copy.
        return simctl.Env(os.environ["BAJUTSU_CONFORMANCE_UDID"]).get_clipboard()
