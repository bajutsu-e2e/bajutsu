"""`tag` at the capability gate, the config, the audit, and codegen (BE-0577)."""

from __future__ import annotations

from typing import Any

import pytest
from _fakes.elements import el

from bajutsu.analysis import audit
from bajutsu.codegen import playwright as pw_codegen
from bajutsu.codegen import uiautomator as ua_codegen
from bajutsu.codegen import xcuitest as xc_codegen
from bajutsu.common import backends
from bajutsu.common.capability import capability_preflight
from bajutsu.common.config import load_config, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake.fake_driver import FakeDriver
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.platform_lifecycle.readiness import await_ready
from bajutsu.common.scenario import Scenario, Step


def _scenario(steps: list[dict[str, Any]], **extra: Any) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": steps, **extra})


def _step(raw: dict[str, Any]) -> Step:
    return Step.model_validate(raw)


# --- capability and preflight ---


def test_only_the_web_backend_advertises_tag_selector() -> None:
    for actuator in backends.IMPLEMENTED:
        advertised = base.Capability.TAG_SELECTOR in backends.capabilities_for(actuator)
        assert advertised == (actuator == "playwright"), actuator


def test_preflight_rejects_a_tag_selector_off_the_web_naming_the_step() -> None:
    sc = _scenario([{"tap": {"id": "a"}}, {"tap": {"id": "b", "within": {"tag": "dialog"}}}])
    caps = {base.Capability.QUERY, base.Capability.ELEMENTS}
    reasons = [r for r in capability_preflight.unsupported(sc, caps) if "tagSelector" in r]
    assert len(reasons) == 1 and reasons[0].startswith("step 2:")
    assert capability_preflight.unsupported(sc, {*caps, base.Capability.TAG_SELECTOR}) == []


@pytest.mark.parametrize(
    "extra",
    [
        {"setup": [{"assert": [{"exists": {"tag": "nav"}}]}]},
        {"cleanup": [{"on": "always", "steps": [{"tap": {"tag": "nav"}}]}]},
        {"expect": [{"exists": {"tag": "nav"}}]},
        {"interrupts": [{"condition": {"exists": {"tag": "nav"}}, "steps": []}]},
    ],
)
def test_preflight_reaches_every_phase_expect_and_interrupts(extra: dict[str, Any]) -> None:
    sc = _scenario([{"tap": {"id": "a"}}], **extra)
    assert capability_preflight._tag_selector_locations(sc)


def test_preflight_reaches_an_interrupts_recovery_steps_and_nested_blocks() -> None:
    sc = _scenario(
        [{"if": {"condition": {"exists": {"id": "a"}}, "then": [{"tap": {"tag": "nav"}}]}}]
    )
    assert capability_preflight._tag_selector_locations(sc)


# --- config ---

_SUBJECT = {"web": "{url: 'http://127.0.0.1:1/'", "ios": "{id: com.x", "android": "{id: com.x"}
_START_WHEN = "{exists: {tag: dialog}}"
_INTERRUPTS = "[{condition: {exists: {tag: dialog}}, steps: [{tap: {id: close}}]}]"


def _config(platform: str, *, start_when: str | None = None, interrupts: str | None = None) -> str:
    subject = _SUBJECT[platform] + (f", startWhen: {start_when}" if start_when else "") + "}"
    hooks = f"    hooks: {{interrupts: {interrupts}}}\n" if interrupts else ""
    return f"targets:\n  t:\n    platform: {platform}\n    subject: {subject}\n{hooks}"


@pytest.mark.parametrize("platform", ["ios", "android"])
@pytest.mark.parametrize(
    ("kwargs", "where"),
    [
        ({"start_when": _START_WHEN}, "subject.startWhen"),
        ({"interrupts": _INTERRUPTS}, "hooks.interrupts[0]"),
    ],
)
def test_a_non_web_config_refuses_tag(platform: str, kwargs: dict[str, str], where: str) -> None:
    with pytest.raises(ValueError, match=r"`tag` selector is web-only") as exc:
        load_config(_config(platform, **kwargs))
    assert where in str(exc.value)


def test_a_web_config_accepts_tag_in_start_when_and_interrupts() -> None:
    cfg = load_config(_config("web", start_when=_START_WHEN, interrupts=_INTERRUPTS))
    assert resolve(cfg, "t").start_when == {"tag": "dialog"}


def test_platform_schema_flag_matches_the_backend_capabilities() -> None:
    from bajutsu.common.config.schema.platform.registry import PLATFORM_SCHEMAS

    for platform, actuators in backends.PLATFORMS.items():
        implemented = [a for a in actuators if a in backends.IMPLEMENTED]
        advertised = {
            base.Capability.TAG_SELECTOR in backends.capabilities_for(a) for a in implemented
        }
        assert advertised <= {PLATFORM_SCHEMAS[platform].tag_selector}, platform


def test_start_when_tag_waits_for_the_tagged_layer_and_restores_the_mode() -> None:
    d = FakeDriver([el("a"), el("b")])  # two elements would satisfy the count fallback
    marked = el(None, None)
    marked["tag"], marked["tagOnly"] = "dialog", True
    d.tagged_layer = [marked]
    d.set_tagged_reads(True)  # the scenario's own mode survives a relaunch's readiness wait
    ready = await_ready(d, timeout=1.0, poll_init=0.01, poll_max=0.02, ready_sel={"tag": "dialog"})
    assert ready.ready and ready.signal == "readyWhen"
    assert d.set_tagged_reads(False) is True
    # And with the mode off beforehand, the wait turns it on for itself and restores it.
    ready = await_ready(d, timeout=1.0, poll_init=0.01, poll_max=0.02, ready_sel={"tag": "dialog"})
    assert ready.ready and d.set_tagged_reads(False) is False


def test_start_when_tag_times_out_when_no_element_has_it() -> None:
    d = FakeDriver([el("a"), el("b")])
    result = await_ready(d, timeout=0.2, poll_init=0.01, poll_max=0.02, ready_sel={"tag": "nav"})
    assert not result.ready and result.signal == "timeout"


def test_the_count_fallback_reads_the_page_layer_alone() -> None:
    d = FakeDriver([el("a")])  # one page element: not ready by the count check
    marked = el(None, None)
    marked["tag"], marked["tagOnly"] = "div", True
    d.tagged_layer = [marked]
    d.set_tagged_reads(True)
    result = await_ready(d, timeout=0.2, poll_init=0.01, poll_max=0.02)
    assert not result.ready and result.signal == "timeout"


# --- a tag inside an extract ---

_EXTRACT_TAG = {"tap": {"id": "a"}, "extract": {"title": {"sel": {"tag": "h2"}, "prop": "label"}}}


def test_a_tag_inside_an_extract_turns_the_tagged_mode_on() -> None:
    d = FakeDriver([el("a", "A")])
    marked = el(None, "Title")
    marked["tag"], marked["tagOnly"] = "h2", True
    d.tagged_layer = [marked]
    result = run_scenario(d, _scenario([_EXTRACT_TAG]))
    assert result.ok, result.steps[-1].reason
    assert d.set_tagged_reads(False) is True


def test_preflight_rejects_a_tag_inside_an_extract_off_the_web() -> None:
    sc = _scenario([_EXTRACT_TAG])
    assert capability_preflight._tag_selector_locations(sc)
    caps = {base.Capability.QUERY, base.Capability.ELEMENTS}
    assert any("tagSelector" in r for r in capability_preflight.unsupported(sc, caps))


def test_xcuitest_codegen_writes_a_web_only_todo_on_a_tag_inside_an_extract() -> None:
    [line] = xc_codegen._emit_step(_step(_EXTRACT_TAG))
    assert '// TODO: tag(name: "h2") — web-only; not generated' in line


# --- audit ---


def test_audit_grades_a_tag_moderate_with_traits_and_counts_it() -> None:
    report = audit.audit_scenario(_scenario([{"tap": {"id": "a"}}, {"tap": {"tag": "nav"}}]))
    assert (report.stable, report.moderate, report.fragile) == (1, 1, 0)
    assert report.tag == 1 and report.grade == "Moderate"
    assert [f.kind for f in report.findings] == ["tag-selector"]
    assert "tag selectors: 1" in audit.render(report)


def test_a_tag_beside_an_id_keeps_the_stronger_grade_and_a_tag_beside_index_the_fragile_one() -> (
    None
):
    stable = audit.audit_scenario(_scenario([{"tap": {"id": "a", "tag": "button"}}]))
    assert (stable.stable, stable.tag, stable.grade) == (1, 1, "Stable")
    fragile = audit.audit_scenario(_scenario([{"tap": {"tag": "li", "index": 0}}]))
    assert (fragile.fragile, fragile.tag, fragile.grade) == (1, 1, "Fragile")
    assert {f.kind for f in fragile.findings} == {"fragile-selector", "tag-selector"}


def test_each_tag_occurrence_appears_once_including_within_and_wider_positions() -> None:
    sc = _scenario(
        [{"assert": [{"exists": {"tag": "h2", "within": {"tag": "dialog"}}}]}],
        setup=[{"tap": {"tag": "nav"}}],
    )
    report = audit.audit_scenario(sc)
    assert report.tag == 3
    assert sum(f.kind == "tag-selector" for f in report.findings) == 3


def test_audit_reports_no_tag_line_without_tag() -> None:
    report = audit.audit_scenario(_scenario([{"tap": {"id": "a"}}]))
    assert report.tag == 0 and "tag selectors" not in audit.render(report)


# --- code generation ---


@pytest.mark.parametrize(
    ("sel", "locator"),
    [
        ({"tag": "dialog"}, "page.locator('dialog').filter({ visible: true })"),
        (
            {"tag": "button", "id": "ok"},
            "page.locator('button[data-testid=\"ok\"]').filter({ visible: true })",
        ),
        ({"tag": "li", "index": 1}, "page.locator('li').filter({ visible: true }).nth(1)"),
    ],
)
def test_playwright_codegen_renders_a_tag_as_a_css_locator(
    sel: dict[str, Any], locator: str
) -> None:
    assert pw_codegen._emit_step(_step({"tap": sel})) == [f"await {locator}.click();"]


@pytest.mark.parametrize(
    "sel", [{"tag": "h2", "label": "Confirm"}, {"tag": "h2", "within": {"tag": "dialog"}}]
)
def test_playwright_codegen_writes_a_labeled_todo_without_a_locator_form(
    sel: dict[str, Any],
) -> None:
    [line] = pw_codegen._emit_step(_step({"tap": sel}))
    assert line.startswith("// TODO: unsupported selector")
    assert "'tag'" in line or "'within'" in line


@pytest.mark.parametrize("emit_step", [xc_codegen._emit_step, ua_codegen._emit_step])
@pytest.mark.parametrize(
    "raw",
    [
        {"tap": {"tag": "nav"}},
        {"tap": {"id": "a", "within": {"tag": "nav"}}},
        {"assert": [{"exists": {"tag": "nav"}}]},
    ],
)
def test_native_codegen_writes_a_web_only_todo_on_tag(emit_step: Any, raw: dict[str, Any]) -> None:
    [line] = emit_step(_step(raw))
    assert '// TODO: tag(name: "nav") — web-only; not generated' in line
