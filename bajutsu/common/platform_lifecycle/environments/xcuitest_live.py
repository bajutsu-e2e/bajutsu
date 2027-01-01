"""The live-route XCUITest lifecycle: open a WebDriver session, no simctl / xcodebuild (BE-0238).

The local XCUITest environment runs the simctl device-prep and an `xcodebuild test-without-building`
subprocess. A reserved device behind an Appium / WebDriver endpoint needs neither: the grid already
holds the device booted with its build installed (the BE-0236 `ProvisionProfile` the `appium`
provider reports), so this environment simply opens a WebDriver session against the endpoint, hands
the run an `XcuitestLiveDriver` bound to it, and closes the session on teardown.

`environment_for` selects this environment when the xcuitest actuator's udid spec is an `http(s)://`
endpoint (`is_webdriver_endpoint`). The URL scheme is the routing signal: it is exactly the value the
shared `device_id` policy rejects, so recognizing it up front both selects the live path and keeps
the endpoint clear of the simctl / xcodebuild udid machinery, which structurally cannot carry a URL.
That same reason forces the simctl-backed seam methods off: `resolve_device`, the device catalog, the
`DeviceControl` controller, and the relauncher all build a `simctl.Env(udid)` that would reject the
URL, so each is overridden to the live route's shape (pass the endpoint through, no catalog, no
controller, relaunch deferred to Slice B).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from pathlib import Path

from bajutsu.common.capability.settings_support import enforce_settings
from bajutsu.common.config import Effective, require_ios
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.crawl_seams import Reset
from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest_live import (
    WdTransportFn,
    WebDriverClient,
    WebDriverError,
    XcuitestLiveDriver,
    _raw_wd_transport,
)
from bajutsu.common.orchestrator import DeviceControl, RelaunchFn
from bajutsu.common.platform_lifecycle.environments.ios import _DeviceEnvironment
from bajutsu.common.scenario import Scenario


def is_webdriver_endpoint(udid: str) -> bool:
    """Whether *udid* is a WebDriver endpoint (an `http(s)://` URL) rather than a device id.

    The routing signal for the live route: a URL is exactly what the shared `device_id` policy
    rejects, so it can never collide with a real simctl / device udid.
    """
    return udid.startswith(("http://", "https://"))


class XcuitestLiveEnvironment(_DeviceEnvironment):
    """Drive a reserved iOS device over a WebDriver endpoint, off the simctl / xcodebuild path.

    Shares the device-style lease surface (`_DeviceEnvironment`) but overrides every method that would
    reach simctl with the URL endpoint. The transport is injectable (`transport_factory`) so the
    session lifecycle is exercised against a fake WebDriver endpoint with no grid on the gate, the same
    way the local driver injects its wire.
    """

    def __init__(
        self,
        actuator: str,
        endpoint: str,
        *,
        transport_factory: Callable[[str], WdTransportFn] = _raw_wd_transport,
    ) -> None:
        # The endpoint stands in for the udid on the shared base; every simctl-touching method it backs
        # is overridden below, so the base's `env_run` is never exercised.
        super().__init__(actuator, endpoint)
        self._endpoint = endpoint
        self._transport_factory = transport_factory
        self._client: WebDriverClient | None = None

    def start(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        *,
        extra_env: Mapping[str, str] | None = None,
        record_video_dir: Path | None = None,  # noqa: ARG002  # Environment shape
        permissions: Mapping[str, str] | None = None,
    ) -> base.Driver:
        # A reserved cloud device is booted with its build installed (the provider's ProvisionProfile),
        # so there is no simctl bring-up here — the endpoint never reaches the udid machinery. The
        # bundle id tells Appium which installed app to drive.
        #
        # The route's settings table refuses every precondition this transport does not wire yet
        # (BE-0467), unless the target ignores it; an ignored one is simply never read here.
        pre, _ = enforce_settings(self._actuator, eff, pre, permissions, self._endpoint)
        # Bajutsu's own launch keys (`BAJUTSU_MOCKS` and the like) sit outside the table, yet this
        # route cannot pass them either, so a scenario relying on them still fails loudly here.
        if extra_env or pre.launch_env:
            raise base.UnsupportedAction(
                "Bajutsu's own launch environment (extra_env, BAJUTSU_* keys) is not yet wired "
                "on the live WebDriver route (BE-0238 Slice B)"
            )
        ios = require_ios(eff)
        self._client = WebDriverClient(self._transport_factory(self._endpoint))
        self._client.new_session(
            {
                "platformName": "iOS",
                "appium:automationName": "XCUITest",
                "appium:bundleId": ios.bundle_id,
            }
        )
        driver = XcuitestLiveDriver(self._client)
        try:
            driver.await_ready()
        except Exception:
            self._client.delete_session()
            raise
        return driver

    def teardown(self, driver: base.Driver, eff: Effective) -> None:  # noqa: ARG002  # Environment shape
        # Close the WebDriver session; the grid, not this run, owns the device, so there is no simctl
        # terminate (the base's teardown) to run. A grid that already expired the session, or a
        # connection reset while the run winds down, is the same "already-gone resource" the guarded
        # teardown pair (CalledProcessError/OSError) exists to warn away — but `WebDriverError`
        # subclasses `RuntimeError`, not `OSError`, so it is suppressed here, at the backend, rather
        # than grow that pair with a fifth class (BE-0342, mirroring `PlaywrightDriver.close()`'s own
        # suppression). Clearing `self._client` unconditionally also makes a second call a no-op.
        if self._client is not None:
            with contextlib.suppress(WebDriverError):
                self._client.delete_session()
            self._client = None

    def resolve_device(self, udid: str) -> str:
        # The endpoint is already the concrete handle; passing it through simctl would reject the URL.
        return udid

    def device_catalog(self) -> dict[str, dict[str, str]]:
        # No simctl catalog for a remote grid — a first-class empty map, like a driver-observed
        # platform, so the report simply omits the device model / OS.
        return {}

    def captures_video(self) -> bool:
        # No simctl interval on the live route; `XcuitestLiveDriver.driver_interval` returns `None`
        # for every kind in Slice A, including "video". Returning `True` here (the base value) would
        # have `record` tag a scenario with `capture: [video]` that silently records nothing on replay.
        return False

    def controller(self, eff: Effective) -> DeviceControl | None:  # noqa: ARG002  # Environment shape
        # simctl device control cannot reach a cloud device; the preflight (Slice C) narrows the
        # device-control capabilities away, and here the runner reads `None` as "no device control".
        return None

    def crawl_reset(self, eff: Effective) -> Reset:  # noqa: ARG002  # Environment shape
        # Crawl reset terminates and relaunches the app via simctl in the base; simctl cannot reach a
        # cloud device. Raise clearly from the closure rather than letting `simctl.Env(endpoint)` crash
        # with a confusing DeviceError (live-route crawl support is a follow-on slice).
        def reset(driver: base.Driver) -> None:  # noqa: ARG001  # Reset shape; refuses instead
            raise base.UnsupportedAction(
                "crawl_reset is not yet wired on the live WebDriver route (BE-0238 Slice B)"
            )

        return reset

    def relauncher(
        self,
        eff: Effective,  # noqa: ARG002  # Environment shape
        scenario: Scenario,  # noqa: ARG002
        driver: base.Driver,  # noqa: ARG002
        *,
        extra_env: Mapping[str, str] | None = None,  # noqa: ARG002
    ) -> RelaunchFn:
        # Building the relaunch fn must not touch simctl (the base builds a `simctl.Env(endpoint)`).
        # Relaunch over WebDriver (recreate the session) is Slice B; until then a scenario that
        # actually relaunches fails loudly rather than silently no-op'ing (determinism first).
        def relaunch(opts: object) -> None:  # noqa: ARG001  # RelaunchFn shape; refuses instead
            raise base.UnsupportedAction(
                "relaunch is not yet wired on the live WebDriver route (BE-0238 Slice B)"
            )

        return relaunch
