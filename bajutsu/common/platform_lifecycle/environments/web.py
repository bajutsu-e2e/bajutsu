"""The web (Playwright) lifecycle: a fresh browser context is the clean state, `navigate()` the launch."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from bajutsu.common import backends
from bajutsu.common.capability.settings_support import enforce_settings
from bajutsu.common.config import Effective, require_web
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.crawl_seams import AliveCheck, ClearBlocking, Recover, Reset
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers import base
from bajutsu.common.evidence.network import Collector
from bajutsu.common.orchestrator import RelaunchFn
from bajutsu.common.platform_lifecycle import readiness
from bajutsu.common.platform_lifecycle.environments._base import _BaseEnvironment
from bajutsu.common.platform_lifecycle.relaunchers import _web_relauncher
from bajutsu.common.platform_lifecycle.webview_source import NO_WEBVIEW_SOURCE, WebViewSource
from bajutsu.common.scenario import Scenario
from bajutsu.common.scenario.models.web_context import HEADER_BROWSERS, WebContext

_logger = logging.getLogger(__name__)


class WebEnvironment(_BaseEnvironment):
    """The web (Playwright) lifecycle: a fresh browser context is the clean state and `navigate()`
    is the launch. There is no device to erase/boot/install, so the sequence is just build + navigate;
    network is observed by hooking the live page, video is recorded at context creation, and a release
    closes the browser (no simctl device control).
    """

    def __init__(self, actuator: str) -> None:
        self._actuator = actuator

    def start(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        *,
        extra_env: Mapping[str, str] | None = None,  # noqa: ARG002
        record_video_dir: Path | None = None,
        permissions: Mapping[str, str] | None = None,
    ) -> base.Driver:
        # A browser has no OS permission model to pre-set and no app launch to pass values to, so the
        # route's settings table refuses them (BE-0467). Preflight normally rejects them before this is
        # reached, but preflight is skippable (a lease driven directly, `capabilities=None` in
        # runner/pipeline.py), so this is the runtime backstop. An ignored setting is never read here.
        enforce_settings(self._actuator, eff, pre, permissions)
        web = require_web(eff)
        if not web.base_url:
            raise device_errors.DeviceError(
                "web backend requires baseUrl (set targets.<name>.subject.url)"
            )
        context = _resolved_context(pre.web_context, eff.base_dir)
        _check_header_browser(context, web.browser)
        context_kwargs: dict[str, Any] = {"web_context": context} if context is not None else {}
        driver = backends.make_driver(
            self._actuator,
            "",
            base_url=web.base_url,
            headless=web.headless,
            browser=web.browser,
            device_mode=web.device_mode,
            viewport=web.viewport,
            device_scale_factor=web.device_scale_factor,
            id_attributes=web.id_attributes,
            record_video_dir=record_video_dir,
            # Passed only when set, so a driver built for a target with no block is built as before.
            **context_kwargs,
        )
        lifecycle = cast(base.BackendLifecycle, driver)  # web-only lifecycle, confined to this env
        try:
            lifecycle.navigate()
        except BaseException:
            # The caller never receives this driver, so nothing else can close it, and a live sync
            # Playwright makes every later start on this thread fail.
            try:
                lifecycle.close()
            except Exception:  # noqa: BLE001  # the start error must stay the one raised
                _logger.warning("closing the browser after a failed start failed", exc_info=True)
            raise
        return driver

    def observes_network_via_driver(self) -> bool:
        return True  # Playwright observes the live page natively

    def webview_source(self, eff: Effective) -> WebViewSource:  # noqa: ARG002  # Environment shape
        return NO_WEBVIEW_SOURCE  # the Playwright driver owns the page itself

    def records_video_up_front(self) -> bool:
        return True  # Playwright records at context-creation, before the scenario runs

    def hook_collector(self, driver: base.Driver, scenario: Scenario) -> Collector:
        from bajutsu.common.drivers.playwright import PlaywrightDriver

        # A fresh context per lease scopes the traffic; the cast names the web-only collector whose
        # `mocks` param the base Protocol widens to `list[object]`.
        return cast(PlaywrightDriver, driver).network_collector(scenario.mocks)

    def relauncher(
        self,
        eff: Effective,
        scenario: Scenario,  # noqa: ARG002  # Environment shape
        driver: base.Driver,
        *,
        extra_env: Mapping[str, str] | None = None,  # noqa: ARG002
    ) -> RelaunchFn:
        return _web_relauncher(driver, ready_sel=eff.start_when, id_namespaces=eff.id_namespaces)

    def teardown(self, driver: base.Driver, eff: Effective) -> None:  # noqa: ARG002  # Environment shape
        cast(base.BackendLifecycle, driver).close()  # web-only lifecycle, confined to this env

    def start_member(
        self,
        eff: Effective,  # noqa: ARG002  # Environment shape
        pre: ResolvedPreconditions,  # noqa: ARG002
        *,
        extra_env: Mapping[str, str] | None = None,  # noqa: ARG002
        permissions: Mapping[str, str] | None = None,  # noqa: ARG002
        install: bool = True,  # noqa: ARG002
    ) -> base.Driver:
        # A browser lane has no device for a second app to share; run preflight refuses a web target
        # in a device group before this is reached (BE-0447).
        raise base.UnsupportedAction("a web target cannot share a device with another target")

    def install_member(self, eff: Effective, *, keep_data: bool) -> None:  # noqa: ARG002  # Environment shape
        raise base.UnsupportedAction("installApp is not supported on a web target")

    def has_devices(self) -> bool:
        return False  # one browser per lane, no simctl device behind it

    def plan_lanes(self, udid_arg: str, workers: int) -> list[str]:  # noqa: ARG002  # Environment shape
        # No device to resolve (resolving "booted" would shell out to simctl and crash off-macOS);
        # the worker count alone sizes the browser lanes, each entry just one more browser.
        return ["web"] * max(1, workers)

    def crawl_reset(self, eff: Effective) -> Reset:
        # A fresh BrowserContext is the clean start (the `erase` equivalent): no cookies / storage
        # carried across visits, so a path recorded in one worker's browser replays in another.
        def reset(driver: base.Driver) -> None:
            cast(base.BackendLifecycle, driver).reset_context()  # web-only (fresh context)
            readiness.await_ready(driver, ready_sel=eff.start_when, id_namespaces=eff.id_namespaces)

        return reset

    def crawl_aliveness(self) -> AliveCheck | None:
        from bajutsu.common.drivers.playwright import PlaywrightDriver, web_is_alive

        # Each web worker owns its browser, so the health signal reads the worker's own driver — not
        # the primary — which is essential once `--workers` > 1 (BE-0077).
        def is_alive(driver: base.Driver, elements: list[base.Element]) -> bool:
            return web_is_alive(cast(PlaywrightDriver, driver), elements)

        return is_alive

    def crawl_recover(self) -> Recover | None:
        from bajutsu.common.drivers.playwright import PlaywrightDriver

        # A wedged browser (renderer crash, hung page, navigation timeout) surfaces as a DeviceError;
        # relaunch this worker's own browser so its lane heals and keeps crawling (BE-0077).
        def recover(driver: base.Driver) -> None:
            cast(PlaywrightDriver, driver).relaunch()

        return recover

    def crawl_dialog_clearer(self) -> ClearBlocking | None:
        from bajutsu.common.drivers.playwright import PlaywrightDriver

        # JS dialogs are auto-dismissed by the driver the moment they appear (they would otherwise
        # block the page); here we just report what was handled, for the screen map.
        def clear(driver: base.Driver) -> list[str]:
            return cast(PlaywrightDriver, driver).pop_dialogs()

        return clear


def _check_header_browser(context: WebContext | None, browser: str) -> None:
    """Refuse request headers on WebKit, before the browser starts (BE-0565, BE-0568).

    A request sent without its header would fail later on an assertion and hide the cause.
    """
    if context is None or not context.header_groups() or browser in HEADER_BROWSERS:
        return
    raise device_errors.DeviceError(
        f"subject.context.headers needs chromium, chrome, edge, or firefox: WebKit has no request "
        f"interception that keeps the scope (BE-0568), but this run uses {browser!r}"
    )


def _resolved_context(context: WebContext | None, base_dir: Path | None) -> WebContext | None:
    """The context block with its `storageState` made an absolute path inside the suite (BE-0529).

    A target's literal path arrives absolute: `Effective.rebased` resolved and confined it with every
    other path field. A scenario's literal path arrives relative, since the scenario schema refuses an
    absolute one, and resolves against the config's directory here; its real path must stay inside
    that directory. A `${hooks.*}`-built path arrives absolute too, confined to the scratch
    directories by the runner (`resolve_state_path`); the schema refuses every other token.
    A missing file fails before the browser starts, naming the field and not the file's contents.
    """
    if context is None or context.storage_state is None:
        return context
    root = (base_dir or Path.cwd()).resolve()
    given = Path(context.storage_state)
    path = given if given.is_absolute() else (root / given).resolve()
    if not given.is_absolute() and not path.is_relative_to(root):
        raise device_errors.DeviceError(
            f"subject.context.storageState {context.storage_state!r} resolves outside the suite root"
        )
    if not path.is_file():
        raise device_errors.DeviceError(
            f"subject.context.storageState {context.storage_state!r} is not a file"
        )
    return context.model_copy(update={"storage_state": str(path)})
