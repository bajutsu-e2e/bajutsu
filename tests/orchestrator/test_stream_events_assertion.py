"""The `streamEvents` assertion: each operator, the load-time refusals, and a run (BE-0540)."""

from __future__ import annotations

from typing import Any

import pytest
from _sse_server import Script, events, serving
from pydantic import ValidationError

from bajutsu.common.assertions.evaluate import evaluate_one
from bajutsu.common.assertions.stream_events_eval import eval_stream_events, stream_events_label
from bajutsu.common.evidence.stream_events import (
    SavedStream,
    StreamEvent,
    StreamStore,
    current_streams,
    using_streams,
)
from bajutsu.common.scenario import Assertion
from bajutsu.common.scenario.models.assertions.stream_events_match import StreamEventsMatch


def _events(*pairs: tuple[str, str], marker: int | None = None) -> SavedStream:
    return SavedStream(
        [StreamEvent(i, n, d, None, 0.0) for i, (n, d) in enumerate(pairs, start=1)],
        marker=marker,
        complete=True,
    )


def _store(saved: SavedStream, name: str = "chat") -> StreamStore:
    store = StreamStore()
    store.save(name, saved)
    return store


def _check(saved: SavedStream, **fields: Any) -> tuple[bool, str]:
    m = StreamEventsMatch.model_validate({"from": "chat", **fields})
    r = eval_stream_events(m, _store(saved))
    return r.ok, r.reason


_CHAT = _events(("start", "{}"), ("delta", '{"seq": 1}'), ("delta", '{"seq": 2}'), ("done", "{}"))


# --- include / exclude ----------------------------------------------------------------------------


def test_include_and_exclude() -> None:
    assert _check(_CHAT, include=["done", "start"]) == (True, "")
    assert _check(_CHAT, include=["error"]) == (False, "include: no `error` event arrived")
    assert _check(_CHAT, exclude=["error"]) == (True, "")
    assert _check(_CHAT, exclude=["delta"]) == (False, "exclude: `delta` arrived at position 2")


# --- order ----------------------------------------------------------------------------------------


def test_order_is_a_subsequence_with_gaps_and_repeats() -> None:
    assert _check(_CHAT, order=["start", "done"])[0]
    assert _check(_CHAT, order=["start", "delta", "delta", "done"])[0]


def test_order_names_the_first_unmatched_name() -> None:
    assert _check(_CHAT, order=["done", "start"]) == (
        False,
        "order: no `start` event after the match for `done`",
    )
    assert _check(_CHAT, order=["error"]) == (False, "order: no `error` event")
    assert not _check(_CHAT, order=["delta", "delta", "delta"])[0]


# --- count ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "name", "ok"),
    [
        ({"equals": 4}, None, True),
        ({"equals": 2}, "delta", True),
        ({"atLeast": 3}, "delta", False),
        ({"atMost": 1}, "done", True),
        ({"atMost": 3}, None, False),
    ],
)
def test_count(count: dict[str, int], name: str | None, ok: bool) -> None:
    fields: dict[str, Any] = {"count": count}
    if name is not None:
        fields["name"] = name
    assert _check(_CHAT, **fields)[0] is ok


def test_count_reason() -> None:
    assert _check(_CHAT, name="result", count={"atLeast": 1}) == (
        False,
        "count: 0 `result` events, expected count>=1",
    )
    assert _check(_CHAT, count={"equals": 1}) == (False, "count: 4 events, expected count==1")


# --- monotonic ------------------------------------------------------------------------------------


def test_monotonic_scoped_by_name() -> None:
    assert _check(_CHAT, name="delta", monotonic="seq") == (True, "")


def test_monotonic_over_all_events_fails_on_the_first_non_json() -> None:
    saved = _events(("message", '{"seq": 1}'), ("message", "hi"))
    assert _check(saved, monotonic="seq") == (
        False,
        "monotonic: the event at position 2 has data that is not JSON",
    )


def test_monotonic_skips_the_until_data_marker() -> None:
    saved = _events(("message", '{"seq": 1}'), ("message", '{"seq": 2}'), ("message", "[DONE]"))
    assert not _check(saved, monotonic="seq")[0]
    saved.marker = 3
    assert _check(saved, monotonic="seq") == (True, "")


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        ('{"seq": 1}', "monotonic: the value did not rise at position 2"),
        ('{"other": 1}', "monotonic: the event at position 2 lacks the key"),
        ('{"seq": "2"}', "monotonic: the event at position 2 holds a non-number at the key"),
        ('{"seq": true}', "monotonic: the event at position 2 holds a non-number at the key"),
    ],
)
def test_monotonic_failures_name_the_position(data: str, reason: str) -> None:
    saved = _events(("m", '{"seq": 1}'), ("m", data))
    assert _check(saved, monotonic="seq") == (False, reason)


def test_monotonic_reads_a_nested_path() -> None:
    saved = _events(("m", '{"a": {"n": [1.5]}}'), ("m", '{"a": {"n": [2]}}'))
    assert _check(saved, monotonic="a.n[0]")[0]


def test_monotonic_with_no_checked_event_fails() -> None:
    assert _check(_CHAT, name="delat", monotonic="seq") == (
        False,
        "monotonic: no event to check",
    )


def test_an_interpolated_path_that_is_malformed_fails_at_run_time() -> None:
    m = StreamEventsMatch.model_validate({"from": "chat", "monotonic": "${vars.p}"})
    m = m.model_copy(update={"monotonic": "a..b"})
    r = eval_stream_events(m, _store(_CHAT))
    assert not r.ok and r.reason.startswith("monotonic:")


# --- the list and its source ----------------------------------------------------------------------


def test_an_unsaved_name_fails() -> None:
    m = StreamEventsMatch.model_validate({"from": "other", "include": ["done"]})
    assert eval_stream_events(m, _store(_CHAT)).reason == "no step saved events as 'other'"
    assert not eval_stream_events(m, None).ok


def test_several_failures_are_joined() -> None:
    ok, reason = _check(_CHAT, include=["error"], exclude=["done"])
    assert not ok and reason.count(";") == 1


def test_the_label_lists_each_check() -> None:
    m = StreamEventsMatch.model_validate(
        {
            "from": "chat",
            "include": ["done"],
            "exclude": ["error"],
            "order": ["a", "b"],
            "name": "d",
            "count": {"atMost": 2},
            "monotonic": "seq",
        }
    )
    assert stream_events_label(m) == (
        "streamEvents from chat include [done] exclude [error] order [a, b] name d count<=2 "
        "monotonic seq"
    )


def test_the_evaluator_reads_the_ambient_store() -> None:
    a = Assertion.model_validate({"streamEvents": {"from": "chat", "include": ["done"]}})
    assert current_streams() is None
    assert not evaluate_one([], a).ok
    with using_streams(_store(_CHAT)):
        result = evaluate_one([], a)
    assert result.ok and result.kind == "streamEvents"
    assert current_streams() is None


# --- the load-time refusals -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "match"),
    [
        ({}, "at least one of include/exclude/order/count/monotonic"),
        ({"name": "x", "include": ["a"]}, "name scopes count or monotonic"),
        ({"include": []}, "at least 1 item"),
        ({"exclude": []}, "at least 1 item"),
        ({"order": []}, "at least 1 item"),
        ({"monotonic": "a..b"}, "streamEvents monotonic"),
        ({"count": {}}, "exactly one of equals/atLeast/atMost"),
    ],
)
def test_load_refuses(fields: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        StreamEventsMatch.model_validate({"from": "chat", **fields})


def test_from_is_required() -> None:
    with pytest.raises(ValidationError, match="from"):
        StreamEventsMatch.model_validate({"include": ["a"]})


# --- a run ----------------------------------------------------------------------------------------


def test_a_scenario_asserts_on_its_saved_stream() -> None:
    from _fakes.elements import el

    from bajutsu.common.drivers.fake import FakeDriver
    from bajutsu.common.orchestrator import run_scenario
    from bajutsu.common.orchestrator.step_exchanges import StepExchangeRecorder, recording
    from bajutsu.common.scenario import Scenario

    wire = events(
        "event: start\ndata: {}\n\n",
        'event: delta\ndata: {"seq": 1}\n\n',
        'event: delta\ndata: {"seq": 2}\n\n',
        "event: done\ndata: {}\n\n",
    )
    with serving(Script(wire, hold=True)) as url:
        step = {
            "http": {
                "url": url,
                "stream": {"kind": "sse", "timeout": 5, "until": {"event": "done"}},
                "saveEvents": "chat",
            }
        }
        checks = [
            {"streamEvents": {"from": "chat", "include": ["done"], "exclude": ["error"]}},
            {"streamEvents": {"from": "chat", "name": "delta", "monotonic": "seq"}},
            {"streamEvents": {"from": "chat", "order": ["start", "done"]}},
        ]
        scenario = Scenario.model_validate(
            {"name": "s", "steps": [step, {"assert": checks}], "expect": checks}
        )
        with recording(StepExchangeRecorder()):
            result = run_scenario(FakeDriver([el("ok", "OK", ["button"])]), scenario)
    assert result.ok, result


def test_event_label_names_each_endpoint_field() -> None:
    from bajutsu.common.assertions.evaluate._functions import _event_label
    from bajutsu.common.scenario.models.assertions.event_match import EventMatch

    match = EventMatch.model_validate(
        {"method": "post", "urlMatches": "chat", "pathMatches": "^/v1", "count": {"equals": 2}}
    )
    assert _event_label(match) == "POST url~chat ~^/v1 count==2"
