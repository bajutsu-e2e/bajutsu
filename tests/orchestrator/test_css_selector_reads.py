"""The pure halves of the css reads a real browser test cannot reach in `make check` (BE-0542)."""

from __future__ import annotations

from typing import Any

import pytest
from _fakes.elements import el

from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import parse_css_attribute_matches
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.playwright.playwright_driver import _css_attribute_of
from bajutsu.common.orchestrator.actions.handlers.scroll import _Locator
from bajutsu.common.orchestrator.evidence_rules import CssReads, _extract_matches, _run_extract
from bajutsu.common.scenario import Extract


def _record(label: str, attr: str | None) -> dict[str, Any]:
    return {"label": label, "frame": [0, 0, 5, 5], "attributes": [attr]}


def test_css_attribute_matches_pair_each_element_with_its_attributes() -> None:
    ok, bad, junk = parse_css_attribute_matches(
        [{"elements": [_record("a", "x"), _record("b", None)]}, {"error": "boom"}, "weird"],
        ["li", "div[", "p"],
    )
    assert isinstance(ok, list) and [vals for _, vals in ok] == [["x"], [None]]
    assert isinstance(bad, base.SelectorError) and "invalid css selector 'div['" in str(bad)
    assert isinstance(junk, base.SelectorError)


def test_css_attribute_of_needs_exactly_one_match() -> None:
    one: tuple[base.Element, list[str | None]] = (el("a"), ["v"])
    assert _css_attribute_of([one], "a", 0) == "v"
    assert _css_attribute_of([one], "a", 3) is None  # a column the page never read
    with pytest.raises(base.ElementNotFound, match="css 'a'"):
        _css_attribute_of([], "a", 0)
    with pytest.raises(base.AmbiguousSelector, match="css 'a'"):
        _css_attribute_of([one, one], "a", 0)
    with pytest.raises(base.SelectorError, match="bad"):
        _css_attribute_of(base.SelectorError("bad"), "a", 0)


def test_the_fake_driver_reads_an_attribute_through_a_seeded_css_match() -> None:
    d = FakeDriver([])
    target = el("t")
    d.css_matches["#t"] = [target]
    d.css_matches["#twice"] = [target, target]
    d.invalid_css.add("[")
    d.attributes[id(target)] = {"aria-busy": "false"}
    got, twice, bad = d.read_attributes(
        [({"css": "#t"}, "aria-busy"), ({"css": "#twice"}, "x"), ({"css": "["}, "x")]
    )
    assert got == "false"
    assert isinstance(twice, base.AmbiguousSelector)
    assert isinstance(bad, base.SelectorError)


def test_a_scroll_locator_asks_the_page_for_css_and_the_tree_otherwise() -> None:
    d = FakeDriver([el("row.1")])
    d.css_matches["#end"] = [el("end")]
    page = _Locator(d, {"css": "#end"})
    assert page.find_all([]) == [el("end")]
    assert page.resolve_unique([])["identifier"] == "end"
    tree = _Locator(d, {"id": "row.1"})
    assert tree.find_all(d.screen) == d.screen
    assert tree.resolve_unique(d.screen)["identifier"] == "row.1"


def test_extract_matches_reads_css_from_the_page_and_tolerates_a_bad_string() -> None:
    d = FakeDriver([])
    d.css_matches["#n"] = [el("n")]
    d.invalid_css.add("[")
    assert _extract_matches(d, [], {"css": "#n"}) == [el("n")]
    assert _extract_matches(d, [], {"css": "["}) == []  # reported later, by `_run_extract`
    with pytest.raises(RuntimeError, match="without a driver"):
        _extract_matches(None, [], {"css": "#n"})


def test_run_extract_reports_a_bad_css_string_and_needs_a_settled_read() -> None:
    ext = {"n": Extract.model_validate({"sel": {"css": "["}, "prop": "label"})}
    reads: CssReads = {"[": base.SelectorError("invalid css selector")}
    ok, reason = _run_extract([], ext, {}, reads)
    assert not ok and "invalid css selector" in reason
    with pytest.raises(RuntimeError, match="no settled page read"):
        _run_extract([], ext, {}, {})
