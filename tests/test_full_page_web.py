"""`PlaywrightDriver.capture_full_page` against real headless Chromium, WebKit, and Firefox
(BE-0536).

Two jobs only a real engine can do. The placement fixture measures, per engine, whether a full-page
capture relays out the page or starts a lazy load, and where a fixed or stuck-sticky element lands;
`FULL_PAGE_SCREENSHOT_KINDS` lists an engine only once this passes for it, and the driver's uniform
"frame plus scroll offset" mapping rests on the placement result. The rest pins the page reads the
verdict is built from: document overflow, qualifying scrollers, the retake around the shutter, and
an iframe that changes around it. Like `test_dom_query_js_web.py`, the `web` marker keeps it out of
`make check` and `web-e2e.yml` runs it by name.
"""

from __future__ import annotations

import importlib.util
import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from bajutsu.common.drivers import base
from bajutsu.common.drivers.playwright import PlaywrightDriver

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

pytestmark = pytest.mark.web

_VIEW = {"width": 600, "height": 400}

_FIXTURE = """<!doctype html><html><head><style>
html,body{margin:0;padding:0} body{width:600px}
#hdr{position:fixed;top:0;left:0;width:600px;height:40px;background:rgb(255,0,0)}
#ftr{position:fixed;bottom:0;left:0;width:600px;height:30px;background:rgb(0,0,255)}
#vh{height:100vh;background:rgb(0,255,0)}
#spacer1{height:500px}
#sticky{position:sticky;top:0;height:20px;background:rgb(255,0,255)}
#spacer2{height:3000px}
#lazy{display:block;width:100px;height:100px}
#tail{height:500px;background:rgb(0,255,255)}
</style></head><body>
<div id=vh data-testid=vh></div><div id=spacer1></div><div id=sticky data-testid=sticky></div>
<div id=spacer2></div>
<img id=lazy loading=lazy src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='100' height='100'%3E%3Crect width='100' height='100' fill='yellow'/%3E%3C/svg%3E">
<div id=tail data-testid=tail></div>
<div id=hdr data-testid=hdr></div><div id=ftr data-testid=ftr></div>
<script>
window.__lazyLoaded = false;
document.getElementById('lazy').addEventListener('load', () => { window.__lazyLoaded = true; });
window.__vh = []; new ResizeObserver(() => window.__vh.push(
  document.getElementById('vh').getBoundingClientRect().height)).observe(document.getElementById('vh'));
</script></body></html>"""


@pytest.fixture(scope="module", params=["chromium", "webkit", "firefox"])
def browser(request: pytest.FixtureRequest) -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = getattr(pw, request.param).launch(headless=True)
        try:
            yield b
        finally:
            b.close()


def page_of(d: PlaywrightDriver) -> Any:
    return d._page


def _driver(browser: Any, html: str, *, dpr: float = 1.0) -> PlaywrightDriver:
    ctx = browser.new_context(viewport=_VIEW, device_scale_factor=dpr)
    page = ctx.new_page()
    page.set_content(html)
    return PlaywrightDriver("about:blank", page=page)


def _size(path: Path) -> tuple[int, int]:
    with Image.open(path) as img:
        return img.size


def _rows(img: Image.Image, color: tuple[int, int, int]) -> tuple[int, int] | None:
    px: Any = img.load()
    assert px is not None
    ys = [y for y in range(img.size[1]) if px[5, y][:3] == color]
    return (ys[0], ys[-1]) if ys else None


# --- The placement fixture: the measurement FULL_PAGE_SCREENSHOT_KINDS rests on ----------------


@pytest.mark.parametrize("dpr", [1.0, 2.0])
def test_a_full_page_capture_neither_relays_out_nor_starts_a_lazy_load(
    browser: Any, tmp_path: Path, dpr: float
) -> None:
    d = _driver(browser, _FIXTURE, dpr=dpr)
    page: Any = d._page
    height = _VIEW["height"]
    # The observer's first callback lands after `set_content` returns (WebKit) and can report a
    # transient height before the viewport settles, so start from a log that ends at the settled
    # `100vh`.
    page.wait_for_function(f"window.__vh.at(-1) === {height}")
    assert page.evaluate("window.__lazyLoaded") is False
    d.capture_full_page(str(tmp_path / "p.png"), max_pixels=10**9)
    # Chromium reports a one-pixel `100vh` for a few milliseconds inside the capture and then
    # restores it (BE-0536), and the observer catches that dip on some runs. Only a relayout the
    # page keeps counts, so give the observer a frame to report what the capture left behind, then
    # wait on the condition that the log ends back at the viewport's height; a capture that left
    # the viewport resized fails at the default timeout. `evaluate` has no timeout, so flag the
    # second frame and wait on it: a stuck frame then fails at the default timeout too.
    page.evaluate(
        "window.__f = 0;"
        "requestAnimationFrame(() => requestAnimationFrame(() => { window.__f = 1; }))"
    )
    page.wait_for_function("window.__f === 1")
    page.wait_for_function(f"window.__vh.at(-1) === {height}")
    # A started lazy load fires `load` in a later task than the frames above; the check is a
    # negative, with no condition to wait on, so give the event a bounded window.
    page.wait_for_timeout(200)
    assert page.evaluate("window.__lazyLoaded") is False


@pytest.mark.parametrize("scroll", [0, 1000])
def test_fixed_and_stuck_elements_land_at_their_frame_plus_the_scroll_offset(
    browser: Any, tmp_path: Path, scroll: int
) -> None:
    d = _driver(browser, _FIXTURE)
    d._page.evaluate(f"window.scrollTo(0, {scroll})")
    path = tmp_path / "p.png"
    cap = d.capture_full_page(str(path), max_pixels=10**9)
    img = Image.open(path).convert("RGB")
    by_id = {ie.element["identifier"]: ie for ie in cap.elements}
    for name, color in (("hdr", (255, 0, 0)), ("ftr", (0, 0, 255))):
        top = by_id[name].frame[1]
        rows = _rows(img, color)
        assert rows is not None and rows[0] == round(top)
    assert by_id["tail"].frame[1] == pytest.approx(img.size[1] - 500)


# --- The capture result ---------------------------------------------------------------------


def test_the_result_carries_the_expected_size_and_the_documents_overflow(
    browser: Any, tmp_path: Path
) -> None:
    d = _driver(browser, _FIXTURE, dpr=2.0)
    path = tmp_path / "p.png"
    cap = d.capture_full_page(str(path), max_pixels=10**9)
    assert _size(path) == cap.expected_size == (1200, 9040)
    assert cap.device_pixel_ratio == 2.0
    assert cap.document_overflow == 4120
    assert cap.scrollers == []


def test_a_page_over_the_budget_is_refused_before_the_shutter(browser: Any, tmp_path: Path) -> None:
    d = _driver(browser, _FIXTURE)
    path = tmp_path / "p.png"
    with pytest.raises(base.FullPageCaptureError, match="capture budget"):
        d.capture_full_page(str(path), max_pixels=1_000)
    assert not path.exists()


def test_a_fragment_only_url_change_does_not_retake(browser: Any, tmp_path: Path) -> None:
    d = _driver(browser, _FIXTURE)
    shots = _count_shots(d)
    d._page.evaluate("location.hash = 'section'")
    d.capture_full_page(str(tmp_path / "p.png"), max_pixels=10**9)
    assert shots == [1]


def _count_shots(d: PlaywrightDriver) -> list[int]:
    n = [0]
    real = d._page.screenshot

    def counting(*a: Any, **k: Any) -> Any:
        n[0] += 1
        return real(*a, **k)

    d._page.screenshot = counting  # type: ignore[method-assign]
    return n


def test_a_scroll_around_the_shutter_retakes_then_fails_after_the_last_attempt(
    browser: Any, tmp_path: Path
) -> None:
    d = _driver(browser, _FIXTURE)
    real = d._page.screenshot
    moves = [0]

    def scrolling(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        moves[0] += 1
        d._page.evaluate(f"window.scrollTo(0, {100 * moves[0]})")
        return out

    d._page.screenshot = scrolling  # type: ignore[method-assign]
    with pytest.raises(base.FullPageCaptureError, match="3 attempts"):
        d.capture_full_page(str(tmp_path / "p.png"), max_pixels=10**9)
    assert moves[0] == 3


def test_a_scroll_that_stops_after_one_retake_succeeds(browser: Any, tmp_path: Path) -> None:
    d = _driver(browser, _FIXTURE)
    real = d._page.screenshot
    moves = [0]

    def scrolling_once(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        if moves[0] == 0:
            moves[0] = 1
            d._page.evaluate("window.scrollTo(0, 300)")
        return out

    d._page.screenshot = scrolling_once  # type: ignore[method-assign]
    cap = d.capture_full_page(str(tmp_path / "p.png"), max_pixels=10**9)
    assert cap.elements


# --- Scrollers and document overflow ----------------------------------------------------------


def _scroller_cap(browser: Any, tmp_path: Path, body: str, css: str = "") -> base.FullPageCapture:
    html = f"<!doctype html><style>html,body{{margin:0}}{css}</style>{body}"
    return _driver(browser, html).capture_full_page(str(tmp_path / "p.png"), max_pixels=10**9)


_PANEL = '<div data-testid=panel style="height:200px;overflow:auto">{}</div>'
_TALL = '<div style="height:900px"></div>'


def test_a_pinned_document_with_a_scrolling_wrapper_hides_what_the_document_does_not_scroll(
    browser: Any, tmp_path: Path
) -> None:
    cap = _scroller_cap(
        browser,
        tmp_path,
        f'<div data-testid=wrap style="height:100vh;overflow-y:auto">{_TALL}</div>',
        "html,body{overflow:hidden}",
    )
    assert cap.document_overflow == 0
    (s,) = cap.scrollers
    assert s.label == "wrap" and s.hidden_height == 500


def test_a_pinned_shell_overflowing_by_a_margin_still_reports_the_wrapper(
    browser: Any, tmp_path: Path
) -> None:
    cap = _scroller_cap(
        browser,
        tmp_path,
        f'<div data-testid=wrap style="height:100vh;overflow-y:auto">{_TALL}</div>',
        "body{height:100vh;margin:8px}",
    )
    assert 0 < cap.document_overflow < sum(s.hidden_height for s in cap.scrollers)


def test_a_long_document_with_a_scrollable_component_hides_less_than_it_overflows(
    browser: Any, tmp_path: Path
) -> None:
    cap = _scroller_cap(
        browser,
        tmp_path,
        '<div style="height:3000px"></div>' + _PANEL.format('<div style="height:260px"></div>'),
    )
    assert cap.document_overflow > sum(s.hidden_height for s in cap.scrollers) > 0


def test_a_root_that_scrolls_by_overflow_scroll_is_not_a_scroller(
    browser: Any, tmp_path: Path
) -> None:
    cap = _scroller_cap(
        browser, tmp_path, '<div style="height:3000px"></div>', "html{overflow-y:scroll}"
    )
    assert cap.scrollers == []


def test_a_hidden_root_with_a_scrolling_body_is_a_scroller(browser: Any, tmp_path: Path) -> None:
    cap = _scroller_cap(
        browser,
        tmp_path,
        _TALL,
        "html{overflow:hidden;height:100%} body{height:100%;overflow:auto}",
    )
    assert [s.label for s in cap.scrollers] == ["body"]


@pytest.mark.parametrize(
    "style",
    [
        "visibility:hidden",
        "opacity:0",
        "width:0;height:0",
        "position:absolute;left:-1000px;top:0;width:200px",
    ],
)
def test_a_scroller_the_user_cannot_see_does_not_count(
    browser: Any, tmp_path: Path, style: str
) -> None:
    panel = f'<div style="height:200px;overflow:auto;{style}">{_TALL}</div>'
    cap = _scroller_cap(browser, tmp_path, '<div style="height:50px"></div>' + panel)
    assert cap.scrollers == []


def test_a_scroller_hiding_one_pixel_is_layout_rounding(browser: Any, tmp_path: Path) -> None:
    cap = _scroller_cap(
        browser,
        tmp_path,
        _PANEL.format('<div style="height:201px"></div>') + '<div style="height:2000px"></div>',
    )
    assert cap.scrollers == []


def test_several_panels_each_report_their_hidden_height(browser: Any, tmp_path: Path) -> None:
    body = "".join(_PANEL.format('<div style="height:400px"></div>') for _ in range(3))
    cap = _scroller_cap(browser, tmp_path, body + '<div style="height:100px"></div>')
    assert [s.hidden_height for s in cap.scrollers] == [200, 200, 200]


# --- Iframes ------------------------------------------------------------------------------------


def _iframe_page(inner: str, style: str = "width:300px;height:200px") -> str:
    return (
        '<!doctype html><style>html,body{margin:0}</style><div style="height:900px"></div>'
        f'<iframe data-testid=frm srcdoc="{inner}" style="{style}"></iframe>'
    )


def test_a_tall_internally_scrolling_iframe_is_a_scroller(browser: Any, tmp_path: Path) -> None:
    inner = "<body style='margin:0'><div style='height:1000px'></div></body>"
    d = _driver(browser, _iframe_page(inner))
    d._page.wait_for_function(
        "document.querySelector('iframe').contentDocument.readyState==='complete'"
    )
    cap = d.capture_full_page(str(tmp_path / "p.png"), max_pixels=10**9)
    assert [s.label for s in cap.scrollers] == ["iframe"]
    assert cap.scrollers[0].hidden_height == 800


def test_a_zero_area_iframe_neither_retakes_nor_counts(browser: Any, tmp_path: Path) -> None:
    d = _driver(browser, _iframe_page("<p>x</p>", "width:0;height:0;border:0"))
    shots = _count_shots(d)
    cap = d.capture_full_page(str(tmp_path / "p.png"), max_pixels=10**9)
    assert shots == [1] and cap.scrollers == []


def test_an_iframe_that_reloads_around_the_shutter_marks_its_elements_unmappable(
    browser: Any, tmp_path: Path
) -> None:
    inner = "<button data-testid='inner'>x</button>"
    d = _driver(browser, _iframe_page(inner))
    d._page.wait_for_function(
        "document.querySelector('iframe').contentDocument.readyState==='complete'"
    )
    real = d._page.screenshot

    def reloading(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        d._page.evaluate("document.querySelector('iframe').srcdoc = '<p>again</p>'")
        page_of(d).wait_for_timeout(200)
        return out

    d._page.screenshot = reloading  # type: ignore[method-assign]
    cap = d.capture_full_page(str(tmp_path / "p.png"), max_pixels=10**9)
    marks = {ie.element["identifier"]: ie.unmappable for ie in cap.elements}
    assert marks["inner"] is True and marks["frm"] is False


def test_the_png_is_a_real_image_at_the_devices_pixel_ratio(browser: Any, tmp_path: Path) -> None:
    d = _driver(browser, "<!doctype html><div style='height:1500px;width:300px'>x</div>", dpr=2.0)
    path = tmp_path / "p.png"
    d.capture_full_page(str(path), max_pixels=10**9)
    img = Image.open(io.BytesIO(path.read_bytes()))
    assert img.size == (1200, 3032)  # 1500 + the body margin, doubled


def test_the_engine_expands_the_horizontal_axis_to_the_documents_width(
    browser: Any, tmp_path: Path
) -> None:
    d = _driver(browser, "<body style='margin:0'><div style='width:1500px;height:300px'>x</div>")
    path = tmp_path / "p.png"
    cap = d.capture_full_page(str(path), max_pixels=10**9)
    assert _size(path) == cap.expected_size == (1500, 400)


def test_a_page_shorter_than_the_viewport_is_viewport_sized_in_standards_mode(
    browser: Any, tmp_path: Path
) -> None:
    d = _driver(
        browser,
        "<!doctype html><body style='margin:0'><div style='width:1500px;height:300px'>x</div>",
    )
    path = tmp_path / "p.png"
    cap = d.capture_full_page(str(path), max_pixels=10**9)
    assert _size(path) == cap.expected_size == (1500, 400)
