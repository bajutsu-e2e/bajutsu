"""The full-page `visual` verdict (BE-0536): capture, coordinates, budgets, and the inner-scroll rule.

A stub provider hands the assertion layer a capture whose numbers the test controls, so every check
runs without a browser: the verdict reads only what the capture carries, and a second provider of the
protocol gets the same one. The real page reads those numbers come from are pinned in
`test_full_page_web.py`.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from bajutsu.common.assertions import AssertionResult, EvalContext, VisualContext, evaluate_one
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import visual as visual_engine
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator.loop._functions import _wants_full_page
from bajutsu.common.scenario import Assertion


def _size(path: Path) -> tuple[int, int]:
    with Image.open(path) as img:
        return img.size


W, H = 100, 2000  # a page twenty "screens" of a 100-pixel viewport tall


def _el(identifier: str, frame: tuple[float, float, float, float], *, bad: bool = False) -> Any:
    el: base.Element = {
        "identifier": identifier,
        "label": None,
        "traits": [],
        "value": None,
        "frame": (0.0, 0.0, 0.0, 0.0),
        "nativeZ": None,
    }
    return base.ImageElement(el, base.ImageFrame(frame), unmappable=bad)


def _cap(
    elements: list[Any] | None = None,
    *,
    size: tuple[int, int] = (W, H),
    overflow: float = H - 100,
    scrollers: list[base.HiddenScroller] | None = None,
    dpr: float = 1.0,
) -> base.FullPageCapture:
    return base.FullPageCapture(
        elements=elements or [],
        expected_size=size,
        device_pixel_ratio=dpr,
        document_overflow=overflow,
        scrollers=scrollers or [],
    )


def _scroller(
    label: str, hidden: float, frame: tuple[float, float, float, float] = (0, 0, 50, 50)
) -> base.HiddenScroller:
    return base.HiddenScroller(base.ImageFrame(frame), hidden, label)


def _page(
    footer: tuple[int, int, int] = (255, 255, 255), size: tuple[int, int] = (W, H)
) -> Image.Image:
    img = Image.new("RGB", size, (255, 255, 255))
    img.paste(footer, (0, size[1] - 100, size[0], size[1]))  # the footer, below the first screen
    return img


class _Provider(FakeDriver):
    """A fake that captures a page the test supplies, counting each capture it takes."""

    def __init__(self, image: Image.Image, cap: base.FullPageCapture | Exception) -> None:
        super().__init__([])
        self.image, self.cap = image, cap
        self.shots = 0
        self.full_shots = 0

    def screenshot(self, path: str) -> None:
        self.shots += 1
        Image.new("RGB", (10, 10)).save(path)

    def capture_full_page(self, path: str, *, max_pixels: int) -> base.FullPageCapture:
        self.full_shots += 1
        if isinstance(self.cap, Exception):
            raise self.cap
        self.image.save(path)
        return self.cap


class _Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        (tmp / "baselines").mkdir()
        (tmp / "00-s").mkdir()
        self.vc = VisualContext(
            screenshot_path=tmp / "00-s" / "visual-actual.png",
            baselines_dir=tmp / "baselines",
            writer=RunArtifactWriter(tmp, Redactor(None)),
            prefix="00-s",
        )

    def baseline(self, img: Image.Image, name: str = "page.png") -> None:
        img.save(self.tmp / "baselines" / name)

    def check(self, driver: base.Driver, **opts: Any) -> AssertionResult:
        a = Assertion.model_validate({"visual": {"baseline": "page.png", "fullPage": True, **opts}})
        self.vc.capture_actual(driver, full_page=True)
        return evaluate_one([], a, ctx=EvalContext(visual=self.vc))


@pytest.fixture
def env(tmp_path: Path) -> _Env:
    return _Env(tmp_path)


# --- The capture and the compare --------------------------------------------------------------


def test_an_identical_full_page_passes(env: _Env) -> None:
    env.baseline(_page())
    r = env.check(_Provider(_page(), _cap()))
    assert r.ok, r.reason
    assert r.visual is not None and r.visual.actual == "00-s/visual-actual-full.png"


def test_a_change_below_the_first_screen_fails_with_the_full_page_actual_and_diff(
    env: _Env,
) -> None:
    env.baseline(_page())
    r = env.check(_Provider(_page(footer=(255, 0, 0)), _cap()))
    assert not r.ok
    ev = r.visual
    assert ev is not None and ev.actual == "00-s/visual-actual-full.png"
    assert ev.diff is not None and (env.tmp / ev.diff).is_file()
    assert _size(env.tmp / ev.actual) == (W, H)


def test_an_exclude_selector_below_the_first_screen_masks_it(env: _Env) -> None:
    env.baseline(_page())
    footer = _el("footer", (0, H - 100, W, 100))
    r = env.check(
        _Provider(_page(footer=(255, 0, 0)), _cap([footer])),
        exclude=[{"selector": {"id": "footer"}}],
    )
    assert r.ok, r.reason
    assert r.visual is not None and r.visual.masked_selectors == ["id='footer'"]


def test_a_tag_exclude_masks_through_a_tagged_capture(env: _Env) -> None:
    env.baseline(_page())
    footer = _el("footer", (0, H - 100, W, 100))
    marked = _el("", (0, H - 100, W, 100))
    marked.element.update(identifier=None, tag="footer", tagOnly=True)
    cap = dataclasses.replace(_cap([footer, marked]), tagged=True)
    r = env.check(
        _Provider(_page(footer=(255, 0, 0)), cap), exclude=[{"selector": {"tag": "footer"}}]
    )
    assert r.ok, r.reason


def test_an_element_taller_than_the_viewport_compares_its_crop(env: _Env) -> None:
    env.baseline(Image.new("RGB", (W, 1500), (255, 255, 255)))
    tall = _el("form", (0, 100, W, 1500))
    r = env.check(_Provider(_page(), _cap([tall])), element={"id": "form"})
    assert r.ok, r.reason
    assert r.visual is not None and r.visual.element_scoped
    assert _size(env.tmp / r.visual.actual) == (W, 1500)


def test_a_scenario_with_both_modes_takes_one_image_each(env: _Env) -> None:
    driver = _Provider(_page(), _cap())
    env.baseline(_page())
    env.check(driver)
    assert (driver.shots, driver.full_shots) == (1, 1)


def test_a_scenario_without_full_page_takes_no_full_page_capture(env: _Env) -> None:
    driver = _Provider(_page(), _cap())
    env.vc.capture_actual(driver)
    assert (driver.shots, driver.full_shots) == (1, 0)


def test_only_a_full_page_visual_asks_for_the_extra_capture() -> None:
    plain = Assertion.model_validate({"visual": {"baseline": "a.png"}})
    full = Assertion.model_validate({"visual": {"baseline": "a.png", "fullPage": True}})
    other = Assertion.model_validate({"exists": {"id": "x"}})
    assert _wants_full_page([plain, other]) is False
    assert _wants_full_page([plain, full]) is True


def test_a_driver_without_the_protocol_fails_the_assertion_not_the_run(env: _Env) -> None:
    r = env.check(FakeDriver([]))
    assert not r.ok and "cannot capture the whole page" in r.reason


def test_a_refused_capture_fails_with_the_drivers_message(env: _Env) -> None:
    r = env.check(_Provider(_page(), base.FullPageCaptureError("the page never held still")))
    assert not r.ok and "the page never held still" in r.reason


# --- Size and budgets --------------------------------------------------------------------------


def test_a_changed_scroll_height_names_the_axis_and_writes_no_diff(env: _Env) -> None:
    env.baseline(_page())
    taller = _page(size=(W, H + 40))
    r = env.check(_Provider(taller, _cap(size=(W, H + 40))))
    assert not r.ok
    assert "height +40 px" in r.reason and "width" not in r.reason
    assert r.visual is not None and r.visual.diff is None
    assert r.visual.actual == "00-s/visual-actual-full.png"


def test_an_image_over_the_capture_budget_fails(env: _Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(visual_engine, "CAPTURE_PIXEL_BUDGET", W * H - 1)
    r = env.check(_Provider(_page(), _cap()))
    assert not r.ok and "capture budget" in r.reason and f"{W}x{H}" in r.reason


def test_a_crop_within_the_compare_budget_passes_on_a_page_over_it(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(visual_engine, "COMPARE_PIXEL_BUDGET", 150_000)
    env.baseline(Image.new("RGB", (W, 1000), (255, 255, 255)))
    el = _el("part", (0, 0, W, 1000))
    r = env.check(_Provider(_page(), _cap([el])), element={"id": "part"})
    assert r.ok, r.reason


def test_a_whole_page_over_the_compare_budget_fails_and_so_does_a_crop_over_it(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(visual_engine, "COMPARE_PIXEL_BUDGET", 50_000)
    env.baseline(_page())
    r = env.check(_Provider(_page(), _cap()))
    assert not r.ok and "compare budget" in r.reason and "element" in r.reason
    big = _el("big", (0, 0, W, 1000))
    r = env.check(_Provider(_page(), _cap([big])), element={"id": "big"})
    assert not r.ok and "compare budget" in r.reason


def test_a_truncated_image_fails_rather_than_comparing_it(env: _Env) -> None:
    env.baseline(_page(size=(W, 1500)))
    r = env.check(_Provider(_page(size=(W, 1500)), _cap(size=(W, H))))
    assert not r.ok and "truncated" in r.reason


def test_a_band_the_engine_did_not_capture_horizontally_fails(env: _Env) -> None:
    env.baseline(_page())
    r = env.check(_Provider(_page(), _cap(size=(W + 300, H))))
    assert not r.ok and "horizontal axis" in r.reason


def test_a_css_pixel_of_rounding_is_not_truncation(env: _Env) -> None:
    env.baseline(_page())
    r = env.check(_Provider(_page(), _cap(size=(W, H + 2), dpr=2.0)))
    assert r.ok, r.reason
    r = env.check(_Provider(_page(), _cap(size=(W, H + 3), dpr=2.0)))
    assert not r.ok and "truncated" in r.reason


# --- The inner-scroll rule ---------------------------------------------------------------------


def test_a_pinned_document_with_a_scrolling_wrapper_fails_and_names_it(env: _Env) -> None:
    env.baseline(_page())
    wrapper = _scroller("shell", 1200)
    r = env.check(_Provider(_page(), _cap(overflow=0, scrollers=[wrapper])))
    assert not r.ok
    assert "shell" in r.reason and "exclude" in r.reason and "adds nothing" in r.reason
    assert r.visual is not None and r.visual.actual == "00-s/visual-actual-full.png"


def test_a_shell_overflowing_by_a_margin_still_fails(env: _Env) -> None:
    env.baseline(_page())
    r = env.check(_Provider(_page(), _cap(overflow=16, scrollers=[_scroller("shell", 1200)])))
    assert not r.ok and "shell" in r.reason and "adds nothing" not in r.reason


def test_a_component_hiding_less_than_the_document_overflows_passes(env: _Env) -> None:
    env.baseline(_page())
    r = env.check(_Provider(_page(), _cap(overflow=1900, scrollers=[_scroller("code", 300)])))
    assert r.ok, r.reason


def test_panels_that_each_fit_but_add_up_past_the_overflow_fail_naming_the_largest(
    env: _Env,
) -> None:
    env.baseline(_page())
    panels = [_scroller("a", 200), _scroller("b", 350), _scroller("c", 200)]
    r = env.check(_Provider(_page(), _cap(overflow=700, scrollers=panels)))
    assert not r.ok and "b (350)" in r.reason


def test_a_scroller_an_exclude_mask_covers_is_outside_the_comparison(env: _Env) -> None:
    env.baseline(_page())
    drawer = _scroller("drawer", 1200, (0, 500, 80, 200))
    mask = {"x": 0, "y": 400, "w": 100, "h": 400}
    r = env.check(_Provider(_page(), _cap(overflow=0, scrollers=[drawer])), exclude=[mask])
    assert r.ok, r.reason
    narrow = {"x": 0, "y": 600, "w": 100, "h": 50}
    r = env.check(_Provider(_page(), _cap(overflow=0, scrollers=[drawer])), exclude=[narrow])
    assert not r.ok


# --- Coordinates -------------------------------------------------------------------------------


def test_a_selector_that_resolves_to_an_unmappable_element_stops_the_assertion(env: _Env) -> None:
    env.baseline(_page())
    framed = _el("ad", (0, 10, 50, 50), bad=True)
    r = env.check(_Provider(_page(), _cap([framed])), exclude=[{"selector": {"id": "ad"}}])
    assert not r.ok and "id='ad'" in r.reason and "cannot place" in r.reason
    # A plain rectangle still masks that region.
    r = env.check(_Provider(_page(), _cap([framed])), exclude=[{"x": 0, "y": 10, "w": 50, "h": 50}])
    assert r.ok, r.reason


def test_an_element_that_maps_outside_the_image_stops_the_assertion(env: _Env) -> None:
    env.baseline(_page())
    off = _el("off", (0, H - 10, W, 400))
    r = env.check(_Provider(_page(), _cap([off])), exclude=[{"selector": {"id": "off"}}])
    assert not r.ok and "outside the full-page image" in r.reason and "id='off'" in r.reason
    r = env.check(_Provider(_page(), _cap([off])), element={"id": "off"})
    assert not r.ok and "outside the full-page image" in r.reason


def test_an_ambiguous_exclude_selector_still_fails(env: _Env) -> None:
    env.baseline(_page())
    twins = [_el("row", (0, 0, 10, 10)), _el("row", (0, 20, 10, 10))]
    r = env.check(_Provider(_page(), _cap(twins)), exclude=[{"selector": {"id": "row"}}])
    assert not r.ok and "exclude selector" in r.reason


def test_a_mask_over_a_fractionally_placed_scroller_still_covers_it(env: _Env) -> None:
    env.baseline(_page())
    shell = _el("shell", (10.4, 20.4, 60.3, 300.3))
    wrapper = _scroller("shell", 1200, (10.4, 20.4, 60.3, 300.3))
    r = env.check(
        _Provider(_page(), _cap([shell], overflow=0, scrollers=[wrapper])),
        exclude=[{"selector": {"id": "shell"}}],
    )
    assert r.ok, r.reason


def test_a_css_exclude_selector_fails_with_a_named_reason(env: _Env) -> None:
    env.baseline(_page())
    r = env.check(_Provider(_page(), _cap([])), exclude=[{"selector": {"css": ".sidebar"}}])
    assert not r.ok and "uses `css`" in r.reason
