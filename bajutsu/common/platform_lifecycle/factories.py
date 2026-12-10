"""The `environment_for` factory — the seam that ends per-actuator branching in the runner."""

from __future__ import annotations

from bajutsu.common.backend_cli import simctl
from bajutsu.common.platform_lifecycle.environments.android import AndroidEnvironment
from bajutsu.common.platform_lifecycle.environments.fake import FakeEnvironment
from bajutsu.common.platform_lifecycle.environments.web import WebEnvironment
from bajutsu.common.platform_lifecycle.environments.xcuitest import XcuitestEnvironment
from bajutsu.common.platform_lifecycle.environments.xcuitest_live import (
    XcuitestLiveEnvironment,
    is_webdriver_endpoint,
)
from bajutsu.common.platform_lifecycle.protocols import Environment, ProvisionProfile


def environment_for(
    actuator: str,
    udid: str,
    env_run: simctl.RunFn = simctl.real_run,
    *,
    provision: ProvisionProfile | None = None,
    respawn: bool = False,
) -> Environment:
    """The `Environment` for *actuator* — the seam that ends per-actuator branching in the runner.

    `provision` carries a device provider's readiness report (BE-0236): a cloud device handed over
    already booted / with the app installed lets the environment skip that setup. None (the default,
    the local provider's inert profile) runs the full bring-up, so an omitted argument is unchanged.
    The Android and XCUITest environments consult it; the others accept the run's default and
    ignore it.

    `respawn` marks a mid-run *re-*bring-up: the pool has already cold-spawned this device once this
    run and a crash evicted its warm resident, so the Simulator is booted and the app installed. Only
    the XCUITest Simulator environment uses it (to pick a tighter cold-start readiness ceiling); the
    others have no resident to respawn and ignore it. False (a first bring-up) is unchanged.
    """
    if actuator == "playwright":
        return WebEnvironment(actuator)
    if actuator == "adb":
        # The Android environment drives adb (its own `argv -> stdout` runner), not simctl, so the
        # simctl-typed `env_run` does not apply — it uses adb's default runner.
        return AndroidEnvironment(actuator, udid, provision=provision)
    if actuator == "maestro":
        # The Android environment without the resident server, which would contend with Maestro's
        # own driver for UI automation. Imported here so the opt-in package stays off the default path.
        from bajutsu.common.drivers.maestro.environment import MaestroEnvironment

        return MaestroEnvironment(actuator, udid, provision=provision)
    if actuator == "fake":
        return FakeEnvironment(actuator, udid, env_run)
    if actuator == "xcuitest":
        # A WebDriver endpoint (the `appium` provider's live udid spec) takes the live route: a
        # WebDriver session against the reserved device, off the simctl / xcodebuild udid machinery
        # that structurally cannot carry a URL (BE-0238). The URL scheme is the routing signal.
        if is_webdriver_endpoint(udid):
            return XcuitestLiveEnvironment(actuator, udid)
        return XcuitestEnvironment(actuator, udid, env_run, provision=provision, respawn=respawn)
    # Every implemented actuator is handled above; an unknown one reaching here is a caller bug
    # (selection should have rejected it). Fail loudly rather than silently mis-routing.
    raise ValueError(f"no environment for actuator: {actuator!r}")
