"""`driver.runner.stepExecution: device` sends a single tap as one `POST /scenario` (BE-0409).

Each test pins one routing decision or one outcome against what the host path raises or records for
the same answer, so turning the switch on changes where a tap resolves and nothing else.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import pytest
from _fakes.touch_monitor import FakeTouchMonitor

from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest import (
    XcuitestChannelError,
    XcuitestDriver,
    XcuitestProtocolError,
    _decode,
    _Reply,
)
from bajutsu.common.drivers.xcuitest.step_execution import (
    STEP_EXECUTOR_REVISION,
    host_reason,
    read_tap_step,
    tap_request,
)

_GO = {
    "identifier": "go",
    "label": "Go",
    "value": None,
    "traits": ["button"],
    "frame": [10.0, 20.0, 100.0, 40.0],
}


def _result(status: str = "ok", **fields: Any) -> dict[str, Any]:
    return {"status": status, **fields}


class _Runner:
    """A runner answering `/scenario` from a script, and every other route as a plain runner does."""

    def __init__(
        self, *results: dict[str, Any], executor: int | None = STEP_EXECUTOR_REVISION
    ) -> None:
        self.results = list(results)
        self.executor = executor
        self.calls: list[tuple[str, str]] = []
        self.bodies: list[Mapping[str, Any] | None] = []
        self.fold: dict[str, Any] = {"labels": [], "unmatched": []}
        self.elements: list[dict[str, Any]] = [{**_GO, "handle": "h1"}]
        self.health_body: bytes | None = None

    def __call__(self, method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        self.calls.append((method, path))
        self.bodies.append(body)
        if path == "/health":
            if self.health_body is not None:
                return _Reply(status="ready", raw=self.health_body)
            health: dict[str, Any] = {"status": "ready", "protocol": 1}
            if self.executor is not None:
                health["stepExecutor"] = self.executor
            return _decode(path, 200, json.dumps(health).encode())
        if path == "/scenario":
            reply = {"results": [self.results.pop(0)], **self.fold}
            return _decode(path, 200, json.dumps(reply).encode())
        if path.startswith("/elements"):
            return _decode(
                path,
                200,
                json.dumps({"status": "ok", "elements": self.elements}).encode(),
            )
        if path == "/app/state":
            return _decode(path, 200, b'{"status":"ok","state":"runningForeground"}')
        if path == "/screen":
            return _decode(path, 200, json.dumps({"width": 400, "height": 800}).encode())
        if path == "/interruptionPolicy/drain":
            return _decode(path, 200, json.dumps({"labels": [], "unmatched": []}).encode())
        return _decode(path, 200, json.dumps({"status": "ok", "synthesisId": "h/1"}).encode())

    def paths(self) -> list[str]:
        return [path for _, path in self.calls]


def _driver(runner: _Runner, *, mode: str = "device", **verdicts: str) -> XcuitestDriver:
    monitor = FakeTouchMonitor()
    monitor.verdicts = verdicts
    return XcuitestDriver(
        transport=runner,
        touch_monitor=monitor,
        step_execution=mode,  # type: ignore[arg-type]
        sleep=lambda _s: None,
    )


# --- which taps go to the runner ---


@pytest.mark.parametrize(
    "sel",
    [
        {"id": "go"},
        {"id": ["go", "go_android"]},
        {"idMatches": "*.go"},
        {"label": "Go", "traits": ["button"]},
        {"value": "1", "index": -1},
        {"id": "go", "within": {"id": "sheet", "within": {"label": "Root"}}},
    ],
)
def test_a_selector_the_runner_resolves_exactly_goes_to_it(sel: dict[str, Any]) -> None:
    assert host_reason(sel) is None


@pytest.mark.parametrize(
    ("sel", "reason"),
    [
        # ICU on the runner, Python `re` on the host.
        ({"labelMatches": "^Go"}, "labelMatches"),
        ({"id": "go", "within": {"labelMatches": "Sheet"}}, "within: the runner does not resolve"),
        ({"tag": "button"}, "tag"),
        ({"css": "#go"}, "css"),
        ({"id": []}, "id is not"),
        ({"index": True}, "index is not"),
        ({"traits": "button"}, "traits is not"),
    ],
)
def test_a_selector_the_runner_cannot_match_exactly_stays_on_the_host(
    sel: dict[str, Any], reason: str
) -> None:
    found = host_reason(sel)
    assert found is not None and reason in found


def test_the_default_never_sends_a_scenario() -> None:
    runner = _Runner()
    _driver(runner, mode="host").tap({"id": "go"})
    assert "/scenario" not in runner.paths()
    assert "/tap" in runner.paths()


def test_a_device_tap_is_one_request_and_reads_no_tree_on_the_host() -> None:
    runner = _Runner(_result(element=_GO, synthesisId="n/1"))
    driver = _driver(runner)
    driver.tap({"id": "go"})
    assert runner.paths() == ["/health", "/scenario"]
    assert runner.bodies[1] == tap_request({"id": "go"})
    (record,) = driver.drain_actuations().records
    assert (record.gesture, record.via, record.target, record.accepted, record.delivery) == (
        "tap",
        "handle",
        "go",
        True,
        "delivered",
    )
    assert record.frame == (10.0, 20.0, 100.0, 40.0)


def test_the_runner_is_asked_about_its_executor_once() -> None:
    runner = _Runner(_result(element=_GO), _result(element=_GO))
    driver = _driver(runner)
    driver.tap({"id": "go"})
    driver.tap({"id": "go"})
    assert runner.paths().count("/health") == 1


@pytest.mark.parametrize(
    "act",
    [
        lambda d: d.double_tap({"id": "go"}),
        lambda d: d.long_press({"id": "go"}, 0.8),
        lambda d: d.tap({"labelMatches": "Go"}),
    ],
)
def test_a_double_tap_a_long_press_and_a_regex_stay_on_the_host(act: Any) -> None:
    runner = _Runner()
    act(_driver(runner))
    assert "/scenario" not in runner.paths()
    assert "/health" not in runner.paths()


def test_a_device_group_member_and_an_open_app_block_stay_on_the_host() -> None:
    member = _Runner()
    driver = _driver(member)
    driver._member_bundle = "dev.bajutsu.other"
    driver.tap({"id": "go"})
    assert "/scenario" not in member.paths()
    assert "/app/state" in member.paths()  # the member's front check ran, on the host's read
    entered = _Runner()
    other = _driver(entered)
    other._entered_apps.append("com.example.widget")
    other.tap({"id": "go"})
    assert "/scenario" not in entered.paths()


def test_a_runner_without_the_executor_is_refused_before_any_step_is_sent() -> None:
    runner = _Runner(executor=None)
    driver = _driver(runner)
    for _ in range(2):
        with pytest.raises(XcuitestProtocolError, match="make runner-build"):
            driver.tap({"id": "go"})
    assert runner.paths() == ["/health"]


# --- what each answer raises and records ---


def _host_error(elements: list[dict[str, Any]], sel: base.Selector) -> str:
    tree: list[base.Element] = [
        {**el, "frame": tuple(el["frame"]), "nativeZ": None}  # type: ignore[typeddict-item]
        for el in elements
    ]
    with pytest.raises(base.SelectorError) as raised:
        base.resolve_unique(tree, sel)
    return f"{type(raised.value).__name__}: {raised.value}"


@pytest.mark.parametrize(
    ("result", "sel", "elements"),
    [
        (
            _result("not-found", resolution={"kind": "notFound", "message": "no match"}),
            {"id": "absent"},
            [_GO],
        ),
        (
            _result(
                "not-found",
                resolution={
                    "kind": "notFound",
                    "message": "index 3 is out of range for 1 candidates",
                },
            ),
            {"id": "go", "index": 3},
            [_GO],
        ),
        (
            _result("failed", resolution={"kind": "ambiguous", "candidates": 2}),
            {"label": "Go"},
            [_GO, {**_GO, "identifier": "go2", "frame": [0.0, 0.0, 1.0, 1.0]}],
        ),
    ],
)
def test_a_selector_that_resolves_to_no_single_element_raises_as_the_host_does(
    result: dict[str, Any], sel: base.Selector, elements: list[dict[str, Any]]
) -> None:
    driver = _driver(_Runner(result))
    with pytest.raises(base.SelectorError) as raised:
        driver.tap(sel)
    assert f"{type(raised.value).__name__}: {raised.value}" == _host_error(elements, sel)
    assert driver.drain_actuations().records == []


def test_a_stale_tap_resolves_again_on_the_runner_and_records_each_attempt() -> None:
    runner = _Runner(_result("stale", element=_GO), _result(element=_GO))
    driver = _driver(runner)
    driver.tap({"id": "go"})
    assert runner.paths().count("/scenario") == 2
    assert [r.accepted for r in driver.drain_actuations().records] == [False, True]


def test_a_tap_stale_three_times_vanishes_as_on_the_host() -> None:
    runner = _Runner(*[_result("stale", element=_GO)] * 3)
    with pytest.raises(base.ElementNotFound, match=r"^element vanished \(stale handle\): "):
        _driver(runner).tap({"id": "go"})


def test_a_dropped_touch_is_sent_again_and_three_drops_fail() -> None:
    runner = _Runner(
        _result(element=_GO, synthesisId="n/1"), _result(element=_GO, synthesisId="n/2")
    )
    driver = _driver(runner, **{"n/1": "dropped"})
    driver.tap({"id": "go"})
    assert [r.delivery for r in driver.drain_actuations().records] == ["dropped", "delivered"]

    dropped = {f"n/{i}": "dropped" for i in range(1, 4)}
    runner = _Runner(*[_result(element=_GO, synthesisId=f"n/{i}") for i in range(1, 4)])
    with pytest.raises(base.TouchNotDelivered, match=r"\(/tap\) 3 times in a row"):
        _driver(runner, **dropped).tap({"id": "go"})


def test_an_unreachable_target_past_the_screen_edge_is_refused_without_a_redirect() -> None:
    below = {**_GO, "frame": [0.0, 900.0, 100.0, 40.0]}
    runner = _Runner(_result("not-hittable", element=below))
    with pytest.raises(base.ElementNotTappable, match=r"^element resolved but not hittable: "):
        _driver(runner).tap({"id": "go"})
    assert not any(path.startswith("/elements") for path in runner.paths())


def test_an_unreachable_on_screen_target_takes_the_host_redirect() -> None:
    runner = _Runner(_result("not-hittable", element=_GO))
    # The host's redirect reads the tree again; `go` has no named descendant there, so it re-raises.
    with pytest.raises(base.ElementNotTappable, match=r"^element resolved but not hittable: "):
        _driver(runner).tap({"id": "go"})
    assert "/elements" in runner.paths()


def test_the_runner_reporting_no_element_to_act_on_raises_as_the_host_does() -> None:
    runner = _Runner(_result("not-found", element=_GO))
    with pytest.raises(base.ElementNotFound, match=r"^no actuatable element for: "):
        _driver(runner).tap({"id": "go"})


@pytest.mark.parametrize(
    "reply",
    [
        _Reply(status="error", raw=b'{"status":"error","message":"bad"}'),
        _Reply(status="ok", raw=b'{"results":[]}'),
        _decode("/scenario", 400, b'{"status":"error","message":"missing selector"}'),
    ],
)
def test_a_reply_without_one_result_is_a_channel_error(reply: _Reply) -> None:
    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if path == "/health":
            return _decode(path, 200, b'{"status":"ready","protocol":1,"stepExecutor":1}')
        return reply

    driver = XcuitestDriver(transport=transport, step_execution="device")
    with pytest.raises(XcuitestChannelError, match="/scenario"):
        driver.tap({"id": "go"})


def test_unknown_reply_fields_are_ignored() -> None:
    raw = json.dumps(
        {"results": [{**_result(element={**_GO, "z": 1}), "later": True}], "more": 1}
    ).encode()
    step = read_tap_step(raw)
    assert step is not None and step.status == "ok"
    assert step.element is not None and step.element["identifier"] == "go"


def test_the_folded_drain_is_current_after_a_device_tap() -> None:
    runner = _Runner(_result(element=_GO))
    runner.fold = {"labels": ["Allow"], "unmatched": [], "banners": []}
    driver = _driver(runner)
    driver.tap({"id": "go"})
    drained = driver.drain_interruptions()
    assert drained.tapped == ["Allow"]
    assert "/interruptionPolicy/drain" not in runner.paths()


def test_a_health_reply_that_is_not_json_states_no_executor() -> None:
    runner = _Runner()
    runner.health_body = b"not json"
    with pytest.raises(XcuitestProtocolError):
        _driver(runner).tap({"id": "go"})


def test_an_ok_result_that_names_no_element_is_a_channel_error() -> None:
    with pytest.raises(XcuitestChannelError, match="status=ok"):
        _driver(_Runner(_result())).tap({"id": "go"})


def test_a_refused_container_redirects_to_its_one_reachable_named_child() -> None:
    row = {**_GO, "identifier": "row", "frame": [0.0, 100.0, 400.0, 60.0]}
    child = {**_GO, "identifier": "row.plus", "frame": [300.0, 110.0, 40.0, 40.0]}
    runner = _Runner(_result("not-hittable", element=row))
    runner.elements = [{**row, "handle": "h-row"}, {**child, "handle": "h-plus"}]
    driver = _driver(runner)
    driver.tap({"id": "row"})
    assert runner.paths()[-2:] == ["/isHittable", "/tap"]
    assert runner.bodies[-1] == {"handle": "h-plus"}
    refused, redirected = driver.drain_actuations().records
    assert (refused.target, refused.accepted) == ("row", False)
    assert (redirected.target, redirected.substitution) == ("row.plus", "soleHittableDescendant")


@pytest.mark.parametrize(
    "sel",
    [{"label": 1}, {"within": "row"}, {"idMatches": 3}],
)
def test_a_malformed_field_value_stays_on_the_host(sel: dict[str, Any]) -> None:
    assert host_reason(sel) is not None


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        json.dumps({"results": [{"status": "ok", "element": {"frame": [1, 2]}}]}).encode(),
    ],
)
def test_a_reply_this_reader_cannot_use_yields_no_step_or_no_element(raw: bytes) -> None:
    step = read_tap_step(raw)
    assert step is None or step.element is None


def test_a_refused_device_tap_reads_the_screen_size_afresh() -> None:
    # The runner resolved the tap, so the host read no tree that would show the app had rotated.
    row = {**_GO, "identifier": "row", "frame": [520.0, 100.0, 200.0, 60.0]}
    child = {**_GO, "identifier": "row.plus", "frame": [660.0, 110.0, 40.0, 40.0]}
    runner = _Runner(_result("not-hittable", element=row))
    runner.elements = [{**row, "handle": "h-row"}, {**child, "handle": "h-plus"}]
    rotated = False

    def transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
        if rotated and path == "/screen":
            return _Reply(status="ok", size=(800.0, 400.0))
        return runner(method, path, body)

    driver = XcuitestDriver(transport=transport, step_execution="device", sleep=lambda _s: None)
    assert driver.viewport() == (400.0, 800.0)
    rotated = True

    driver.tap({"id": "row"})

    assert runner.bodies[-1] == {"handle": "h-plus"}
