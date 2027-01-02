"""`FakeDriver` reads see an in-place mutation of `screen` (issue #3021).

`base.find_all` memoises its identifier index by list identity, so every case here first primes that
memo with a lookup on the unmutated screen and then reads again with no other list indexed between.
"""

from __future__ import annotations

from typing import Any

import pytest
from _fakes.elements import el

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver


def test_an_appended_element_is_visible_to_the_next_id_lookup() -> None:
    d = FakeDriver([el("a")])
    assert not d.wait_for({"id": "b"})
    d.screen.append(el("b"))
    assert d.wait_for({"id": "b"})
    d.tap({"id": "b"})
    assert d.is_tappable({"id": "b"})


def test_a_removed_element_stops_matching() -> None:
    d = FakeDriver([el("a"), el("b")])
    assert d.wait_for({"id": "b"})
    del d.screen[1]
    assert not d.wait_for({"id": "b"})
    with pytest.raises(base.ElementNotFound):
        d.tap({"id": "b"})


def test_a_replaced_item_is_resolved_by_its_new_id() -> None:
    d = FakeDriver([el("a")])
    d.tap({"id": "a"})
    d.screen[0] = el("b")
    d.tap({"id": "b"})
    assert not d.wait_for({"id": "a"})


def test_an_action_that_resolves_against_the_bare_screen_sees_the_mutation() -> None:
    d = FakeDriver([el("a")])
    with pytest.raises(base.ElementNotFound):
        d.pinch({"id": "b"}, 2.0)
    d.screen.append(el("b"))
    d.pinch({"id": "b"}, 2.0)


def test_a_react_callback_mutating_in_place_is_seen_by_the_following_read() -> None:
    def react(driver: FakeDriver, kind: str, _arg: Any) -> None:
        if kind == "tap":
            driver.screen.append(el("next"))

    d = FakeDriver([el("a")], react=react)
    assert not d.wait_for({"id": "next"})
    d.tap({"id": "a"})
    assert d.wait_for({"id": "next"})


def test_a_system_alert_button_added_in_place_is_resolved() -> None:
    d = FakeDriver([el("a")])
    d.system_alert_buttons = [el("allow")]
    with pytest.raises(base.ElementNotFound):
        d.handle_system_alert({"id": "deny"}, 1.0)
    d.system_alert_buttons.append(el("deny"))
    d.handle_system_alert({"id": "deny"}, 1.0)
