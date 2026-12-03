"""An explicit web viewport: the target keys and the `setViewport` step (BE-0528).

Covers the `runsOn.browser.viewport` / `deviceScaleFactor` config and its refusal beside a device
preset, the `new_context` arguments it becomes (on the first context, after `reset_context` and
`relaunch`, and on every browser of a matrix), the `setViewport` step's model, handler, size wait and
timeout message, the `viewportResize` capability's narrowing and preflight, and code generation.
"""

from __future__ import annotations

import sys
from typing import Any, cast

import pytest
from pydantic import ValidationError

from bajutsu.codegen import playwright as pw_codegen
from bajutsu.codegen import uiautomator as ua_codegen
from bajutsu.codegen import xcuitest as xc_codegen
from bajutsu.common.backend_cli import simctl
from bajutsu.common.backends import capabilities_for, capabilities_for_route, capabilities_for_run
from bajutsu.common.capability import capability_preflight
from bajutsu.common.config import Effective, WebConfig, load_config, resolve
from bajutsu.common.devices.runs import unpack_conditions
from bajutsu.common.drivers import base
from bajutsu.common.drivers.adb.adb_driver import AdbDriver
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.playwright import PlaywrightDriver, _size_context_kwargs, _Started
from bajutsu.common.drivers.tracing import _TRACED_METHODS
from bajutsu.common.drivers.webview.web_context_driver import WebContextDriver
from bajutsu.common.drivers.xcuitest.xcuitest_driver import XcuitestDriver
from bajutsu.common.drivers.xcuitest_live.xcuitest_live_driver import XcuitestLiveDriver
from bajutsu.common.orchestrator import _action_of, run_scenario
from bajutsu.common.scenario import Scenario, Step, load_scenarios
from bajutsu.run.device_matrix import apply_engine

# --- Target config ---


def _target(browser: str) -> str:
    return (
        "targets:\n"
        "  web:\n"
        "    platform: web\n"
        "    subject: {url: 'http://127.0.0.1:8787/'}\n"
        f"    runsOn: {{browser: {browser}}}\n"
    )


def _web(eff: Effective) -> WebConfig:
    assert isinstance(eff.platform_config, WebConfig)
    return eff.platform_config


def test_viewport_and_scale_resolve_onto_the_web_config() -> None:
    cfg = load_config(_target("{viewport: {width: 768, height: 1024}, deviceScaleFactor: 2}"))
    web = _web(resolve(cfg, "web"))
    assert (web.viewport, web.device_scale_factor, web.device_mode) == ((768, 1024), 2.0, "desktop")


def test_a_target_without_the_keys_is_unchanged() -> None:
    web = _web(resolve(load_config(_target("{kind: chromium}")), "web"))
    assert (web.viewport, web.device_scale_factor) == (None, None)


def test_either_key_may_appear_alone() -> None:
    assert _web(resolve(load_config(_target("{deviceScaleFactor: 3}")), "web")).viewport is None
    web = _web(resolve(load_config(_target("{viewport: {width: 1440, height: 900}}")), "web"))
    assert web.device_scale_factor is None


@pytest.mark.parametrize(
    ("keys", "named"),
    [
        ("viewport: {width: 768, height: 1024}", "runsOn.browser.viewport cannot"),
        ("deviceScaleFactor: 2", "runsOn.browser.deviceScaleFactor cannot"),
        (
            "viewport: {width: 768, height: 1024}, deviceScaleFactor: 2",
            "runsOn.browser.viewport and runsOn.browser.deviceScaleFactor cannot",
        ),
    ],
)
def test_a_size_beside_a_preset_fails_at_load(keys: str, named: str) -> None:
    with pytest.raises(ValidationError) as caught:
        load_config(_target(f"{{emulate: iPhone 13, {keys}}}"))
    message = str(caught.value)
    assert named in message
    assert "runsOn.browser.emulate 'iPhone 13'" in message


def test_the_desktop_default_combines_with_a_size() -> None:
    cfg = load_config(_target("{emulate: desktop, viewport: {width: 768, height: 1024}}"))
    assert _web(resolve(cfg, "web")).viewport == (768, 1024)


@pytest.mark.parametrize(
    "viewport",
    [
        "{width: 0, height: 1024}",
        "{width: 768, height: -1}",
        "{width: '768', height: 1024}",
        "{width: 768.5, height: 1024}",
        "{width: 768}",
    ],
)
def test_a_bad_viewport_fails_at_load(viewport: str) -> None:
    with pytest.raises(ValidationError):
        load_config(_target(f"{{viewport: {viewport}}}"))


@pytest.mark.parametrize("scale", ["0", "-1"])
def test_a_non_positive_scale_fails_at_load(scale: str) -> None:
    with pytest.raises(ValidationError):
        load_config(_target(f"{{deviceScaleFactor: {scale}}}"))


def test_the_size_is_not_a_run_condition() -> None:
    raw = {"browser": {"kind": "chromium", "viewport": {"width": 1, "height": 2}, "emulate": "x"}}
    assert unpack_conditions({**raw, "browser": {**raw["browser"], "deviceScaleFactor": 2}}) == {
        "browser.kind": "chromium"
    }


def test_every_matrix_browser_keeps_the_size() -> None:
    cfg = load_config(
        _target("{kind: [chromium, firefox, webkit], viewport: {width: 768, height: 1024}}")
    )
    eff = resolve(cfg, "web")
    for engine in ("chromium", "firefox", "webkit"):
        web = _web(apply_engine(eff, engine))
        assert (web.browser, web.viewport) == (engine, (768, 1024))


# --- Context creation ---


def test_size_kwargs_set_only_the_screen_fields() -> None:
    assert _size_context_kwargs(None, None) == {}
    assert _size_context_kwargs((768, 1024), 2) == {
        "viewport": {"width": 768, "height": 1024},
        "device_scale_factor": 2,
    }
    assert _size_context_kwargs(None, 1.5) == {"device_scale_factor": 1.5}


class _Page:
    """The slice of a Playwright page the context and resize paths touch."""

    def __init__(self, reports: tuple[int, int] = (1280, 720), fail: Exception | None = None):
        self.reports = reports
        self.fail = fail
        self.resized: list[dict[str, int]] = []
        self.waits: list[tuple[str, Any, float | None]] = []

    def set_viewport_size(self, viewport_size: dict[str, int]) -> None:
        self.resized.append(viewport_size)

    def wait_for_function(
        self, expression: str, *, arg: Any = None, timeout: float | None = None
    ) -> object:
        self.waits.append((expression, arg, timeout))
        if self.fail is not None:
            raise self.fail
        return None

    def evaluate(self, expression: str) -> Any:
        assert "innerWidth" in expression
        return list(self.reports)

    def goto(self, url: str) -> object:
        return None

    def on(self, event: str, handler: object) -> None:
        pass


class _Context:
    def __init__(self, page: _Page) -> None:
        self.page = page

    def new_page(self) -> _Page:
        return self.page

    def close(self) -> None:
        pass


class _Browser:
    def __init__(self) -> None:
        self.context_kwargs: list[dict[str, Any]] = []

    def new_context(self, **kwargs: Any) -> _Context:
        self.context_kwargs.append(kwargs)
        return _Context(_Page())

    def close(self) -> None:
        pass


class _Pw:
    devices: dict[str, Any] = {}  # noqa: RUF012  # read-only stand-in for playwright.devices

    def stop(self) -> None:
        pass


def _sized_driver(browser: _Browser, starts: list[int]) -> PlaywrightDriver:
    def starter(_headless: bool) -> _Started:
        starts.append(1)
        ctx = browser.new_context(reduced_motion="reduce")
        return _Started(_Pw(), browser, ctx, cast(Any, ctx.page))

    return PlaywrightDriver(
        "http://app.test/", viewport=(768, 1024), device_scale_factor=2, starter=starter
    )


def test_reset_context_rebuilds_the_target_size_with_a_desktop_face() -> None:
    browser = _Browser()
    drv = _sized_driver(browser, [])
    drv.reset_context()
    assert browser.context_kwargs[-1] == {
        "reduced_motion": "reduce",
        "viewport": {"width": 768, "height": 1024},
        "device_scale_factor": 2,
    }


def test_the_next_context_starts_at_the_target_size_after_a_resize() -> None:
    # A `setViewport` changes only the live page; the next scenario's fresh context comes from config.
    browser = _Browser()
    drv = _sized_driver(browser, [])
    drv.reset_context()
    page = cast(_Page, drv._page)
    page.reports = (375, 812)
    drv.set_viewport(375, 812, 5)
    drv.reset_context()
    assert browser.context_kwargs[-1]["viewport"] == {"width": 768, "height": 1024}


def test_relaunch_rebuilds_through_the_same_starter() -> None:
    browser = _Browser()
    starts: list[int] = []
    drv = _sized_driver(browser, starts)
    drv.relaunch()
    assert len(starts) == 2


class _FakeEngine:
    def __init__(self) -> None:
        self.browser = _Browser()

    def launch(self, **_kwargs: Any) -> _Browser:
        return self.browser


class _FakeSyncPw:
    def __init__(self) -> None:
        self.chromium = _FakeEngine()
        self.firefox = _FakeEngine()
        self.webkit = _FakeEngine()
        self.devices: dict[str, Any] = {}

    def start(self) -> _FakeSyncPw:
        return self

    def stop(self) -> None:
        pass


@pytest.mark.parametrize("kind", ["chromium", "firefox", "webkit"])
def test_the_first_context_of_every_engine_carries_the_size(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    pw = _FakeSyncPw()
    monkeypatch.setitem(sys.modules, "playwright", type(sys)("playwright"))
    sync_api = type(sys)("playwright.sync_api")
    sync_api.sync_playwright = lambda: pw  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_api)
    PlaywrightDriver("http://app.test/", browser=kind, viewport=(768, 1024))
    kwargs = getattr(pw, kind).browser.context_kwargs[0]
    assert kwargs == {"reduced_motion": "reduce", "viewport": {"width": 768, "height": 1024}}


# --- The `setViewport` step: model ---


def _one(body: str) -> str:
    return f"- name: t\n  steps:\n    - {body}\n"


def test_parse_the_step() -> None:
    step = load_scenarios(_one("setViewport: {width: 375, height: 812, timeout: 5}"))[0].steps[0]
    assert step.set_viewport is not None
    assert (step.set_viewport.width, step.set_viewport.height) == (375, 812)
    assert step.set_viewport.timeout == 5
    assert _action_of(step) == "set_viewport"


@pytest.mark.parametrize(
    "value",
    [
        {"width": 375, "height": 812},
        {"width": 0, "height": 812, "timeout": 5},
        {"width": "375", "height": 812, "timeout": 5},
        {"width": 375, "height": 812, "timeout": 0},
        {"width": 375, "height": 812, "timeout": 5, "deviceScaleFactor": 2},
    ],
    ids=["no-timeout", "zero-width", "string-width", "zero-timeout", "scale"],
)
def test_a_bad_step_fails_at_load(value: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"setViewport": value})


# --- Handler and the fake driver ---


def test_fake_run_dispatches_set_viewport() -> None:
    driver = FakeDriver(screen=[])
    yaml = _one("setViewport: {width: 375, height: 812, timeout: 5}")
    result = run_scenario(driver, load_scenarios(yaml)[0])
    assert result.ok, result.failure
    assert driver.actions == [("set_viewport", (375, 812, 5.0))]
    assert driver.viewport() == (375.0, 812.0)


@pytest.mark.parametrize(
    "driver_cls", [AdbDriver, XcuitestDriver, XcuitestLiveDriver, WebContextDriver]
)
def test_non_web_backends_refuse(driver_cls: Any) -> None:
    # Called unbound: the refusal reads no driver state, so no device is needed to pin it.
    with pytest.raises(base.UnsupportedAction, match="setViewport"):
        driver_cls.set_viewport(cast(Any, None), 375, 812, 5)
    assert base.Capability.VIEWPORT_RESIZE not in getattr(driver_cls, "CAPABILITIES", frozenset())


def test_the_tracing_wrapper_forwards_set_viewport() -> None:
    assert "set_viewport" in _TRACED_METHODS


# --- Playwright `set_viewport`: resize, then wait on the reported size ---


def test_set_viewport_resizes_then_waits_on_the_reported_size() -> None:
    page = _Page()
    drv = PlaywrightDriver("http://app.test/", page=cast(Any, page))
    drv.set_viewport(375, 812, 5)
    assert page.resized == [{"width": 375, "height": 812}]
    ((expression, arg, timeout),) = page.waits
    assert "window.innerWidth === w" in expression and "window.innerHeight === h" in expression
    assert (arg, timeout) == ([375, 812], 5000)
    assert [(r.gesture, r.via) for r in drv.drain_actuations().records] == [
        ("setViewport", "window")
    ]


class _PwError(Exception):
    """Stands in for Playwright's `Error`, which the gate env does not install."""


class _PwTimeout(_PwError):
    pass


# The driver recognizes Playwright's timeout by class name; assigned so the builtin isn't shadowed.
_PwTimeout.__name__ = "TimeoutError"


@pytest.fixture
def _pw_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sys.modules["bajutsu.common.drivers.playwright._functions"], "_PW_ERRORS", (_PwError,)
    )


@pytest.mark.usefixtures("_pw_errors")
def test_a_size_the_page_never_reports_fails_the_step_with_both_sizes() -> None:
    page = _Page(reports=(980, 812), fail=_PwTimeout("Timeout 5000ms exceeded."))
    drv = PlaywrightDriver("http://app.test/", page=cast(Any, page))
    with pytest.raises(base.SelectorError) as caught:
        drv.set_viewport(375, 812, 5)
    assert str(caught.value) == (
        "setViewport: the page reports 980x812 after 5s, not the requested 375x812"
    )


@pytest.mark.usefixtures("_pw_errors")
def test_any_other_browser_error_stays_a_wedge() -> None:
    page = _Page(fail=_PwError("Target page, context or browser has been closed"))
    drv = PlaywrightDriver("http://app.test/", page=cast(Any, page))
    with pytest.raises(simctl.DeviceError):
        drv.set_viewport(375, 812, 5)


# --- Capability: advertised by the web backend, dropped under a device preset ---


def test_the_web_backend_and_route_advertise_the_capability() -> None:
    assert base.Capability.VIEWPORT_RESIZE in capabilities_for("playwright")
    assert base.Capability.VIEWPORT_RESIZE in capabilities_for_route("web")
    for actuator in ("xcuitest", "adb"):
        assert base.Capability.VIEWPORT_RESIZE not in capabilities_for(actuator)


def test_run_capabilities_drop_the_token_for_a_preset_target() -> None:
    preset = resolve(load_config(_target("{emulate: iPhone 13}")), "web")
    desktop = resolve(load_config(_target("{viewport: {width: 768, height: 1024}}")), "web")
    assert base.Capability.VIEWPORT_RESIZE not in capabilities_for_run("playwright", preset)
    # The one other per-run narrowing is `fullPageScreenshot`, empty per kind until capture lands (BE-0536).
    assert capabilities_for_run("playwright", desktop) == capabilities_for("playwright") - {
        base.Capability.FULL_PAGE_SCREENSHOT
    }


def test_the_live_driver_narrows_as_the_run_set_does() -> None:
    page = cast(Any, _Page())
    phone = PlaywrightDriver("http://app.test/", device_mode="iPhone 13", page=page)
    assert base.Capability.VIEWPORT_RESIZE not in phone.capabilities()
    desktop = PlaywrightDriver("http://app.test/", page=page)
    assert base.Capability.VIEWPORT_RESIZE in desktop.capabilities()


# --- Preflight ---

_STEP = {"setViewport": {"width": 375, "height": 812, "timeout": 5}}
_REASON = (
    "setViewport (resize the page; web only, not with a runsOn.browser.emulate device preset) "
    "needs 'viewportResize'"
)


def _sc(*steps: object) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": list(steps)})


@pytest.mark.parametrize("actuator", ["xcuitest", "adb"])
def test_preflight_refuses_the_step_on_a_mobile_backend(actuator: str) -> None:
    reasons = capability_preflight.unsupported(
        _sc({"tap": {"id": "ok"}}, _STEP), capabilities_for(actuator)
    )
    assert reasons == [f"step 2: {_REASON}"]
    assert capability_preflight.unsupported(_sc(_STEP), capabilities_for("playwright")) == []


def test_preflight_sees_the_step_inside_a_web_block_on_a_mobile_target() -> None:
    sc = _sc({"web": {"within": {"id": "host"}, "steps": [{"tap": {"id": "a"}}, _STEP]}})
    assert capability_preflight.unsupported(sc, capabilities_for("xcuitest")) == [
        f"step 1 > web[1]: {_REASON}"
    ]


def test_preflight_refuses_the_step_on_a_preset_target() -> None:
    preset = resolve(load_config(_target("{emulate: iPhone 13}")), "web")
    caps = capabilities_for_run("playwright", preset)
    assert capability_preflight.unsupported(_sc(_STEP), caps) == [f"step 1: {_REASON}"]


# --- Code generation ---


def _step() -> Step:
    return Step.model_validate(_STEP)


def test_playwright_codegen_resizes_and_waits() -> None:
    wait = (
        "await page.waitForFunction(([w, h]) => window.innerWidth === w && "
        "window.innerHeight === h, [375, 812], { timeout: 5000 });"
    )
    assert pw_codegen._emit_step(_step()) == [
        "await page.setViewportSize({ width: 375, height: 812 });",
        wait,
    ]


def test_mobile_codegen_emits_a_labeled_comment() -> None:
    expected = "// TODO: setViewport(width: 375, height: 812) — web-only; not generated"
    assert xc_codegen._emit_step(_step()) == [expected]
    assert ua_codegen._emit_step(_step()) == [expected]


def test_a_resize_arms_the_navigation_settle_like_any_input() -> None:
    # A router may swap the document on a width change, so the next read settles first (#2432).
    drv = PlaywrightDriver("http://app.test/", page=cast(Any, _Page()))
    drv.set_viewport(375, 812, 5)
    assert drv._input_since_read is True


def test_a_resize_moves_the_scrollable_fake_viewport_too() -> None:
    # In scrollable mode `scroll` clamps against `_viewport`, so it must follow the new size.
    driver = FakeDriver(screen=[], viewport=(1280.0, 720.0))
    driver.set_viewport(375, 812, 5)
    assert driver.viewport() == (375.0, 812.0)
    assert driver._viewport == (375.0, 812.0)
