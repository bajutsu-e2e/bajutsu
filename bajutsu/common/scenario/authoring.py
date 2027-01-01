"""Describe and complete an authored step, for the AI authoring paths (`record` and `enrich`)."""

from __future__ import annotations

from bajutsu.common.drivers import base
from bajutsu.common.scenario.models import Assertion, Selector, Step


def describe_selector(sel: Selector | None) -> str:
    """A compact human label for a selector — id if present, else label/value/traits[index]."""
    if sel is None:
        return "?"
    if sel.id:
        return f"#{sel.first_id()}"  # primary candidate, not a raw list, for a candidate-list id
    parts = []
    if sel.label is not None:
        parts.append(f"label={sel.label!r}")
    if sel.value is not None:
        parts.append(f"value={sel.value!r}")
    if sel.traits:
        parts.append(f"traits={sel.traits}")
    if sel.index is not None:
        parts.append(f"index={sel.index}")
    return " ".join(parts) or "?"


def describe_step(step: Step) -> str:
    """A one-line summary of a proposed step, for live record output."""
    if step.tap is not None:
        return f"tap {describe_selector(step.tap)}"
    if step.tap_point is not None:
        return f"tap point ({step.tap_point.x:.2f}, {step.tap_point.y:.2f}) [located in screenshot]"
    if step.swipe is not None and step.swipe.direction is not None:
        extent = f" {step.swipe.amount:.0%}" if step.swipe.amount is not None else ""
        return f"swipe {step.swipe.direction}{extent} on {describe_selector(step.swipe.on)}"
    if step.type is not None:
        return f"type {step.type.text!r} into {describe_selector(step.type.into)}"
    if step.wait is not None:
        return f"wait for {describe_selector(step.wait.for_)}"
    if step.manual is not None:
        return f"manual takeover: {step.manual.label}"
    return next((f for f in step.model_dump(exclude_none=True)), "step")


def _settle_target(assertion: Assertion) -> base.Selector | None:
    """The selector of a positive-existence assertion (something that must be present)."""
    if assertion.exists is not None and not assertion.exists.negate:
        return assertion.exists.sel.as_selector()
    if assertion.value is not None:
        return assertion.value.sel.as_selector()
    if assertion.label is not None:
        return assertion.label.sel.as_selector()
    if assertion.attribute is not None:
        return assertion.attribute.sel.as_selector()
    for state in (assertion.enabled, assertion.disabled, assertion.selected):
        if state is not None:
            return state.as_selector()
    return None  # notExists / count: no single element to wait for


def settle_step(expect: list[Assertion], timeout: float = 5.0) -> Step | None:
    """A wait for the first asserted element, recorded before the assertions.

    The agent observes a settled screen between turns, but deterministic replay runs
    fast and can verify before an async transition (e.g. a sheet) has rendered. A wait
    for an asserted element makes the recorded scenario self-sufficient without adding
    implicit timing to `run`.
    """
    for assertion in expect:
        target = _settle_target(assertion)
        if target is not None:
            return Step.model_validate({"wait": {"for": target, "timeout": timeout}})
    return None
