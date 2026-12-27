"""capturePolicy firing and `extract` — deciding which evidence a step records, and pulling
element properties into runtime vars.*."""

from __future__ import annotations

import fnmatch
from collections.abc import Mapping

from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.css_target import resolve_element
from bajutsu.common.scenario import CaptureRule, Extract, Scenario, Selector, Step
from bajutsu.common.scenario.step_walk import nested_steps

# Scenario-wide interval recordings, in canonical order. These are heavy, so they are opt-in
# (BE-0028): recorded only when a scenario actually requests the kind (see requested_intervals).
_SCENARIO_INTERVALS = ("video", "webcam", "deviceLog", "appTrace")

_DSL_ACTION = {
    "long_press": "longPress",
    "double_tap": "doubleTap",
    "assert_": "assert",
    "handle_system_alert": "handleSystemAlert",
}


def _primary_selector(step: Step) -> Selector | None:
    if step.tap is not None:
        return step.tap
    if step.double_tap is not None:
        return step.double_tap
    if step.long_press is not None:
        return step.long_press.sel
    if step.type is not None:
        return step.type.into
    if step.swipe is not None:
        return step.swipe.on
    if step.pinch is not None:
        return step.pinch.sel
    if step.rotate is not None:
        return step.rotate.sel
    if step.scroll is not None:
        return step.scroll.to
    if step.handle_system_alert is not None:
        return step.handle_system_alert.sel
    return None


def _rule_fires(
    rule: CaptureRule, kind: str, primary_id: str | None, screen_changed: bool, ok: bool
) -> bool:
    trigger = rule.on
    if trigger.action is not None:
        if trigger.action != _DSL_ACTION.get(kind, kind):
            return False
        if trigger.id_matches is not None:
            return primary_id is not None and fnmatch.fnmatchcase(primary_id, trigger.id_matches)
        return True
    if trigger.event == "screenChanged":
        return screen_changed
    if trigger.result == "failure":
        return not ok
    return False


def _dedupe(tokens: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for token in tokens:
        if token not in seen:
            seen.add(token)
            out.append(token)
    return out


def _kind_of(token: str) -> str:
    return token.partition(".")[0]


CssReads = dict[str, "list[base.Element] | base.SelectorError"]


def _extract_matches(
    driver: base.Driver | None,
    elements: list[base.Element],
    sel: base.Selector,
    reads: CssReads | None = None,
) -> list[base.Element]:
    """The elements an extract selector matches in this read: the page's for `css` (BE-0542).

    A string the browser rejects reads as no match here: the settle poll only needs a stable key,
    and `_run_extract` reports the syntax error once the read has settled. `reads` keeps what the
    page said for each string, so the settled read's own value is what gets bound.
    """
    if "css" not in sel:
        return base.find_all(elements, sel)
    if driver is None:
        raise RuntimeError(f"css extract {sel['css']!r} reached the settle poll without a driver")
    (got,) = driver.query_css([sel["css"]])
    if reads is not None:
        reads[sel["css"]] = got
    return [] if isinstance(got, base.SelectorError) else got


def _extract_stable_key(
    elements: list[base.Element],
    extracts: Mapping[str, Extract],
    driver: base.Driver | None = None,
    css_reads: CssReads | None = None,
) -> tuple[object, ...]:
    """A settle projection for `extract`: whole-screen layout plus each target's read property.

    Two halves. The **layout** half is the driver-side settle projection (`_stable_key` in
    `coordinate_tree.py`): every element's identifier and frame, sorted — a whole-screen resolve
    stability check that a text-only animation (which does not move layout) leaves quiet. The
    **target** half carries, per extract, only the property that extract copies out (`ext.prop`) on
    the element its selector resolves to — scoped to the target, so an `extract` polls until *the
    value it actually reads* stops changing, not until every live-updating label elsewhere on the
    screen (a timer, a "Loading…" animation) happens to be quiet, which would burn the whole deadline
    on every extract step on such a screen (BE-0299 Unit 3).

    When a target does not resolve to exactly one element — a screen still mid-transition — the target
    half falls back to the whole-screen projection of that property, so the settle keeps polling until
    the selector resolves uniquely rather than reading a half-rendered screen. Both halves are sorted
    and every value is coerced with `or ""`, so the key is a function of the element *set* (not the
    order the driver returned it in) and an optional field reported as `None` on one read and `""` on
    the next does not look changed; a genuine `None → real value` change still differs.
    """
    layout = tuple(sorted((e["identifier"] or "", e["frame"]) for e in base.page_layer(elements)))
    targets: list[tuple[str, tuple[str, ...]]] = []
    for name, ext in sorted(extracts.items()):
        matched = _extract_matches(driver, elements, ext.sel.as_selector(), css_reads)
        projected: tuple[str, ...]
        if len(matched) == 1:
            projected = (matched[0].get(ext.prop) or "",)
        else:  # not uniquely resolvable yet: keep polling on the whole-screen prop until it is
            projected = tuple(sorted((e.get(ext.prop) or "") for e in elements))
        targets.append((name, projected))
    return (layout, tuple(targets))


def _run_extract(
    elements: list[base.Element],
    extracts: Mapping[str, Extract],
    live_bindings: dict[str, str],
    driver: base.Driver | None = None,
    css_reads: CssReads | None = None,
) -> tuple[bool, str]:
    """Resolve each extract selector and store the property value in live_bindings.

    A `css` selector binds from `css_reads`, the page read the settle poll agreed on, so the value
    is the settled one and not a later read; with no read for it, the driver is asked afresh.
    """
    for name, ext in extracts.items():
        try:
            sel = ext.sel.as_selector()
            if "css" in sel:
                got = (css_reads or {}).get(sel["css"])
                if got is None:
                    if driver is None:
                        raise RuntimeError(
                            f"css extract {sel['css']!r} reached the runner without a driver"
                        )
                    el = resolve_element(driver, sel, elements)
                elif isinstance(got, base.SelectorError):
                    raise got
                else:
                    el = base.only_css_match(got, sel["css"])
            else:
                el = base.resolve_unique(elements, sel)
        except base.SelectorError as e:
            return False, f"extract '{name}': {e}"
        raw: str | None = el.get(ext.prop)
        if raw is None:
            return False, f"extract '{name}': {ext.prop} is None on the matched element"
        live_bindings[f"vars.{name}"] = str(raw)
    return True, ""


def requested_intervals(scenario: Scenario, config_capture: list[str] | None = None) -> list[str]:
    """The scenario-wide interval kinds (video / deviceLog / appTrace) the scenario actually
    asks for — via a `capturePolicy` rule, any step's inline `capture` (every nested body
    `nested_steps` walks, and an interrupt entry's `steps`), or
    the config's `defaults.capture` baseline (`config_capture`, BE-0028's third source). Empty by
    default, so a scenario that requests no heavy capture records none.

    "Any step" spans the `setup` / `cleanup` lifecycle phases as well as `steps` (BE-0392). An
    interval kind is opened once for the whole scenario and split back out of the per-step list
    downstream, so a hook step naming one and not seen here records nothing at all — and appends no
    `SkippedCapture` either, leaving the gap undisclosed (the opposite of BE-0020)."""
    requested = {_kind_of(token) for rule in scenario.capture_policy for token in rule.capture}
    phase_steps = [
        *scenario.setup,
        *scenario.steps,
        *(s for rule in scenario.cleanup for s in rule.steps),
        *(s for entry in scenario.screens for s in entry.steps),
    ]
    requested.update(
        _kind_of(token) for step in nested_steps(phase_steps) for token in (step.capture or [])
    )
    requested.update(_kind_of(token) for token in (config_capture or []))
    return [kind for kind in _SCENARIO_INTERVALS if kind in requested]


def _collect_captures(
    scenario: Scenario,
    step: Step,
    kind: str,
    ok: bool,
    screen_changed: bool,
    config_capture: list[str] | None = None,
) -> list[str]:
    """Post-step capture kinds for this step: `elements`, then inline `capture`, any matching
    capturePolicy rules, and the config's `defaults.capture` baseline (`config_capture`) — a
    guarantee applied to every step regardless of trigger, unlike the other two sources.

    `elements` leads the list because every step records the post-action tree whether or not
    anything asked — the pre-step baseline writes no tree of its own (BE-0407), so this is the
    step's only one, into `elements.json`'s one fixed filename: after any step that acts, the
    recorded tree describes the screen the action produced — the screen the step's `after.png`
    shows, which viewers draw element frames onto.

    The screenshot half of that pair is *not* here. `_handle_action` starts it directly, right after
    the step's action and ahead of anything that could read the tree, so the image is taken as close
    to the action as the backend allows (`loop.py`). On a backend that overlaps the shot with that
    read (BE-0407 Unit 2) neither their order nor their separation is fixed — the tree still costs
    whatever the post-step read costs. `_handle_action` then drops any `screenshot.after` from this
    list, which is why a scenario's own `screenshot` spelling normalizes to that token below rather
    than shooting again.
    `screenshot.before` is dropped for a different reason: the pre-step baseline already wrote that
    file, so re-taking it post-step would mislabel a post-action pixel as `before.png`. Interval
    kinds (`video` / `deviceLog` / `appTrace`) are left in; the caller splits those out separately.
    """
    fired: list[str] = [
        "elements",
        *(step.capture or []),
        *(config_capture or []),
    ]
    primary = _primary_selector(step)
    primary_id = primary.first_id() if primary is not None else None
    for rule in scenario.capture_policy:
        if _rule_fires(rule, kind, primary_id, screen_changed, ok):
            fired.extend(rule.capture)
    # A bare `screenshot` names the file `screenshot.after` does, and every `elements.<modifier>`
    # names the one bare `elements` does (`evidence.capture` defaults the screenshot modifier to
    # `after` and ignores it entirely for `elements`) — and `_dedupe` compares whole tokens, so
    # normalize both first, or the always-on tokens above and a scenario's own spelling each fire,
    # writing the same file twice and leaving a duplicate artifact entry in the manifest.
    normalized = [
        "screenshot.after" if t == "screenshot" else "elements" if _kind_of(t) == "elements" else t
        for t in fired
    ]
    return [t for t in _dedupe(normalized) if t != "screenshot.before"]
