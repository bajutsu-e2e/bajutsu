"""The web driver's tagged reads against a scripted page, with no browser (BE-0577).

`test_tag_selector_web.py` runs the same paths in a real Chromium; this file pins the script
selection, the one-call read, and the fault handling on the fast gate.
"""

from __future__ import annotations

import json
import sys
import types
from typing import Any

import pytest
from _playwright_fakes import (
    HIT_OK,
    FakeChildFrame,
    FakeIframeHost,
    FakePage,
    element_record,
    fake_page_driver,
    framed_page_driver,
    use_playwright_errors,
)

from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import (
    ATTRIBUTE_QUERY_JS,
    CSS_QUERY_JS,
    QUERY_JS,
    TAGGED_ATTRIBUTE_QUERY_JS,
    TAGGED_QUERY_JS,
)
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.drivers.playwright._functions import (
    _FRAME_ATTRIBUTE_QUERY_JS,
    _FRAME_QUERY_JS,
    _frame_script,
    css_attribute_script,
    tagged_attribute_script,
    tagged_query_script,
)

_IDS = ("data-testid",)


def _tagged(**kw: Any) -> dict[str, Any]:
    return element_record(tag=kw.pop("tag"), tagOnly=True, **kw)


class _TagPage(FakePage):
    """A page that answers the page, tagged, and attribute scripts with scripted results."""

    def __init__(self, records: list[dict[str, Any]], tagged: list[dict[str, Any]]) -> None:
        super().__init__(records)
        self.tagged = tagged

    def evaluate(self, expression: str) -> Any:
        self.evaluated.append(expression)
        if expression == tagged_query_script(_IDS):
            return {"records": list(self._records), "tagged": list(self.tagged)}
        if expression == tagged_attribute_script(["open"], _IDS):
            return {"records": list(self._records), "tagged": list(self.tagged)}
        return super().evaluate(expression)


def _tag_driver() -> tuple[PlaywrightDriver, _TagPage]:
    page = _TagPage(
        [element_record(identifier="save", role="button", label="Save", frame=[0, 0, 10, 10])],
        [
            _tagged(tag="DIALOG", frame=[0, 0, 100, 100], attributes=[""]),
            _tagged(tag="h2", label="Confirm", frame=[5, 5, 50, 10]),
        ],
    )
    return PlaywrightDriver("http://app.test/", page=page), page


def test_the_mode_is_off_by_default_and_set_returns_the_previous_value() -> None:
    drv, _ = _tag_driver()
    assert drv.set_tagged_reads(True) is False
    assert drv.set_tagged_reads(False) is True


def test_a_plain_query_runs_the_page_script_alone_and_returns_a_plain_list() -> None:
    drv, page = _tag_driver()
    elements = drv.query()
    assert type(elements) is list
    assert page.evaluated[-1] == QUERY_JS
    assert tagged_query_script(_IDS) not in page.evaluated


def test_a_tagged_query_reads_both_layers_in_one_call_and_marks_the_snapshot() -> None:
    drv, page = _tag_driver()
    drv.set_tagged_reads(True)
    snap = drv.query()
    assert isinstance(snap, base.TaggedElements)
    assert page.evaluated == [tagged_query_script(_IDS)]
    assert [e.get("tag") for e in snap] == [None, "dialog", "h2"]
    assert len(base.find_all(snap, {"tag": "h2", "within": {"tag": "dialog"}})) == 1
    assert len(base.find_all(snap, {"label": "Save"})) == 1


def test_a_tagged_read_that_returns_no_dict_is_a_browser_fault_not_an_empty_page() -> None:
    drv, page = _tag_driver()
    drv.set_tagged_reads(True)
    page.tagged = []
    page.evaluate = lambda expression: None  # type: ignore[method-assign]
    with pytest.raises(device_errors.DeviceError, match="tagged read returned NoneType"):
        drv.query()


def test_a_tag_selector_resolves_through_the_tagged_layer_whatever_the_mode() -> None:
    drv, page = _tag_driver()
    page.evaluate_returns = [dict(HIT_OK), dict(HIT_OK)]
    drv.tap({"tag": "h2"})
    assert tagged_query_script(_IDS) in page.evaluated
    assert QUERY_JS not in page.evaluated
    assert page.mouse.calls == [("click", 30.0, 10.0)]
    # A selector without `tag` keeps the plain read.
    page.evaluated.clear()
    page.evaluate_returns = [dict(HIT_OK), dict(HIT_OK)]
    drv.tap({"id": "save"})
    assert QUERY_JS in page.evaluated
    assert tagged_query_script(_IDS) not in page.evaluated


def test_tagged_reads_reach_iframes_through_the_tagged_frame_script() -> None:
    child = FakeChildFrame([], FakeIframeHost([100, 50, 200, 150]))
    child.evaluate_returns = [
        {
            "crossOrigin": False,
            "records": [element_record(identifier="inner", frame=[0, 0, 10, 10])],
            "tagged": [_tagged(tag="H3", label="Inner", frame=[0, 20, 30, 10])],
        }
    ]
    drv, page = framed_page_driver([], [child])
    page.evaluate = lambda expression: {"records": [], "tagged": []}  # type: ignore[method-assign]
    drv.set_tagged_reads(True)
    snap = drv._scoped_query(tagged=True)
    assert child.evaluated == [_frame_script(None, True, _IDS)]
    assert [(e.get("tag"), e["frame"]) for e, _ in snap] == [
        (None, (100.0, 50.0, 10.0, 10.0)),
        ("h3", (100.0, 70.0, 30.0, 10.0)),
    ]


def test_frame_scripts_keep_the_untagged_constants_and_add_the_tagged_walk() -> None:
    assert _frame_script(None, False, _IDS) == _FRAME_QUERY_JS
    assert _frame_script(["href"], False, _IDS) == f'() => ({_FRAME_ATTRIBUTE_QUERY_JS})(["href"])'
    assert _frame_script(None, False, ["id"]) == f'() => ({_FRAME_QUERY_JS})(["id"])'
    assert f"tagged: ({TAGGED_QUERY_JS})()" in _frame_script(None, True, _IDS)
    attrs = _frame_script(["href"], True, ["id"])
    assert f'tagged: ({TAGGED_ATTRIBUTE_QUERY_JS})(["href"], ["id"])' in attrs
    assert f'records: ({ATTRIBUTE_QUERY_JS})(["href"], ["id"])' in attrs


def test_the_tagged_page_scripts_carry_the_names_and_the_default_id_list() -> None:
    assert tagged_query_script(["id"]) == (
        f'() => ({{records: ({QUERY_JS})(["id"]), tagged: ({TAGGED_QUERY_JS})(["id"])}})'
    )
    assert tagged_attribute_script(["href"], _IDS) == (
        f'() => ({{records: ({ATTRIBUTE_QUERY_JS})(["href"]),'
        f' tagged: ({TAGGED_ATTRIBUTE_QUERY_JS})(["href"])}})'
    )
    mixed = css_attribute_script(["href"], [".x"], _IDS, tagged=True)
    assert f'tagged: ({TAGGED_ATTRIBUTE_QUERY_JS})(["href"])' in mixed
    assert f"css: ({CSS_QUERY_JS})(" in mixed
    assert "tagged:" not in css_attribute_script(["href"], [".x"], _IDS)


def test_read_attributes_resolves_a_tag_selector_in_the_same_call() -> None:
    drv, page = _tag_driver()
    out = drv.read_attributes([({"tag": "dialog"}, "open")])
    assert out == [""]
    assert page.evaluated == [tagged_attribute_script(["open"], _IDS)]


def test_read_attributes_reports_a_missing_tag_as_not_found_and_faults_loudly() -> None:
    drv, page = _tag_driver()
    (miss,) = drv.read_attributes([({"tag": "table"}, "open")])
    assert isinstance(miss, base.ElementNotFound)
    page.evaluate = lambda expression: None  # type: ignore[method-assign]
    with pytest.raises(device_errors.DeviceError, match="tagged attribute read returned NoneType"):
        drv.read_attributes([({"tag": "dialog"}, "open")])


def test_read_attributes_mixes_a_tag_and_a_css_selector_in_one_call() -> None:
    drv, page = _tag_driver()
    mixed = css_attribute_script(["open"], [".x"], _IDS, tagged=True)
    css_match = element_record(
        identifier="x", role="div", label="X", attributes=["yes"], frame=[0, 0, 5, 5]
    )
    page.evaluate = lambda expression: (  # type: ignore[method-assign]
        {
            "rows": [],
            "tagged": [_tagged(tag="dialog", frame=[0, 0, 100, 100], attributes=["open!"])],
            "css": [{"elements": [css_match]}],
        }
        if expression == mixed
        else None
    )
    out = drv.read_attributes([({"tag": "dialog"}, "open"), ({"css": ".x"}, "open")])
    assert out == ["open!", "yes"]


def test_the_hit_check_pins_the_tag_only_for_a_tagged_record() -> None:
    drv, page = _tag_driver()
    drv.set_tagged_reads(True)
    tagged_el = next(e for e in drv.query() if e.get("tag") == "h2")
    page.evaluated.clear()
    page.evaluate_returns = [dict(HIT_OK)]
    drv._point_hits((10.0, 10.0), tagged_el)
    assert 'const tag = "h2";' in page.evaluated[-1]
    plain = next(e for e in drv.query() if "tag" not in e)
    page.evaluate_returns = [dict(HIT_OK)]
    drv._point_hits((5.0, 5.0), plain)
    assert "const tag = null;" in page.evaluated[-1]
    assert json.dumps(None) == "null"


def test_the_driver_advertises_the_tag_selector_capability() -> None:
    drv, _ = fake_page_driver([])
    assert base.Capability.TAG_SELECTOR in drv.capabilities()
    assert isinstance(drv, base.TaggedReadProvider)


def test_launch_keyword_helpers_cover_both_branches() -> None:
    from bajutsu.common.drivers.playwright import _functions as pf

    assert pf._bidi(None) == {}
    assert pf._bidi(9222) == {"args": ["--remote-debugging-port=9222"]}
    assert pf._channel(None) == {}
    assert pf._channel("chrome") == {"channel": "chrome"}


def test_playwright_error_types_memoize_and_survive_a_missing_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    from bajutsu.common.drivers.playwright import _functions as pf

    use_playwright_errors(monkeypatch, None)
    real_import = builtins.__import__

    def _no_playwright(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("playwright"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_playwright)
    assert pf._playwright_error_types() == ()
    monkeypatch.setattr(builtins, "__import__", real_import)
    use_playwright_errors(monkeypatch, None)
    fake = types.ModuleType("playwright.sync_api")
    fake.Error = ValueError  # type: ignore[attr-defined]
    fake.TimeoutError = KeyError  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)
    assert pf._playwright_error_types() == (ValueError, KeyError)
