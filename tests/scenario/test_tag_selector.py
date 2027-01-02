"""The `tag` selector field, its layer rule, and the tagged element records (BE-0577)."""

from __future__ import annotations

import pytest
from _fakes.elements import el
from pydantic import ValidationError

from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import parse_dom
from bajutsu.common.scenario import ElementSelector, Scenario, Selector, find_tag


def _tagged(
    tag: str,
    *,
    identifier: str | None = None,
    label: str | None = None,
    frame: tuple[float, float, float, float] = (0.0, 0.0, 10.0, 10.0),
) -> base.Element:
    out = el(identifier, label, frame=frame)
    out["tag"] = tag
    out["tagOnly"] = True
    return out


def _snapshot(*elements: base.Element) -> base.TaggedElements:
    return base.TaggedElements(elements)


# --- grammar ---


@pytest.mark.parametrize("name", ["dialog", "h2", "my-widget", "SVG", "a1-b2"])
def test_an_element_name_is_a_valid_tag(name: str) -> None:
    assert Selector(tag=name).tag == name


@pytest.mark.parametrize("name", ["", "2h", "-x", "a b", "svg:rect", "div > p", ".x", "a_b"])
def test_anything_but_an_element_name_is_refused_at_load(name: str) -> None:
    with pytest.raises(ValidationError):
        Selector(tag=name)


def test_a_tag_alone_is_a_valid_selector() -> None:
    assert Selector(tag="nav").as_selector() == {"tag": "nav"}


def test_a_tag_combines_with_every_other_field_and_within() -> None:
    sel = Selector.model_validate(
        {"tag": "h2", "label": "Confirm", "index": 0, "within": {"tag": "dialog"}}
    )
    assert sel.as_selector() == {
        "tag": "h2",
        "label": "Confirm",
        "index": 0,
        "within": {"tag": "dialog"},
    }


def test_css_stands_alone_so_a_tag_beside_it_fails_to_load() -> None:
    with pytest.raises(ValidationError, match="stands alone"):
        ElementSelector.model_validate({"css": ".x", "tag": "nav"})


def test_find_tag_reaches_a_within_chain_and_ignores_free_form_bodies() -> None:
    sc = Scenario.model_validate(
        {"name": "n", "steps": [{"tap": {"id": "a", "within": {"tag": "dialog"}}}]}
    )
    assert find_tag(sc) == "dialog"
    plain = Scenario.model_validate({"name": "n", "steps": [{"tap": {"id": "a"}}]})
    assert find_tag(plain) is None


# --- the layer rule ---


def test_a_tag_selector_matches_the_tagged_layer_by_name_ignoring_case() -> None:
    snap = _snapshot(el("page"), _tagged("dialog"), _tagged("h2"))
    assert [e["tag"] for e in base.find_all(snap, {"tag": "DIALOG"})] == ["dialog"]


def test_a_selector_without_tag_never_sees_a_tagged_only_element() -> None:
    # The negative check: a labelled `tagOnly` record is invisible without `tag`, so a `count` of a
    # label never doubles when the same element sits in both layers.
    snap = _snapshot(el("save", "Save"), _tagged("button", identifier="save", label="Save"))
    assert len(base.find_all(snap, {"id": "save"})) == 1
    assert len(base.find_all(snap, {"label": "Save"})) == 1
    assert len(base.find_all(snap, {"tag": "button"})) == 1


def test_a_tag_selector_never_sees_the_page_query_records() -> None:
    snap = _snapshot(el("a", "A", traits=["button"]))
    assert base.find_all(snap, {"tag": "button"}) == []


def test_tag_combines_with_label_and_id_over_the_tagged_layer() -> None:
    snap = _snapshot(
        _tagged("h2", label="Confirm"), _tagged("h2", label="Other"), _tagged("p", label="Confirm")
    )
    assert len(base.find_all(snap, {"tag": "h2", "label": "Confirm"})) == 1
    assert len(base.find_all(snap, {"tag": "h2"})) == 2


def test_within_reads_its_own_layer_independent_of_the_outer_selector() -> None:
    inner = el("ok", "OK", frame=(60.0, 60.0, 20.0, 10.0))
    snap = _snapshot(
        inner,
        _tagged("dialog", frame=(50.0, 50.0, 100.0, 100.0)),
        _tagged("dialog", frame=(300.0, 300.0, 100.0, 100.0)),
    )
    # The outer `label` reads the page layer; its `within` reads the tagged one.
    assert base.find_all(snap, {"label": "OK", "within": {"tag": "dialog"}}) == [inner]
    nested = _tagged("h2", label="Confirm", frame=(60.0, 60.0, 30.0, 10.0))
    snap2 = _snapshot(nested, _tagged("dialog", frame=(50.0, 50.0, 100.0, 100.0)))
    assert base.find_all(snap2, {"tag": "h2", "within": {"tag": "dialog"}}) == [nested]


def test_a_tag_selector_needs_a_tagged_snapshot_and_raises_outside_selector_error() -> None:
    # A plain list means a place was not routed; matching nothing would pass `negate` and `gone`.
    with pytest.raises(base.TagSnapshotMissing):
        base.find_all([el("a")], {"tag": "nav"})
    with pytest.raises(base.TagSnapshotMissing):
        base.find_all([el("x")], {"within": {"tag": "nav"}, "id": "x"})
    assert not issubclass(base.TagSnapshotMissing, (base.SelectorError, ValueError))


def test_an_empty_tagged_snapshot_is_still_tagged() -> None:
    assert base.find_all(_snapshot(), {"tag": "nav"}) == []


def test_resolve_unique_fails_fast_on_an_ambiguous_tag() -> None:
    snap = _snapshot(_tagged("li", frame=(0, 0, 5, 5)), _tagged("li", frame=(0, 10, 5, 5)))
    with pytest.raises(base.AmbiguousSelector):
        base.resolve_unique(snap, {"tag": "li"})
    assert base.resolve_unique(snap, {"tag": "li", "index": 1})["frame"] == (0, 10, 5, 5)


def test_selector_has_tag_follows_within() -> None:
    assert base.selector_has_tag({"id": "a", "within": {"tag": "nav"}})
    assert not base.selector_has_tag({"id": "a", "within": {"label": "x"}})


# --- the records ---


def test_a_tagged_record_carries_its_lowercase_name_and_the_mark() -> None:
    (e,) = parse_dom(
        [{"role": "div", "label": "x", "frame": [0, 0, 5, 5], "tag": "DIV", "tagOnly": True}]
    )
    assert (e["tag"], e["tagOnly"]) == ("div", True)


def test_a_page_query_record_carries_neither_field() -> None:
    (e,) = parse_dom([{"role": "button", "label": "x", "frame": [0, 0, 5, 5]}])
    assert "tag" not in e and "tagOnly" not in e


@pytest.mark.parametrize("fields", [{"tag": "nav"}, {"tag": "nav", "label": "A"}])
def test_the_matcher_compares_the_element_name_only_for_a_tag_selector(
    fields: base.Selector,
) -> None:
    assert base.matches(_tagged("nav", label="A"), fields)
    assert not base.matches(el("nav", "A"), fields)
