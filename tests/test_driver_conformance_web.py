"""Run the driver conformance contract (BE-0114) against the Playwright backend.

Unlike `test_driver_conformance.py` (FakeDriver, browser-free, on the fast Linux gate), this
drives a real headless Chromium: the point of the suite is to catch drift on a backend's own
query / action code, which only surfaces against the real browser, not the shared base alone.
So it needs the `web` extra + a Chromium binary and runs in the separate web CI job, never in
`make check`: a `web` pytest marker (deselected by the gate's default `-m 'not web'`) keeps it
out even when the extra is installed, and a `find_spec` module-skip drops it when Playwright is
absent — the fast gate's state, since the `web` extra is not in the dev group.

Each conformance screen is realized as real HTML: every seeded element becomes a visible,
non-zero-size node tagged with `data-testid` (the id convention `QUERY_JS` reads), rendered via
`page.set_content`, then driven through the real `PlaywrightDriver` on an injected page — so the
contract exercises the actual query → resolve → mouse-click / CDP-touch path against Chromium.
"""

from __future__ import annotations

import html
import importlib.util
from collections.abc import Iterator
from typing import Any

import pytest
from driver_conformance import (
    FIELD_ID,
    OBSTRUCTION_CLEAR_ID,
    OBSTRUCTION_COVER_ID,
    OBSTRUCTION_TARGET_ID,
    SCROLL_ROW_COUNT,
    SCROLL_ROW_PREFIX,
    SCROLL_TALL_ID,
    SECURE_FIELD_ID,
    TAP_MIRROR_A_ID,
    TAP_MIRROR_A_VALUE_ID,
    TAP_MIRROR_B_ID,
    TAP_MIRROR_B_VALUE_ID,
    ConformanceHarness,
    DriverConformanceContract,
)

from bajutsu.common.drivers import base
from bajutsu.common.drivers.playwright import PlaywrightDriver

# Skip cleanly when the web extra is absent (running this file directly on a bare env). `find_spec`
# locates Playwright *without importing it*, so merely collecting this module never pulls the heavy
# dep into sys.modules — keeping `test_playwright.py`'s "importing the driver doesn't load
# playwright" invariant intact even when the extra is installed. The `@pytest.mark.web` below is
# what actually keeps this out of the fast gate; the real import is deferred into the fixture.
if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)


# The always-present editable field (BE-0280), the web twin of the iOS `ConformanceView` /
# Compose `ConformanceScreen` field. Absolutely positioned at a known, off-flow box so its frame
# stays fixed (the coordinate-tap invariant aims at its center) and it never overlaps the seeded
# nodes above; a real `<input>` so `QUERY_JS` reads its live `value` for the round-trip invariant.
_FIELD_HTML = (
    f'<input data-testid="{FIELD_ID}" '
    'style="position:absolute;left:8px;top:400px;width:200px;height:40px">'
    # The always-present masked field (BE-0331). `type="password"` is the web's own source for the
    # normalized secure trait, and it carries no ARIA role, so this is exactly the case that used to
    # reach `_ROLE_MAP` as a bare `input` and normalize to `textField` like any other.
    f'<input type="password" data-testid="{SECURE_FIELD_ID}" '
    'style="position:absolute;left:8px;top:460px;width:200px;height:40px">'
)

# The two always-present, independently-mirrored tap-target pairs (BE-0339 Unit 6) — the web twin
# of `LogScreen.kt`'s `log.longpress` / `log.longpress.value` split. Each pair is a stable tap
# target (`type="button"`, its own `value` never changing) plus a *separate* `<input>` mirroring
# the tap count, so the tap target's identity stays constant across the very click that resolves
# and injects it — not a value this harness computes and injects, but a real click event mutating
# the DOM itself, the same "act on the real target" guarantee the other conformance screens give
# the click / query code under test.
_TAP_MIRROR_HTML = "".join(
    f'<input type="button" id="{tap_id}" data-testid="{tap_id}" value="tap" '
    f'style="position:absolute;left:8px;top:{top}px;width:100px;height:40px" '
    f"onclick=\"var v=document.getElementById('{value_id}'); "
    'v.value = String(Number(v.value) + 1);">'
    f'<input type="text" id="{value_id}" data-testid="{value_id}" value="0" readonly '
    f'style="position:absolute;left:120px;top:{top}px;width:100px;height:40px">'
    for tap_id, value_id, top in (
        (TAP_MIRROR_A_ID, TAP_MIRROR_A_VALUE_ID, 520),
        (TAP_MIRROR_B_ID, TAP_MIRROR_B_VALUE_ID, 580),
    )
)


#: A secure-context origin for the contract's page (localhost counts as one), never actually served.
_SECURE_ORIGIN = "http://localhost/"


def _render(elements: list[base.Element]) -> str:
    """One HTML page realizing the seeded conformance screen for `QUERY_JS` to read.

    Each element is a `data-testid` node with an explicit size and margin so it is visible,
    non-zero (`QUERY_JS` drops collapsed nodes), and on-screen (so the resolved center is a
    real, clickable point) — the seeded ids come through as the driver's element identifiers.
    An element seeded with the `button` trait renders as a `<button>` (which `QUERY_JS` maps back
    to that trait), so the cross-backend `{ label, traits: [button] }` case resolves on Chromium
    too (BE-0223); every other element stays a plain `<div>`. The editable conformance field is
    always appended (BE-0280), like the app-side screens' field, so the text-editing / `tap_point`
    invariants have a live field regardless of what was seeded. The two tap-mirror targets
    (BE-0339 Unit 6) are always appended too, so the tap-identity invariant has real, independent
    counters regardless of what was seeded.
    """
    nodes = "".join(_node(el) for el in elements)
    return f"<!doctype html><html><body>{nodes}{_FIELD_HTML}{_TAP_MIRROR_HTML}</body></html>"


def _node(el: base.Element) -> str:
    tag = "button" if base.Trait.BUTTON in el["traits"] else "div"
    testid = html.escape(el["identifier"] or "", quote=True)
    label = html.escape(el["label"] or "")
    return (
        f'<{tag} data-testid="{testid}" style="width:100px;height:100px;margin:8px">{label}</{tag}>'
    )


class PlaywrightConformanceHarness:
    """Realizes a conformance screen as HTML in a headless Chromium the real driver drives.

    Holds one `PlaywrightDriver` over an injected live page; `with_screen` re-renders the page and
    returns that same driver, so the contract's interleaved act-then-reseed steps see the current
    screen without relaunching the browser per call.
    """

    backend = "playwright"

    def __init__(self, page: Any) -> None:
        self._page = page
        # Inject the real page: the driver's browser-launch path is skipped, but every action still
        # runs through its real query()/tap()/gesture code against Chromium — the drift the suite hunts.
        self._driver = PlaywrightDriver("about:blank", page=page)

    def with_screen(self, elements: list[base.Element]) -> base.Driver:
        self._page.set_content(_render(elements))
        return self._driver

    def scrollable_screen(self) -> base.Driver:
        # A document taller than the viewport (BE-0326): block rows stack down the page, so the lower
        # ones and the tall row start below the fold. They stay in the DOM (so `query()` reports them
        # with an out-of-viewport `getBoundingClientRect`), and the driver's real wheel scroll brings
        # the target's center into `window.innerHeight` — the exact viewport `viewport()` reports.
        rows = "".join(
            f'<div data-testid="{SCROLL_ROW_PREFIX}{i}" '
            f'style="height:90px;background:#ccc">row {i}</div>'
            for i in range(SCROLL_ROW_COUNT)
        )
        tall = (
            f'<div data-testid="{SCROLL_TALL_ID}" style="height:1400px;background:#aaa">tall</div>'
        )
        self._page.set_content(
            f"<!doctype html><html><body style='margin:0'>{rows}{tall}</body></html>"
        )
        return self._driver

    def obstruction_screen(self) -> base.Driver:
        # `cover` is later in the DOM than `target` and shares its top-left corner, so with no
        # z-index set, normal stacking order paints it on top — a real `document.elementFromPoint`
        # hit-test at `target`'s center resolves to `cover`, not `target` (BE-0326's own driver, not
        # a fake). `cover` is taller than `target` (30px vs. 20px) so the center point (y=10) lands
        # safely inside it rather than exactly on its bottom edge, which some engines read as just
        # outside the box. `clear` sits far below, alone, so nothing covers it.
        self._page.set_content(
            "<!doctype html><html><body style='margin:0'>"
            f'<div data-testid="{OBSTRUCTION_TARGET_ID}" '
            'style="position:absolute;left:0;top:0;width:100px;height:20px"></div>'
            f'<div data-testid="{OBSTRUCTION_COVER_ID}" '
            'style="position:absolute;left:0;top:0;width:300px;height:30px"></div>'
            f'<div data-testid="{OBSTRUCTION_CLEAR_ID}" '
            'style="position:absolute;left:0;top:500px;width:100px;height:20px"></div>'
            "</body></html>"
        )
        return self._driver

    def clipboard_text(self) -> str:
        # The page's own clipboard read, which the `clipboard-read` permission the harness fixture
        # grants lets run without a user gesture (#2390).
        return str(self._page.evaluate("navigator.clipboard.readText()"))


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    # Imported here, not at module top, so collection stays free of the heavy dep (see the skip above).
    from playwright.sync_api import sync_playwright

    # The `with` form stops Playwright even if `launch()` raises — a bare `.start()` before the
    # try/finally would leak the process on a launch failure.
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            yield browser
        finally:
            browser.close()


@pytest.mark.web
class TestPlaywrightDriverConformance(DriverConformanceContract):
    @pytest.fixture
    def harness(self, chromium: Any) -> Iterator[ConformanceHarness]:
        # `clipboard_text` reads back what the driver's copy wrote (#2390). `navigator.clipboard`
        # exists only in a secure context, which `about:blank` is not, so the page starts on a
        # localhost origin served by a route rather than a server; `set_content` keeps that origin.
        page = chromium.new_page(permissions=["clipboard-read", "clipboard-write"])
        try:
            page.route(_SECURE_ORIGIN, lambda route: route.fulfill(body="<!doctype html>"))
            page.goto(_SECURE_ORIGIN)
            yield PlaywrightConformanceHarness(page)
        finally:
            page.close()


@pytest.mark.web
def test_is_tappable_true_for_a_below_the_fold_target_not_actually_covered(chromium: Any) -> None:
    """A resolved target past the viewport bottom reads as tappable, not "covered".

    `document.elementFromPoint` returns `null` for any point outside the viewport regardless of
    occlusion (`query()`'s frames are viewport-relative, so a below-the-fold element is still
    resolvable with a center past `window.innerHeight`). Reading that `null` as "covered" would
    make `tap` implicitly scroll a below-the-fold target into view through the occlusion check —
    behavior `docs/internals/drivers.md` documents as adb-only. This target has nothing drawn over it at
    all; it is merely past the bottom of a deliberately short viewport.
    """
    page = chromium.new_page()
    try:
        page.set_viewport_size({"width": 800, "height": 200})
        driver = PlaywrightDriver("about:blank", page=page)
        page.set_content(
            '<div data-testid="below-fold" '
            'style="position:absolute;left:0;top:900px;width:100px;height:20px"></div>'
        )
        assert driver.is_tappable({"id": "below-fold"}) is True
    finally:
        page.close()


@pytest.mark.web
def test_is_tappable_false_for_an_identically_sized_cover_with_no_data_testid(
    chromium: Any,
) -> None:
    """The no-`data-testid` fallback must not read a same-rect cover as the target itself.

    `_point_hits`'s fallback (for a target `QUERY_JS` matched by tag/role/`aria-label` rather than
    `data-testid`) walks the hit's ancestor chain comparing bounding rects. A rect match alone is
    ambiguous: a transparent click-blocking overlay sized to exactly cover a button shares its rect
    but not its accessible name, so the fallback must also require the hit's name to match — else a
    same-sized overlay silently reads as the button underneath it, and a tap clicks straight through.
    """
    page = chromium.new_page()
    try:
        driver = PlaywrightDriver("about:blank", page=page)
        page.set_content(
            '<button style="position:absolute;left:0;top:0;width:100px;height:40px">Submit</button>'
            '<div style="position:absolute;left:0;top:0;width:100px;height:40px"></div>'
        )
        assert driver.is_tappable({"label": "Submit"}) is False
        with pytest.raises(base.ElementNotTappable):
            driver.tap({"label": "Submit"})
    finally:
        page.close()


@pytest.mark.web
def test_is_tappable_true_for_a_same_named_element_matched_without_a_data_testid(
    chromium: Any,
) -> None:
    """The no-`data-testid` fallback still accepts the target itself: rect *and* name both match."""
    page = chromium.new_page()
    try:
        driver = PlaywrightDriver("about:blank", page=page)
        page.set_content(
            '<button style="position:absolute;left:0;top:0;width:100px;height:40px">Submit</button>'
        )
        assert driver.is_tappable({"label": "Submit"}) is True
    finally:
        page.close()


@pytest.mark.web
def test_native_checkbox_checked_reads_as_selected(chromium: Any) -> None:
    """A native checkbox's live checked state must surface as the `selected` trait.

    ARIA-free pages (a bare `<input type=checkbox>`, like the serve UI's theme switch) carry
    their state only on the DOM property, so `QUERY_JS` must read `el.checked` — the web
    equivalent of a UISwitch's value — for the DSL's `selected` assertion to see it.
    """
    page = chromium.new_page()
    try:
        driver = PlaywrightDriver("about:blank", page=page)
        page.set_content(
            '<input type="checkbox" data-testid="on" checked>'
            '<input type="checkbox" data-testid="off">'
        )
        by_id = {el["identifier"]: el for el in driver.query()}
        assert base.Trait.SELECTED in by_id["on"]["traits"]
        assert base.Trait.SELECTED not in by_id["off"]["traits"]
    finally:
        page.close()


@pytest.mark.web
def test_goto_maps_a_bad_url_to_a_step_failure_and_a_closed_page_to_a_wedge(chromium: Any) -> None:
    """The error mapping BE-0464 left to a real-browser test: which `page.goto` failures are whose.

    An unresolvable host is the author's URL, so it must fail the step (`SelectorError`) rather than
    pass through `_wedge_guard` as a browser fault; a closed page is the browser's, and stays one.
    """
    from bajutsu.common.backend_cli import simctl

    page = chromium.new_page()
    driver = PlaywrightDriver("about:blank", page=page)
    # Matched on the driver's own wording: behind a proxy Chromium reports a tunnel error instead.
    with pytest.raises(base.SelectorError, match="navigate could not load"):
        driver.goto("http://bajutsu-navigate.invalid/")
    page.close()
    with pytest.raises(simctl.DeviceError):
        driver.goto("about:blank")


@pytest.mark.web
def test_goto_loads_a_page_without_reading_its_status(chromium: Any) -> None:
    """A `data:` page stands in for any loaded page: `goto` returns once it loads, status unread."""
    page = chromium.new_page()
    try:
        driver = PlaywrightDriver("about:blank", page=page)
        driver.goto('data:text/html,<div data-testid="landed">ok</div>')
        assert [e["identifier"] for e in driver.query()] == ["landed"]
    finally:
        page.close()


# A button and a <select> at known spots, for an iframe to host. Clicking the button relabels it,
# so the test reads the click's effect back through `query()` itself.
_IFRAME_INNER = (
    '<body style="margin:0">'
    '<button data-testid="inner.button" onclick="this.textContent=\'clicked\'" '
    'style="position:absolute;left:10px;top:20px;width:80px;height:30px">Inner</button>'
    '<select data-testid="inner.select" style="position:absolute;left:10px;top:60px">'
    '<option value="a">A</option><option value="b">B</option></select>'
    '<button data-testid="inner.below" style="position:absolute;left:10px;top:500px">Below</button>'
    "</body>"
)


@pytest.mark.web
def test_query_and_actions_reach_into_same_and_cross_origin_iframes(chromium: Any) -> None:
    """`srcdoc` shares the parent's origin; a `data:` URL is opaque, out of the parent script's reach."""
    srcdoc = html.escape(_IFRAME_INNER, quote=True)
    data_url = html.escape("data:text/html," + _IFRAME_INNER, quote=True)
    page = chromium.new_page()
    try:
        page.set_content(
            '<body style="margin:0">'
            f'<iframe data-testid="same" srcdoc="{srcdoc}" style="position:absolute;left:100px;'
            'top:50px;width:200px;height:150px;border:5px solid;padding:3px"></iframe>'
            f'<iframe data-testid="cross" src="{data_url}" style="position:absolute;left:400px;'
            'top:50px;width:200px;height:150px;border:0"></iframe>'
            "</body>"
        )
        driver = PlaywrightDriver("about:blank", page=page)
        buttons = [e["frame"] for e in driver.query() if e["identifier"] == "inner.button"]
        # Border + padding of the first iframe put its document's origin at (108, 58).
        assert buttons == [(118, 78, 80, 30), (410, 70, 80, 30)]
        # Clipped below the iframe's own viewport, so it is not on screen.
        assert all(e["identifier"] != "inner.below" for e in driver.query())

        driver.tap({"id": "inner.button", "index": 0})
        driver.tap({"id": "inner.button", "index": 1})
        driver.select_option({"id": "inner.select", "index": 1}, "b")
        after = driver.query()
        assert [e["label"] for e in after if e["identifier"] == "inner.button"] == ["clicked"] * 2
        assert [e["value"] for e in after if e["identifier"] == "inner.select"] == ["a", "b"]

        page.evaluate(
            "() => { const d = document.createElement('div'); d.id = 'overlay';"
            " d.style.cssText = 'position:absolute;inset:0;z-index:9'; document.body.append(d); }"
        )
        with pytest.raises(base.ElementNotTappable, match="div#overlay"):
            driver.tap({"id": "inner.button", "index": 1})
    finally:
        page.close()


@pytest.mark.web
def test_query_reads_plain_text_as_static_text(chromium: Any) -> None:
    """Copy outside any control comes back as `staticText`; text a control or tag already carries
    does not come back a second time, so a selector that was unique stays unique."""
    page = chromium.new_page()
    try:
        page.set_content(
            "<h1>Welcome</h1>"
            "<p>Hello <b>world</b></p>"
            "<button><span>Save</span></button>"
            '<a href="#"><span>Profile</span><span>3 new</span></a>'
            '<div data-testid="status"><span>Ready</span></div>'
            '<div data-testid="card"><h2>Title</h2><p>Body</p></div>'
            "<label>Email <input></label>"
            '<p style="display:none">Hidden</p>'
            "<select><option>Only option</option></select>"
            '<div role="menuitemcheckbox"><span>Show grid</span></div>'
            "Stray body text"
            '<video style="width:40px;height:20px">Unsupported</video>'
        )
        driver = PlaywrightDriver("about:blank", page=page)
        texts = [e["label"] for e in driver.query() if "staticText" in e["traits"]]
        assert texts == ["Welcome", "Hello world", "world", "Title", "Body", "Email"]
        # The tag keeps its label; its repeating child adds nothing to resolve against.
        assert base.resolve_unique(driver.query(), {"label": "Ready"})["identifier"] == "status"
        assert base.resolve_unique(driver.query(), {"label": "Save"})["traits"] == ["button"]
        heading = base.resolve_unique(
            driver.query(), {"label": "Welcome", "traits": ["staticText"]}
        )
        assert heading["frame"][2] > 0
    finally:
        page.close()


@pytest.mark.web
def test_tap_reaches_an_iframe_inside_a_shadow_root(chromium: Any) -> None:
    """`elementFromPoint` stops at a shadow host; the `<iframe>` check must look through it."""
    srcdoc = html.escape(_IFRAME_INNER, quote=True)
    page = chromium.new_page()
    try:
        page.set_content(
            '<div id="embed"></div><script>'
            "document.getElementById('embed').attachShadow({mode: 'open'}).innerHTML ="
            f' \'<iframe srcdoc="{srcdoc}" style="border:0;width:200px;height:150px"></iframe>\';'
            "</script>"
        )
        page.wait_for_function(
            "() => document.getElementById('embed').shadowRoot"
            ".querySelector('iframe').contentDocument?.querySelector('button')"
        )
        driver = PlaywrightDriver("about:blank", page=page)
        driver.tap({"id": "inner.button"})
        clicked = base.resolve_unique(driver.query(), {"id": "inner.button"})
        assert clicked["label"] == "clicked"
    finally:
        page.close()


@pytest.mark.web
@pytest.mark.parametrize(
    "transform",
    ["transform:scale(0.5)", "transform:rotate(180deg)", "transform:scaleX(-1)", "rotate:180deg"],
)
def test_query_does_not_read_a_css_transformed_iframe(chromium: Any, transform: str) -> None:
    """A transformed iframe's inner rects are untransformed, so offsetting them would aim taps
    elsewhere. Leaving it unread turns that silent miss into a loud ElementNotFound — including for
    the size-preserving transforms a bounding-rect size check alone would let through."""
    srcdoc = html.escape(_IFRAME_INNER, quote=True)
    page = chromium.new_page()
    try:
        page.set_content(
            f'<div style="width:400px;{transform};transform-origin:0 0">'
            f'<iframe srcdoc="{srcdoc}" style="border:0;width:400px;height:300px"></iframe></div>'
        )
        driver = PlaywrightDriver("about:blank", page=page)
        assert all(e["identifier"] != "inner.button" for e in driver.query())
        with pytest.raises(base.ElementNotFound):
            driver.tap({"id": "inner.button"})
    finally:
        page.close()


@pytest.mark.web
@pytest.mark.parametrize(
    "transform",
    ["transform:translate(-50%,-50%)", "transform:translate(-50%,-50%);scale:1", "rotate:0deg"],
)
def test_query_still_reads_a_translated_iframe(chromium: Any, transform: str) -> None:
    """A pure translation (a centred modal), or an identity `scale` / `rotate` left on by a CSS
    utility class, keeps rects aligned, so the iframe is read and tappable."""
    srcdoc = html.escape(_IFRAME_INNER, quote=True)
    page = chromium.new_page()
    try:
        page.set_content(
            f'<div style="position:absolute;left:50%;top:50%;{transform}">'
            f'<iframe srcdoc="{srcdoc}" style="display:block;border:0;width:200px;height:150px">'
            "</iframe></div>"
        )
        driver = PlaywrightDriver("about:blank", page=page)
        driver.tap({"id": "inner.button"})
        assert base.resolve_unique(driver.query(), {"id": "inner.button"})["label"] == "clicked"
    finally:
        page.close()


@pytest.mark.web
def test_only_cross_origin_iframe_elements_are_marked(chromium: Any) -> None:
    """`srcdoc` shares the page's origin; a `data:` iframe is opaque. Both pages here are opaque
    too (`about:blank`), so the mark must not rest on comparing `location.origin` strings."""
    srcdoc = html.escape(_IFRAME_INNER, quote=True)
    data_url = html.escape("data:text/html," + _IFRAME_INNER, quote=True)
    page = chromium.new_page()
    try:
        page.set_content(
            f'<iframe srcdoc="{srcdoc}" style="border:0;width:200px;height:150px"></iframe>'
            f'<iframe src="{data_url}" style="border:0;width:200px;height:150px"></iframe>'
        )
        driver = PlaywrightDriver("about:blank", page=page)
        marks = [
            e.get("crossOriginFrame", False)
            for e in driver.query()
            if e["identifier"] == "inner.button"
        ]
        assert marks == [False, True]
    finally:
        page.close()


# A component library's styled control: the native input kept for semantics but clipped out of
# sight, with its `<label>` drawn over the same spot (the build BE-0523's measurement found).
_HIDDEN = "position:absolute;left:0;top:0;width:20px;height:20px;clip:rect(0 0 0 0)"
_OVER = "position:absolute;left:0;top:0;width:200px;height:40px;background:#eee"


@pytest.mark.web
def test_tap_through_the_owning_label_toggles_a_hidden_radio(chromium: Any) -> None:
    """A tap whose point lands on the target's own `<label>` is a hit, and the record says so.

    The browser forwards a click on a label to its control, so the press works for a user; the check
    accepts it, and the actuation names the substitution (BE-0523). Addressed by role and name: the
    tree names the radio after its label, and the `switch` trait sets it apart from the label's own
    text record of the same name.
    """
    page = chromium.new_page()
    try:
        driver = PlaywrightDriver("about:blank", page=page)
        page.set_content(
            f'<input type="radio" name="ship" id="express" style="{_HIDDEN}">'
            f'<label for="express" style="{_OVER}">Express shipping</label>'
        )
        target: base.Selector = {"label": "Express shipping", "traits": ["switch"]}
        assert driver.is_tappable(target) is True
        driver.drain_actuations()
        driver.tap(target)
        assert page.evaluate("document.getElementById('express').checked") is True
        (record,) = driver.drain_actuations().records
        assert record.substitution == "owningLabel"
    finally:
        page.close()


@pytest.mark.web
def test_select_option_through_the_owning_label_sets_the_select(chromium: Any) -> None:
    """`select_option` takes the `<select>` from the label's control when the hit lands on the label."""
    page = chromium.new_page()
    try:
        driver = PlaywrightDriver("about:blank", page=page)
        page.set_content(
            f'<select data-testid="size" id="size" style="{_HIDDEN}">'
            '<option value="S">S</option><option value="M">M</option></select>'
            f'<label for="size" style="{_OVER}">Size</label>'
        )
        driver.select_option({"id": "size"}, "M")
        assert page.evaluate("document.getElementById('size').value") == "M"
        (record,) = driver.drain_actuations().records
        assert record.substitution == "owningLabel"
    finally:
        page.close()


@pytest.mark.web
@pytest.mark.parametrize(
    ("html_content", "target"),
    [
        pytest.param(
            '<button style="position:absolute;left:0;top:0;width:100px;height:40px">Pay</button>'
            '<div data-testid="backdrop" '
            'style="position:fixed;left:0;top:0;width:100%;height:100%"></div>',
            {"label": "Pay", "traits": ["button"]},
            id="button-behind-a-modal-backdrop",
        ),
        pytest.param(
            f'<input type="checkbox" data-testid="mine" id="mine" style="{_HIDDEN}">'
            '<input type="checkbox" id="other">'
            f'<label for="other" style="{_OVER}">Other</label>',
            {"id": "mine"},
            id="covered-by-another-controls-label",
        ),
        pytest.param(
            f'<input type="checkbox" data-testid="terms" id="terms" style="{_HIDDEN}">'
            f'<label for="terms" style="{_OVER}">I accept the '
            '<a href="#terms" style="position:absolute;left:0;top:0;width:20px;height:20px">'
            "terms</a></label>",
            {"id": "terms"},
            id="point-on-a-link-inside-its-own-label",
        ),
    ],
)
def test_a_cover_that_is_not_the_targets_own_label_still_refuses_the_tap(
    chromium: Any, html_content: str, target: base.Selector
) -> None:
    """Only the target's own label forwards the click: every other cover keeps BE-0349's refusal.

    A backdrop and another control's label run no action on the target, and a link inside the
    target's label runs its own action instead of forwarding, so each still ends the tap.
    """
    page = chromium.new_page()
    try:
        driver = PlaywrightDriver("about:blank", page=page)
        page.set_content(html_content)
        assert driver.is_tappable(target) is False
        with pytest.raises(base.ElementNotTappable):
            driver.tap(target)
    finally:
        page.close()
