"""`tag` in the places a selector sits, driven through `run_scenario` (BE-0577).

The runner reads the tagged layer for the whole run when any selector names a `tag`, so one mode
serves every step; each test would pass vacuously (`negate`, `count: 0`, `gone`) if a place were
left on a plain snapshot, which is why `TagSnapshotMissing` exists and why each negated form is here.
"""

from __future__ import annotations

from typing import Any

import pytest
from _fakes.elements import el

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.scenario import Interrupt, Scenario


def _tagged(
    tag: str, label: str | None = None, frame: Any = (0.0, 0.0, 300.0, 200.0)
) -> base.Element:
    out = el(None, label, frame=frame)
    out["tag"] = tag
    out["tagOnly"] = True
    return out


def _driver() -> FakeDriver:
    d = FakeDriver([el("anchor", "A", frame=(0.0, 0.0, 400.0, 800.0))])
    d.tagged_layer = [
        _tagged("dialog"),
        _tagged("h2", "Confirm", (10.0, 10.0, 100.0, 20.0)),
    ]
    return d


def _run(driver: FakeDriver, steps: list[dict[str, Any]], **extra: Any) -> Any:
    sc = Scenario.model_validate({"name": "n", "steps": steps, **extra})
    return run_scenario(driver, sc)


def test_a_tag_assertion_reads_the_tagged_layer() -> None:
    d = _driver()
    sel = {"tag": "h2", "label": "Confirm", "within": {"tag": "dialog"}}
    assert _run(d, [{"assert": [{"exists": sel}]}]).ok


def test_a_negated_tag_assertion_does_not_pass_vacuously() -> None:
    d = _driver()
    assert not _run(d, [{"assert": [{"exists": {"sel": {"tag": "dialog"}, "negate": True}}]}]).ok
    assert _run(d, [{"assert": [{"exists": {"sel": {"tag": "table"}, "negate": True}}]}]).ok


def test_a_count_assertion_counts_each_element_once() -> None:
    d = _driver()
    assert _run(d, [{"assert": [{"count": {"sel": {"label": "A"}, "equals": 1}}]}]).ok
    assert _run(d, [{"assert": [{"count": {"sel": {"tag": "h2"}, "equals": 1}}]}]).ok


def test_a_tag_selector_in_expect_is_judged() -> None:
    d = _driver()
    assert _run(d, [{"tap": {"id": "anchor"}}], expect=[{"exists": {"tag": "dialog"}}]).ok
    assert not _run(d, [{"tap": {"id": "anchor"}}], expect=[{"exists": {"tag": "nav"}}]).ok


def test_a_tap_resolves_a_tag_selector_through_the_tagged_layer() -> None:
    d = _driver()
    assert _run(d, [{"tap": {"tag": "h2"}}]).ok
    assert [kind for kind, _ in d.actions if kind == "tap"] == ["tap"]


def test_an_ambiguous_tag_fails_the_step() -> None:
    d = _driver()
    d.tagged_layer.append(_tagged("h2", "Other", (10.0, 40.0, 100.0, 20.0)))
    result = _run(d, [{"tap": {"tag": "h2"}}])
    assert not result.ok
    assert "elements matched" in (result.failure or "")


def test_wait_until_gone_passes_once_no_element_has_the_tag() -> None:
    d = _driver()
    assert _run(d, [{"wait": {"until": {"gone": {"tag": "table"}}, "timeout": 1}}]).ok
    assert not _run(d, [{"wait": {"until": {"gone": {"tag": "dialog"}}, "timeout": 0.2}}]).ok


def test_an_if_condition_reads_the_tagged_layer() -> None:
    d = _driver()
    steps = [
        {
            "if": {
                "condition": {"exists": {"tag": "dialog"}},
                "then": [{"tap": {"id": "anchor"}}],
                "else": [{"tap": {"id": "missing"}}],
            }
        }
    ]
    assert _run(d, steps).ok


def test_setup_and_cleanup_phases_read_it_too() -> None:
    d = _driver()
    sc = Scenario.model_validate(
        {
            "name": "n",
            "setup": [{"assert": [{"exists": {"tag": "dialog"}}]}],
            "steps": [{"tap": {"id": "anchor"}}],
            "cleanup": [{"on": "always", "steps": [{"assert": [{"exists": {"tag": "h2"}}]}]}],
        }
    )
    assert run_scenario(d, sc).ok


def test_an_interrupt_condition_with_a_tag_turns_the_mode_on_for_the_run() -> None:
    d = _driver()
    interrupt = Interrupt.model_validate(
        {"condition": {"exists": {"tag": "dialog"}}, "steps": [{"tap": {"id": "anchor"}}]}
    )
    sc = Scenario.model_validate({"name": "n", "steps": [{"tap": {"id": "anchor"}}]})
    run_scenario(d, sc, interrupts=[interrupt])
    assert d.set_tagged_reads(False) is True


def test_a_scenario_without_a_tag_leaves_the_mode_off_and_resets_a_reused_driver() -> None:
    d = _driver()
    d.set_tagged_reads(True)  # a pooled driver that the last scenario left on
    assert _run(d, [{"tap": {"id": "anchor"}}]).ok
    assert d.set_tagged_reads(False) is False
    assert type(d.query()) is list


def test_the_mode_is_on_while_a_tag_scenario_runs() -> None:
    d = _driver()
    assert _run(d, [{"assert": [{"exists": {"tag": "dialog"}}]}]).ok
    assert isinstance(d.query(), base.TaggedElements)


def test_a_driver_without_the_provider_is_left_alone() -> None:
    class Plain(FakeDriver):
        set_tagged_reads = None  # type: ignore[assignment]

    d = Plain([el("anchor", "A")])
    assert _run(d, [{"tap": {"id": "anchor"}}]).ok


@pytest.mark.parametrize("sel", [{"id": "anchor"}, {"label": "A"}])
def test_selectors_without_tag_ignore_the_layer_in_a_tagged_run(sel: dict[str, Any]) -> None:
    d = _driver()
    d.tagged_layer.append(_tagged("div", "A"))
    steps = [{"assert": [{"count": {"sel": sel, "equals": 1}}, {"exists": {"tag": "div"}}]}]
    assert _run(d, steps).ok
