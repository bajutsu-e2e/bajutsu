"""Evaluate `QUERY_JS` with a custom id-attribute list in a real headless Chromium (BE-0543).

Which elements the walk collects, and which of them keeps a label, only shows against a real DOM.
Like `test_dom_query_js_web.py`, this needs the `web` extra plus a Chromium binary.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from typing import Any

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import QUERY_JS, parse_dom

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

_PAGE = """
<input id="email" type="text" aria-label="Email">
<h1 id="title">Welcome</h1>
<div id="save-row"><button id="save">Save</button></div>
<button data-testid="both" id="other">Both</button>
<span id="s" style="display:block">Save</span>
<div data-testid="row"><div id="inner"><p>Row copy</p></div></div>
<div id="plain" style="width:10px;height:10px"></div>
<button data-testid="wrap"><span id="inner-save">Wrapped</span></button>
<button data-testid="dup">A</button><div id="dup" style="width:5px;height:5px"></div>
"""


@pytest.fixture(scope="module")
def page() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            pg = browser.new_page()
            pg.set_content(_PAGE)
            yield pg
        finally:
            browser.close()


def _query(page: Any, ids: list[str] | None = None) -> list[dict[str, Any]]:
    records = (
        page.evaluate(QUERY_JS) if ids is None else page.evaluate(f"() => ({QUERY_JS})({ids})")
    )
    return [dict(e) for e in parse_dom(records)]


@pytest.mark.web
def test_default_list_ignores_plain_id_attributes(page: Any) -> None:
    ids = {e["identifier"] for e in _query(page)}
    assert "email" not in ids and "save" not in ids
    assert "both" in ids and "row" in ids


@pytest.mark.web
def test_id_attribute_names_a_control_that_has_no_data_testid(page: Any) -> None:
    by_id = {e["identifier"]: e for e in _query(page, ["data-testid", "id"]) if e["identifier"]}
    assert by_id["email"]["label"] == "Email"
    assert by_id["save"]["label"] == "Save"


@pytest.mark.web
def test_first_listed_attribute_wins(page: Any) -> None:
    both = ["data-testid", "id"]
    assert "both" in {e["identifier"] for e in _query(page, both)}
    assert "other" not in {e["identifier"] for e in _query(page, both)}
    # Reversed, the same element answers to its `id` and no longer to its `data-testid`.
    ids = {e["identifier"] for e in _query(page, ["id", "data-testid"])}
    assert "other" in ids and "both" not in ids


@pytest.mark.web
def test_a_text_element_keeps_label_and_trait_and_gains_its_id(page: Any) -> None:
    title = next(e for e in _query(page, ["id"]) if e["identifier"] == "title")
    assert title["label"] == "Welcome" and "staticText" in title["traits"]


@pytest.mark.web
def test_an_element_added_by_an_id_alone_carries_no_label(page: Any) -> None:
    # `<div id="save-row">` wraps the Save button: if it took the label too, `label: Save` would
    # turn ambiguous the moment the list grew.
    elements = _query(page, ["data-testid", "id"])
    row = next(e for e in elements if e["identifier"] == "save-row")
    assert row["label"] is None
    saves = [e for e in elements if e["label"] == "Save" and "button" in e["traits"]]
    assert len(saves) == 1


@pytest.mark.web
def test_a_wider_list_loses_no_label_the_default_reports(page: Any) -> None:
    default = {e["label"] for e in _query(page) if e["label"]}
    wider = {e["label"] for e in _query(page, ["data-testid", "id"]) if e["label"]}
    assert default <= wider


@pytest.mark.web
def test_an_extra_ancestor_does_not_resurface_a_repeated_label(page: Any) -> None:
    # `#inner` is not a tagged ancestor, so `<p>Row copy</p>` still repeats `row`'s label.
    copies = [e for e in _query(page, ["data-testid", "id"]) if e["label"] == "Row copy"]
    assert len(copies) == 1


@pytest.mark.web
def test_an_id_inside_a_control_carries_no_label(page: Any) -> None:
    # The control already names itself `Wrapped`; a second label on its inner span would make
    # `label: Wrapped` ambiguous the moment the list grows.
    elements = _query(page, ["data-testid", "id"])
    inner = next(e for e in elements if e["identifier"] == "inner-save")
    assert inner["label"] is None
    assert [e["identifier"] for e in elements if e["label"] == "Wrapped"] == ["wrap"]


@pytest.mark.web
def test_two_elements_with_one_identifier_are_an_ambiguous_selector(page: Any) -> None:
    # `data-testid="dup"` on one element and `id="dup"` on another resolve to the same identifier.
    elements = parse_dom(page.evaluate(f'() => ({QUERY_JS})(["data-testid", "id"])'))
    assert [e["identifier"] for e in elements].count("dup") == 2
    with pytest.raises(base.AmbiguousSelector):
        base.resolve_unique(elements, {"id": "dup"})
