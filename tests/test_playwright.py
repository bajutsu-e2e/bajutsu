"""Tests for the Playwright web driver — browser-free via an injected fake page.

The DOM→Element parser is pure (unit-tested directly); the driver's actions are exercised
through a fake page that records mouse/keyboard calls, so the whole module is covered without
launching Chromium.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import (
    ATTRIBUTE_QUERY_JS,
    QUERY_JS,
    _norm_role,
    _str_or_none,
    parse_dom,
    parse_dom_with_attributes,
)
from bajutsu.common.drivers.playwright import PlaywrightDriver, _Started
from bajutsu.common.drivers.playwright._functions import (
    _FRAME_ATTRIBUTE_QUERY_JS,
    _FRAME_QUERY_JS,
    _call_script,
)
from bajutsu.common.evidence import FileSink


def _one(driver: base.Driver, sel: base.Selector, name: str) -> str | None:
    # One pair through the batch read; a selector failure comes back as a value, so re-raise it.
    (result,) = driver.read_attributes([(sel, name)])
    if isinstance(result, base.SelectorError):
        raise result
    return result


def _rec(**kw: Any) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "identifier": None,
        "role": None,
        "label": None,
        "value": None,
        "disabled": False,
        "selected": False,
        "frame": [0, 0, 0, 0],
    }
    rec.update(kw)
    return rec


# --- pure parser ---


def test_parse_dom_maps_fields() -> None:
    [el] = parse_dom(
        [
            _rec(
                identifier="auth.email",
                role="input",
                label="Email",
                value="a@b.com",
                frame=[10, 20, 40, 10],
            )
        ]
    )
    assert el["identifier"] == "auth.email"
    assert el["label"] == "Email"
    assert el["value"] == "a@b.com"
    assert "textField" in el["traits"]  # input role normalized to iOS-aligned trait
    assert el["frame"] == (10.0, 20.0, 40.0, 10.0)


def test_parse_dom_disabled_and_selected_traits() -> None:
    [el] = parse_dom([_rec(role="button", disabled=True, selected=True)])
    assert base.Trait.BUTTON in el["traits"]
    assert base.Trait.NOT_ENABLED in el["traits"]
    assert base.Trait.SELECTED in el["traits"]


def test_parse_dom_blank_fields_become_none() -> None:
    [el] = parse_dom([_rec(identifier="", label="", value="", role=None)])
    assert el["identifier"] is None
    assert el["label"] is None
    assert el["value"] is None
    assert el["traits"] == []  # no role -> no trait


def test_parse_dom_skips_non_dict() -> None:
    out = parse_dom([_rec(identifier="x"), "nope"])  # type: ignore[list-item]
    assert len(out) == 1
    assert out[0]["identifier"] == "x"


def test_norm_role_and_str_or_none() -> None:
    assert _norm_role("a") == base.Trait.LINK
    assert _norm_role("custom") == "custom"  # unmapped passes through
    assert _norm_role(None) is None
    assert _str_or_none("") is None
    assert _str_or_none(None) is None
    assert _str_or_none(3) == "3"


# --- expanded role mapping (BE-0024): interactive HTML elements → ACTIONABLE_TRAITS ---


def test_input_and_textbox_map_to_textfield() -> None:
    """input / textbox (ARIA) should become textField — the iOS-aligned trait that
    ACTIONABLE_TRAITS already includes, so doctor counts text inputs as actionable."""
    for role in ("input", "textbox"):
        [el] = parse_dom([_rec(role=role)])
        assert "textField" in el["traits"], f"role={role!r} should map to textField"


def test_textarea_maps_to_textview() -> None:
    """textarea should become textView — the trait for multi-line text areas."""
    [el] = parse_dom([_rec(role="textarea")])
    assert "textView" in el["traits"]


def test_checkbox_and_radio_map_to_switch() -> None:
    """checkbox / radio ARIA roles should become switch so doctor scores them."""
    for role in ("checkbox", "radio"):
        [el] = parse_dom([_rec(role=role)])
        assert "switch" in el["traits"], f"role={role!r} should map to switch"


def test_switch_role_maps_to_switch() -> None:
    """The ARIA switch role should map to the switch trait directly."""
    [el] = parse_dom([_rec(role="switch")])
    assert "switch" in el["traits"]


def test_select_and_combobox_and_listbox_map_to_button() -> None:
    """select / combobox / listbox are tappable controls — map to button."""
    for role in ("select", "combobox", "listbox"):
        [el] = parse_dom([_rec(role=role)])
        assert "button" in el["traits"], f"role={role!r} should map to button"


def test_slider_role_maps_to_slider() -> None:
    """The ARIA slider role should map to the slider trait."""
    [el] = parse_dom([_rec(role="slider")])
    assert "slider" in el["traits"]


def test_tab_role_maps_to_tab() -> None:
    """The ARIA tab role should map to the tab trait."""
    [el] = parse_dom([_rec(role="tab")])
    assert "tab" in el["traits"]


def test_option_and_menuitem_map_to_cell() -> None:
    """option / menuitem are selectable items — map to cell."""
    for role in ("option", "menuitem", "menuitemcheckbox", "menuitemradio"):
        [el] = parse_dom([_rec(role=role)])
        assert "cell" in el["traits"], f"role={role!r} should map to cell"


def test_spinbutton_maps_to_textfield() -> None:
    """spinbutton is a numeric text input — map to textField."""
    [el] = parse_dom([_rec(role="spinbutton")])
    assert "textField" in el["traits"]


def test_searchbox_maps_to_searchfield() -> None:
    """searchbox ARIA role should map to searchField."""
    [el] = parse_dom([_rec(role="searchbox")])
    assert "searchField" in el["traits"]


def test_password_input_carries_the_masked_input_trait_alongside_its_role() -> None:
    """BE-0331: `input[type=password]` has no ARIA role of its own, so it reaches the role map as a
    bare `input` and normalizes to textField indistinguishably from a plain one. The trait is what
    lets the default masking mean the same thing here as on iOS — and it is added *beside* the role,
    so the field stays a text input to selectors and to the crawl's INPUT_TRAITS."""
    [secure] = parse_dom([_rec(role="input", secure=True)])
    assert base.Trait.SECURE_TEXT_FIELD in secure["traits"]
    assert "textField" in secure["traits"]
    [plain] = parse_dom([_rec(role="input")])
    assert base.Trait.SECURE_TEXT_FIELD not in plain["traits"]


def test_query_js_reads_the_password_type_off_the_node() -> None:
    """The trait is only as good as the record the browser produces, and QUERY_JS is the one place
    the DOM is asked — a parser fed a `secure` key nothing ever sets would pass while every real
    page reported a plain input."""
    assert "el.type === 'password'" in QUERY_JS
    assert "secure:" in QUERY_JS


def test_a_text_record_carries_the_static_text_trait_and_nothing_else() -> None:
    """A plain text element has no role of its own: `staticText` (iOS's name for a label) is its
    only trait, so `{ label, traits: [staticText] }` reads the same on both platforms."""
    [el] = parse_dom([_rec(label="Welcome back", text=True)])
    assert el["traits"] == ["staticText"]
    assert el["label"] == "Welcome back"
    [control] = parse_dom([_rec(role="button", label="Save")])
    assert "staticText" not in control["traits"]


def test_query_js_reads_value_from_each_tags_own_attribute() -> None:
    """A link's value is its `href`, not the (absent) `value` property; the other attribute-valued
    tags and ARIA range widgets follow the same rule. The real-DOM check is
    `test_dom_query_js_web.py`; this pins the script on the fast gate."""
    assert "value: valueOf(el)" in QUERY_JS
    for source in (
        "getAttribute('href')",
        "getAttribute('src')",
        "getAttribute('datetime')",
        "getAttribute('aria-valuetext')",
        "el.hasAttribute('role')",
        "getAttribute('aria-valuenow')",
    ):
        assert source in QUERY_JS


# --- fake page + driver actions ---


class _FakeMouse:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def click(self, x: float, y: float) -> None:
        self.calls.append(("click", x, y))

    def dblclick(self, x: float, y: float) -> None:
        self.calls.append(("dblclick", x, y))

    def move(self, x: float, y: float) -> None:
        self.calls.append(("move", x, y))

    def down(self) -> None:
        self.calls.append(("down",))

    def up(self) -> None:
        self.calls.append(("up",))

    def wheel(self, delta_x: float, delta_y: float) -> None:
        self.calls.append(("wheel", delta_x, delta_y))


class _FakeKeyboard:
    def __init__(self) -> None:
        self.typed: list[str] = []
        self.pressed: list[str] = []

    def type(self, text: str) -> None:
        self.typed.append(text)

    def press(self, key: str) -> None:
        self.pressed.append(key)


class _FakeCDP:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def send(self, method: str, params: Any) -> None:
        self.calls.append((method, params))


class _FakeBrowserContext:
    def __init__(self, cdp: _FakeCDP) -> None:
        self._cdp = cdp

    def new_cdp_session(self, page: Any) -> _FakeCDP:
        return self._cdp


class _FakePage:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self._records = records
        self.mouse = _FakeMouse()
        self.keyboard = _FakeKeyboard()
        self.goto_url: str | None = None
        self.went_back = False
        self.shot: str | None = None
        self._handlers: dict[str, list[Any]] = {}
        self.cdp = _FakeCDP()
        self.context = _FakeBrowserContext(self.cdp)
        self.evaluated: list[str] = []  # every evaluate() expression, for asserting non-query JS
        # Optional queue of return values for non-query evaluate() calls. Each pop() serves one
        # non-query call; once empty, non-query calls return None (simulating undefined JS return).
        self.evaluate_returns: list[Any] = []
        self.load_waits: list[str] = []  # every wait_for_load_state() state, in call order

    def evaluate(self, expression: str) -> Any:
        self.evaluated.append(expression)
        if expression == QUERY_JS:
            return list(self._records)
        if self.evaluate_returns:
            return self.evaluate_returns.pop(0)
        return list(self._records)

    def goto(self, url: str) -> object:
        self.goto_url = url
        return None

    def go_back(self) -> object:
        self.went_back = True
        return None

    def set_viewport_size(self, viewport_size: dict[str, int]) -> None:
        pass

    def wait_for_function(
        self, expression: str, *, arg: Any = None, timeout: float | None = None
    ) -> object:
        return None

    def screenshot(self, *, path: str, timeout: float | None = None) -> object:
        self.shot = path
        return None

    def wait_for_load_state(self, state: str, *, timeout: float | None = None) -> object:
        self.load_waits.append(state)
        return None

    def wait_for_event(self, event: str, *, predicate: Any, timeout: float) -> object:
        raise NotImplementedError("only a page that fires a navigation request is waited on")

    def on(self, event: str, handler: Any) -> None:
        self._handlers.setdefault(event, []).append(handler)

    def remove_listener(self, event: str, handler: Any) -> None:
        handlers = self._handlers.get(event, [])
        if handler in handlers:
            handlers.remove(handler)

    def fire(self, event: str, arg: Any) -> None:
        for handler in self._handlers.get(event, []):
            handler(arg)


class _FakeConsole:
    """A Playwright ConsoleMessage stand-in (has .type and .text)."""

    def __init__(self, type: str, text: str) -> None:
        self.type = type
        self.text = text


class _FakeDialog:
    def __init__(self, message: str, type: str = "alert") -> None:
        self.message = message
        self.type = type
        self.dismissed = False

    def dismiss(self) -> None:
        self.dismissed = True


class _FakeRequest:
    def __init__(self, nav: bool) -> None:
        self._nav = nav

    def is_navigation_request(self) -> bool:
        return self._nav


class _FakeFrame:
    def __init__(self, parent: object | None = None) -> None:
        self.parent_frame = parent


class _FakeResponse:
    def __init__(self, status: int, nav: bool = True, frame: _FakeFrame | None = None) -> None:
        self.status = status
        self.request = _FakeRequest(nav)
        self.frame = frame


def _driver(records: list[dict[str, Any]]) -> tuple[PlaywrightDriver, _FakePage]:
    page = _FakePage(records)
    return PlaywrightDriver("http://app.test/index.html", page=page), page


# --- engine selection (BE-0076): the Starter built from `browser` picks getattr(pw, engine) ---


class _FakeEngine:
    """A Playwright engine handle (pw.chromium / pw.firefox / pw.webkit) recording its launch."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.launched: dict[str, Any] | None = None
        self.browser: _FakeBrowser | None = None  # the most recent browser launched (device tests)

    def launch(self, **kwargs: Any) -> _FakeBrowser:
        self.launched = kwargs
        self.browser = _FakeBrowser([_FakePage([])])
        return self.browser


class _FakeSyncPw:
    """A `sync_playwright()` stand-in exposing the three engines as attributes."""

    def __init__(self) -> None:
        self.chromium = _FakeEngine("chromium")
        self.firefox = _FakeEngine("firefox")
        self.webkit = _FakeEngine("webkit")
        self.stopped = 0
        # Playwright's device-preset registry (BE-0228): a test populates the presets it drives.
        self.devices: dict[str, dict[str, Any]] = {}

    def start(self) -> _FakeSyncPw:
        return self

    def stop(self) -> None:
        self.stopped += 1


def _patch_playwright(monkeypatch: pytest.MonkeyPatch, pw: _FakeSyncPw) -> None:
    """Make the driver's lazy `from playwright.sync_api import sync_playwright` return `pw`."""
    # Python imports the parent package before the submodule, so the `playwright` package must be in
    # sys.modules too — otherwise `from playwright.sync_api import …` raises ModuleNotFoundError in
    # the fast gate, where the web extra (and the real playwright package) isn't installed.
    monkeypatch.setitem(sys.modules, "playwright", type(sys)("playwright"))
    sync_api = type(sys)("playwright.sync_api")
    sync_api.sync_playwright = lambda: pw  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_api)


@pytest.mark.parametrize("engine", ["chromium", "firefox", "webkit"])
def test_start_browser_launches_the_named_engine(
    monkeypatch: pytest.MonkeyPatch, engine: str
) -> None:
    # _start_browser(engine) reaches the engine via getattr(pw, engine), so firefox/webkit launch
    # the same way Chromium did — the one generalization Phase 1 needs.
    from bajutsu.common.drivers.playwright import _start_browser

    pw = _FakeSyncPw()
    _patch_playwright(monkeypatch, pw)
    _start_browser(engine)(True)
    assert getattr(pw, engine).launched == {"headless": True, "slow_mo": 0}


def test_driver_browser_arg_selects_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    # PlaywrightDriver(..., browser="firefox") builds its starter for that engine, so the real
    # browser process is Firefox — proving make_driver's `browser=` reaches the launch.
    pw = _FakeSyncPw()
    _patch_playwright(monkeypatch, pw)
    PlaywrightDriver("http://app.test/", browser="firefox")
    assert pw.firefox.launched is not None
    assert pw.chromium.launched is None and pw.webkit.launched is None


def test_driver_browser_defaults_to_chromium(monkeypatch: pytest.MonkeyPatch) -> None:
    pw = _FakeSyncPw()
    _patch_playwright(monkeypatch, pw)
    PlaywrightDriver("http://app.test/")
    assert pw.chromium.launched is not None
    assert pw.firefox.launched is None


def test_relaunch_rebuilds_the_same_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    # relaunch() re-invokes the engine starter, so a wedged webkit lane comes back as webkit, not
    # silently as chromium.
    pw = _FakeSyncPw()
    _patch_playwright(monkeypatch, pw)
    drv = PlaywrightDriver("http://app.test/", browser="webkit")
    pw.webkit.launched = None  # reset to observe only the relaunch
    drv.relaunch()
    assert pw.webkit.launched is not None


# --- device mode (BE-0228): a context is created with a Playwright device preset's emulation ---

_IPHONE_13 = {
    "viewport": {"width": 390, "height": 844},
    "device_scale_factor": 3,
    "is_mobile": True,
    "has_touch": True,
    "user_agent": "Mozilla/5.0 (iPhone; ...)",
}


def test_device_context_kwargs_desktop_is_empty() -> None:
    # "desktop" is a plain context — no emulation — so the mapping is empty and playwright.devices is
    # never consulted (the default path stays free).
    from bajutsu.common.drivers.playwright import _device_context_kwargs

    class _NoDevices:
        @property
        def devices(self) -> dict[str, Any]:
            raise AssertionError("desktop must not consult playwright.devices")

    assert _device_context_kwargs(_NoDevices(), "desktop") == {}


def test_device_context_kwargs_resolves_a_preset() -> None:
    # A preset name expands to its Playwright descriptor, ready to spread into new_context.
    from bajutsu.common.drivers.playwright import _device_context_kwargs

    pw = _FakeSyncPw()
    pw.devices["iPhone 13"] = dict(_IPHONE_13)
    assert _device_context_kwargs(pw, "iPhone 13") == _IPHONE_13


def test_device_context_kwargs_unknown_preset_raises() -> None:
    # An unknown preset fails loudly (at driver start), not silently as the desktop layout.
    from bajutsu.common.drivers.playwright import _device_context_kwargs

    with pytest.raises(ValueError, match=r"unknown runsOn\.browser\.emulate"):
        _device_context_kwargs(_FakeSyncPw(), "iPhone 999")


def test_driver_device_mode_emulates_the_initial_context(monkeypatch: pytest.MonkeyPatch) -> None:
    # PlaywrightDriver(..., device_mode="iPhone 13") builds its starter for that preset, so the very
    # first context is created with the mobile viewport/touch alongside the reduced_motion lever.
    pw = _FakeSyncPw()
    pw.devices["iPhone 13"] = dict(_IPHONE_13)
    _patch_playwright(monkeypatch, pw)
    PlaywrightDriver("http://app.test/", device_mode="iPhone 13")
    assert pw.chromium.browser is not None
    kwargs = pw.chromium.browser.context_kwargs[0]
    assert kwargs["reduced_motion"] == "reduce"
    assert kwargs["is_mobile"] is True and kwargs["has_touch"] is True


def test_driver_desktop_adds_no_device_kwargs(monkeypatch: pytest.MonkeyPatch) -> None:
    # The default (desktop) context carries only the reduced_motion lever — unchanged from before.
    pw = _FakeSyncPw()
    _patch_playwright(monkeypatch, pw)
    PlaywrightDriver("http://app.test/")
    assert pw.chromium.browser is not None
    assert pw.chromium.browser.context_kwargs[0] == {"reduced_motion": "reduce"}


def test_reset_context_carries_device_mode() -> None:
    # The web `erase` (reset_context) opens a fresh context; it must re-apply the device emulation so
    # a crawl's clean start keeps driving the mobile face, not silently fall back to desktop.
    pw = _FakePw()
    pw.devices["iPhone 13"] = dict(_IPHONE_13)
    initial_ctx = _FakeContext(_FakePage([]))
    fresh = _FakePage([])
    browser = _FakeBrowser([fresh])
    drv = PlaywrightDriver(
        "http://app.test/",
        device_mode="iPhone 13",
        starter=lambda _h: _Started(pw, browser, initial_ctx, initial_ctx.page),
    )

    drv.reset_context()

    assert browser.context_kwargs[-1]["is_mobile"] is True
    assert browser.context_kwargs[-1]["reduced_motion"] == "reduce"


def test_device_mode_descriptor_is_resolved_once() -> None:
    # The descriptor is fixed data, so it is resolved against playwright.devices once and cached: a
    # later context reuses the memoized value rather than re-resolving. Proven by deleting the preset
    # after the first resolution — a re-resolution would raise "unknown runsOn.browser.emulate"; the
    # memo doesn't.
    pw = _FakePw()
    pw.devices["iPhone 13"] = dict(_IPHONE_13)
    initial_ctx = _FakeContext(_FakePage([]))
    browser = _FakeBrowser([_FakePage([]), _FakePage([])])  # two fresh contexts to open
    drv = PlaywrightDriver(
        "http://app.test/",
        device_mode="iPhone 13",
        starter=lambda _h: _Started(pw, browser, initial_ctx, initial_ctx.page),
    )

    drv.reset_context()  # first _new_context: resolves + caches the descriptor
    del pw.devices["iPhone 13"]  # a re-resolution from here on would fail
    drv.reset_context()  # second _new_context: must reuse the cache, not re-resolve

    assert browser.context_kwargs[-1]["is_mobile"] is True


def test_relaunch_keeps_device_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    # relaunch() re-invokes the device-aware starter, so a recovered lane comes back emulating the
    # same phone rather than silently as desktop (BE-0077 recovery + BE-0228 stability).
    pw = _FakeSyncPw()
    pw.devices["iPhone 13"] = dict(_IPHONE_13)
    _patch_playwright(monkeypatch, pw)
    drv = PlaywrightDriver("http://app.test/", device_mode="iPhone 13")
    drv.relaunch()
    assert pw.chromium.browser is not None  # the relaunch's fresh browser
    assert pw.chromium.browser.context_kwargs[0]["is_mobile"] is True


def test_query_parses_page() -> None:
    drv, _ = _driver([_rec(identifier="home.title", role="heading")])
    els = drv.query()
    assert els[0]["identifier"] == "home.title"


def test_is_a_driver() -> None:
    drv, _ = _driver([])
    assert isinstance(drv, base.Driver)
    assert drv.name == "playwright"


def test_tap_clicks_frame_center() -> None:
    drv, page = _driver([_rec(identifier="counter.increment", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.tap({"id": "counter.increment"})
    assert page.mouse.calls == [("click", 30.0, 25.0)]


def test_tap_ambiguous_raises() -> None:
    # Distinct frames: two different on-page elements sharing a duplicate DOM id, not a
    # content-identical duplicate (which resolve_unique now collapses rather than flags ambiguous).
    drv, _ = _driver(
        [
            _rec(identifier="x", frame=[0, 0, 10, 10]),
            _rec(identifier="x", frame=[0, 20, 10, 10]),
        ]
    )
    with pytest.raises(base.AmbiguousSelector):
        drv.tap({"id": "x"})


def test_tap_not_found_raises() -> None:
    drv, _ = _driver([])
    with pytest.raises(base.ElementNotFound):
        drv.tap({"id": "missing"})


def test_tap_point() -> None:
    drv, page = _driver([])
    drv.tap_point((5.0, 6.0))
    assert page.mouse.calls == [("click", 5.0, 6.0)]


def test_double_tap() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.double_tap({"id": "x"})
    assert page.mouse.calls == [("dblclick", 5.0, 5.0)]


def test_tap_raises_element_not_tappable_when_covered() -> None:
    # elementFromPoint's hit chain never reaches the resolved target: an unrelated element covers
    # its point, so `tap` fails with the dedicated error rather than clicking through it.
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": False, "cover": None, "rect": None, "viaLabel": False}]
    with pytest.raises(base.ElementNotTappable, match="covered by another element"):
        drv.tap({"id": "x"})
    assert page.mouse.calls == []  # never clicked


def test_tap_raises_element_not_tappable_naming_the_cover() -> None:
    # Mirrors `base.raise_if_covered`'s message shape on the other backends: the covering element's
    # identifier (or tag/DOM id) and rect are named, not just "covered by another element" with no
    # way to tell a sticky header from a toast from a modal backdrop.
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [
        {
            "ok": False,
            "cover": "modal-backdrop",
            "rect": [0.0, 0.0, 400.0, 800.0],
            "viaLabel": False,
        }
    ]
    with pytest.raises(
        base.ElementNotTappable,
        match=r"covered by another element \('modal-backdrop' at \(0\.0, 0\.0, 400\.0, 800\.0\)\)",
    ):
        drv.tap({"id": "x"})


def test_double_tap_raises_element_not_tappable_when_covered() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": False, "cover": None, "rect": None, "viaLabel": False}]
    with pytest.raises(base.ElementNotTappable):
        drv.double_tap({"id": "x"})
    assert page.mouse.calls == []


def test_long_press_raises_element_not_tappable_when_covered() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": False, "cover": None, "rect": None, "viaLabel": False}]
    with pytest.raises(base.ElementNotTappable):
        drv.long_press({"id": "x"}, 0.0)
    assert page.mouse.calls == []


def test_tap_raises_element_not_tappable_for_an_off_viewport_target() -> None:
    # `ok` stays true off-viewport (so `is_tappable` does not read it as covered), but a click there
    # lands on nothing, so every tap-family action must fail instead of passing silently.
    off = {"ok": True, "cover": None, "rect": None, "viaLabel": False, "offscreen": True}
    acts: list[Callable[[Any], None]] = [
        lambda d: d.tap({"id": "x"}),
        lambda d: d.double_tap({"id": "x"}),
        lambda d: d.long_press({"id": "x"}, 0.0),
    ]
    for act in acts:
        drv, page = _driver([_rec(identifier="x", frame=[0, 5000, 10, 10])])
        page.evaluate_returns = [off]
        with pytest.raises(base.ElementNotTappable, match="outside the viewport"):
            act(drv)
        assert page.mouse.calls == []


def test_is_tappable_stays_true_for_an_off_viewport_target() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 5000, 10, 10])])
    page.evaluate_returns = [
        {"ok": True, "cover": None, "rect": None, "viaLabel": False, "offscreen": True}
    ]
    assert drv.is_tappable({"id": "x"}) is True


def test_tap_clicks_when_the_point_hits_the_element() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.tap({"id": "x"})
    assert page.mouse.calls == [("click", 5.0, 5.0)]


def test_is_tappable_true_when_the_point_hits_the_element() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    assert drv.is_tappable({"id": "x"}) is True


def test_is_tappable_false_when_covered() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [
        {"ok": False, "cover": "div#overlay", "rect": [0.0, 0.0, 10.0, 10.0], "viaLabel": False}
    ]
    assert drv.is_tappable({"id": "x"}) is False


def test_is_tappable_false_when_not_found() -> None:
    drv, _ = _driver([])
    assert drv.is_tappable({"id": "missing"}) is False


def test_is_tappable_propagates_ambiguous_selector() -> None:
    drv, _ = _driver(
        [
            _rec(identifier="x", frame=[0, 0, 10, 10]),
            _rec(identifier="x", frame=[0, 20, 10, 10]),
        ]
    )
    with pytest.raises(base.AmbiguousSelector):
        drv.is_tappable({"id": "x"})


def test_is_tappable_never_clicks() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.is_tappable({"id": "x"})
    assert page.mouse.calls == []


def test_is_tappable_checks_element_from_point_at_the_frame_center() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.is_tappable({"id": "x"})
    assert "elementFromPoint(30.0, 25.0)" in page.evaluated[-1]


def test_is_tappable_guards_against_a_below_viewport_point_before_hit_testing() -> None:
    # `elementFromPoint` returns null off-viewport regardless of occlusion (real-browser behavior
    # pinned by test_driver_conformance_web.py's below-the-fold test); this only checks that the
    # emitted JS carries the viewport guard ahead of the `elementFromPoint` call, since the fake
    # page returns a canned value rather than evaluating real JavaScript.
    drv, page = _driver([_rec(identifier="x", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.is_tappable({"id": "x"})
    script = page.evaluated[-1]
    assert "window.innerWidth" in script and "window.innerHeight" in script


def test_is_tappable_fallback_requires_a_name_match_not_just_a_rect_match() -> None:
    # The no-`data-testid` fallback (real-browser behavior pinned by
    # test_driver_conformance_web.py's identically-sized-cover test) must not accept a same-rect
    # ancestor on rect alone: this only checks that the emitted JS carries the element's own
    # accessible name (`label`) into the fallback's match condition, since the fake page returns a
    # canned value rather than evaluating real JavaScript.
    drv, page = _driver([_rec(identifier=None, label="Submit", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.is_tappable({"label": "Submit"})
    script = page.evaluated[-1]
    assert '"Submit"' in script
    assert "nameOf(node) === label" in script and "sameRect" in script
    assert script.index("window.innerHeight") < script.index("elementFromPoint")


def test_back_goes_back_in_history() -> None:
    # The web's `back` is browser history (BE-0210), the platform peer of Android's system back key.
    drv, page = _driver([])
    drv.back()
    assert page.went_back is True


def test_long_press() -> None:
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.long_press({"id": "x"}, 0.0)
    assert [c[0] for c in page.mouse.calls] == ["move", "down", "up"]


def test_long_press_releases_the_pointer_when_the_hold_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A button left down would turn every later click of the scenario into a drag.
    drv, page = _driver([_rec(identifier="x", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]

    def _interrupted(_seconds: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(
        "bajutsu.common.drivers.playwright.playwright_driver.time.sleep", _interrupted
    )
    with pytest.raises(KeyboardInterrupt):
        drv.long_press({"id": "x"}, 0.5)
    assert [c[0] for c in page.mouse.calls] == ["move", "down", "up"]


def test_swipe_is_a_literal_pointer_drag_on_a_desktop_context() -> None:
    # On a desktop context the coordinate `swipe` form and the `drag` action are a raw mouse drag
    # (canvas / map pan / resize handle) — distinct from the directional "scroll" form, which wheels.
    drv, page = _driver([])
    drv.swipe((0.0, 0.0), (10.0, 0.0))
    assert [c[0] for c in page.mouse.calls] == ["move", "down", "move", "up"]


def test_swipe_touch_drags_under_a_touch_context() -> None:
    # On a touch context (BE-0228) a pointer drag (coordinate swipe / the drag action) must be a real
    # touch drag — the pinch/rotate CDP path — so a touch-bound handle (a slider thumb, a resize
    # divider) responds; a synthesized mouse drag fires no touch listeners (BE-0227).
    drv, page = _driver([])
    drv._device_kwargs = {"has_touch": True}  # emulate a context created for touch input
    drv.swipe((5.0, 40.0), (5.0, 10.0))
    assert page.mouse.calls == []  # no mouse drag on a touch context
    types = [p["type"] for _, p in page.cdp.calls]
    assert types[0] == "touchStart" and types[-1] == "touchEnd"
    start = _touch_points(page.cdp.calls[0][1])
    last_move = _touch_points(page.cdp.calls[-2][1])  # final touchMove before touchEnd
    assert len(start) == 1 and start[0] == (5.0, 40.0)  # one finger, beginning at frm
    assert last_move[0] == (5.0, 10.0)  # travelling to `to` (the finger follows the drag)


def test_scroll_wheels_on_a_desktop_context() -> None:
    # A directional scroll on the default (desktop) context is a wheel over the gesture's start, since
    # a mouse drag does not scroll a page (BE-0227). The wheel delta is the reverse of the travel: an
    # up swipe (frm below to) scrolls the page down (positive delta_y).
    drv, page = _driver([])
    drv.scroll((5.0, 40.0), (5.0, 10.0))
    assert page.mouse.calls == [("move", 5.0, 40.0), ("wheel", 0.0, 30.0)]


def test_scroll_delta_signs_match_each_direction() -> None:
    # frm - to is the wheel delta: down/right (frm before to) go negative, up/left positive.
    drv, page = _driver([])
    drv.scroll((10.0, 10.0), (10.0, 40.0))  # a down swipe
    drv.scroll((10.0, 10.0), (40.0, 10.0))  # a right swipe
    wheels = [c for c in page.mouse.calls if c[0] == "wheel"]
    assert wheels == [("wheel", 0.0, -30.0), ("wheel", -30.0, 0.0)]


def test_scroll_touch_drags_under_a_touch_context() -> None:
    # A touch context (BE-0228) scrolls with a real single-finger touch drag — the pinch/rotate path
    # (CDP touch events), not a wheel — so the page's touch/scroll listeners fire (BE-0227).
    drv, page = _driver([])
    drv._device_kwargs = {"has_touch": True}  # emulate a context created for touch input
    drv.scroll((5.0, 40.0), (5.0, 10.0))
    assert page.mouse.calls == []  # no wheel / mouse drag on a touch context
    types = [p["type"] for _, p in page.cdp.calls]
    assert types[0] == "touchStart" and types[-1] == "touchEnd"
    start = _touch_points(page.cdp.calls[0][1])
    last_move = _touch_points(page.cdp.calls[-2][1])  # final touchMove before touchEnd
    assert len(start) == 1 and start[0] == (5.0, 40.0)  # one finger, beginning at frm
    assert last_move[0] == (5.0, 10.0)  # travelling to `to` (the finger follows the drag)


def test_type_text() -> None:
    drv, page = _driver([])
    drv.type_text("hello")
    assert page.keyboard.typed == ["hello"]


def test_delete_text_presses_backspace_count_times() -> None:
    # `count` Backspace presses on the focused field — Playwright has no repeat-count (BE-0265).
    drv, page = _driver([])
    drv.delete_text(3)
    assert page.keyboard.pressed == ["Backspace", "Backspace", "Backspace"]


def test_select_all_focuses_the_field_then_presses_control_or_meta_a() -> None:
    # `ControlOrMeta`, not `Control`: Ctrl+A selects nothing in Chromium on a macOS host (#2390).
    drv, page = _driver([_rec(identifier="form.coupon", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.select_all({"id": "form.coupon"})
    assert page.mouse.calls == [("click", 30.0, 25.0)]
    assert page.keyboard.pressed == ["ControlOrMeta+a"]


def test_copy_selection_presses_control_or_meta_c() -> None:
    drv, page = _driver([])
    drv.copy_selection({"id": "form.coupon"})
    assert page.keyboard.pressed == ["ControlOrMeta+c"]


def test_paste_focuses_the_field_then_presses_control_or_meta_v() -> None:
    drv, page = _driver([_rec(identifier="form.coupon", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.paste({"id": "form.coupon"})
    assert page.mouse.calls == [("click", 30.0, 25.0)]
    assert page.keyboard.pressed == ["ControlOrMeta+v"]


def test_wait_for_is_single_shot() -> None:
    # BE-0118: single-shot check of the current DOM; the deadline poll lives in base.wait_until.
    drv, _ = _driver([_rec(identifier="home.title")])
    assert drv.wait_for({"id": "home.title"}) is True
    assert drv.wait_for({"id": "nope"}) is False


def test_select_option_sets_value_at_resolved_point() -> None:
    # The <select> resolves through the determinism core (unique match); the driver then locates it
    # at the frame center — the same coordinate a click would use — and sets the value there,
    # so matching never leaves resolve_unique for Playwright's own engine (BE-0191).
    drv, page = _driver(
        [_rec(identifier="nav.theme-picker", role="select", frame=[10, 20, 40, 10])]
    )
    # First return serves `_center_checked`'s own occlusion check (`_point_hits`); second is the
    # select JS's own result.
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}, "ok"]
    drv.select_option({"id": "nav.theme-picker"}, "midnight")
    # The last evaluate() is the select JS; it reads the resolved center (30, 25) via
    # elementFromPoint and assigns the requested option value.
    select_js = page.evaluated[-1]
    assert "elementFromPoint(30.0, 25.0)" in select_js
    assert '"midnight"' in select_js
    assert "new Event('change'" in select_js


def test_select_option_ambiguous_raises() -> None:
    # Distinct frames: two different <select>s sharing a duplicate DOM id, not a content-identical
    # duplicate (which resolve_unique now collapses rather than flags ambiguous).
    drv, _ = _driver(
        [
            _rec(identifier="dup", role="select", frame=[0, 0, 10, 10]),
            _rec(identifier="dup", role="select", frame=[0, 20, 10, 10]),
        ]
    )
    with pytest.raises(base.AmbiguousSelector):
        drv.select_option({"id": "dup"}, "midnight")


def test_select_option_raises_element_not_found_when_not_a_select() -> None:
    # When JS returns 'no-select' (the resolved element is not a <select>), the driver raises
    # ElementNotFound rather than letting _wedge_guard turn it into a DeviceError crash. First
    # return serves the occlusion check (`_center_checked`); the <select> itself is not covered.
    drv, page = _driver([_rec(identifier="nav.theme-picker", role="select", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [
        {"ok": True, "cover": None, "rect": None, "viaLabel": False},
        "no-select",
    ]
    with pytest.raises(base.ElementNotFound, match="not a <select>"):
        drv.select_option({"id": "nav.theme-picker"}, "midnight")


def test_select_option_raises_element_not_found_when_no_matching_option() -> None:
    # When JS returns 'no-option' (no <option> has the requested value), the driver raises
    # ElementNotFound — the same taxonomy as a missing element, not a browser crash.
    drv, page = _driver([_rec(identifier="nav.theme-picker", role="select", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [
        {"ok": True, "cover": None, "rect": None, "viaLabel": False},
        "no-option",
    ]
    with pytest.raises(base.ElementNotFound, match="no option with value"):
        drv.select_option({"id": "nav.theme-picker"}, "midnight")


def test_select_option_raises_element_not_tappable_when_covered() -> None:
    # An overlay covering the <select> makes `elementFromPoint` resolve to the overlay: the old
    # unchecked path would then see `closest('select')` come back null and raise the factually
    # wrong "not a <select>". Checking via `_center_checked` first raises `ElementNotTappable`
    # naming the actual cover instead, before the select JS ever runs.
    drv, page = _driver([_rec(identifier="nav.theme-picker", role="select", frame=[0, 0, 10, 10])])
    page.evaluate_returns = [
        {"ok": False, "cover": "div#overlay", "rect": [0.0, 0.0, 10.0, 10.0], "viaLabel": False}
    ]
    with pytest.raises(base.ElementNotTappable, match="covered by another element"):
        drv.select_option({"id": "nav.theme-picker"}, "midnight")
    # The select JS itself never ran: only the occlusion check's own evaluate() was consumed.
    assert len(page.evaluate_returns) == 0


def test_select_photos_is_unsupported_on_the_web() -> None:
    # `PHPickerViewController` is an iOS system control; the web has no equivalent (roadmap item).
    drv, _page = _driver([])
    with pytest.raises(base.UnsupportedAction):
        drv.select_photos([0], timeout=10)


def _touch_points(params: Any) -> list[tuple[float, float]]:
    return [(p["x"], p["y"]) for p in params["touchPoints"]]


def test_pinch_dispatches_two_diverging_touch_points() -> None:
    # An element centered at (50,50); a scale>1 pinch ends with the two fingers farther apart.
    drv, page = _driver([_rec(identifier="img", frame=[0, 0, 100, 100])])
    drv.pinch({"id": "img"}, 2.0)
    events = [m for m, _ in page.cdp.calls]
    assert events[0] == "Input.dispatchTouchEvent"
    types = [p["type"] for _, p in page.cdp.calls]
    assert types[0] == "touchStart" and types[-1] == "touchEnd"
    start = _touch_points(page.cdp.calls[0][1])
    last_move = _touch_points(page.cdp.calls[-2][1])  # final touchMove before touchEnd
    assert len(start) == 2  # two fingers
    start_span = abs(start[1][0] - start[0][0])
    end_span = abs(last_move[1][0] - last_move[0][0])
    assert end_span > start_span  # scale 2.0 spreads the fingers apart


def test_pinch_in_converges_touch_points() -> None:
    drv, page = _driver([_rec(identifier="img", frame=[0, 0, 100, 100])])
    drv.pinch({"id": "img"}, 0.5)
    start = _touch_points(page.cdp.calls[0][1])
    last_move = _touch_points(page.cdp.calls[-2][1])
    assert abs(last_move[1][0] - last_move[0][0]) < abs(start[1][0] - start[0][0])


def test_rotate_moves_points_off_the_starting_axis() -> None:
    # The fingers start on a horizontal axis; a rotation gives them a vertical component.
    drv, page = _driver([_rec(identifier="img", frame=[0, 0, 100, 100])])
    drv.rotate({"id": "img"}, 1.0)  # ~57°
    start = _touch_points(page.cdp.calls[0][1])
    last_move = _touch_points(page.cdp.calls[-2][1])
    assert start[0][1] == start[1][1]  # started level (same y)
    assert last_move[0][1] != last_move[1][1]  # rotated out of the horizontal


def test_screenshot_and_navigate_and_close() -> None:
    drv, page = _driver([])
    drv.screenshot("/tmp/shot.png")
    assert page.shot == "/tmp/shot.png"
    drv.navigate()
    assert page.goto_url == "http://app.test/index.html"
    drv.close()  # injected page -> no browser to close; must not raise


def test_close_does_not_resolve_playwright_errors_for_an_injected_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An injected page has nothing to close, so close() must not resolve the error types: that
    # memoizes a real `from playwright.sync_api import …` process-wide wherever the `web` extra
    # is installed, loading the package with no browser ever started.
    drv, _ = _driver([])
    calls = 0

    def _spy() -> tuple[type[BaseException], ...]:
        nonlocal calls
        calls += 1
        return ()

    monkeypatch.setattr(
        "bajutsu.common.drivers.playwright.playwright_driver._playwright_error_types", _spy
    )
    drv.close()
    assert calls == 0


def test_capabilities() -> None:
    drv, _ = _driver([])
    caps = drv.capabilities()
    assert base.Capability.SEMANTIC_TAP in caps
    assert base.Capability.CONDITION_WAIT in caps
    assert base.Capability.NETWORK in caps  # native observe + stub (BE-0054)
    assert (
        base.Capability.MULTI_TOUCH in caps
    )  # two-finger gestures via CDP touch synthesis (BE-0054)
    assert base.Capability.TEXT_SELECTION in caps  # Ctrl+A / Ctrl+C actuate (BE-0280)


@pytest.mark.parametrize(
    ("kind", "has_multi_touch"),
    [("chromium", True), ("chrome", True), ("edge", True), ("webkit", False), ("firefox", False)],
)
def test_multi_touch_only_on_chromium_based_kinds(kind: str, has_multi_touch: bool) -> None:
    # pinch/rotate go through a CDP session, which Playwright offers on Chromium only (#2992).
    drv, _ = _driver([])
    drv._browser_kind = kind
    assert (base.Capability.MULTI_TOUCH in drv.capabilities()) is has_multi_touch


def test_notification_banner_frame_is_none() -> None:
    # No OS-level foreground banner on the web; this backend never advertises
    # HANDLE_NOTIFICATION_BANNER (BE-0416).
    drv, _ = _driver([])
    assert base.Capability.HANDLE_NOTIFICATION_BANNER not in drv.capabilities()
    assert drv.notification_banner_frame() is None


def test_importing_module_does_not_load_playwright() -> None:
    # The playwright package must stay off the import path until a browser is actually started.
    # A fresh interpreter keeps the check order-independent: sys.modules is process-wide, so any
    # earlier test on this xdist worker that resolves the real error types would leak it (#2121).
    probe = "import sys, bajutsu.common.drivers.playwright; assert 'playwright' not in sys.modules"
    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, (
        f"importing the driver module loaded playwright (exit {result.returncode}).\n"
        f"stderr: {result.stderr.strip() or '(none)'}\n"
        "Keep `from playwright.sync_api import …` lazy, inside the call that starts a browser."
    )


# --- web health / dialog signals (the crawl crash-detection seam, BE-0066) ---


def test_page_errors_accumulate_and_are_consumed() -> None:
    drv, page = _driver([])
    assert drv.pop_page_errors() == []
    page.fire("pageerror", "ReferenceError: x is not defined")
    assert drv.pop_page_errors() == ["ReferenceError: x is not defined"]
    assert drv.pop_page_errors() == []  # consumed by the previous read


def test_nav_status_tracks_main_frame_navigations_only() -> None:
    drv, page = _driver([])
    assert drv.last_nav_status() is None
    page.fire("response", _FakeResponse(500, nav=True))
    assert drv.last_nav_status() == 500
    page.fire("response", _FakeResponse(200, nav=False))  # a subresource — ignored
    assert drv.last_nav_status() == 500


def test_nav_status_ignores_subframe_navigations() -> None:
    # An iframe 404 is a sub-frame navigation, not the top-level document — it must not be read
    # as the app crashing. A main-frame navigation (parent_frame is None) is still recorded.
    drv, page = _driver([])
    page.fire("response", _FakeResponse(404, nav=True, frame=_FakeFrame(parent=object())))
    assert drv.last_nav_status() is None  # iframe navigation ignored
    page.fire("response", _FakeResponse(200, nav=True, frame=_FakeFrame(parent=None)))
    assert drv.last_nav_status() == 200  # main-frame navigation recorded


def test_dialog_is_auto_dismissed_and_recorded() -> None:
    drv, page = _driver([])
    dialog = _FakeDialog("Leave page?", type="beforeunload")
    page.fire("dialog", dialog)
    assert dialog.dismissed is True  # deterministic fixed policy: dismiss, no model
    assert drv.pop_dialogs() == ["Leave page?"]
    assert drv.pop_dialogs() == []  # consumed


def test_page_events_drain_apart_from_the_crawl_buffers() -> None:
    drv, page = _driver([])
    page.fire("dialog", _FakeDialog("Sure?", type="confirm"))
    page.fire("pageerror", "TypeError: boom")
    assert drv.drain_page_events() == [
        "JavaScript confirm dialog dismissed: Sure?",
        "uncaught page error: TypeError: boom",
    ]
    assert drv.drain_page_events() == []
    assert drv.pop_dialogs() == ["Sure?"]
    assert drv.pop_page_errors() == ["TypeError: boom"]


def test_page_events_are_capped_and_the_rest_counted() -> None:
    drv, page = _driver([])
    for i in range(23):
        page.fire("pageerror", f"e{i}")
    events = drv.drain_page_events()
    assert len(events) == 21
    assert events[-1] == "3 more page event(s) omitted"


def test_web_is_alive_flags_each_crash_signal() -> None:
    from bajutsu.common.drivers.playwright import web_is_alive

    drv, page = _driver([])
    els = parse_dom([_rec(identifier="home.title")])
    assert web_is_alive(drv, els) is True  # healthy: content, no error, no bad status
    assert web_is_alive(drv, []) is False  # blank document = collapsed page
    page.fire("pageerror", "TypeError: boom")
    assert web_is_alive(drv, els) is False  # uncaught JS exception
    assert web_is_alive(drv, els) is True  # the error was consumed; back to healthy
    page.fire("response", _FakeResponse(503, nav=True))
    assert web_is_alive(drv, els) is False  # navigated to a 5xx
    page.fire("response", _FakeResponse(200, nav=True))
    assert web_is_alive(drv, els) is True  # a later good navigation clears it


# --- parallel crawl: fresh-context reset, browser relaunch, wedge → DeviceError (BE-0077) ---


class _FakeContext:
    def __init__(self, page: _FakePage) -> None:
        self.page = page
        self.closed = 0

    def new_page(self) -> _FakePage:
        return self.page

    def close(self) -> None:
        self.closed += 1


class _FakeBrowser:
    def __init__(self, pages: list[_FakePage]) -> None:
        self._pages = list(pages)  # one handed out per new_context().new_page()
        self.contexts: list[_FakeContext] = []
        self.context_kwargs: list[dict[str, Any]] = []  # kwargs each new_context() was opened with
        self.closed = 0

    def new_context(self, **kwargs: Any) -> _FakeContext:
        self.context_kwargs.append(kwargs)
        ctx = _FakeContext(self._pages.pop(0))
        self.contexts.append(ctx)
        return ctx

    def close(self) -> None:
        self.closed += 1


class _FakePw:
    def __init__(self) -> None:
        self.stopped = 0
        # Playwright's device-preset registry (BE-0228); a device-mode test populates what it drives.
        self.devices: dict[str, dict[str, Any]] = {}

    def stop(self) -> None:
        self.stopped += 1


def test_reset_context_opens_a_fresh_context_closing_the_old_one() -> None:
    """The web `erase` (BE-0077): reset_context discards the current context, opens a fresh one, and
    navigates the new page — clean cookies / storage per frontier visit, one context alive at a
    time (no leak), with the health handlers rebound to the fresh page."""
    pw, initial_ctx = _FakePw(), _FakeContext(_FakePage([]))
    fresh = _FakePage([])
    browser = _FakeBrowser([fresh])  # hands `fresh` to the next new_context().new_page()
    drv = PlaywrightDriver(
        "http://app.test/index.html",
        starter=lambda _h: _Started(pw, browser, initial_ctx, initial_ctx.page),
    )

    drv.reset_context()

    assert initial_ctx.closed == 1  # the prior context was discarded, not leaked
    assert len(browser.contexts) == 1  # exactly one fresh context opened
    assert fresh.goto_url == "http://app.test/index.html"  # navigated on the fresh page
    fresh.fire("pageerror", "boom")  # health handlers rebound to the fresh page
    assert drv.pop_page_errors() == ["boom"]
    # The determinism lever (BE-0191 unit 5): every context collapses the app's CSS motion to instant.
    assert browser.context_kwargs[-1].get("reduced_motion") == "reduce"


def test_starter_context_carries_reduced_motion() -> None:
    """The real `_start_browser` passes reduced_motion="reduce" to new_context() (BE-0191 unit 5).

    The inner `start` function imports Playwright at call time, so a live browser is never needed to
    inspect its source. A source-level assertion mirrors how tests/serve/test_theme_tokens.py regexes
    CSS/JS: it fails if the line in playwright.py is reverted, which a fake-starter that independently
    re-implements the behavior would not catch.
    """
    import inspect

    # _start_browser(engine) returns the inner `start` closure; Playwright is imported lazily inside
    # it (only when start(headless) is actually called), so this is safe in the fast suite.
    import re

    from bajutsu.common.drivers import playwright as pw_module

    start_fn = pw_module._start_browser("chromium")
    src = inspect.getsource(start_fn)
    # Regex on the semantic content so a harmless quote-style / spacing reformat doesn't break the
    # test — only an actual removal of reduced_motion from new_context() would cause failure.
    assert re.search(r'reduced_motion\s*=\s*[\'"]reduce[\'"]', src), (
        '_start_browser start() must pass reduced_motion="reduce" to new_context() '
        "(the BE-0191 unit 5 determinism lever — revert new_context(reduced_motion=...) in playwright.py's start() to see this fail)"
    )


def test_relaunch_replaces_the_browser_process() -> None:
    """relaunch tears down the wedged browser + Playwright and starts a fresh process (BE-0077), then
    rebinds the health handlers to the new page so the recovered lane keeps reporting crash signals."""
    old_pw, old_browser, old_page = _FakePw(), _FakeBrowser([]), _FakePage([])
    new_pw, new_browser, new_page = _FakePw(), _FakeBrowser([]), _FakePage([])
    starts = iter(
        [
            _Started(old_pw, old_browser, _FakeContext(old_page), old_page),  # initial
            _Started(new_pw, new_browser, _FakeContext(new_page), new_page),  # the relaunch
        ]
    )
    drv = PlaywrightDriver("http://app.test/", starter=lambda _h: next(starts))

    drv.relaunch()

    assert old_browser.closed == 1 and old_pw.stopped == 1  # the wedged process was torn down
    new_page.fire("pageerror", "boom")  # the fresh page's signals now feed the driver
    assert drv.pop_page_errors() == ["boom"]


def test_relaunch_stops_playwright_even_if_browser_close_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A wedged browser's close() usually raises (it's already dead). Teardown is per-handle, so the
    Playwright process (`pw`) is still stopped rather than leaked across relaunches."""

    class _PwError(Exception):
        pass

    monkeypatch.setattr(
        sys.modules["bajutsu.common.drivers.playwright._functions"], "_PW_ERRORS", (_PwError,)
    )

    class _DeadBrowser(_FakeBrowser):
        def close(self) -> None:
            raise _PwError("Target page, context or browser has been closed")

    old_pw, dead_browser = _FakePw(), _DeadBrowser([])
    new_pw, new_browser, new_page = _FakePw(), _FakeBrowser([]), _FakePage([])
    starts = iter(
        [
            _Started(old_pw, dead_browser, _FakeContext(_FakePage([])), _FakePage([])),
            _Started(new_pw, new_browser, _FakeContext(new_page), new_page),
        ]
    )
    drv = PlaywrightDriver("http://app.test/", starter=lambda _h: next(starts))

    drv.relaunch()

    assert old_pw.stopped == 1  # pw stopped despite the browser's close() raising — no process leak
    new_page.fire("pageerror", "boom")
    assert drv.pop_page_errors() == ["boom"]  # the fresh process was still adopted


def test_close_stops_playwright_even_if_browser_close_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BE-0342: the pool's end-of-lease teardown now escalates anything `close()` doesn't suppress
    into a run-failing wiring defect — so a browser that already died (the same "expected, not a
    defect" case `relaunch` above already suppresses) must not raise here either, and `pw` must
    still be stopped rather than leaked."""

    class _PwError(Exception):
        pass

    monkeypatch.setattr(
        sys.modules["bajutsu.common.drivers.playwright._functions"], "_PW_ERRORS", (_PwError,)
    )

    class _DeadBrowser(_FakeBrowser):
        def close(self) -> None:
            raise _PwError("Target page, context or browser has been closed")

    pw, dead_browser = _FakePw(), _DeadBrowser([])
    drv = PlaywrightDriver(
        "http://app.test/",
        starter=lambda _h: _Started(pw, dead_browser, _FakeContext(_FakePage([])), _FakePage([])),
    )

    drv.close()  # must not raise despite the browser's close() raising

    assert pw.stopped == 1  # pw stopped despite the browser's close() raising — no process leak


def test_close_is_idempotent_after_clearing_its_handles() -> None:
    """BE-0342: `launch_driver`'s failure path can call `close()` a second time — every backend's
    teardown must now tolerate that. A second `_pw.stop()` on an already-stopped Playwright is a
    driver-connection error, not a `playwright.sync_api.Error`, so it would escape `close()`'s own
    suppress and fail the run — unless the first call already cleared the handles, the same reason
    `relaunch` above clears them before starting fresh."""

    class _OnceOnlyPw(_FakePw):
        def stop(self) -> None:
            if self.stopped:
                raise RuntimeError("driver connection already closed")
            super().stop()

    pw = _OnceOnlyPw()
    drv = PlaywrightDriver(
        "http://app.test/",
        starter=lambda _h: _Started(
            pw, _FakeBrowser([]), _FakeContext(_FakePage([])), _FakePage([])
        ),
    )

    drv.close()
    drv.close()  # must not raise — the first call already cleared the handles

    assert pw.stopped == 1  # stopped exactly once, never retried against an already-stopped process


def test_relaunch_is_a_noop_for_an_injected_page() -> None:
    drv, _ = _driver([])  # an injected test page has no real browser to relaunch
    drv.relaunch()  # must not raise


def test_reset_context_on_an_injected_page_just_navigates() -> None:
    """With no real browser (an injected page), reset_context has no context to swap — it falls back
    to re-navigating, the path the crawl uses when a page is injected for tests."""
    drv, page = _driver([])
    drv.reset_context()
    assert page.goto_url == "http://app.test/index.html"


def test_wedge_surfaces_as_device_error_but_selection_errors_pass_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A wedged browser raises a Playwright error from a page op; the driver re-raises it as the
    crawl's recoverable `simctl.DeviceError` (BE-0077), so a pool worker relaunches instead of the crawl
    aborting. A selection failure is not a wedge and still propagates unchanged."""
    from bajutsu.common.backend_cli import simctl

    class _PwError(Exception):
        pass

    # Playwright isn't installed in the gate env, so stand in its error types (the cached module
    # global). Patch via sys.modules to keep this file's single `from bajutsu.common.drivers.playwright`
    # import style (no second `import … as` of the same module).
    monkeypatch.setattr(
        sys.modules["bajutsu.common.drivers.playwright._functions"], "_PW_ERRORS", (_PwError,)
    )

    class _WedgedPage(_FakePage):
        def evaluate(self, expression: str) -> Any:
            raise _PwError("Target page, context or browser has been closed")

    wedged = PlaywrightDriver("http://app.test/", page=_WedgedPage([]))
    with pytest.raises(simctl.DeviceError):
        wedged.query()
    with pytest.raises(simctl.DeviceError):
        wedged.tap({"id": "anything"})  # tap → _center → query() wedges → DeviceError

    # A missing selector is a SelectorError, not a wedge — it must not be masked as a DeviceError.
    healthy = PlaywrightDriver("http://app.test/", page=_FakePage([]))
    with pytest.raises(base.ElementNotFound):
        healthy.tap({"id": "missing"})


class _NavPwError(Exception):
    """Stands in for Playwright's base `Error` in the navigation-race tests (issue #2432)."""


class _PwTimeout(_NavPwError):
    pass


# The driver recognizes Playwright's timeout by class name, so the stand-in carries that name. It is
# named by assignment rather than `class TimeoutError` so the builtin isn't shadowed.
_PwTimeout.__name__ = "TimeoutError"


def _stub_playwright_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sys.modules["bajutsu.common.drivers.playwright._functions"], "_PW_ERRORS", (_NavPwError,)
    )


class _NavigatingPage(_FakePage):
    """A page whose first few calls land mid-navigation, then succeed on the new document."""

    def __init__(self, records: list[dict[str, Any]], failures: list[BaseException]) -> None:
        super().__init__(records)
        self.failures = failures
        self.shot_timeouts: list[float | None] = []

    def evaluate(self, expression: str) -> Any:
        if self.failures:
            raise self.failures.pop(0)
        return super().evaluate(expression)

    def screenshot(self, *, path: str, timeout: float | None = None) -> object:
        self.shot_timeouts.append(timeout)
        if self.failures:
            raise self.failures.pop(0)
        return super().screenshot(path=path, timeout=timeout)


_DESTROYED = "Page.evaluate: Execution context was destroyed, most likely because of a navigation"


def test_screenshot_retries_a_timeout_after_waiting_for_the_new_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A screenshot issued before a navigation commits never returns; the retry against the new
    document does (issue #2432). The first attempt is short, the last keeps Playwright's default."""
    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage([], [_PwTimeout("Page.screenshot: Timeout 5000ms exceeded.")])
    PlaywrightDriver("http://app.test/", page=page).screenshot("after.png")

    assert page.shot == "after.png"
    assert page.shot_timeouts == [5_000, None]
    assert page.load_waits == ["domcontentloaded"]


def test_screenshot_timeout_on_every_attempt_still_wedges(monkeypatch: pytest.MonkeyPatch) -> None:
    from bajutsu.common.backend_cli import simctl

    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage([], [_PwTimeout("first"), _PwTimeout("second")])
    with pytest.raises(simctl.DeviceError, match="second"):
        PlaywrightDriver("http://app.test/", page=page).screenshot("after.png")
    assert page.shot_timeouts == [5_000, None]


def test_screenshot_does_not_retry_a_closed_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """A timeout or a refused capture is the navigation race; a closed target is a real wedge."""
    from bajutsu.common.backend_cli import simctl

    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage([], [_NavPwError("Target page, context or browser has been closed")])
    with pytest.raises(simctl.DeviceError, match="has been closed"):
        PlaywrightDriver("http://app.test/", page=page).screenshot("after.png")
    assert page.shot_timeouts == [5_000]
    assert page.load_waits == []


_CAPTURE_REFUSED = (
    "Page.screenshot: Protocol error (Page.captureScreenshot): Unable to capture screenshot"
)


def test_screenshot_retries_a_refused_capture_after_the_new_document_paints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chromium refuses a capture that lands just after a script-initiated navigation commits; the
    recapture once the new document has painted succeeds (issue #2509)."""
    from bajutsu.common.drivers.playwright.playwright_driver import _SETTLE_JS

    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage([], [_NavPwError(_CAPTURE_REFUSED)])
    PlaywrightDriver("http://app.test/", page=page).screenshot("after.png")

    assert page.shot == "after.png"
    assert page.shot_timeouts == [5_000, None]
    assert page.load_waits == ["domcontentloaded"]
    assert page.evaluated == [_SETTLE_JS]


def test_screenshot_refused_on_every_attempt_still_wedges(monkeypatch: pytest.MonkeyPatch) -> None:
    from bajutsu.common.backend_cli import simctl

    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage([], [])

    def refuse(*, path: str, timeout: float | None = None) -> object:
        page.shot_timeouts.append(timeout)
        raise _NavPwError(_CAPTURE_REFUSED)

    page.screenshot = refuse  # type: ignore[method-assign]
    with pytest.raises(simctl.DeviceError, match="Unable to capture screenshot"):
        PlaywrightDriver("http://app.test/", page=page).screenshot("after.png")
    assert page.shot_timeouts == [5_000, None]


def test_wedge_message_does_not_call_a_run_fault_recoverable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the crawl recovers from a wedge, so the message a `run` sees must not promise recovery
    (issue #2509)."""
    from bajutsu.common.backend_cli import simctl

    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage([], [_NavPwError("Target crashed")])
    with pytest.raises(simctl.DeviceError) as info:
        PlaywrightDriver("http://app.test/", page=page).screenshot("after.png")
    assert str(info.value) == "web browser fault: Target crashed"


def test_query_reruns_on_the_new_document_when_navigation_destroys_its_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage(
        [_rec(identifier="welcome", label="Welcome home")],
        [_NavPwError(_DESTROYED), _NavPwError(_DESTROYED)],
    )
    elements = PlaywrightDriver("http://app.test/", page=page).query()

    assert [el["identifier"] for el in elements] == ["welcome"]
    assert page.load_waits == ["domcontentloaded", "domcontentloaded"]


def test_read_attributes_reruns_on_the_new_document_when_navigation_destroys_its_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_playwright_errors(monkeypatch)
    record = {**_rec(identifier="welcome", label="Welcome home"), "attributes": ["ready"]}
    page = _NavigatingPage([record], [_NavPwError(_DESTROYED)])
    driver = PlaywrightDriver("http://app.test/", page=page)

    assert driver.read_attributes([({"id": "welcome"}, "data-state")]) == ["ready"]
    assert page.load_waits == ["domcontentloaded"]


def test_the_tap_hit_check_reruns_on_the_new_document_when_navigation_destroys_its_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The occlusion check is the tap path's second page read; a commit landing between it and the
    lookup must not wedge the lane either (issue #2432)."""
    _stub_playwright_errors(monkeypatch)

    class _CommitBeforeHitCheck(_FakePage):
        def evaluate(self, expression: str) -> Any:
            if expression != QUERY_JS and not self.load_waits:
                raise _NavPwError(_DESTROYED)
            return super().evaluate(expression)

    page = _CommitBeforeHitCheck([_rec(identifier="go", label="Go")])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]

    assert PlaywrightDriver("http://app.test/", page=page).is_tappable({"id": "go"}) is True
    assert page.load_waits == ["domcontentloaded"]


def test_query_gives_up_after_its_attempts_and_wedges(monkeypatch: pytest.MonkeyPatch) -> None:
    from bajutsu.common.backend_cli import simctl

    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage([], [_NavPwError(_DESTROYED) for _ in range(3)])
    with pytest.raises(simctl.DeviceError, match="Execution context was destroyed"):
        PlaywrightDriver("http://app.test/", page=page).query()
    assert page.load_waits == ["domcontentloaded", "domcontentloaded"]


def test_query_does_not_retry_an_unrelated_page_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from bajutsu.common.backend_cli import simctl

    _stub_playwright_errors(monkeypatch)
    page = _NavigatingPage([], [_NavPwError("Target page, context or browser has been closed")])
    with pytest.raises(simctl.DeviceError):
        PlaywrightDriver("http://app.test/", page=page).query()
    assert page.load_waits == []


def test_a_document_wait_that_itself_fails_does_not_mask_the_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The between-attempt wait is best-effort: its own timeout leaves the retry to decide."""
    _stub_playwright_errors(monkeypatch)

    class _SlowLoadPage(_NavigatingPage):
        def wait_for_load_state(self, state: str, *, timeout: float | None = None) -> object:
            super().wait_for_load_state(state, timeout=timeout)
            raise _PwTimeout("Page.wait_for_load_state: Timeout 10000ms exceeded.")

    page = _SlowLoadPage([], [_PwTimeout("Page.screenshot: Timeout 5000ms exceeded.")])
    PlaywrightDriver("http://app.test/", page=page).screenshot("after.png")
    assert page.shot == "after.png"


_MAIN_FRAME = _FakeFrame()
_CHILD_FRAME = _FakeFrame(parent=_MAIN_FRAME)


class _NavRequest:
    """A request carrying its frame, for the navigation-settle tests (issue #2432)."""

    def __init__(self, *, navigation: bool = True, frame: _FakeFrame = _MAIN_FRAME) -> None:
        self._navigation = navigation
        self.frame = frame

    def is_navigation_request(self) -> bool:
        return self._navigation


class _SubmittingPage(_FakePage):
    """A page where the frame the settle step runs lets a scheduled form submit send its request.

    `on_settle` lists the events that frame fires; `commits` says whether the navigation then lands
    while the driver waits for it (issue #2432).
    """

    def __init__(self, on_settle: list[tuple[str, Any]], *, commits: bool = True) -> None:
        super().__init__([_rec(identifier="go", label="Go")])
        self.on_settle = on_settle
        self.commits = commits
        self.calls: list[str] = []

    def evaluate(self, expression: str) -> Any:
        if expression.startswith("new Promise"):
            self.calls.append("settle")
            for event, arg in self.on_settle:
                self.fire(event, arg)
            return None
        self.calls.append("evaluate")
        return super().evaluate(expression)

    def wait_for_event(self, event: str, *, predicate: Any, timeout: float) -> object:
        self.calls.append(f"wait:{event}")
        if not self.commits:
            raise _PwTimeout(f"Timeout {timeout}ms exceeded while waiting for event {event!r}")
        self.fire("framenavigated", _CHILD_FRAME)  # an iframe's commit does not satisfy the wait
        assert not predicate(_CHILD_FRAME)
        self.fire("framenavigated", _MAIN_FRAME)
        assert predicate(_MAIN_FRAME)
        return _MAIN_FRAME

    def wait_for_load_state(self, state: str, *, timeout: float | None = None) -> object:
        self.calls.append(f"load:{state}")
        return super().wait_for_load_state(state, timeout=timeout)

    def screenshot(self, *, path: str, timeout: float | None = None) -> object:
        self.calls.append(f"shot:{timeout}")
        return super().screenshot(path=path, timeout=timeout)


def test_a_screenshot_after_a_navigating_tap_waits_for_the_commit_instead_of_racing_it() -> None:
    """The after-shot of a submitting tap waits for the new document, so its first, short attempt
    succeeds rather than timing out first (issue #2432)."""
    page = _SubmittingPage([("request", _NavRequest())])
    driver = PlaywrightDriver("http://app.test/", page=page)
    driver.tap_point((10, 10))
    driver.screenshot("after.png")

    assert page.calls == ["settle", "wait:framenavigated", "load:domcontentloaded", "shot:5000"]


def test_a_tap_that_does_not_navigate_costs_one_settled_frame_and_no_wait() -> None:
    page = _SubmittingPage([("request", _NavRequest(navigation=False))])
    driver = PlaywrightDriver("http://app.test/", page=page)
    driver.tap_point((10, 10))
    driver.screenshot("after.png")
    driver.screenshot("again.png")  # no input in between, so no second settle

    assert page.calls == ["settle", "shot:5000", "shot:5000"]


def test_an_iframe_navigation_or_an_aborted_one_is_not_waited_for() -> None:
    child = _NavRequest(frame=_CHILD_FRAME)
    aborted = _NavRequest()
    page = _SubmittingPage([("request", child), ("request", aborted), ("requestfailed", aborted)])
    driver = PlaywrightDriver("http://app.test/", page=page)
    driver.tap_point((10, 10))
    driver.screenshot("after.png")

    assert page.calls == ["settle", "shot:5000"]


def test_a_refused_capture_before_a_script_navigation_commits_waits_for_the_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A capture refused while a page script's navigation is still in flight waits for its commit
    before recapturing, since the old document already satisfies the load wait (issue #2509)."""
    _stub_playwright_errors(monkeypatch)

    class _RefusingPage(_SubmittingPage):
        def screenshot(self, *, path: str, timeout: float | None = None) -> object:
            if not self.calls:
                self.calls.append(f"shot:{timeout}")
                self.fire("request", _NavRequest())  # no input started it, so no settle ran
                raise _NavPwError(_CAPTURE_REFUSED)
            return super().screenshot(path=path, timeout=timeout)

    page = _RefusingPage([])
    PlaywrightDriver("http://app.test/", page=page).screenshot("after.png")

    assert page.calls == [
        "shot:5000",
        "wait:framenavigated",
        "load:domcontentloaded",
        "settle",
        "shot:None",
    ]
    assert page.shot == "after.png"


def test_a_query_after_a_navigating_tap_reads_the_new_document() -> None:
    page = _SubmittingPage([("request", _NavRequest())])
    driver = PlaywrightDriver("http://app.test/", page=page)
    driver.tap_point((10, 10))
    assert [el["identifier"] for el in driver.query()] == ["go"]

    assert page.calls == [
        "settle",
        "wait:framenavigated",
        "load:domcontentloaded",
        "evaluate",
    ]


def test_a_commit_that_lands_during_the_settle_frame_needs_no_wait() -> None:
    page = _SubmittingPage([("request", _NavRequest()), ("framenavigated", _MAIN_FRAME)])
    driver = PlaywrightDriver("http://app.test/", page=page)
    driver.tap_point((10, 10))
    driver.screenshot("after.png")

    assert page.calls == ["settle", "shot:5000"]


def test_an_iframe_request_failing_does_not_cancel_the_main_frame_wait() -> None:
    page = _SubmittingPage(
        [("request", _NavRequest()), ("requestfailed", _NavRequest(frame=_CHILD_FRAME))]
    )
    driver = PlaywrightDriver("http://app.test/", page=page)
    driver.tap_point((10, 10))
    driver.screenshot("after.png")

    assert page.calls == ["settle", "wait:framenavigated", "load:domcontentloaded", "shot:5000"]


def test_a_no_content_answer_to_the_navigation_needs_no_wait() -> None:
    """A 204 keeps the current document, so no commit is coming to wait for."""
    page = _SubmittingPage([("request", _NavRequest()), ("response", _FakeResponse(204))])
    driver = PlaywrightDriver("http://app.test/", page=page)
    driver.tap_point((10, 10))
    driver.screenshot("after.png")

    assert page.calls == ["settle", "shot:5000"]


def test_a_navigation_that_never_commits_is_waited_for_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A navigation answered with no document (a 204) never commits: the bounded wait is suppressed
    and cleared, so later reads do not wait for it again."""
    _stub_playwright_errors(monkeypatch)
    page = _SubmittingPage([("request", _NavRequest())], commits=False)
    driver = PlaywrightDriver("http://app.test/", page=page)
    driver.tap_point((10, 10))
    driver.screenshot("after.png")
    driver.screenshot("again.png")

    assert page.calls == [
        "settle",
        "wait:framenavigated",
        "load:domcontentloaded",
        "shot:5000",
        "shot:5000",
    ]


def test_driver_interval_captures_console_and_pageerror(tmp_path: Any) -> None:
    # The web `deviceLog` evidence kind streams the browser console + uncaught page errors.
    drv, page = _driver([])
    path = tmp_path / "device.log"
    interval = drv.driver_interval("deviceLog", path)
    assert interval is not None
    assert interval.kind == "deviceLog"
    assert interval.provider == "playwright"

    page.fire("console", _FakeConsole("log", "hello"))
    page.fire("console", _FakeConsole("error", "oops"))
    page.fire("pageerror", "boom")
    interval.stop()

    text = path.read_text(encoding="utf-8")
    assert "[log] hello" in text
    assert "[error] oops" in text
    assert "[pageerror] boom" in text


def test_driver_interval_stop_detaches_handlers(tmp_path: Any) -> None:
    # After stop(), further console events must not be written (the listener is removed).
    drv, page = _driver([])
    path = tmp_path / "device.log"
    interval = drv.driver_interval("deviceLog", path)
    assert interval is not None
    interval.stop()
    page.fire("console", _FakeConsole("log", "after-stop"))
    assert "after-stop" not in path.read_text(encoding="utf-8")


def test_driver_interval_unknown_kind_is_none(tmp_path: Any) -> None:
    drv, _ = _driver([])
    assert drv.driver_interval("appTrace", tmp_path / "appTrace.raw") is None


# --- video evidence (BE-0054) ---


class _FakeVideo:
    def __init__(self, src: Any) -> None:
        self._src = src

    def path(self) -> str:
        return str(self._src)


class _FakeVideoPage(_FakePage):
    def __init__(self, records: list[dict[str, Any]], video: _FakeVideo) -> None:
        super().__init__(records)
        self.video = video
        self.url = "about:blank"  # a page the context reports as new is read for its address


class _VideoContext:
    def __init__(self, page: Any, record_video_dir: Any = None) -> None:
        self.record_video_dir = record_video_dir
        self._page = page
        self.closed = False
        self.handlers: dict[str, Any] = {}

    def on(self, event: str, handler: Any) -> None:
        # Playwright keeps every listener, and the driver adds two for a new page.
        earlier = self.handlers.get(event)

        def both(arg: Any) -> None:
            if earlier is not None:
                earlier(arg)
            handler(arg)

        self.handlers[event] = both

    def new_page(self) -> Any:
        return self._page

    def close(self) -> None:
        self.closed = True


class _VideoBrowser:
    def __init__(self, page: Any) -> None:
        self._page = page
        self.contexts: list[_VideoContext] = []

    def new_context(self, **kwargs: Any) -> _VideoContext:
        ctx = _VideoContext(self._page, kwargs.get("record_video_dir"))
        self.contexts.append(ctx)
        return ctx

    def close(self) -> None:
        return None


class _VideoPw:
    def stop(self) -> None:
        return None


def _video_driver(video_dir: Any, src: Any) -> tuple[PlaywrightDriver, _VideoBrowser]:
    page = _FakeVideoPage([], _FakeVideo(src))
    browser = _VideoBrowser(page)
    pw = _FakePw()

    def starter(_h: bool) -> _Started:
        return _Started(pw, browser, _FakeContext(page), page)

    drv = PlaywrightDriver("http://app.test/", record_video_dir=video_dir, starter=starter)
    return drv, browser


def test_web_driver_records_video_when_dir_set(tmp_path: Any) -> None:
    src = tmp_path / "raw.webm"
    src.write_bytes(b"vid")
    _, browser = _video_driver(tmp_path / "vtmp", src)
    # The live context was (re)created with record_video_dir so Playwright records it.
    assert browser.contexts[-1].record_video_dir == str(tmp_path / "vtmp")


def test_driver_interval_video_finalizes_to_target(tmp_path: Any) -> None:
    src = tmp_path / "raw.webm"
    src.write_bytes(b"vid")
    target = tmp_path / "out" / "scenario.mp4"
    drv, browser = _video_driver(tmp_path / "vtmp", src)
    interval = drv.driver_interval("video", target)
    assert interval is not None
    assert interval.kind == "video"
    assert interval.provider == "playwright"
    interval.stop()
    assert browser.contexts[-1].closed  # context closed to finalize the recording
    assert target.read_bytes() == b"vid"  # the saved video moved to the artifact path
    assert not src.exists()


def test_driver_interval_video_carries_true_start(tmp_path: Any) -> None:
    # The web actuator needs no confirmation poll: page-creation latency is negligible next to a
    # subprocess spawn's, so stamping right after new_page() (where the video itself first exists)
    # is accurate enough.
    src = tmp_path / "raw.webm"
    src.write_bytes(b"vid")
    drv, _ = _video_driver(tmp_path / "vtmp", src)
    interval = drv.driver_interval("video", tmp_path / "out" / "scenario.mp4")
    assert interval is not None
    assert isinstance(interval.true_start, float)


def test_web_intervals_answer_the_stderr_wait_with_no_confirmation(tmp_path: Any) -> None:
    # Both web captures satisfy `intervals.Proc` without a child process behind them, so the
    # recorder-start wait has nothing to listen to and says so. This lane stamps `true_start` from
    # `new_page()` instead, which the test above pins.
    src = tmp_path / "raw.webm"
    src.write_bytes(b"vid")
    drv, _ = _video_driver(tmp_path / "vtmp", src)
    video = drv.driver_interval("video", tmp_path / "out" / "scenario.mp4")
    console = drv.driver_interval("deviceLog", tmp_path / "console.log")
    assert video is not None and console is not None
    assert video._proc.await_stderr("Recording started", 0.0) is None
    assert video._proc.await_stdout(0.0) is None
    assert console._proc.await_stderr("Recording started", 0.0) is None
    assert console._proc.await_stdout(0.0) is None


def test_driver_interval_video_none_without_recording(tmp_path: Any) -> None:
    # No record_video_dir on this lane (video not requested): no video interval.
    drv, _ = _driver([])
    assert drv.driver_interval("video", tmp_path / "scenario.mp4") is None


def test_playwright_declares_its_native_video_container() -> None:
    # The device pool reads this to pick the artifact's extension (FileSink.video_extension) —
    # regressing it back to "mp4" would silently mislabel every web scenario's real WebM recording.
    assert PlaywrightDriver.video_extension == "webm"


def test_finalized_video_keeps_its_real_webm_magic_bytes(tmp_path: Any) -> None:
    # Playwright's own recorder always writes Matroska/WebM (VP8/VP9), never ISO base media —
    # `_finalize_video` only moves the file, it never transcodes it. Regression guard for the actual
    # container, not just the path: a real Playwright recording starts with the EBML magic number
    # (\x1a\x45\xdf\xa3), and `_finalize_video` must deliver those exact bytes, untouched, to
    # whatever extension the sink reserved (`scenario.webm`, matching `video_extension` above) —
    # never silently re-labeled as `video/mp4`, the pre-fix bug this pins.
    ebml_magic = b"\x1a\x45\xdf\xa3"
    src = tmp_path / "raw.webm"
    src.write_bytes(
        ebml_magic + b"\x00" * 32
    )  # a real file has more after the magic; irrelevant here
    target = tmp_path / "out" / "scenario.webm"
    drv, _ = _video_driver(tmp_path / "vtmp", src)
    interval = drv.driver_interval("video", target)
    assert interval is not None
    interval.stop()
    assert target.suffix == ".webm"
    assert target.read_bytes()[:4] == ebml_magic  # the genuine WebM signature, byte for byte
    assert not src.exists()


def test_failed_video_move_deletes_the_staged_recording(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    src = run_dir / "_video_tmp" / "raw.webm"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"vid")
    drv, _ = _video_driver(src.parent, src)
    sink = FileSink(run_dir, driver_interval=drv.driver_interval, video_extension="webm")
    recordings = sink.start_scenario_intervals("s1", ["video"])

    def fail(*_args: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "move", fail)

    assert sink.finish_scenario_intervals("s1", recordings) == []
    assert not src.exists()
    assert sink.take_dropped_captures() == [
        ("video", "the recording could not be finalized (OSError); its files were deleted")
    ]


def test_video_finalize_deletes_popup_recordings(tmp_path: Any) -> None:
    src = tmp_path / "raw.webm"
    popup = tmp_path / "popup.webm"
    other_lane = tmp_path / "other-lane.webm"
    for f in (src, popup, other_lane):
        f.write_bytes(b"vid")
    drv, browser = _video_driver(tmp_path, src)
    opened = browser.contexts[-1].handlers["page"]  # what Playwright calls for each new page
    opened(_FakeVideoPage([], _FakeVideo(src)))
    opened(_FakeVideoPage([], _FakeVideo(popup)))
    interval = drv.driver_interval("video", tmp_path / "out" / "scenario.webm")
    assert interval is not None
    interval.stop()
    assert (tmp_path / "out" / "scenario.webm").exists()
    assert not popup.exists()
    assert other_lane.exists()  # another lane's recording in the shared staging directory


def test_a_popup_recording_that_cannot_be_deleted_keeps_the_scenarios_video(
    tmp_path: Any, caplog: pytest.LogCaptureFixture
) -> None:
    src = tmp_path / "raw.webm"
    src.write_bytes(b"vid")
    stuck = tmp_path / "stuck.webm"
    stuck.mkdir()  # `unlink` refuses a directory, as a locked file would be refused
    drv, _ = _video_driver(tmp_path, src)
    drv._recorded_pages = [_FakeVideoPage([], _FakeVideo(stuck))]
    interval = drv.driver_interval("video", tmp_path / "out" / "scenario.webm")
    assert interval is not None
    interval.stop()
    assert (tmp_path / "out" / "scenario.webm").exists()
    assert "could not delete the stray recording" in caplog.text


def test_a_popup_whose_recording_never_arrived_keeps_the_scenarios_video(
    tmp_path: Any, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.common.drivers.playwright import playwright_driver

    class _PageClosed(Exception):
        pass

    class _NoFrames:
        def path(self) -> str:
            raise _PageClosed("Page closed")

    monkeypatch.setattr(playwright_driver, "_playwright_error_types", lambda: (_PageClosed,))

    src = tmp_path / "raw.webm"
    src.write_bytes(b"vid")
    drv, browser = _video_driver(tmp_path, src)
    browser.contexts[-1].handlers["page"](_FakeVideoPage([], _NoFrames()))  # type: ignore[arg-type]
    interval = drv.driver_interval("video", tmp_path / "out" / "scenario.webm")
    assert interval is not None
    interval.stop()
    assert (tmp_path / "out" / "scenario.webm").exists()
    assert "could not delete the stray recording" in caplog.text


def test_enter_app_and_leave_app_unsupported() -> None:
    # app: rests on a native backend's own app switching; a browser has no bundle ids.
    drv, _ = _driver([])
    with pytest.raises(base.UnsupportedAction):
        drv.enter_app("com.example")
    with pytest.raises(base.UnsupportedAction):
        drv.leave_app()


# --- iframes: every frame's elements in one snapshot, actions reaching into the element's frame ---

_HIT = {"ok": True, "cover": None, "rect": None, "viaLabel": False}


class _FakeIframeHost:
    """An `<iframe>` element handle: its content box, and the hit verdict at a point on it."""

    def __init__(self, box: list[float] | str | None, hit: dict[str, Any] | None = None) -> None:
        self._box = box
        self._hit = hit if hit is not None else _HIT
        self.hit_points: list[list[float]] = []
        self.disposed = 0

    def dispose(self) -> None:
        self.disposed += 1

    def evaluate(self, expression: str, arg: Any = None) -> Any:
        if arg is None:
            return self._box
        self.hit_points.append(arg)
        return self._hit


class _FakeChildFrame:
    def __init__(
        self,
        records: list[dict[str, Any]],
        host: _FakeIframeHost,
        children: list[_FakeChildFrame] | None = None,
        *,
        cross_origin: bool = False,
    ) -> None:
        self._records = records
        self._host = host
        self._cross_origin = cross_origin
        self.child_frames = children or []
        self.detached = False
        self.evaluated: list[str] = []
        self.evaluate_returns: list[Any] = []

    def is_detached(self) -> bool:
        return self.detached

    def frame_element(self) -> _FakeIframeHost:
        return self._host

    def evaluate(self, expression: str) -> Any:
        if expression == _FRAME_QUERY_JS:
            return {"crossOrigin": self._cross_origin, "records": list(self._records)}
        self.evaluated.append(expression)
        return self.evaluate_returns.pop(0)


class _FakeMainFrame:
    def __init__(self, children: list[_FakeChildFrame]) -> None:
        self.child_frames = children


class _FramedPage(_FakePage):
    def __init__(self, records: list[dict[str, Any]], children: list[_FakeChildFrame]) -> None:
        super().__init__(records)
        self.main_frame = _FakeMainFrame(children)


def _framed_driver(
    records: list[dict[str, Any]], children: list[_FakeChildFrame]
) -> tuple[PlaywrightDriver, _FramedPage]:
    page = _FramedPage(records, children)
    return PlaywrightDriver("http://app.test/index.html", page=page), page


def test_query_reads_iframe_elements_in_main_page_pixels() -> None:
    # Nested iframes: each frame's records are shifted by every enclosing content box's origin.
    nested = _FakeChildFrame(
        [_rec(identifier="deep", frame=[1, 2, 10, 10])], _FakeIframeHost([5, 5, 50, 50])
    )
    child = _FakeChildFrame(
        [_rec(identifier="inner", frame=[10, 20, 30, 10])],
        _FakeIframeHost([100, 50, 200, 150]),
        [nested],
    )
    drv, _ = _framed_driver([_rec(identifier="outer", frame=[0, 0, 10, 10])], [child])
    frames = {el["identifier"]: el["frame"] for el in drv.query()}
    assert frames == {
        "outer": (0, 0, 10, 10),
        "inner": (110, 70, 30, 10),
        "deep": (106, 57, 10, 10),
    }


def test_query_drops_iframe_elements_outside_the_iframe_box() -> None:
    # Scrolled below the iframe's own viewport: not on screen, so not in the snapshot.
    child = _FakeChildFrame(
        [
            _rec(identifier="seen", frame=[0, 0, 10, 10]),
            _rec(identifier="gone", frame=[0, 500, 10, 10]),
        ],
        _FakeIframeHost([100, 50, 200, 150]),
    )
    drv, _ = _framed_driver([], [child])
    assert [el["identifier"] for el in drv.query()] == ["seen"]


def test_query_drops_an_iframe_element_starting_exactly_at_its_bottom_edge() -> None:
    child = _FakeChildFrame(
        [
            _rec(identifier="edge", frame=[0, 150, 10, 10]),
            _rec(identifier="rule", frame=[0, 0, 10, 0]),
        ],
        _FakeIframeHost([100, 50, 200, 150]),
    )
    drv, _ = _framed_driver([], [child])
    assert [el["identifier"] for el in drv.query()] == ["rule"]


def test_query_marks_only_cross_origin_iframe_elements() -> None:
    same = _FakeChildFrame(
        [_rec(identifier="own", frame=[0, 0, 10, 10])], _FakeIframeHost([0, 0, 100, 100])
    )
    embed = _FakeChildFrame(
        [_rec(identifier="ad", frame=[0, 0, 10, 10])],
        _FakeIframeHost([200, 0, 100, 100]),
        cross_origin=True,
    )
    drv, _ = _framed_driver([_rec(identifier="main", frame=[0, 0, 10, 10])], [same, embed])
    marks = {el["identifier"]: el.get("crossOriginFrame", False) for el in drv.query()}
    assert marks == {"main": False, "own": False, "ad": True}
    kept = base.without_cross_origin_frames(drv.query())
    assert [el["identifier"] for el in kept] == ["main", "own"]


def test_query_skips_an_unrendered_iframe() -> None:
    child = _FakeChildFrame([_rec(identifier="x", frame=[0, 0, 10, 10])], _FakeIframeHost(None))
    drv, _ = _framed_driver([], [child])
    assert drv.query() == []


def _detaching_frame(
    monkeypatch: pytest.MonkeyPatch, failures: int
) -> tuple[_FakeChildFrame, list[int]]:
    class _PwError(Exception):
        pass

    monkeypatch.setattr(
        sys.modules["bajutsu.common.drivers.playwright._functions"], "_PW_ERRORS", (_PwError,)
    )
    calls = [0]

    class _DetachedFrame(_FakeChildFrame):
        def frame_element(self) -> _FakeIframeHost:
            calls[0] += 1
            if calls[0] <= failures:
                raise _PwError("Frame was detached")
            return super().frame_element()

    frame = _DetachedFrame(
        [_rec(identifier="x", frame=[0, 0, 10, 10])], _FakeIframeHost([0, 0, 50, 50])
    )
    return frame, calls


def test_query_rereads_a_frame_that_detaches_mid_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    frame, calls = _detaching_frame(monkeypatch, failures=1)
    drv, _ = _framed_driver([_rec(identifier="outer", frame=[0, 0, 10, 10])], [frame])
    assert sorted(str(el["identifier"]) for el in drv.query()) == ["outer", "x"]
    assert calls[0] == 2


def test_query_retry_rereads_the_main_document_too(monkeypatch: pytest.MonkeyPatch) -> None:
    frame, _ = _detaching_frame(monkeypatch, failures=1)
    drv, page = _framed_driver([_rec(identifier="old", frame=[0, 0, 10, 10])], [frame])
    reads = [
        [_rec(identifier="old", frame=[0, 0, 10, 10])],
        [_rec(identifier="new", frame=[0, 0, 10, 10])],
    ]
    original = page.evaluate

    def evaluate(expression: str) -> Any:
        if reads and "querySelectorAll" in expression:
            return reads.pop(0)
        return original(expression)

    page.evaluate = evaluate  # type: ignore[method-assign]
    ids = sorted(str(el["identifier"]) for el in drv.query())
    assert ids == ["new", "x"]


def test_tap_resolves_against_what_was_read_when_a_frame_never_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frame, _ = _detaching_frame(monkeypatch, failures=99)
    drv, page = _framed_driver([_rec(identifier="outer", frame=[0, 0, 10, 10])], [frame])
    query = page.evaluate
    page.evaluate = lambda expr: _HIT if "elementFromPoint" in expr else query(expr)  # type: ignore[method-assign, assignment]
    drv.tap({"id": "outer"})
    assert page.mouse.calls == [("click", 5.0, 5.0)]


def test_query_fails_when_a_frame_never_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    # Returning the snapshot without the frame would let `not exists` pass on an unread iframe.
    frame, _ = _detaching_frame(monkeypatch, failures=99)
    drv, _ = _framed_driver([_rec(identifier="outer", frame=[0, 0, 10, 10])], [frame])
    from bajutsu.common.backend_cli import simctl

    with pytest.raises(simctl.DeviceError, match="iframe detached or navigated"):
        drv.query()


@pytest.mark.parametrize(("box", "incomplete"), [("untranslatable", True), (None, False)])
def test_query_marks_a_snapshot_that_left_a_drawn_iframe_out(
    box: str | None, incomplete: bool
) -> None:
    child = _FakeChildFrame([_rec(identifier="inner", frame=[0, 0, 10, 10])], _FakeIframeHost(box))
    drv, _ = _framed_driver([_rec(identifier="outer", frame=[0, 0, 10, 10])], [child])
    elements = drv.query()
    assert [el["identifier"] for el in elements] == ["outer"]
    assert isinstance(elements, base.IncompleteElements) is incomplete
    # A tagged read keeps both marks; dropping the tagged one makes a `tag` selector raise.
    scoped: list[tuple[base.Element, Any]] = [(el, None) for el in elements]
    tagged = PlaywrightDriver._snapshot(scoped, True, incomplete=incomplete)
    assert isinstance(tagged, base.TaggedElements)
    assert isinstance(tagged, base.IncompleteElements) is incomplete


def test_query_ignores_an_iframe_already_removed_from_the_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Playwright keeps a removed iframe in `child_frames` for the life of the page, so reading it
    # would fail every later query.
    frame, calls = _detaching_frame(monkeypatch, failures=99)
    frame.detached = True
    drv, _ = _framed_driver([_rec(identifier="outer", frame=[0, 0, 10, 10])], [frame])
    assert [el["identifier"] for el in drv.query()] == ["outer"]
    assert calls[0] == 0


def test_query_rereads_when_an_iframe_leaves_between_the_two_reads() -> None:
    # The error moves from the closing iframe to the main document. The first main read predates the
    # move, so returning it would show the error nowhere and let `not exists` pass.
    child = _FakeChildFrame(
        [_rec(identifier="error", frame=[0, 0, 10, 10])], _FakeIframeHost([0, 0, 50, 50])
    )
    drv, page = _framed_driver([], [child])
    original = page.evaluate
    reads: list[list[dict[str, Any]]] = [[], [_rec(identifier="error", frame=[0, 0, 10, 10])]]

    def evaluate(expression: str) -> Any:
        if reads and "querySelectorAll" in expression:
            child.detached = True
            return reads.pop(0)
        return original(expression)

    page.evaluate = evaluate  # type: ignore[method-assign]
    assert [el["identifier"] for el in drv.query()] == ["error"]


def test_iframe_records_without_a_skip_callback_drops_a_detached_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bajutsu.common.drivers.playwright._functions import _iframe_records

    frame, _ = _detaching_frame(monkeypatch, failures=99)
    _, page = _framed_driver([], [frame])
    assert _iframe_records(page) == []


def test_tap_on_an_iframe_element_checks_the_hit_inside_its_frame() -> None:
    host = _FakeIframeHost([100, 50, 200, 150])
    child = _FakeChildFrame([_rec(identifier="inner", frame=[10, 20, 30, 10])], host)
    child.evaluate_returns = [_HIT]
    drv, page = _framed_driver([], [child])
    drv.tap({"id": "inner"})
    # The click lands at main-page coordinates; the iframe is confirmed hit at its owner's point,
    # and the element check runs in the child document at the frame-local point.
    assert page.mouse.calls == [("click", 125.0, 75.0)]
    assert host.hit_points == [[125.0, 75.0]]
    assert "elementFromPoint(25.0, 25.0)" in child.evaluated[0]
    # Every handle taken (the snapshot's box read, the tap's hit check) is released.
    assert host.disposed == 2


def test_tap_on_an_iframe_element_fails_when_the_iframe_is_covered() -> None:
    cover = {
        "ok": False,
        "cover": "div#overlay",
        "rect": [0.0, 0.0, 400.0, 400.0],
        "viaLabel": False,
    }
    child = _FakeChildFrame(
        [_rec(identifier="inner", frame=[10, 20, 30, 10])],
        _FakeIframeHost([100, 50, 200, 150], hit=cover),
    )
    drv, page = _framed_driver([], [child])
    with pytest.raises(base.ElementNotTappable, match="div#overlay"):
        drv.tap({"id": "inner"})
    assert page.mouse.calls == []
    assert child.evaluated == []  # the inner check never ran


def test_tap_on_an_iframe_element_past_the_viewport_fails_without_the_inner_check() -> None:
    off = {"ok": True, "cover": None, "rect": None, "offscreen": True}
    child = _FakeChildFrame(
        [_rec(identifier="inner", frame=[10, 20, 30, 10])],
        _FakeIframeHost([100, 50, 200, 150], hit=off),
    )
    drv, page = _framed_driver([], [child])
    with pytest.raises(base.ElementNotTappable, match="outside the viewport"):
        drv.tap({"id": "inner"})
    assert page.mouse.calls == []
    assert child.evaluated == []


def test_tap_on_an_iframe_element_reports_an_inner_cover_in_main_page_pixels() -> None:
    child = _FakeChildFrame(
        [_rec(identifier="inner", frame=[10, 20, 30, 10])], _FakeIframeHost([100, 50, 200, 150])
    )
    child.evaluate_returns = [
        {"ok": False, "cover": "modal", "rect": [0.0, 0.0, 50.0, 50.0], "viaLabel": False}
    ]
    drv, _ = _framed_driver([], [child])
    with pytest.raises(
        base.ElementNotTappable, match=r"'modal' at \(100\.0, 50\.0, 50\.0, 50\.0\)"
    ):
        drv.tap({"id": "inner"})


def test_select_option_in_an_iframe_runs_in_that_frame() -> None:
    child = _FakeChildFrame(
        [_rec(identifier="pick", role="select", frame=[10, 20, 30, 10])],
        _FakeIframeHost([100, 50, 200, 150]),
    )
    child.evaluate_returns = [_HIT, "ok"]
    drv, page = _framed_driver([], [child])
    drv.select_option({"id": "pick"}, "b")
    assert "elementFromPoint(25.0, 25.0)" in child.evaluated[1]
    assert not any("closest('select')" in e for e in page.evaluated)


# --- read_attributes (BE-0466) --------------------------------------------------------------------


def test_attribute_query_js_is_the_query_walk_plus_one_field() -> None:
    # Derived from QUERY_JS, so the walk `resolve_unique` sees cannot drift from the query's.
    field = " attributes: attrs.map((a) => el.getAttribute(a)),"
    assert ATTRIBUTE_QUERY_JS.count(field) == 2
    assert (
        ATTRIBUTE_QUERY_JS.replace(field, "").replace("(attrs, idAttrs) => {", "(idAttrs) => {", 1)
        == QUERY_JS
    )


def test_parse_dom_with_attributes_keeps_empty_apart_from_missing() -> None:
    pairs = parse_dom_with_attributes(
        [
            _rec(identifier="a", attributes=["/docs"]),
            _rec(identifier="b", attributes=[""]),
            _rec(identifier="c", attributes=[None]),
            "nope",  # type: ignore[list-item]
        ]
    )
    assert [(el["identifier"], v) for el, v in pairs] == [
        ("a", ["/docs"]),
        ("b", [""]),
        ("c", [None]),
    ]


def test_read_attribute_resolves_through_resolve_unique() -> None:
    drv, page = _driver(
        [
            _rec(identifier="docs", role="a", attributes=["/docs"], frame=[0, 0, 10, 10]),
            _rec(
                identifier="twin", role="button", label="A", attributes=["1"], frame=[0, 20, 10, 10]
            ),
            _rec(
                identifier="twin", role="button", label="B", attributes=["2"], frame=[0, 40, 10, 10]
            ),
        ]
    )
    assert _one(drv, {"id": "docs"}, "href") == "/docs"
    # The name reaches the page JSON-encoded inside the derived walk, never spliced in raw.
    assert page.evaluated[-1] == f'() => ({ATTRIBUTE_QUERY_JS})(["href"])'
    assert _one(drv, {"id": "twin", "index": 1}, "data-n") == "2"
    with pytest.raises(base.AmbiguousSelector):
        _one(drv, {"id": "twin"}, "data-n")
    with pytest.raises(base.ElementNotFound):
        _one(drv, {"id": "missing"}, "href")


def test_read_attribute_reaches_an_iframe_element() -> None:
    child = _FakeChildFrame([], _FakeIframeHost([100, 50, 200, 150]))
    rec = _rec(identifier="framed", role="a", attributes=["/inside"], frame=[10, 20, 30, 10])
    child.evaluate_returns = [{"crossOrigin": False, "records": [rec]}]
    drv, _ = _framed_driver([], [child])
    assert _one(drv, {"id": "framed"}, "href") == "/inside"
    # The frame runs the attribute-reading walk with the name JSON-encoded, not the plain query.
    assert child.evaluated == [f'() => ({_FRAME_ATTRIBUTE_QUERY_JS})(["href"])']


def test_read_attribute_refuses_content_identical_twins_that_disagree() -> None:
    twin = {"identifier": "status", "role": "status", "label": "Hi", "frame": [0, 0, 10, 10]}
    drv, _ = _driver([_rec(**twin, attributes=["a"]), _rec(**twin, attributes=["b"])])
    with pytest.raises(base.AmbiguousSelector, match="different 'data-state' values"):
        _one(drv, {"id": "status"}, "data-state")
    agree, _ = _driver([_rec(**twin, attributes=["a"]), _rec(**twin, attributes=["a"])])
    assert _one(agree, {"id": "status"}, "data-state") == "a"


def test_read_attributes_reads_a_whole_block_in_one_walk() -> None:
    drv, page = _driver(
        [_rec(identifier="panel", role="status", attributes=["ready", None], frame=[0, 0, 10, 10])]
    )
    before = len(page.evaluated)
    values = drv.read_attributes(
        [
            ({"id": "panel"}, "data-state"),
            ({"id": "panel"}, "aria-busy"),
            ({"id": "x"}, "data-state"),
        ]
    )
    # One evaluate for every pair, the repeated name sent once, in first-seen order.
    assert page.evaluated[before:] == [f'() => ({ATTRIBUTE_QUERY_JS})(["data-state", "aria-busy"])']
    assert values[:2] == ["ready", None]
    assert isinstance(values[2], base.ElementNotFound)


def test_read_attributes_resolves_css_in_the_same_page_call_as_the_tree_walk() -> None:
    # A `css` pair rides the walk's own evaluate (BE-0542): one instant, one round trip.
    drv, page = _driver([])
    match = _rec(label="Go", attributes=["ready"], frame=[0, 0, 10, 10])
    page.evaluate_returns = [
        {"rows": [], "css": [{"elements": [match]}, {"elements": []}, {"error": "boom"}]}
    ]
    got, none, bad = drv.read_attributes(
        [({"css": ".go"}, "data-state"), ({"css": ".none"}, "data-state"), ({"css": "["}, "x")]
    )
    assert got == "ready"
    assert isinstance(none, base.ElementNotFound)
    assert isinstance(bad, base.SelectorError)
    sent = page.evaluated[-1]
    assert sent.startswith("() => ({rows: (") and ATTRIBUTE_QUERY_JS in sent
    assert '[".go", ".none", "["]' in sent


def test_read_attributes_refuses_a_css_read_the_page_did_not_answer() -> None:
    from bajutsu.common.backend_cli import simctl

    drv, page = _driver([])
    page.evaluate_returns = [None]
    with pytest.raises(simctl.DeviceError, match="css attribute read returned NoneType"):
        drv.read_attributes([({"css": ".go"}, "x")])


def test_press_key_presses_the_named_key_count_times_and_records_it() -> None:
    # The `press` vocabulary is Playwright's own key names, so the key passes through (BE-0527).
    drv, page = _driver([])
    drv.press_key("Space", 2)
    assert page.keyboard.pressed == ["Space", "Space"]
    (record,) = drv.drain_actuations().records
    assert (record.gesture, record.key, record.count) == ("pressKey", "Space", 2)


def test_web_backend_declares_every_press_key_token() -> None:
    from bajutsu.common.scenario import PRESS_KEYS

    assert {base.press_key_capability(k) for k in PRESS_KEYS} <= PlaywrightDriver.CAPABILITIES


@pytest.mark.parametrize(
    ("action", "gesture"),
    [
        (lambda d: d.tap({"id": "ship"}), "tap"),
        (lambda d: d.double_tap({"id": "ship"}), "doubleTap"),
        (lambda d: d.long_press({"id": "ship"}, 0.0), "longPress"),
    ],
)
def test_a_hit_through_the_owning_label_is_recorded_as_a_substitution(
    action: Any, gesture: str
) -> None:
    # The click still lands on the label, which the browser forwards to its control (BE-0523): the
    # record names that, so a reader sees the press went through the label, not onto the control.
    drv, page = _driver([_rec(identifier="ship", role="radio", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": True}]
    action(drv)
    (record,) = drv.drain_actuations().records
    assert record.gesture == gesture
    assert record.substitution == "owningLabel"


def test_a_direct_hit_records_no_substitution() -> None:
    drv, page = _driver([_rec(identifier="ship", role="radio", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv.tap({"id": "ship"})
    (record,) = drv.drain_actuations().records
    assert record.substitution is None


def test_select_option_through_the_owning_label_takes_the_labels_control() -> None:
    # A hit on the <select>'s label finds no <select> by `closest`, so the script reads the label's
    # control instead, and only when the hit check accepted the point through that label (BE-0523).
    drv, page = _driver([_rec(identifier="size", role="select", frame=[10, 20, 40, 10])])
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": True}, "ok"]
    drv.select_option({"id": "size"}, "M")
    select_js = page.evaluated[-1]
    assert "const tie = true && el && el.closest('label');" in select_js
    assert "tie.control" in select_js
    (record,) = drv.drain_actuations().records
    assert record.substitution == "owningLabel"


# --- id attributes (BE-0543) ----------------------------------------------------------------------


def test_default_id_attributes_send_the_query_unchanged() -> None:
    drv, page = _driver([_rec(identifier="a", role="button", frame=[0, 0, 10, 10])])
    drv.query()
    assert page.evaluated[-1] == QUERY_JS  # no argument: the page script defaults to data-testid


def test_custom_id_attributes_reach_the_page_query() -> None:
    page = _FakePage([_rec(identifier="a", role="button", frame=[0, 0, 10, 10])])
    drv = PlaywrightDriver("http://app.test/", page=page, id_attributes=["data-testid", "id"])
    drv.query()
    assert page.evaluated[-1] == f'() => ({QUERY_JS})(["data-testid", "id"])'


def test_custom_id_attributes_reach_the_attribute_query_and_the_hit_test() -> None:
    page = _FakePage([_rec(identifier="a", role="a", attributes=["/x"], frame=[0, 0, 10, 10])])
    drv = PlaywrightDriver("http://app.test/", page=page, id_attributes=["id"])
    drv.read_attributes([({"id": "a"}, "href")])
    assert page.evaluated[-1] == f'() => ({ATTRIBUTE_QUERY_JS})(["href"], ["id"])'
    el = drv.query()[0]
    page.evaluated.clear()
    page.evaluate_returns = [{"ok": True, "cover": None, "rect": None, "viaLabel": False}]
    drv._point_hits((5.0, 5.0), el)
    hit = page.evaluated[-1]
    assert 'const idAttrs = ["id"];' in hit
    assert "idOf(node) === identifier" in hit


def test_custom_id_attributes_reach_the_iframe_walk() -> None:
    ids = ["data-testid", "id"]
    child = _FakeChildFrame([], _FakeIframeHost([100, 50, 200, 150]))
    child.evaluate_returns = [{"crossOrigin": False, "records": []}] * 2
    page = _FramedPage([], [child])
    drv = PlaywrightDriver("http://app.test/", page=page, id_attributes=ids)
    drv.query()
    drv.read_attributes([({"id": "a"}, "href")])
    assert child.evaluated == [
        _call_script(_FRAME_QUERY_JS, ids),
        _call_script(_FRAME_ATTRIBUTE_QUERY_JS, ["href"], ids),
    ]


# --- popups and new tabs ---


class _FakeEventContext(_FakeContext):
    def __init__(self, page: _FakePage) -> None:
        super().__init__(page)
        self.handlers: dict[str, list[Any]] = {}

    def on(self, event: str, handler: Any) -> None:
        self.handlers.setdefault(event, []).append(handler)


class _FakePopup:
    def __init__(self, url: str) -> None:
        self.url = url
        self.handlers: dict[str, Any] = {}

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://user:pw@shop.test:8443/pay?token=abc#frag", "https://shop.test:8443/pay"),
        ("data:text/html,<p>secret</p>", "data:"),
        ("", "an unknown address"),
    ],
)
def test_a_new_page_is_noted_without_the_parts_that_carry_secrets(url: str, shown: str) -> None:
    drv, page = _driver([])
    context = _FakeEventContext(page)
    drv._context = context
    drv._bind(page)
    popup = _FakePopup(url)
    context.handlers["page"][0](popup)
    dialog = _FakeDialog("Pay?", type="confirm")
    popup.handlers["dialog"](dialog)
    popup.handlers["pageerror"]("boom")
    assert drv.drain_page_events() == [
        f"a new page (popup or tab) opened at {shown}; the run keeps driving the original page",
        "JavaScript confirm dialog on a new page dismissed: Pay?",
        "uncaught error on a new page: boom",
    ]
    assert dialog.dismissed is True
    # The crawl's signals stay those of the page it drives.
    assert drv.pop_dialogs() == []
    assert drv.pop_page_errors() == []


def test_a_popup_opened_blank_is_noted_again_once_it_has_an_address() -> None:
    drv, page = _driver([])
    context = _FakeEventContext(page)
    drv._context = context
    drv._bind(page)
    context.handlers["page"][0](page)  # the driven page is never a popup
    popup = _FakePopup("about:blank")
    context.handlers["page"][0](popup)
    navigated = popup.handlers["framenavigated"]
    for url in ("about:blank", "https://shop.test/pay?token=abc", "https://shop.test/done"):
        navigated(SimpleNamespace(url=url, parent_frame=None))
    assert drv.drain_page_events() == [
        "a new page (popup or tab) opened at about:; the run keeps driving the original page",
        "the new page navigated to https://shop.test/pay",
    ]
