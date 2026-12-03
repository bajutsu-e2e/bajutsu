"""The native emitters write a labeled web-only TODO for a `css` selector (BE-0542)."""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.codegen import uiautomator as ua_codegen
from bajutsu.codegen import xcuitest as xc_codegen
from bajutsu.common.scenario import Scenario, Step

_TODO = '// TODO: css(selector: "{}") — web-only; not generated'


def _render(gen: str, sc: Scenario) -> str:
    if gen == "xcuitest":
        return xc_codegen.to_xcuitest([sc], "T")
    return ua_codegen.to_uiautomator([sc], "T", "com.example")


@pytest.mark.parametrize("gen", ["xcuitest", "uiautomator"])
def test_a_step_with_css_becomes_a_todo(gen: str) -> None:
    sc = Scenario.model_validate({"name": "n", "steps": [{"tap": {"css": "#go"}}]})
    assert _TODO.format("#go") in _render(gen, sc)


@pytest.mark.parametrize("gen", ["xcuitest", "uiautomator"])
@pytest.mark.parametrize(
    "assertion",
    [
        {"exists": {"sel": {"css": ".x"}, "negate": True}},
        {"count": {"sel": {"css": ".x"}, "equals": 0}},
    ],
)
def test_an_expect_with_css_becomes_a_todo_not_a_vacuous_assertion(
    gen: str, assertion: dict[str, Any]
) -> None:
    sc = Scenario.model_validate(
        {"name": "n", "steps": [{"tap": {"id": "a"}}], "expect": [assertion]}
    )
    out = _render(gen, sc)
    assert _TODO.format(".x") in out
    assert "UNSUPPORTED_SELECTOR" not in out


@pytest.mark.parametrize("emit_step", [xc_codegen._emit_step, ua_codegen._emit_step])
def test_a_mixed_assert_step_keeps_its_checkable_assertions(emit_step: Any) -> None:
    step = Step.model_validate(
        {"assert": [{"exists": {"id": "a"}}, {"exists": {"sel": {"css": ".x"}}}]}
    )
    lines = emit_step(step)
    assert len(lines) == 2
    assert '// TODO: css(selector: ".x")' in lines[1]
    assert "TODO" not in lines[0]
