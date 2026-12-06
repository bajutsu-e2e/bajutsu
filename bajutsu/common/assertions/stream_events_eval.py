"""Evaluate a `streamEvents` assertion over a saved event list (BE-0540).

Every check is a pure function of the list held in memory, so one list always gives one verdict. A
reason names positions and event names, never an event's `data`, which can carry a secret the
masking of `events.json` would have hidden.
"""

from __future__ import annotations

import json

from bajutsu.common.assertions._common import AssertionResult
from bajutsu.common.evidence.stream_events import SavedStream, StreamEvent, StreamStore
from bajutsu.common.scenario.json_path import (
    JsonPathError,
    PathSeg,
    PathUnresolved,
    parse_path,
    resolve_path,
)
from bajutsu.common.scenario.models.assertions.count_op import CountOp
from bajutsu.common.scenario.models.assertions.stream_events_match import StreamEventsMatch

_KIND = "streamEvents"


class _Unusable(Exception):
    """An event a `monotonic` check cannot read; the message names its position."""


def _count_label(c: CountOp) -> str:
    if c.equals is not None:
        return f"=={c.equals}"
    if c.at_least is not None:
        return f">={c.at_least}"
    return f"<={c.at_most}"


def _count_holds(n: int, c: CountOp) -> bool:
    if c.equals is not None:
        return n == c.equals
    if c.at_least is not None:
        return n >= c.at_least
    return c.at_most is not None and n <= c.at_most


def stream_events_label(m: StreamEventsMatch) -> str:
    """A compact description of the checks, for the report."""
    parts = [f"from {m.from_}"]
    for key, names in (("include", m.include), ("exclude", m.exclude), ("order", m.order)):
        if names is not None:
            parts.append(f"{key} [{', '.join(names)}]")
    if m.name is not None:
        parts.append(f"name {m.name}")
    if m.count is not None:
        parts.append(f"count{_count_label(m.count)}")
    if m.monotonic is not None:
        parts.append(f"monotonic {m.monotonic}")
    return "streamEvents " + " ".join(parts)


def _include(m: StreamEventsMatch, events: list[StreamEvent]) -> list[str]:
    seen = {e.name for e in events}
    return [f"include: no `{n}` event arrived" for n in m.include or [] if n not in seen]


def _exclude(m: StreamEventsMatch, events: list[StreamEvent]) -> list[str]:
    out: list[str] = []
    for n in m.exclude or []:
        hit = next((e for e in events if e.name == n), None)
        if hit is not None:
            out.append(f"exclude: `{n}` arrived at position {hit.position}")
    return out


def _order(m: StreamEventsMatch, events: list[StreamEvent]) -> list[str]:
    if m.order is None:
        return []
    at = 0
    for i, n in enumerate(m.order):
        found = next((j for j in range(at, len(events)) if events[j].name == n), None)
        if found is None:
            after = f" after the match for `{m.order[i - 1]}`" if i else ""
            return [f"order: no `{n}` event{after}"]
        at = found + 1
    return []


def _scoped(m: StreamEventsMatch, events: list[StreamEvent]) -> list[StreamEvent]:
    return events if m.name is None else [e for e in events if e.name == m.name]


def _count(m: StreamEventsMatch, events: list[StreamEvent]) -> list[str]:
    if m.count is None:
        return []
    n = len(_scoped(m, events))
    if _count_holds(n, m.count):
        return []
    what = f"`{m.name}` events" if m.name is not None else "events"
    return [f"count: {n} {what}, expected count{_count_label(m.count)}"]


def _number(event: StreamEvent, segments: list[PathSeg]) -> float:
    """The number at the path in *event*'s JSON `data`.

    Raises:
        _Unusable: The data is not JSON, lacks the path, or holds a non-number there; the message
            names the event's position.
    """
    where = f"monotonic: the event at position {event.position}"
    try:
        data = json.loads(event.data)
    except (ValueError, RecursionError):
        raise _Unusable(f"{where} has data that is not JSON") from None
    try:
        value = resolve_path(data, segments, "streamEvents monotonic")
    except PathUnresolved:
        raise _Unusable(f"{where} lacks the key") from None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise _Unusable(f"{where} holds a non-number at the key")
    return float(value)


def _monotonic(m: StreamEventsMatch, saved: SavedStream) -> list[str]:
    if m.monotonic is None:
        return []
    try:
        segments = parse_path(m.monotonic, "streamEvents monotonic")
    except JsonPathError as e:
        return [f"monotonic: {e}"]
    # The event an `until` on `data` matched is an end marker such as `[DONE]`, not a step.
    checked = [e for e in _scoped(m, saved.events) if e.position != saved.marker]
    if not checked:
        return ["monotonic: no event to check"]
    previous: float | None = None
    for event in checked:
        try:
            value = _number(event, segments)
        except _Unusable as e:
            return [str(e)]
        if previous is not None and value <= previous:
            return [f"monotonic: the value did not rise at position {event.position}"]
        previous = value
    return []


def eval_stream_events(m: StreamEventsMatch, store: StreamStore | None) -> AssertionResult:
    """Evaluate a `streamEvents` assertion. Total: a failed check returns a not-ok result."""
    detail = stream_events_label(m)
    saved = store.get(m.from_) if store is not None else None
    if saved is None:
        return AssertionResult(False, _KIND, detail, f"no step saved events as {m.from_!r}")
    events = saved.events
    problems = [
        *_include(m, events),
        *_exclude(m, events),
        *_order(m, events),
        *_count(m, events),
        *_monotonic(m, saved),
    ]
    if problems:
        return AssertionResult(False, _KIND, detail, "; ".join(problems))
    return AssertionResult(True, _KIND, detail)
