"""Which taps the runner resolves itself, and how its `POST /scenario` answer reads (BE-0409).

Under `driver.runner.stepExecution: device` a single tap goes to the runner as a one-step bundle,
which resolves the selector against the tree `GET /elements` returns and acts on the element the way
`POST /tap` acts on its handle. Every decision here is made from the request alone, before anything
is sent: a tap the runner cannot match exactly stays on the host's two requests, and nothing is ever
tried on the runner first and retried on the host.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bajutsu.common.drivers import base

# The `stepExecutor` revision `GET /health` states for a runner whose bundled tap is the handle tap
# with the drain folded in. An older runner states none and is refused, never guessed about.
STEP_EXECUTOR_REVISION = 1

# The selector fields the runner's resolver matches exactly as `find_all` / `resolve_unique` do,
# pinned by `tests/fixtures/be0408/`. `labelMatches` is left out: the runner evaluates it with ICU,
# whose syntax and matching differ from Python's `re`.
_RUNNER_FIELDS = frozenset({"id", "idMatches", "label", "traits", "value", "within", "index"})


def host_reason(sel: Mapping[str, Any]) -> str | None:
    """Why *sel* must resolve on the host, or None when the runner resolves it exactly.

    Checks the value shapes as well as the keys, since a value the wire schema refuses would answer
    400 rather than resolve.
    """
    extra = sorted(set(sel) - _RUNNER_FIELDS)
    if extra:
        return f"the runner does not resolve {', '.join(extra)}"
    for key in ("id", "idMatches"):
        if key in sel and not _strings(sel[key]):
            return f"{key} is not a string or a non-empty list of strings"
    for key in ("label", "value"):
        if key in sel and not isinstance(sel[key], str):
            return f"{key} is not a string"
    if "traits" in sel and not (
        isinstance(sel["traits"], list) and all(isinstance(t, str) for t in sel["traits"])
    ):
        return "traits is not a list of strings"
    if "index" in sel and type(sel["index"]) is not int:
        return "index is not an integer"
    if "within" in sel:
        if not isinstance(sel["within"], Mapping):
            return "within is not a selector"
        inner = host_reason(sel["within"])
        if inner is not None:
            return f"within: {inner}"
    return None


def _strings(value: object) -> bool:
    if isinstance(value, str):
        return True
    return isinstance(value, list) and bool(value) and all(isinstance(v, str) for v in value)


def tap_request(sel: Mapping[str, Any]) -> dict[str, Any]:
    """The one-step `POST /scenario` body for a single tap on *sel*."""
    return {"steps": [{"kind": "tap", "payload": {"selector": dict(sel)}}]}


@dataclass(frozen=True)
class TapStep:
    """The runner's answer for a bundled tap, read off a `POST /scenario` reply."""

    status: str
    # The element the selector resolved to, set whatever the tap's own status.
    element: base.Element | None
    # Why the selector resolved to no single element: `notFound`, `ambiguous` or `invalidPattern`.
    resolution: str | None
    # The host's own wording up to its selector, for `notFound`.
    resolution_message: str | None
    candidates: int | None
    synthesis_id: str | None


def read_tap_step(raw: bytes | None) -> TapStep | None:
    """The single result of a one-step tap bundle, or None when the reply carries none.

    Unknown fields are ignored, so a later runner may add to the reply without breaking this reader.
    """
    try:
        body = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        return None
    results = body.get("results") if isinstance(body, dict) else None
    if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
        return None
    result = results[0]
    resolution = result.get("resolution")
    if not isinstance(resolution, dict):
        resolution = {}
    candidates = resolution.get("candidates")
    message = resolution.get("message")
    sid = result.get("synthesisId")
    return TapStep(
        status=str(result.get("status")),
        element=_element(result.get("element")),
        resolution=str(kind) if (kind := resolution.get("kind")) is not None else None,
        resolution_message=message if isinstance(message, str) else None,
        candidates=candidates if type(candidates) is int else None,
        synthesis_id=sid if isinstance(sid, str) and sid else None,
    )


def _element(item: object) -> base.Element | None:
    if not isinstance(item, dict):
        return None
    frame = item.get("frame")
    if not (isinstance(frame, list) and len(frame) == 4):
        return None
    return {
        "identifier": item.get("identifier"),
        "label": item.get("label"),
        "value": item.get("value"),
        "traits": list(item.get("traits") or []),
        "frame": (float(frame[0]), float(frame[1]), float(frame[2]), float(frame[3])),
        "nativeZ": None,
    }


def resolution_error(step: TapStep, sel: base.Selector) -> base.SelectorError | None:
    """The error `resolve_unique` raises for the same outcome, word for word, or None."""
    if step.resolution == "notFound" and step.resolution_message is not None:
        return base.ElementNotFound(f"{step.resolution_message}: {sel!r}")
    if step.resolution == "ambiguous" and step.candidates is not None:
        return base.AmbiguousSelector(
            f"{step.candidates} {base.AMBIGUOUS_MATCH_MARKER} {sel!r} — "
            "add `within` or `index` to disambiguate"
        )
    return None
