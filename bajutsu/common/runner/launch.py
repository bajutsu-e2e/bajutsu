"""Bring a device up and launch the app: erase/boot/install/launch, then wait until ready."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from bajutsu.common.backend_cli import simctl
from bajutsu.common.config import Effective
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.drivers import base, tracing
from bajutsu.common.evidence.network import TransitionSource, _no_transitions

# Readiness polling lives with the platform lifecycle now (BE-0009 Phase 0); re-exported here so
# `from bajutsu.common.runner import await_ready` and the crawl path keep their import unchanged.
from bajutsu.common.platform_lifecycle import (
    ReadinessResult,
    RunEnvironment,
    await_ready,
    environment_for,
)
from bajutsu.common.runner.recovery import guarded_teardown

__all__ = ["ReadinessResult", "await_ready", "launch_driver"]


def launch_driver(
    udid: str,
    eff: Effective,
    actuator: str,
    preconditions: ResolvedPreconditions | None = None,
    env_run: simctl.RunFn = simctl.real_run,
    extra_env: Mapping[str, str] | None = None,
    record_video_dir: Path | None = None,
    environment: RunEnvironment | None = None,
    permissions: Mapping[str, str] | None = None,
    transitions: TransitionSource = _no_transitions,
    skip_readiness: bool = False,
) -> tuple[base.Driver, ReadinessResult]:
    """Bring a device up, launch the app under config + scenario env, and return a ready driver.

    With `skip_readiness` the driver is returned as soon as the environment has started, unverified.

    The iOS backend runs the simctl lifecycle (erase → boot → install → launch). simctl `erase`
    needs a shut-down device, so an erase run shuts down first (shutdown → erase → boot); any simctl
    step that fails (e.g. the app isn't installed) is surfaced as a clean `simctl.DeviceError` so the
    CLI exits 2 instead of dumping a traceback. The web backend has no device to boot: a fresh
    browser context is the clean state and `navigate()` is the launch.

    Args:
        udid: The booted Simulator's udid; the web backend ignores it (one browser lane).
        eff: The resolved target config (bundle id / baseUrl, launch env/args, app path, locale).
        actuator: The selected actuator (`xcuitest` / `adb` / `playwright` / `fake`).
        preconditions: The scenario's preconditions (erase, reinstall mode, locale, deeplink, extra
            launch env/args). None applies the defaults.
        env_run: The subprocess runner for simctl, injectable for tests (iOS only).
        extra_env: Launch env merged in last — e.g. the per-device `BAJUTSU_COLLECTOR` url so the
            app reports to its own collector.
        record_video_dir: Web only — when set, the browser context records video here for the
            whole scenario (the `video` capture kind collects it). None records no video.
        environment: The lifecycle environment to start (and, for a stateful backend like XCUITest,
            the instance that must later tear itself down). Defaults to a fresh
            `environment_for(actuator, udid, env_run)`; the pool passes its own per-lease environment
            so the instance that starts the resident runner is the one that terminates it (BE-0240).
            A caller-supplied environment may be torn down here too, on a launch that fails after
            `env.start` (BE-0342) — a backend's `teardown` must tolerate a second call from the
            caller's own failure path.
        permissions: The scenario's `permissions` field (BE-0276), applied before the app process
            starts. None (or a platform with no mechanism) applies nothing.
        transitions: The screen-transition signal (BE-0310) `await_ready` consults as its strongest
            readiness rung; the default reports none, so a caller that doesn't pass one keeps the
            unchanged BE-0218 fallback ladder.
        skip_readiness: Return as soon as the environment has started, recording the wait as
            `skipped`. For `repl --attach` (BE-0455), whose app is wherever the operator left it, so
            waiting for the launch screen `startWhen` names would only time out.

    Returns:
        The driver bound to the launched app (already polled until its UI has rendered, unless
        `skip_readiness` skipped that poll), paired with the readiness gate's outcome (which signal declared it ready, or that readiness timed out) —
        carried so a first-wait timeout can be diagnosed from artifacts (BE-0231).

    Raises:
        device_errors.DeviceError: A device step failed, or a web target declares no `baseUrl`.
    """
    pre = preconditions or ResolvedPreconditions()
    # The per-platform startup (iOS simctl sequence, web browser context, …) lives behind the
    # `Environment` seam, so this path no longer branches on the actuator name (BE-0009 Phase 0).
    env = environment if environment is not None else environment_for(actuator, udid, env_run)
    # `env.start` can leave a runner (or browser context) up before `await_ready` finishes; if the
    # readiness probe then raises, the driver never reaches the caller. Tear that environment down
    # here so every caller inherits the same guard the pool already had around a failed lease
    # (BE-0342): the pool, `crawl`'s lane builder, `record`, and the on-device suites' lease thunk.
    # This runs for a caller-supplied `environment` too, so a backend's `teardown` must tolerate a
    # second call from the caller's own failure path. Mid-run swallow keeps a teardown hiccup from
    # masking the original launch error.
    driver: base.Driver | None = None
    try:
        with tracing.timed("lease.start"):
            driver = env.start(
                eff,
                pre,
                extra_env=extra_env,
                record_video_dir=record_video_dir,
                permissions=permissions,
            )
        with tracing.timed("lease.ready"):
            readiness = (
                ReadinessResult(True, "skipped", 0.0)
                if skip_readiness
                else await_ready(driver, ready_sel=eff.start_when, transitions=transitions)
            )
    except BaseException:
        if driver is not None:
            started = driver
            guarded_teardown(
                lambda: env.teardown(started, eff),
                mid_run=True,
                what=f"tearing down the environment on {udid} after a failed launch",
            )
        raise
    else:
        return driver, readiness
