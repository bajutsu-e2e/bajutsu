"""Tests for the orchestrator if/forEach control-flow steps (deterministic branch + loop)."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from _fakes.elements import el
from _orch import FakeClock, _scenario

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario


def test_if_takes_then_branch() -> None:
    driver = FakeDriver([el("flag", "F", value="on"), el("ok", "OK", ["button"])])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "if then",
                "steps": [
                    {
                        "if": {
                            "condition": {"value": {"sel": {"id": "flag"}, "equals": "on"}},
                            "then": [{"tap": {"id": "ok"}}],
                            "else": [{"tap": {"id": "missing"}}],
                        },
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    assert ("tap", {"id": "ok"}) in driver.actions


def test_if_takes_else_branch() -> None:
    driver = FakeDriver([el("flag", "F", value="off"), el("fallback", "FB", ["button"])])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "if else",
                "steps": [
                    {
                        "if": {
                            "condition": {"value": {"sel": {"id": "flag"}, "equals": "on"}},
                            "then": [{"tap": {"id": "missing"}}],
                            "else": [{"tap": {"id": "fallback"}}],
                        },
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    assert ("tap", {"id": "fallback"}) in driver.actions


def test_if_without_else_skips() -> None:
    driver = FakeDriver([el("flag", "F", value="off")])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "if no else",
                "steps": [
                    {
                        "if": {
                            "condition": {"exists": {"id": "nonexistent"}},
                            "then": [{"tap": {"id": "missing"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    assert driver.actions == []


def test_if_condition_check_undeclared_interruption_still_fails_the_step() -> None:
    # `_run_if`'s own condition query — evaluated before any nested step, including on the taken
    # `else`-less path above where nothing else ever queries the driver — can be interrupted too
    # (BE-0406 Unit 2b).
    driver = FakeDriver([el("flag", "F", value="off")])
    driver.interruptions_declined_to_drain = [["Save", "Not Now"]]
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "if no else",
                "steps": [
                    {
                        "if": {
                            "condition": {"exists": {"id": "nonexistent"}},
                            "then": [{"tap": {"id": "missing"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok is False
    assert result.failure is not None
    assert "undeclared system alert" in result.failure
    assert "Save" in result.failure
    assert "Not Now" in result.failure


def test_if_condition_is_interpolated() -> None:
    """${vars.*} tokens in if conditions are substituted."""
    driver = FakeDriver([el("x", "X", value="hello"), el("ok", "OK", ["button"])])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "if interp",
                "steps": [
                    {"tap": {"id": "x"}, "extract": {"val": {"sel": {"id": "x"}}}},
                    {
                        "if": {
                            "condition": {"value": {"sel": {"id": "x"}, "equals": "${vars.val}"}},
                            "then": [{"tap": {"id": "ok"}}],
                        }
                    },
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    assert ("tap", {"id": "ok"}) in driver.actions


def test_foreach_iterates() -> None:
    driver = FakeDriver(
        [el("item.a", "A", ["button"]), el("item.b", "B", ["button"]), el("other", "X")]
    )
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "forEach",
                "steps": [
                    {
                        "forEach": {
                            "sel": {"idMatches": "item.*"},
                            "as": "current",
                            "steps": [{"tap": {"id": "${vars.current}"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    tapped = [a[1] for a in driver.actions if a[0] == "tap"]
    assert tapped == [{"id": "item.a"}, {"id": "item.b"}]


def test_foreach_empty_succeeds() -> None:
    driver = FakeDriver([el("other", "X")])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "forEach empty",
                "steps": [
                    {
                        "forEach": {
                            "sel": {"idMatches": "item.*"},
                            "as": "x",
                            "steps": [{"tap": {"id": "${vars.x}"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    assert driver.actions == []


def test_foreach_selector_query_undeclared_interruption_still_fails_the_step() -> None:
    # `_run_for_each`'s own selector query, evaluated before any nested step — including on the
    # zero-match path above where the body never runs at all — can be interrupted too (BE-0406
    # Unit 2b).
    driver = FakeDriver([el("other", "X")])
    driver.interruptions_declined_to_drain = [["Save", "Not Now"]]
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "forEach empty",
                "steps": [
                    {
                        "forEach": {
                            "sel": {"idMatches": "item.*"},
                            "as": "x",
                            "steps": [{"tap": {"id": "${vars.x}"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok is False
    assert result.failure is not None
    assert "undeclared system alert" in result.failure
    assert "Save" in result.failure
    assert "Not Now" in result.failure


def test_foreach_no_identifier_fails() -> None:
    driver = FakeDriver(
        [
            {
                "identifier": None,
                "label": "L",
                "traits": [],
                "value": None,
                "frame": (0, 0, 10, 10),
                "nativeZ": None,
            }
        ]
    )
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "forEach no id",
                "steps": [
                    {
                        "forEach": {
                            "sel": {"label": "L"},
                            "as": "x",
                            "steps": [{"tap": {"id": "${vars.x}"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert not result.ok
    assert "identifier" in (result.failure or "").lower()


def test_nested_step_indices_are_unique() -> None:
    """Steps inside if/forEach get monotonically increasing indices, not duplicates."""
    driver = FakeDriver(
        [el("flag", "F", value="on"), el("a", "A", ["button"]), el("b", "B", ["button"])]
    )
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "unique idx",
                "steps": [
                    {
                        "if": {
                            "condition": {"exists": {"id": "flag"}},
                            "then": [{"tap": {"id": "a"}}],
                        }
                    },
                    {"tap": {"id": "b"}},
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    indices = [s.index for s in result.steps]
    assert len(indices) == len(set(indices)), f"duplicate indices: {indices}"


def test_if_condition_css_reads_the_page_and_picks_the_branch() -> None:
    driver = FakeDriver([el("a", "A")])
    driver.css_matches["canvas"] = [el("c", "C")]
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "if css",
                "steps": [
                    {
                        "if": {
                            "condition": {"exists": {"css": "canvas"}},
                            "then": [{"tap": {"id": "a"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok, result.failure
    assert len(driver.actions) == 1


def test_while_condition_with_an_invalid_css_string_fails_the_step() -> None:
    driver = FakeDriver([el("a", "A")])
    driver.invalid_css.add("div[")
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "while bad css",
                "steps": [
                    {
                        "while": {
                            "condition": {"exists": {"css": "div["}},
                            "maxIterations": 2,
                            "steps": [{"tap": {"id": "a"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok is False
    assert result.failure is not None
    assert "while condition: invalid css selector 'div['" in result.failure
    assert driver.actions == []


def test_if_condition_with_an_invalid_css_string_fails_the_step_not_the_else_branch() -> None:
    driver = FakeDriver([el("a", "A")])
    driver.invalid_css.add("div[")
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "if bad css",
                "steps": [
                    {
                        "if": {
                            "condition": {"exists": {"css": "div["}},
                            "then": [{"tap": {"id": "a"}}],
                            "else": [{"tap": {"id": "a"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok is False
    assert result.failure is not None
    assert "invalid css selector 'div['" in result.failure
    assert driver.actions == []


def test_for_each_with_an_invalid_css_string_fails_the_step() -> None:
    driver = FakeDriver([el("a", "A")])
    driver.invalid_css.add("li..row")
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "forEach bad css",
                "steps": [
                    {
                        "forEach": {
                            "sel": {"css": "li..row"},
                            "as": "r",
                            "steps": [{"tap": {"id": "a"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok is False
    assert result.failure is not None
    assert "forEach: invalid css selector 'li..row'" in result.failure
    assert driver.actions == []


class _AppBehindDriver(FakeDriver):
    """A device-group member whose app is behind another: every tree read is refused."""

    def query(self) -> list[base.Element]:
        raise base.AppNotInFront("com.example.a is not in front")


_CONTROL_FLOW_STEPS = {
    "if": {"if": {"condition": {"exists": {"id": "a"}}, "then": [{"tap": {"id": "a"}}]}},
    "while": {
        "while": {
            "condition": {"exists": {"id": "a"}},
            "maxIterations": 2,
            "steps": [{"tap": {"id": "a"}}],
        }
    },
    "forEach": {"forEach": {"sel": {"id": "a"}, "as": "r", "steps": [{"tap": {"id": "a"}}]}},
}


@pytest.mark.parametrize("kind", sorted(_CONTROL_FLOW_STEPS))
def test_control_flow_fails_the_step_when_the_app_is_not_in_front(kind: str) -> None:
    driver = _AppBehindDriver([el("a", "A", ["button"])])
    result = run_scenario(
        driver,
        _scenario({"name": f"{kind} app behind", "steps": [_CONTROL_FLOW_STEPS[kind]]}),
        clock=FakeClock(),
    )
    assert result.ok is False
    assert result.failure is not None
    assert "com.example.a is not in front" in result.failure
    assert driver.actions == []


class _CssReadRefusedDriver(FakeDriver):
    """The tree read answers, but the page read a `css` condition needs is refused."""

    def query_css(self, css: Sequence[str]) -> list[list[base.Element] | base.SelectorError]:
        raise base.AppNotInFront("com.example.a is not in front")


def test_if_fails_the_step_when_the_css_read_of_its_condition_is_refused() -> None:
    driver = _CssReadRefusedDriver([el("a", "A", ["button"])])
    result = run_scenario(
        driver,
        _scenario(
            {
                "name": "if css read refused",
                "steps": [
                    {
                        "if": {
                            "condition": {"exists": {"css": ".row"}},
                            "then": [{"tap": {"id": "a"}}],
                        }
                    }
                ],
            }
        ),
        clock=FakeClock(),
    )
    assert result.ok is False
    assert result.failure is not None
    assert "if condition: com.example.a is not in front" in result.failure
    assert driver.actions == []
