"""The device-style lifecycle base shared by the simctl family.

`_DeviceEnvironment` holds the lease-shaping methods the simctl family (XCUITest, fake) share.
XCUITest adds its own `start` sequence; the fake backend, which drives no device, also overrides
every method that would narrow the target to iOS or drive the Simulator (issue #2208).
"""

from __future__ import annotations

from collections.abc import Mapping

from bajutsu.common.backend_cli import simctl
from bajutsu.common.config import Effective, require_ios
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.crawl_seams import Reset
from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import Collector
from bajutsu.common.orchestrator import DeviceControl, RelaunchFn
from bajutsu.common.platform_lifecycle import readiness
from bajutsu.common.platform_lifecycle.device_control import device_control
from bajutsu.common.platform_lifecycle.environments._base import _BaseEnvironment
from bajutsu.common.platform_lifecycle.relaunchers import device_relauncher
from bajutsu.common.platform_lifecycle.webview_source import WebViewSource, http_bridge_source
from bajutsu.common.scenario import Scenario


class _DeviceEnvironment(_BaseEnvironment):
    """The device-style lifecycle: the iOS Simulator (`simctl`) backend and the fake test backend,
    which mimics the same shape without a real device.

    The lease-shaping methods (catalog, relaunch, control, teardown, the external-receiver network
    strategy) live here. The fake runs no device sequence, so it overrides `start` and every method
    that would narrow the target to iOS or drive the Simulator (issue #2208); only the best-effort
    `device_catalog` probe still reads simctl.
    """

    def __init__(
        self,
        actuator: str,
        udid: str,
        env_run: simctl.RunFn = simctl.real_run,
    ) -> None:
        self._actuator = actuator
        self._udid = udid
        self._run = env_run

    def resolve_device(self, udid: str) -> str:
        return simctl.resolve_udid(udid, self._run)

    def captures_video(self) -> bool:
        return True  # a simctl-backed device records a scenario-wide video via a simctl interval

    def device_catalog(self) -> dict[str, dict[str, str]]:
        return simctl.device_catalog(self._run)

    def webview_source(self, eff: Effective) -> WebViewSource:
        # Through `self.reach_device_port`, so a real device's usbmuxd override bridges it too.
        return http_bridge_source(self.reach_device_port, eff)

    def hook_collector(self, driver: base.Driver, scenario: Scenario) -> Collector:
        raise NotImplementedError("device backends observe network via an external receiver")

    def relauncher(
        self,
        eff: Effective,
        scenario: Scenario,
        driver: base.Driver,
        *,
        extra_env: Mapping[str, str] | None = None,
    ) -> RelaunchFn:
        return device_relauncher(self._udid, self._run, extra_env)(eff, scenario, driver)

    def controller(self, eff: Effective) -> DeviceControl | None:
        return device_control(self._udid, require_ios(eff).bundle_id, self._run)

    def teardown(self, driver: base.Driver, eff: Effective) -> None:  # noqa: ARG002  # Environment shape
        simctl.Env(self._udid, run=self._run).terminate(require_ios(eff).bundle_id)

    def start_member(
        self,
        eff: Effective,  # noqa: ARG002  # Environment shape
        pre: ResolvedPreconditions,  # noqa: ARG002
        *,
        extra_env: Mapping[str, str] | None = None,  # noqa: ARG002
        permissions: Mapping[str, str] | None = None,  # noqa: ARG002
        install: bool = True,  # noqa: ARG002
    ) -> base.Driver:
        # `XcuitestEnvironment` overrides this to share its runner between members (BE-0447); the
        # live WebDriver route drives a device it does not own and the fake backend overrides it, so
        # this is the backstop for a route preflight already refuses.
        raise base.UnsupportedAction(f"device groups are not supported on {self._actuator}")

    def install_member(self, eff: Effective, *, keep_data: bool) -> None:  # noqa: ARG002  # Environment shape
        # `XcuitestEnvironment` installs over simctl (BE-0447); a device this environment does not
        # own has no local build to install.
        raise base.UnsupportedAction(f"installApp is not supported on {self._actuator}")

    def end_member(self, driver: base.Driver, eff: Effective) -> None:  # noqa: ARG002  # Environment shape
        simctl.Env(self._udid, run=self._run).terminate(require_ios(eff).bundle_id)

    def has_devices(self) -> bool:
        return True

    def plan_lanes(self, udid_arg: str, workers: int) -> list[str]:
        udids = [self.resolve_device(u.strip()) for u in udid_arg.split(",") if u.strip()]
        return udids[: max(1, min(workers, len(udids)))]

    def crawl_reset(self, eff: Effective) -> Reset:
        # Return to a clean start the way `run` reaches any state: relaunch (not a full erase) so each
        # frontier revisit stays fast; the engine then replays the shortest path from the entry.
        e = simctl.Env(self._udid, run=self._run)
        bundle_id = require_ios(eff).bundle_id

        def reset(driver: base.Driver) -> None:
            e.terminate(bundle_id)
            e.launch(bundle_id, [*eff.launch_args, *simctl.locale_args(eff.locale)], eff.launch_env)
            readiness.await_ready(driver, ready_sel=eff.start_when, id_namespaces=eff.id_namespaces)

        return reset
