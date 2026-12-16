"""The audit itself: grade a scenario's selectors, diff a repeat run, and mine run history."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from pydantic import BaseModel

from bajutsu.common.devices import os as device_os
from bajutsu.common.devices.os import DeviceOS
from bajutsu.common.drivers import base
from bajutsu.common.scenario import (
    Assertion,
    CycleSettle,
    ElementSelector,
    Gone,
    RenderSettle,
    Scenario,
    Selector,
    Sleep,
    Step,
    Wait,
    screen_entries,
)

from .audit_report import AuditReport
from .finding import Finding
from .longitudinal_report import LongitudinalReport
from .repeat_report import RepeatReport
from .scenario_history import ScenarioHistory

if TYPE_CHECKING:
    from bajutsu.common.orchestrator import RunResult

# `until` conditions that wait for no concrete element / event — best-effort settles, not a
# condition the run can prove was met, so they are a determinism risk worth surfacing.
_LOOSE_UNTIL = {"screenChanged", "settled"}

# Total fixed `sleep` time above which a scenario stops grading Stable: a few short pauses for
# genuinely unobservable delays are tolerable, but past this the scenario leans on wall-clock time.
_FIXED_SLEEP_MODERATE_S = 10.0


def _tier(sel: base.Selector) -> str:
    """Place a selector on the stability ladder by its strongest field."""
    # A `css` selector is the BE-0525 escape hatch: it names page structure, not a stable id.
    if "css" in sel:
        return "fragile"
    if "index" in sel:  # nth-of-many: a flaky last resort, even alongside an id / idMatches
        return "fragile"
    if "id" in sel or "idMatches" in sel:
        return "stable"
    return "moderate"  # label / labelMatches / traits / value / within


def _with_nested(where: str, sel: base.Selector) -> Iterator[tuple[str, base.Selector]]:
    """Yield a selector and, recursively, any `within` scope it nests (each graded on its own)."""
    yield where, sel
    inner = sel.get("within")
    if isinstance(inner, dict):
        yield from _with_nested(f"{where} within", inner)


def _describe(sel: base.Selector) -> str:
    # The `within` scope is graded separately, so don't repeat its dict in this selector's text.
    fields: Mapping[str, object] = sel
    return ", ".join(f"{key}={value!r}" for key, value in fields.items() if key != "within")


def _assertion_selectors(a: Assertion) -> Iterator[tuple[str, base.Selector]]:
    """Every UI selector an assertion addresses (request / visual have none)."""
    if a.exists is not None:
        yield "expect: exists", a.exists.sel.as_selector()
    if a.value is not None:
        yield "expect: value", a.value.sel.as_selector()
    if a.label is not None:
        yield "expect: label", a.label.sel.as_selector()
    if a.attribute is not None:
        yield "expect: attribute", a.attribute.sel.as_selector()
    if a.count is not None:
        yield "expect: count", a.count.sel.as_selector()
    if a.enabled is not None:
        yield "expect: enabled", a.enabled.as_selector()
    if a.disabled is not None:
        yield "expect: disabled", a.disabled.as_selector()
    if a.selected is not None:
        yield "expect: selected", a.selected.as_selector()


# One branch per selector-bearing scenario step kind: the count tracks the schema's size, not tangled
# logic, and a split would leave no single place a new step kind clearly belongs (BE-0386).
def _step_selectors(step: Step) -> Iterator[tuple[str, base.Selector]]:  # noqa: C901
    """Every selector a step addresses, recursing into control-flow steps.

    Action fields are enumerated by hand (not derived from the Step model), so a new
    selector-bearing action must be added here too, or it escapes the audit.
    """
    if step.tap is not None:
        yield "tap", step.tap.as_selector()
    if step.double_tap is not None:
        yield "doubleTap", step.double_tap.as_selector()
    if step.long_press is not None:
        yield "longPress", step.long_press.sel.as_selector()
    if step.type is not None and step.type.into is not None:
        yield "type", step.type.into.as_selector()
    if step.swipe is not None and step.swipe.on is not None:
        yield "swipe", step.swipe.on.as_selector()
    if step.pinch is not None:
        yield "pinch", step.pinch.sel.as_selector()
    if step.rotate is not None:
        yield "rotate", step.rotate.sel.as_selector()
    if step.drag is not None:
        yield "drag", step.drag.on.as_selector()
    if step.scroll is not None:
        yield "scroll", step.scroll.to.as_selector()
        if step.scroll.within is not None:
            yield "scroll", step.scroll.within.as_selector()
    if step.wait is not None:
        if step.wait.for_ is not None:
            yield "wait", step.wait.for_.as_selector()
        elif isinstance(step.wait.until, Gone):
            yield "wait", step.wait.until.gone.as_selector()
    if step.extract is not None:
        for ex in step.extract.values():
            yield "extract", ex.sel.as_selector()
    for a in step.assert_ or []:
        yield from _assertion_selectors(a)
    yield from _nested_step_selectors(step)


def _nested_step_selectors(step: Step) -> Iterator[tuple[str, base.Selector]]:
    """Selectors inside a step's own nested step list (`if` / `forEach` / `while` / `group` / `parallel`).

    Split from `_step_selectors` to keep that function's branch count under the lint limit —
    `group` is compile-time-only, like `use` (BE-0030), and gone by the time a scenario reaches
    here through `load_expanded_scenarios`. This branch covers `load_scenario_file`'s
    pre-expansion callers (the editor's live-content audit), so a `group`-wrapped selector still
    counts.
    """
    if step.if_ is not None:
        yield from _assertion_selectors(step.if_.condition)
        for nested in (*step.if_.then, *(step.if_.else_ or [])):
            yield from _step_selectors(nested)
    if step.for_each is not None:
        yield "forEach", step.for_each.sel.as_selector()
        for nested in step.for_each.steps:
            yield from _step_selectors(nested)
    if step.while_ is not None:
        yield from _assertion_selectors(step.while_.condition)
        for nested in step.while_.steps:
            yield from _step_selectors(nested)
    if step.group is not None:
        for nested in step.group.steps:
            yield from _step_selectors(nested)
    if step.parallel is not None:
        for nested in step.parallel.steps:
            yield from _step_selectors(nested)


def _phased_steps(scenario: Scenario) -> Iterator[tuple[str, Step]]:
    """Each top-level step of the scenario with the list it was written in, in execution order.

    Lists the phases explicitly rather than walking the model tree: a nested step is reached through
    its parent's own recursion (`_step_selectors` / `_step_findings`), so a tree walk that descended
    past a matched `Step` would yield it twice. Does not reach an `interrupts` condition, nor a
    `web` / `app` / target-group body, which those recursions have no branch for.
    """
    phases = [("setup", scenario.setup), ("steps", scenario.steps)]
    phases.extend(("cleanup", rule.steps) for rule in scenario.cleanup)
    phases.extend(("interrupts", entry.steps) for entry in screen_entries(scenario.interrupts))
    for phase, steps in phases:
        for step in steps:
            yield phase, step


def _in_phase(phase: str, where: str) -> str:
    """Label a location with its step list; `steps` stays bare so main-list findings read as before."""
    return where if phase == "steps" else f"{phase}: {where}"


def _phase_of_written(scenario: Scenario) -> dict[int, str]:
    """Map each `Sleep` / `Wait` the step lists contain to the list it was written in, by identity.

    `_written(scenario, ...)` walks the whole model tree and cannot say which list a match came from;
    a match missing here sits outside the four lists and keeps a bare location.
    """
    return {
        id(m): phase
        for phase, step in _phased_steps(scenario)
        for model in (Sleep, Wait)
        for m in _written(step, model)
    }


def _labelled(finding: Finding, phase: str) -> Finding:
    return replace(finding, where=_in_phase(phase, finding.where))


def _located_selectors(scenario: Scenario) -> Iterator[tuple[str, base.Selector]]:
    """Every selector the scenario addresses, each followed by the selectors nested in its `within` scope.

    Covers `setup`, `steps`, each `cleanup` rule, each `interrupts` entry's recovery steps, and
    scenario-level assertions; a location outside `steps` carries its list as a prefix. It does not
    reach an `interrupts` condition, nor a `web` / `app` / target-group body. The single lazy walk the
    determinism audit, the coverage map (BE-0050) and impact analysis (BE-0321) consume, so a new
    selector source is added in one place and they never diverge.
    """
    for phase, step in _phased_steps(scenario):
        for where, sel in _step_selectors(step):
            yield from _with_nested(_in_phase(phase, where), sel)
    for a in scenario.expect:
        for where, sel in _assertion_selectors(a):
            yield from _with_nested(where, sel)


def _selector_ids(sel: base.Selector) -> Iterator[str]:
    """The stable id(s) one selector references (`id` / `idMatches`).

    `id` / `idMatches` may each be a list of OR candidates (BE-0221) — the same logical id in each
    platform's spelling. Consumers bucket by `namespace_of` (splits on `.`), so only the primary
    (SPEC, dotted) candidate is the referenced id; a platform's underscore alternate (`stable_row_1`)
    has no `.` and would otherwise register as a spurious off-namespace id.
    """
    if "id" in sel:
        yield base.id_candidates(sel["id"])[0]
    if "idMatches" in sel:
        yield base.id_candidates(sel["idMatches"])[0]


def _selector_match_ids(sel: base.Selector) -> Iterator[str]:
    """Every literal id spelling one selector references — **all** `id` OR-candidates, no `idMatches`.

    The string-matching counterpart of `_selector_ids`, for test impact analysis (BE-0321), which
    substring-matches these against app source rather than bucketing by `namespace_of`. Two differences
    follow from that: every BE-0221 candidate is yielded, not just the canonical dotted one, because a
    change to any platform's spelling (`login.button` *or* `login_button`) must be matched; and
    `idMatches` is dropped, because a regex is a pattern, not a literal that appears verbatim in source
    (mirroring the endpoint side dropping `urlMatches` / `pathMatches`).
    """
    if "id" in sel:
        yield from base.id_candidates(sel["id"])


def step_matchable_ids(step: Step) -> set[str]:
    """Every literal id spelling one step references (all candidates, no `idMatches`), for BE-0321.

    Covers the step's nested control flow and `within` scopes. Impact analysis inverts these into a
    literal → step index and substring-matches each against a diff. Pure.
    """
    return {
        rid
        for where, sel in _step_selectors(step)
        for _, scoped in _with_nested(where, sel)
        for rid in _selector_match_ids(scoped)
    }


def assertion_matchable_ids(assertion: Assertion) -> set[str]:
    """Every literal id spelling one assertion references (all candidates, no `idMatches`), for BE-0321."""
    return {
        rid
        for where, sel in _assertion_selectors(assertion)
        for _, scoped in _with_nested(where, sel)
        for rid in _selector_match_ids(scoped)
    }


def scenario_matchable_ids(scenario: Scenario) -> set[str]:
    """Every literal id spelling a scenario references (all candidates, no `idMatches`), for BE-0321.

    The scenario-wide counterpart of `step_matchable_ids`, covering steps, nested control flow,
    `within` scopes, and scenario-level assertions. Pure.
    """
    return {rid for _, sel in _located_selectors(scenario) for rid in _selector_match_ids(sel)}


def referenced_ids(scenario: Scenario) -> set[str]:
    """The stable ids (`id` / `idMatches`) a scenario statically references.

    Covers steps, nested control flow, `within` scopes, and assertions. The coverage map (BE-0050)
    measures these against an app's declared `idNamespaces`. Pure: no device, no model, no side
    effects.
    """
    return {rid for _, sel in _located_selectors(scenario) for rid in _selector_ids(sel)}


def _step_findings(step: Step) -> Iterator[Finding]:
    """Non-selector determinism risks in a step (coordinate gestures, over-loose waits)."""
    if step.swipe is not None and step.swipe.from_ is not None:
        yield Finding(
            "swipe",
            "coordinate-gesture",
            "swipes by raw coordinates ({from,to}); prefer {on,direction} on a stable id",
        )
    if (
        step.wait is not None
        and isinstance(step.wait.until, str)
        and step.wait.until in _LOOSE_UNTIL
    ):
        yield Finding(
            "wait",
            "loose-wait",
            f"waits on {step.wait.until!r} (no concrete element/condition); prefer wait `for` an id",
        )
    if step.if_ is not None:
        for nested in (*step.if_.then, *(step.if_.else_ or [])):
            yield from _step_findings(nested)
    loop = step.for_each or step.while_
    if loop is not None:
        for nested in loop.steps:
            yield from _step_findings(nested)
    if step.group is not None:
        for nested in step.group.steps:
            yield from _step_findings(nested)
    if step.parallel is not None:
        for nested in step.parallel.steps:
            yield from _step_findings(nested)


def _written[M: BaseModel](node: object, model: type[M]) -> Iterator[M]:
    """Every *model* written anywhere in a scenario, nested blocks included.

    Covers `setup`, `steps`, `cleanup`, `interrupts`, and the insides of `if` / `forEach` / `group` /
    `web` / `app`, by walking the model tree rather than naming each container, so a new nesting
    construct cannot hide a fixed pause from the audit. A match is yielded and not descended into, so
    pass a model that does not nest itself (`Sleep`, `Wait`); `Step` nests, which is why the step walk
    uses `_phased_steps` instead.
    """
    if isinstance(node, model):
        yield node
    elif isinstance(node, BaseModel):
        for name in type(node).model_fields:
            yield from _written(getattr(node, name), model)
    elif isinstance(node, list | tuple):
        for item in node:
            yield from _written(item, model)
    elif isinstance(node, dict):
        for item in node.values():
            yield from _written(item, model)


def _css_selectors(node: object, where: str) -> Iterator[tuple[str, str]]:
    """Every `css` string an `ElementSelector` carries anywhere in *node*, with a field path (BE-0542).

    Walks the typed models, so a `css` key inside a free-form matcher body is not mistaken for a
    selector. Reaches the positions `_located_selectors` does not (`web` / `app` blocks, an interrupt
    condition, `visual` element and masks, the remaining actions), and feeds only the
    `css-selector` finding and count, never the stability grade or the coverage map.
    """
    if isinstance(node, ElementSelector):
        if node.css is not None:
            yield where, node.css
    elif isinstance(node, BaseModel):
        for name in type(node).model_fields:
            child = getattr(node, name)
            yield from _css_selectors(child, f"{where}.{name}" if where else name)
    elif isinstance(node, list | tuple):
        for item in node:
            yield from _css_selectors(item, where)
    elif isinstance(node, dict):  # `extract` maps a name to its selector
        for item in node.values():
            yield from _css_selectors(item, where)


def _css_findings(scenario: Scenario) -> list[Finding]:
    """One `css-selector` finding per `css` selector anywhere in the scenario (BE-0542).

    The graded walk skips some positions (an interrupt condition, `web` / `app` bodies, the remaining
    actions), so it cannot say which occurrence is which. The typed walk reaches every `ElementSelector`, the graded walk's
    positions included, so it alone reports and counts them: no cancelling of one walk against the
    other, and no occurrence reported twice or not at all.
    """
    return [
        _selector_finding(where, {"css": css}, "fragile")
        for where, css in _css_selectors(scenario, "")
    ]


def _tag_selectors(node: object, where: str) -> Iterator[tuple[str, str]]:
    """Every `tag` any `Selector` carries anywhere in *node*, `within` chains included (BE-0577).

    The typed walk the `tag-selector` finding and count come from, as `_css_selectors` is for `css`.
    It also reaches a selector that holds `id` too, which grades stable: the docs name `id` as the
    preferred field, so a team can still count what leans on a tag.
    """
    if isinstance(node, Selector):
        if node.tag is not None:
            yield where, node.tag
        if node.within is not None:
            yield from _tag_selectors(node.within, f"{where} within")
    elif isinstance(node, BaseModel):
        for name in type(node).model_fields:
            child = getattr(node, name)
            yield from _tag_selectors(child, f"{where}.{name}" if where else name)
    elif isinstance(node, list | tuple):
        for item in node:
            yield from _tag_selectors(item, where)
    elif isinstance(node, dict):
        for item in node.values():
            yield from _tag_selectors(item, where)


def _tag_findings(scenario: Scenario) -> list[Finding]:
    """One `tag-selector` finding per `tag` selector anywhere in the scenario (BE-0577)."""
    return [
        Finding(
            where,
            "tag-selector",
            f"tag={tag!r} addresses an element by its HTML tag name (prefer an id; use a tag to"
            " narrow an element or to reach one that has none)",
        )
        for where, tag in _tag_selectors(scenario, "")
    ]


def _render_wait_finding(params: RenderSettle, from_target: bool) -> Finding:
    source = "" if from_target else " (schema defaults: no target resolved)"
    return Finding(
        "wait",
        "render-wait",
        f"waits on 'renderSettled' with cellSize {params.cell_size}, tolerance {params.tolerance}, "
        f"onsetArea {params.onset_area:g}, quietArea {params.quiet_area:g}, "
        f"quietWindow {params.quiet_window:g}s, minSamples {params.min_samples}{source}; "
        f"its onset cap of {params.onset_timeout:g}s counts as a bounded pause",
    )


def _cycle_settle_finding(until: str, params: CycleSettle, from_target: bool) -> Finding:
    source = "" if from_target else " (schema defaults: no target resolved)"
    accepts = (
        "accepts a repeating screen"
        if params.enabled
        else "does not accept a repeating screen (cycleSettle disabled)"
    )
    return Finding(
        "wait",
        "cycle-settle",
        f"waits on '{until}', which {accepts}: window {params.window:g}s, "
        f"minRecurrences {params.min_recurrences}, maxStates {params.max_states}{source}",
    )


def _sleep_finding(sleep: Sleep) -> Finding:
    return Finding(
        "sleep",
        "fixed-sleep",
        f"pauses a fixed {sleep.seconds:g}s ({sleep.reason}); "
        "replace with a `wait` once a condition can observe it",
    )


def _selector_finding(where: str, sel: base.Selector, tier: str) -> Finding:
    if "css" in sel:
        return Finding(
            where,
            "css-selector",
            f"{_describe(sel)} is a css selector (a last-resort escape hatch; prefer an id)",
        )
    if tier == "fragile":
        return Finding(
            where, "fragile-selector", f"{_describe(sel)} relies on index (a flaky last resort)"
        )
    return Finding(where, "moderate-selector", f"{_describe(sel)} is auxiliary; prefer a unique id")


def audit_scenario(
    scenario: Scenario,
    render_settle: RenderSettle | None = None,
    cycle_settle: CycleSettle | None = None,
) -> AuditReport:
    """Grade one scenario's determinism, statically. Pure: no device, no model, no side effects.

    Args:
        scenario: The scenario to grade.
        render_settle: The resolved target's `renderSettle`, whose effective values the
            `render-wait` findings and the fixed-pause total use (BE-0547). None, for a caller with
            no target, reads the schema defaults and says so in each finding.
        cycle_settle: The resolved target's `cycleSettle` for the `cycle-settle` findings
            (BE-0562), with the same meaning for None.
    """
    # A `within` scope is itself resolved at runtime, so grade nested selectors too — a fragile
    # `within` (e.g. by index) is a determinism risk that would otherwise slip through. The walk
    # (step lists + assertions, each with its nested scopes) is shared with the coverage map.
    located = list(_located_selectors(scenario))
    # Grade each selector once, then derive both the counts and the findings from that.
    graded = [(where, sel, _tier(sel)) for where, sel in located]
    tiers = Counter(tier for _, _, tier in graded)
    gesture_findings = [
        replace(f, where=_in_phase(phase, f.where))
        for phase, step in _phased_steps(scenario)
        for f in _step_findings(step)
    ]
    # Counted per written `sleep`, not per execution: a static audit cannot know how often a
    # `forEach` body runs or which `if` branch is taken, and each written pause is one a reviewer
    # has to justify either way.
    sleeps = list(_written(scenario, Sleep))
    waits = list(_written(scenario, Wait))
    phase_of = _phase_of_written(scenario)
    render_waits = [w for w in waits if w.until == "renderSettled"]
    params = render_settle or RenderSettle()
    css_found = _css_findings(scenario)
    tag_found = _tag_findings(scenario)
    findings = [
        *(
            _selector_finding(w, sel, tier)
            for w, sel, tier in graded
            # A css selector is reported by `_css_findings`, and a moderate tag selector by
            # `_tag_findings`; a fragile one (a tag beside `index`) keeps its own grade's finding.
            if tier != "stable" and "css" not in sel and not ("tag" in sel and tier == "moderate")
        ),
        *css_found,
        *tag_found,
        *gesture_findings,
        *(_labelled(_sleep_finding(s), phase_of.get(id(s), "steps")) for s in sleeps),
        *(
            _labelled(
                _render_wait_finding(params, render_settle is not None),
                phase_of.get(id(w), "steps"),
            )
            for w in render_waits
        ),
        *(
            _labelled(
                _cycle_settle_finding(
                    str(w.until), cycle_settle or CycleSettle(), cycle_settle is not None
                ),
                phase_of.get(id(w), "steps"),
            )
            for w in waits
            if w.until in ("settled", "renderSettled")
        ),
    ]
    total = len(located)
    # Each `renderSettled` wait can spend its onset cap in full on an action with no visible effect.
    paused = sum(s.seconds for s in sleeps) + len(render_waits) * params.onset_timeout
    grade = _grade(tiers, gesture_findings, paused)
    return AuditReport(
        scenario=scenario.name,
        selectors=total,
        stable=tiers["stable"],
        moderate=tiers["moderate"],
        fragile=tiers["fragile"],
        stability=tiers["stable"] / total if total else 1.0,
        grade=grade,
        findings=findings,
        css=len(css_found),
        tag=len(tag_found),
    )


def _grade(tiers: Counter[str], gesture_findings: list[Finding], sleep_total: float) -> str:
    if tiers["fragile"] or any(f.kind == "coordinate-gesture" for f in gesture_findings):
        return "Fragile"
    if (
        tiers["moderate"]
        or any(f.kind == "loose-wait" for f in gesture_findings)
        or sleep_total > _FIXED_SLEEP_MODERATE_S
    ):
        return "Moderate"
    return "Stable"


def render(report: AuditReport) -> str:
    """Human-readable summary that points at what to harden."""
    stability = (
        "stability: n/a (no selectors)"
        if report.selectors == 0
        else f"stability: {report.stability:.2f} "
        f"({report.stable}/{report.selectors} selectors id-based)"
    )
    lines = [f"scenario: {report.scenario}", f"grade: {report.grade}", stability]
    if report.css:
        lines.append(f"css selectors: {report.css} (escape hatch; retire each with an id)")
    if report.tag:
        lines.append(f"tag selectors: {report.tag} (prefer an id where the element can carry one)")
    lines.extend(f"  {f.where}: {f.detail}" for f in report.findings)
    return "\n".join(lines)


def _verdicts(oks: list[bool]) -> list[str]:
    return ["pass" if o else "fail" for o in oks]


def _step_divergences(results: list[RunResult]) -> list[str]:
    """Which shared step, or step assertion, flips across runs — over the common step prefix."""
    divergences: list[str] = []
    common = min(len(r.steps) for r in results)
    for i in range(common):
        if len({r.steps[i].ok for r in results}) > 1:
            action = results[0].steps[i].action
            divergences.append(
                f"step {i} ({action}) verdict varied: {_verdicts([r.steps[i].ok for r in results])}"
            )
        acounts = {len(r.steps[i].assertion_results) for r in results}
        if len(acounts) == 1:
            for j in range(next(iter(acounts))):
                aoks = [r.steps[i].assertion_results[j].ok for r in results]
                if len(set(aoks)) > 1:
                    kind = results[0].steps[i].assertion_results[j].kind
                    divergences.append(f"step {i} assertion {j} ({kind}) varied: {_verdicts(aoks)}")
        else:
            divergences.append(f"step {i} assertion count varied across runs: {sorted(acounts)}")
    return divergences


def _expect_divergences(results: list[RunResult]) -> list[str]:
    """Which scenario-level `expect` assertion flips across runs, or that their count varied."""
    ecounts = {len(r.expect_results) for r in results}
    if len(ecounts) != 1:
        return [f"expect-assertion count varied across runs: {sorted(ecounts)}"]
    divergences: list[str] = []
    for j in range(next(iter(ecounts))):
        eoks = [r.expect_results[j].ok for r in results]
        if len(set(eoks)) > 1:
            kind = results[0].expect_results[j].kind
            divergences.append(f"expect {j} ({kind}) varied: {_verdicts(eoks)}")
    return divergences


def repeat_diff(results: list[RunResult]) -> RepeatReport:
    """Classify K runs of one scenario as deterministic or flaky by diffing their outcomes.

    Compares the per-step pass/fail, per-assertion pass/fail, and the overall verdict across runs;
    any variation is a divergence. With fewer than two runs there is nothing to compare, so the
    result is trivially deterministic (unproven, not flaky).
    """
    scenario = results[0].scenario if results else ""
    if len(results) < 2:
        return RepeatReport(scenario, len(results), deterministic=True)

    def signature(r: RunResult) -> object:
        return (
            r.ok,
            tuple(
                (s.index, s.action, s.ok, tuple((a.ok, a.kind) for a in s.assertion_results))
                for s in r.steps
            ),
            tuple((a.ok, a.kind) for a in r.expect_results),
        )

    if all(signature(r) == signature(results[0]) for r in results):
        return RepeatReport(scenario, len(results), deterministic=True)

    divergences: list[str] = []
    if len({r.ok for r in results}) > 1:
        divergences.append(f"overall verdict varied: {_verdicts([r.ok for r in results])}")
    if len({len(r.steps) for r in results}) > 1:
        counts = sorted({len(r.steps) for r in results})
        divergences.append(f"step count varied across runs: {counts}")

    # Compare step- and assertion-level pass/fail over the common prefix (a varying step count is
    # already reported above; here we surface *which* shared step or assertion flips).
    divergences.extend(_step_divergences(results))
    divergences.extend(_expect_divergences(results))

    # The signatures differed but none of the above pinpointed it — a step's action name or an
    # assertion kind changed between runs while every verdict and count matched. Still flaky, so
    # report it rather than swallow it. (repeat_diff is pure — there is no evidence to point at.)
    if not divergences:
        divergences.append(
            "run outcomes differed across repeats (a step action or assertion kind changed)"
        )
    return RepeatReport(scenario, len(results), deterministic=False, divergences=divergences)


def render_repeat(report: RepeatReport) -> str:
    """Human-readable repeat-and-diff verdict, pointing at what varied."""
    classification = "deterministic" if report.deterministic else "flaky"
    lines = [f"scenario: {report.scenario}", f"{report.runs} runs: {classification}"]
    lines.extend(f"  {d}" for d in report.divergences)
    return "\n".join(lines)


def longitudinal(manifests: Iterable[Mapping[str, object]]) -> LongitudinalReport:
    """Group accumulated runs by scenario fingerprint and classify each scenario's stability (BE-0049).

    The longitudinal half of the determinism audit. A run stamps one `provenance.scenarioHash` (the
    executed file's content) over its whole `scenarios` list, so each scenario's outcomes are keyed by
    that fingerprint *and* the scenario's name: a verdict that flips at a constant fingerprint is true
    flakiness, while an edited scenario gets a new fingerprint and a fresh group (an edit can't look
    like a flake). The key also carries the parsed device OS (BE-0358), so two runs of one scenario on
    two OS versions form two histories, each classified on its own evidence — a reproducible OS
    difference is a finding about that OS, not a flake. Pure and observational — it reads the identity
    stamp and the recorded per-scenario verdict only, never deciding or changing a verdict.

    Args:
        manifests: Parsed `manifest.json` mappings, in any order. A manifest with no
            `provenance.scenarioHash` (a pre-provenance run) can't be grouped and is counted in
            `skipped` instead of contributing history. A scenario entry whose `device_runtime` is
            missing or unrecognized groups under a distinct unknown-OS key: merging it into a
            version's history would reintroduce the blending this grouping removes, and dropping it
            would lose a run the audit can still classify.

    Returns:
        The per-(fingerprint, scenario, OS) histories, flaky first then by descending run count, plus
        the count of runs skipped for lacking a fingerprint.
    """
    groups: dict[tuple[str, str, DeviceOS | None], list[bool]] = {}
    skipped = 0
    for m in manifests:
        prov = m.get("provenance")
        scenario_hash = prov.get("scenarioHash") if isinstance(prov, dict) else None
        if not isinstance(scenario_hash, str):
            skipped += 1
            continue
        scenarios = m.get("scenarios")
        for s in scenarios if isinstance(scenarios, list) else []:
            name = s.get("scenario") if isinstance(s, dict) else None
            if isinstance(name, str) and name:
                key = (scenario_hash, name, device_os.parse(s.get("device_runtime")))
                groups.setdefault(key, []).append(bool(s.get("ok")))

    histories = [_history(h, name, os, oks) for (h, name, os), oks in groups.items()]
    # Flaky first (the findings to act on), then the most-observed scenarios — both descending. The
    # OS sits ahead of the name so two histories that differ only by it order deterministically
    # rather than by input order.
    histories.sort(
        key=lambda h: (
            h.classification != "flaky",
            -h.runs,
            h.scenario_hash,
            device_os.ordering_key(h.device_os),
            h.name,
        )
    )
    return LongitudinalReport(histories=histories, skipped=skipped)


def classify_stability(passed: int, runs: int) -> str:
    """Classify a scenario's verdict history as `flaky` / `deterministic` / `unproven`.

    The single classification rule shared by the longitudinal audit and the DB-backed cross-run
    flakiness score (BE-0220), so both label identically. A single run proves nothing (mirrors
    repeat-and-diff with K<2): `unproven`, not flaky. With two or more, a mix of pass and fail at
    the *same* fingerprint is true flakiness; an all-pass or all-fail history is `deterministic` (a
    consistent failure is reproducible, not flaky).

    Args:
        passed: Runs in which the scenario passed.
        runs: Total runs observed at one content fingerprint.
    """
    if runs < 2:
        return "unproven"
    if passed and passed < runs:
        return "flaky"
    return "deterministic"


def _history(
    scenario_hash: str, name: str, os: DeviceOS | None, oks: list[bool]
) -> ScenarioHistory:
    """Tally one scenario's verdicts at a fingerprint, on one OS, into a classified history."""
    passed = sum(oks)
    runs = len(oks)
    return ScenarioHistory(
        scenario_hash=scenario_hash,
        name=name,
        device_os=canonical_os(os),
        runs=runs,
        passed=passed,
        failed=runs - passed,
        pass_rate=passed / runs,
        classification=classify_stability(passed, runs),
    )


def canonical_os(os: DeviceOS | None) -> DeviceOS | None:
    """The parsed OS with its raw label replaced by the canonical spelling, for a report entry.

    A group can hold several spellings of one version (`iOS 18.6` and `iOS 18.6.1` are the same OS),
    and the one that survives into the group key is whichever run was read first. Emitting that raw
    label would make `--json` depend on input order for a history that is otherwise identical — the
    same order-dependence the OS component of the sort keys exists to remove.
    """
    return replace(os, label=os.display) if os is not None else None


def unknown_os_note(unknown: int) -> str:
    """The disclosure line both flakiness surfaces print when *unknown* histories have no recorded OS.

    Shared so the file-backed audit and the hosted ranking word it identically (BE-0358). Without it,
    a deployment that started recording the OS mid-history would show its older runs split off under
    the unknown OS with nothing saying why, and a genuine flake spanning that boundary would read as
    two `unproven` histories rather than as one finding. "No *single* OS" rather than "no OS": a run
    whose scenarios spanned two versions lands here too, and did record one per scenario.
    """
    subject = "history" if unknown == 1 else "histories"
    return (
        f"{unknown} {subject} with no single recorded device OS, grouped under "
        f"{device_os.describe(None)} separately from the per-OS ones"
    )


def render_longitudinal(report: LongitudinalReport) -> str:
    """Human-readable longitudinal view: each scenario's OS, classification, and pass rate."""
    if not report.histories:
        body = ["no runs with a scenario fingerprint to analyze"]
    else:
        body = [
            f"{h.name} on {device_os.describe(h.device_os)}: {h.classification} "
            f"({h.passed}/{h.runs} passed, {h.pass_rate:.0%})"
            for h in report.histories
        ]
    if unknown := sum(1 for h in report.histories if h.device_os is None):
        body.append(unknown_os_note(unknown))
    if report.skipped:
        body.append(f"skipped {report.skipped} run(s) with no scenario fingerprint")
    return "\n".join(body)
