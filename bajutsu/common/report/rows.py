"""Row/detail data for the merged Result table (steps, network exchanges, expectations)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bajutsu.common.drivers.actuation import Actuation
from bajutsu.common.evidence import step_view
from bajutsu.common.orchestrator import AlertEvent, RunResult
from bajutsu.common.report.format import (
    _ACTION_META,
    Part,
    _as_float,
    _gnum,
    _read_json,
    _status_class,
    _truncate,
    video_seconds,
)
from bajutsu.common.report.from_grouping import grouped_provenance
from bajutsu.common.report.richtext import (
    _assert_parts,
    _step_desc_parts,
)
from bajutsu.common.report.tree_store import TreeStore


def _anchor_for(r: RunResult, target: str) -> float:
    """Which video a step's own recording-relative offset is measured against (BE-0428).

    `r.video_anchor_s` is the primary's own anchor and stays the answer for a step naming no target
    (a single-target run), or naming the primary itself (its own video, no other target's own
    anchor to prefer, and the key `target_video_anchors` never carries). Any other declared target
    falls back the same way when it recorded no video of its own: better a step lining up on the
    primary's timeline than a `0.0` anchor seeking every one of that target's steps to the very
    start of a recording that documents a different device's screen entirely.
    """
    return r.target_video_anchors.get(target, r.video_anchor_s)


def _acted_at(actuations: list[Actuation]) -> float | None:
    """The absolute instant a step's action reached the device, or None when it recorded none.

    The first record the platform did not refuse: a stale-retried XCUITest tap records its refused
    attempt first, and only the accepted one changes the screen. Falls back to the first stamped
    record when every attempt was refused, since that is still when the step tried to act. None for
    a step that never actuated (`wait`, `assert`) and for every run recorded before `Actuation.at`.
    """
    stamped = [a for a in actuations if a.at is not None]
    landed = next((a for a in stamped if a.accepted is not False), None)
    chosen = landed or (stamped[0] if stamped else None)
    return chosen.at if chosen is not None else None


def _acted_seconds(out: Any, anchor: float) -> float | None:
    """Seconds into the recording where `out`'s action landed, or None when it recorded no instant."""
    acted = _acted_at(out.actuations)
    return None if acted is None else video_seconds(acted, video_anchor_s=anchor)


# --- detail / row data (the merged Result table) ---


def _step_detail(step_def: dict[str, Any] | None, from_: str | None = None) -> dict[str, Any]:
    """The 'detail' cell content for a planned step.

    Tokenized parts (or a nested assert table), plus the optional step name, capture tags, and
    `from:` provenance.

    `from_` is the already-grouped provenance to show (None when this step continues a run of the
    same phrase), not the step's raw `from:` — the caller dedupes consecutive equal values.
    """
    empty: dict[str, Any] = {"kind": "parts", "parts": [], "name": None, "caps": [], "from_": None}
    if step_def is None:
        return empty
    action = next((k for k in _ACTION_META if k in step_def), None)
    if action is None:
        return empty
    name = step_def.get("name")
    caps = step_def.get("capture") or []
    if action == "assert":
        return {
            "kind": "asserts",
            "rows": [_assert_parts(a) for a in step_def["assert"]],
            "name": name,
            "caps": caps,
            "from_": from_,
        }
    return {
        "kind": "parts",
        "parts": _step_desc_parts(action, step_def[action]),
        "name": name,
        "caps": caps,
        "from_": from_,
    }


def _action_data(step_def: dict[str, Any] | None, out_action: str | None) -> dict[str, str] | None:
    if step_def is not None:
        action = next((k for k in _ACTION_META if k in step_def), None)
        if action is not None:
            label, cls = _ACTION_META[action]
            return {"label": label, "cls": cls}
    if out_action:
        return {"label": out_action, "cls": ""}
    return None


def _tree_row(e: dict[str, Any]) -> dict[str, Any]:
    """One captured element rendered as a row for the in-report element viewer.

    `rect` carries the raw frame (points) so the viewer can highlight it on the screenshot.
    """
    frame = e.get("frame")
    fr = ""
    rect: dict[str, str] | None = None
    if isinstance(frame, (list, tuple)) and len(frame) == 4:
        x, y, w, h = frame
        fr = f"{_gnum(x)}, {_gnum(y)} · {_gnum(w)}×{_gnum(h)}"
        rect = {"x": _gnum(x), "y": _gnum(y), "w": _gnum(w), "h": _gnum(h)}
    val = e.get("value")
    return {
        "id": e.get("identifier") or "",
        "label": e.get("label") or "",
        "value": "" if val is None else str(val),
        "traits": " ".join(e.get("traits") or []),
        "frame": fr,
        "rect": rect,
    }


def _screen_rect(elements: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    """The screen extent in points — the bounding box of every element frame.

    The element viewer maps a hovered frame onto the (full-screen) screenshot as a percentage of
    this, so it needs no device scale. The JS refines the height from the screenshot's true pixel
    size, so a long scrolling list does not distort the mapping.
    """
    w = h = 0.0
    for e in elements:
        fr = e.get("frame")
        if isinstance(fr, (list, tuple)) and len(fr) == 4:
            x, y, fw, fh = (_as_float(v) for v in fr)
            w, h = max(w, x + fw), max(h, y + fh)
    if w <= 0 or h <= 0:
        return None, None
    return _gnum(w), _gnum(h)


def _view_data(out: Any, run_dir: Path | None, trees: TreeStore) -> dict[str, Any]:
    # One screenshot and one tree per step, resolved by `step_view` — the same choice the serve
    # editor's picker and the triage context make, so no consumer disagrees about which screen a
    # step "is". The candidates are filtered to the files that are actually there: a report
    # re-rendered from a stored run (`serve/artifacts.py`) can name a screenshot the store no longer
    # holds, and choosing it would emit a broken `<img>` and an element viewer with nothing to draw
    # frames on, while the `before.png` beside it sits unused.
    view = step_view(
        ((a.kind, a.name, a.depicts) for a in out.artifacts),
        exists=None if run_dir is None else lambda name: (run_dir / name).exists(),
    )
    # The captured elements travel inside the report (`TreeStore`), so the viewer also works on a
    # report opened from `file://`.
    tree: int | None = None
    count = 0
    if view.elements is not None and run_dir is not None:
        data = _read_json(run_dir, view.elements)
        if isinstance(data, list):
            els = [e for e in data if isinstance(e, dict)]
            # The extent goes out only for a pair that describes one screen. It is the whole input
            # to the viewer's frame mapping, so withholding it is all `report.js` needs to draw no
            # frame at all (`tvHighlight` hides the box unless the extent is positive) — the honest
            # rendering when the frames would land on pixels they never described.
            screen_w, screen_h = _screen_rect(els) if view.paired else (None, None)
            count = len(els)
            tree = trees.add([_tree_row(e) for e in els], screen_w, screen_h)
    return {
        "shot": view.screenshot,
        "tree": view.elements,
        "tree_index": tree,
        "tree_count": count,
        "unpaired": not view.paired,
        "alt": f"step {out.index} result",
    }


def _step_run_row(
    i: int,
    step_def: dict[str, Any] | None,
    out: Any,
    run_dir: Path | None,
    trees: TreeStore,
    at: float,
    from_: str | None = None,
    line: int | None = None,
    group: str | None = None,
    group_id: int | None = None,
    act: float | None = None,
) -> dict[str, Any]:
    """One executed step's row. `at` is its already-derived seconds into the recording (BE-0348).

    `act` is where in that recording the step's action landed (`_acted_seconds`), or None for a step
    that recorded no actuation instant. It becomes the row's `data-t-act`, the instant the report
    highlights the row at and seeks a row click to, because the screen changes once the action
    lands — on a backend that reads the tree first, seconds after `at`.

    `line` is the step's original 1-based line number in the scenario file, when the caller could
    recover one (`html.scenario_source_meta`) — None wherever it could not. `group` / `group_id`
    come from the step definition's own `_reportGroup` / `_reportGroupId` (set by `expand()` when
    the step came from a `group:` block); `_fold_groups` below uses `group_id` to find a run of
    consecutive rows to fold, and `group` to label the fold's heading.
    """
    at_text = f"{at:.1f}s"
    # The step's own end instant — its `before`/`after` moment in the recording, not the
    # scenario-level `setup`/`cleanup` phases this table sits beside. A second jump target only
    # when it reads differently from the start: a near-instant tap would otherwise show two
    # identical-looking buttons. Computed once: the button's visible text and its seek target
    # must agree, and a second copy of this arithmetic could drift from this one silently.
    end_s = at + max(0.0, out.duration_s)
    end_text = f"{end_s:.1f}s"
    # The step's own elapsed time — how long the action itself took, shown at the end of the `at`
    # cell so a slow step (a long `wait`, a sluggish gesture) is visible without opening the
    # recording. Gated the same way as `at_end`: a near-instant step would otherwise show a noisy
    # "(0.0s)" on every row.
    elapsed = f"{end_s - at:.1f}s" if end_text != at_text else None
    # Where a click on the row lands: its action instant when it has one (report.js's
    # `rowSwitchTime`), so the hover title names the same place the click then seeks to.
    click_s = max(at, act) if act is not None else at
    return {
        "rowcls": f"srow {'ok' if out.ok else 'ng'}",
        "data_t": f"{at:.3f}",
        "data_t_end": f"{end_s:.3f}" if end_text != at_text else None,
        # Never before `at`: the report's own zero clamp can lift `at` past an action that landed
        # before the recording's first frame, and the pair must still read in order.
        "data_t_act": f"{click_s:.3f}" if act is not None else None,
        "title": f"jump to {click_s:.1f}s in the recording",
        "num": str(i),
        "numcls": None,
        "line": line,
        "result": {"cls": "ok" if out.ok else "ng", "text": "PASS" if out.ok else "FAIL"},
        "action": _action_data(step_def, out.action),
        # Which declared target ran this step (BE-0428), shown beside the action so a reader of a
        # cross-platform scenario can tell the app-side rows from the web-side ones. Empty — and so
        # rendered as nothing at all — for a scenario that declares no targets.
        "target": out.target,
        "detail": _step_detail(step_def, from_),
        "at": at_text,
        "elapsed": elapsed,
        "at_end": end_text if end_text != at_text else None,
        "view": _view_data(out, run_dir, trees),
        "reason": out.reason if (not out.ok and out.reason) else None,
        "expand": None,
        "alerts": _alert_rows(out.alerts),
        "actuations": _actuation_rows(out.actuations, out.started_at),
        "dropped_actuations": out.dropped_actuations,
        "generated": out.generated,
        "system_alert": (
            {"label": out.system_alert.label, "rule": out.system_alert.rule}
            if out.system_alert is not None
            else None
        ),
        "before_screenshot": (
            {"source": out.before_screenshot.source, "declined": out.before_screenshot.declined}
            if out.before_screenshot is not None
            else None
        ),
        "warnings": list(out.warnings),
        "parallel_exchanges": [
            {
                "position": e.position,
                "start": f"+{e.start_offset_s:.3f}s",
                "duration": f"{e.duration_s:.3f}s",
                "result": str(e.status) if e.status is not None else e.error,
            }
            for e in out.parallel_exchanges
        ],
        "group": group,
        "group_id": group_id,
        # The outcome's own index, so a phase's `http` exchange finds its row (BE-0524).
        "index": out.index,
        "http": None,
    }


def _alert_rows(alerts: list[AlertEvent]) -> list[dict[str, Any]]:
    """One display row per dismissed prompt, including its kind (an alert vs. a notification banner)."""
    return [{"label": a.label, "kind": a.kind, "unconfirmed": a.unconfirmed} for a in alerts]


def _actuation_rows(
    actuations: list[Actuation], started_at: float | None = None
) -> list[dict[str, Any]]:
    """One display row per actuation: the gesture, its geometry, and the channel that carried it.

    A record with no coordinate (a handle-based iOS tap, an Android device-side gesture) shows its
    resolved frame instead, so a reader always sees *where* — and `via` says whether the number is the
    point that was sent or the bounds the far side resolved from.

    `started_at`, when given, is the owning step's start: each record then shows how long after it
    the action went out, which is the gap between a row's `at` and the moment the recording changes.
    """
    rows = []
    for a in actuations:
        points = " → ".join(f"({_gnum(x)}, {_gnum(y)})" for x, y in a.points)
        frame = (
            f"[{_gnum(a.frame[0])}, {_gnum(a.frame[1])} {_gnum(a.frame[2])}×{_gnum(a.frame[3])}]"
            if a.frame is not None
            else ""
        )
        params = [
            f"{name} {_gnum(v)}"
            for name, v in (("for", a.duration_s), ("scale", a.scale), ("rad", a.radians))
            if v is not None
        ]
        # A `press` record names its key and repeat count (BE-0527): without them the row cannot say
        # which key went out. `key` is a fixed vocabulary name, never authored text.
        if a.key is not None:
            params.append(f"key {a.key}")
        if a.count is not None:
            params.append(f"× {a.count}")
        rows.append(
            {
                "gesture": a.gesture,
                "via": a.via,
                # Shown for a frame too, not only a point: a frame is in a coordinate space as much as
                # a coordinate is, and on a WebView record that space is the WebView's own — the
                # difference between a comparable number and a misleading one.
                "unit": a.unit if (a.points or a.frame) else "",
                "points": points,
                "frame": frame,
                "target": a.target or "",
                "params": " · ".join(params),
                # A refused attempt (a stale handle, a declined device-side gesture) must not read as
                # one that landed; `None` means the channel gave no separate answer.
                "refused": a.accepted is False,
                # Why this element rather than the one the selector named. Empty on the ordinary
                # path, so a reader sees the token only where a driver really substituted.
                "substitution": a.substitution or "",
                # Only the verdicts a reader must act on: a delivered touch is the ordinary case.
                "delivery": a.delivery if a.delivery in ("dropped", "unverified") else "",
                "lag": (
                    f"+{max(0.0, a.at - started_at):.2f}s"
                    if a.at is not None and started_at is not None
                    else ""
                ),
            }
        )
    return rows


def _step_skip_row(
    i: int,
    step_def: dict[str, Any] | None,
    from_: str | None = None,
    line: int | None = None,
    group: str | None = None,
    group_id: int | None = None,
) -> dict[str, Any]:
    return {
        "rowcls": "skip",
        "data_t": None,
        "data_t_end": None,
        "title": None,
        "num": str(i),
        "numcls": None,
        "line": line,
        "result": {"cls": "", "text": "—"},
        "action": _action_data(step_def, None),
        "detail": _step_detail(step_def, from_),
        "at": "",
        "elapsed": None,
        "at_end": None,
        "view": None,
        "reason": None,
        "expand": None,
        "group": group,
        "group_id": group_id,
    }


def _nx_pairs(d: dict[str, Any], fields: list[tuple[str, str]]) -> list[tuple[str, dict[str, Any]]]:
    """Build (label, value) pairs for an exchange's collapsible settings table.

    Built from a list of (label, key) — tokens for scalars, header lists, and body blocks.
    """
    pairs: list[tuple[str, dict[str, Any]]] = []
    for label, key in fields:
        v = d.get(key)
        if key == "method":
            pairs.append((label, {"kind": "parts", "parts": [("kw", str(v or "req"))]}))
        elif key == "endpoint":
            ep = str(d.get("url") or d.get("path") or "")
            if ep:
                pairs.append((label, {"kind": "parts", "parts": [("str", ep)]}))
        elif key == "status" and v is not None:
            pairs.append((label, {"kind": "parts", "parts": [("num", str(v))]}))
        elif key == "durationMs" and isinstance(v, (int, float)) and not isinstance(v, bool):
            pairs.append((label, {"kind": "parts", "parts": [("num", f"{v:.0f} ms")]}))
        elif key in ("requestHeaders", "responseHeaders") and isinstance(v, dict) and v:
            pairs.append((label, {"kind": "headers", "pairs": list(v.items())}))
        elif key in ("requestBody", "responseBody") and isinstance(v, str) and v:
            pairs.append((label, {"kind": "body", "text": _truncate(v)}))
    return pairs


def _exchange_summary(d: dict[str, Any], fallback: str) -> list[Part]:
    endpoint = str(d.get("url") or d.get("path") or "")
    return [("str", endpoint)] if endpoint else [("kw", fallback)]


def _request_row(d: dict[str, Any], at: float) -> dict[str, Any]:
    """A request row.

    Its detail cell is just the endpoint (a click target); the full settings table renders in a
    separate full-width row below (so it gets the whole width instead of the cramped detail column).
    """
    method = str(d.get("method") or "req")
    pairs = _nx_pairs(
        d,
        [
            ("method", "method"),
            ("endpoint", "endpoint"),
            ("headers", "requestHeaders"),
            ("body", "requestBody"),
        ],
    )
    return {
        "rowcls": "nrow xrow",
        "data_t": None,
        "title": None,
        "num": "→",
        "numcls": "nix",
        "result": None,
        "action": {"label": method, "cls": "act-net"},
        "detail": {
            "kind": "nxsummary",
            "summary": _exchange_summary(d, method),
            "name": None,
            "caps": [],
        },
        "expand": {"pairs": pairs},
        "at": f"{at:.1f}s",
        "view": None,
        "reason": None,
    }


def _response_row(d: dict[str, Any], at: float) -> dict[str, Any]:
    status = d.get("status")
    pairs = _nx_pairs(
        d,
        [
            ("status", "status"),
            ("duration", "durationMs"),
            ("headers", "responseHeaders"),
            ("body", "responseBody"),
        ],
    )
    return {
        "rowcls": "nrow xrow",
        "data_t": None,
        "title": None,
        "num": "←",
        "numcls": "nix",
        "result": {
            "cls": _status_class(status),
            "text": str(status) if status is not None else "—",
        },
        "action": {"label": "response", "cls": "act-net"},
        "detail": {
            "kind": "nxsummary",
            "summary": _exchange_summary(d, "response"),
            "name": None,
            "caps": [],
        },
        "expand": {"pairs": pairs},
        "at": f"{at:.1f}s",
        "view": None,
        "reason": None,
    }


def _row_failed(row: dict[str, Any]) -> bool:
    result = row.get("result")
    return isinstance(result, dict) and result.get("cls") == "ng"


def _fold_groups(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Insert one heading row per run of consecutive rows sharing a `group_id`.

    A row with no `group_id` (an ordinary step, or a network exchange row — never tagged, by
    scope) passes through unchanged and ends any run in progress. A network exchange row or a
    not-run step can therefore split one `group:` invocation into more than one run, each getting
    its own heading — an accepted scope limit, not a bug: this function only ever sees the flat,
    already-ordered row list the caller built, with no way to tell "this invocation, elsewhere in
    the list" from "a different invocation that reused the same name".

    A run containing a failing row (`_row_failed`) is marked open (`hidden` left unset on its
    member rows and the heading); a run with no failure is marked closed (`hidden: True`), so
    `report.html.j2` renders it collapsed until a reader opens it.
    """
    out: list[dict[str, Any]] = []
    i, n = 0, len(rows)
    while i < n:
        gid = rows[i].get("group_id")
        if gid is None:
            out.append(rows[i])
            i += 1
            continue
        j = i
        while j < n and rows[j].get("group_id") == gid:
            j += 1
        run = rows[i:j]
        open_ = any(_row_failed(row) for row in run)
        # Keyed on this fragment's own occurrence, not the shared `gid`: two fragments split from
        # one `group:` invocation (a network exchange row, or a not-run tail, breaking the run)
        # would otherwise both carry the same `data-group-id`, and toggling one fragment's heading
        # in `report.js` would then un-hide (or re-hide) the other fragment's rows too.
        fold_id = f"{gid}-{len(out)}"
        out.append(
            {
                "heading": {
                    "name": run[0].get("group"),
                    "count": len(run),
                    "id": fold_id,
                    "open": open_,
                }
            }
        )
        for row in run:
            row["hidden"] = not open_
            row["group_id"] = fold_id
        out.extend(run)
        i = j
    return out


def _merged_rows(
    r: RunResult,
    plan: list[dict[str, Any]],
    exchanges: list[tuple[str, dict[str, Any]]],
    run_dir: Path | None,
    trees: TreeStore,
    step_lines: list[int] | None = None,
) -> list[dict[str, Any]]:
    """Step rows plus the observed exchanges (split request/response) interleaved in time order.

    Steps and exchanges both record absolute wall-clock instants, and the timeline sorts on those.
    The recording-relative seconds it displays are derived here, once, against each target's own
    video (BE-0348, BE-0428), so they are not comparable across targets.

    `exchanges` pairs each observed exchange with the target whose collector saw it, "" when the
    run has only one.

    `step_lines[i]`, when given, is step *i*'s original line number in the scenario file; it is
    looked up positionally, same as `plan[i]`.

    Not-run steps trail at the end in plan order.
    """
    by_index = {s.index: s for s in r.steps}
    total = max(len(plan), len(r.steps))
    # Provenance to display per step, grouped in plan order so a run of identical consecutive
    # `from:` is labeled once (BE-0044); each step keeps its own value regardless of time sorting.
    shown_from = grouped_provenance(
        [(plan[i].get("from") if i < len(plan) else None) for i in range(total)]
    )

    def line(i: int) -> int | None:
        return step_lines[i] if step_lines and i < len(step_lines) else None

    def group_of(i: int) -> str | None:
        return plan[i].get("_reportGroup") if i < len(plan) else None

    def group_id_of(i: int) -> int | None:
        return plan[i].get("_reportGroupId") if i < len(plan) else None

    timed: list[tuple[float, int, dict[str, Any]]] = []
    skipped: list[dict[str, Any]] = []
    for i in range(total):
        step_def = plan[i] if i < len(plan) else None
        out = by_index.get(i)
        if out is None:
            skipped.append(
                _step_skip_row(i, step_def, shown_from[i], line(i), group_of(i), group_id_of(i))
            )
        else:
            anchor = _anchor_for(r, out.target)
            at = video_seconds(out.started_at, video_anchor_s=anchor)
            timed.append(
                (
                    out.started_at,
                    0,
                    _step_run_row(
                        i,
                        step_def,
                        out,
                        run_dir,
                        trees,
                        at,
                        shown_from[i],
                        line(i),
                        group_of(i),
                        group_id_of(i),
                        act=_acted_seconds(out, anchor),
                    ),
                )
            )
    for target, d in exchanges:
        started = _as_float(d.get("startedAt"))
        anchor = _anchor_for(r, target)
        t0 = video_seconds(started, video_anchor_s=anchor)
        dur_s = _as_float(d.get("durationMs")) / 1000.0
        request, response = _request_row(d, t0), _response_row(d, t0 + dur_s)
        if target:
            request["target"] = response["target"] = target
        timed.append((started, 1, request))
        timed.append((started + dur_s, 2, response))
    timed.sort(key=lambda x: (x[0], x[1]))
    return _fold_groups([row for _, _, row in timed] + skipped)


def _phase_rows(
    outcomes: list[Any],
    plan: list[dict[str, Any]],
    r: RunResult,
    run_dir: Path | None,
    trees: TreeStore,
) -> list[dict[str, Any]]:
    """A `setup` / `cleanup` phase's step rows (BE-0392), in the order the phase ran them.

    A plain list, not `_merged_rows`: the network exchanges are interleaved into the scenario's own
    timeline once, and repeating them beside setup and teardown would double-count them. Rows pair
    with their definition by the outcome's own `index`, the same way `_merged_rows` does. That
    inherits `_merged_rows`' limit as well: a container step (`if` / `forEach` / `web`) numbers its
    nested steps from the same counter, so the rows after it pair with the wrong definition and the
    container's own successors render with none. Not-run steps trail in plan order, the same
    disclosure `_merged_rows` gives: a phase that stopped partway through must show which steps never
    started rather than an unexplained short list.
    """
    shown_from = grouped_provenance([d.get("from") for d in plan])
    by_index = {out.index: out for out in outcomes}
    rows: list[dict[str, Any]] = []
    for i in range(max(len(plan), len(outcomes))):
        step_def = plan[i] if i < len(plan) else None
        from_ = shown_from[i] if i < len(shown_from) else None
        group = step_def.get("_reportGroup") if step_def else None
        group_id = step_def.get("_reportGroupId") if step_def else None
        out = by_index.get(i)
        if out is None:
            rows.append(_step_skip_row(i, step_def, from_, group=group, group_id=group_id))
            continue
        anchor = _anchor_for(r, out.target)
        at = video_seconds(out.started_at, video_anchor_s=anchor)
        rows.append(
            _step_run_row(
                i,
                step_def,
                out,
                run_dir,
                trees,
                at,
                from_,
                group=group,
                group_id=group_id,
                act=_acted_seconds(out, anchor),
            )
        )
    _name_components(rows, plan)
    return _fold_groups(rows)


def _name_components(rows: list[dict[str, Any]], plan: list[dict[str, Any]]) -> None:
    """Label each run of steps one `hooks` component added with its file, once (BE-0512)."""
    shown = grouped_provenance([d.get("_component") for d in plan])
    for row, component in zip(rows, shown, strict=False):
        detail = row.get("detail")
        if component and isinstance(detail, dict):
            detail["component"] = component


def _cleanup_rows(
    r: RunResult,
    rules: list[dict[str, Any]],
    run_dir: Path | None,
    trees: TreeStore,
) -> list[dict[str, Any]]:
    """The `cleanup` phase's step rows (BE-0392), each lined up with the rule that declared it.

    Only the rules the run dispatched contribute — `r.after_verdict` says which, since the failure
    string can no longer say once a cleanup step's own reason has been folded into it. Within a
    dispatched rule the outcomes are consumed in order, and the phase stops a rule at its first
    failing step, so the rest of that rule's steps (and every rule left when a cancelled run's
    teardown budget ran out) show as not-run rather than silently vanishing.

    One shape this ordering cannot resolve: a container step (`if` / `forEach` / `web`) inside a rule
    records its nested steps' outcomes in the same list, so the rows after it in that rule pair with
    the wrong definition. Neither `_phase_rows` nor `_merged_rows` resolves it either — they key on
    the outcome's own `index`, which a container's nested steps also consume — so every step table
    shares the shift rather than this one alone. The verdict, the JUnit body, and the CTRF record are
    unaffected; only the attribution in these blocks is.
    """
    rows: list[dict[str, Any]] = []
    cursor = 0
    for rule in rules:
        on = str(rule.get("on") or "")
        if on != "always" and on != r.after_verdict:
            continue
        steps = rule.get("steps") or []
        shown_from = grouped_provenance([d.get("from") for d in steps])
        stopped = False
        for i, step_def in enumerate(steps):
            group = step_def.get("_reportGroup")
            group_id = step_def.get("_reportGroupId")
            # The `#` cell carries the rule's outcome word, so a reader can tell teardown that ran
            # unconditionally from teardown this run's verdict selected without a second table. An
            # executed step is numbered by its own outcome index — the phase numbers its steps once
            # across every rule — so the HTML, the JUnit body, and the evidence directory name the
            # same step. A step that never ran has no such number, and says so.
            if stopped or cursor >= len(r.after_outcomes):
                row = _step_skip_row(i, step_def, shown_from[i], group=group, group_id=group_id)
                row["num"] = f"{on}·—"
            else:
                out = r.after_outcomes[cursor]
                cursor += 1
                anchor = _anchor_for(r, out.target)
                at = video_seconds(out.started_at, video_anchor_s=anchor)
                row = _step_run_row(
                    i,
                    step_def,
                    out,
                    run_dir,
                    trees,
                    at,
                    shown_from[i],
                    group=group,
                    group_id=group_id,
                    act=_acted_seconds(out, anchor),
                )
                row["num"] = f"{on}·{out.index}"
                stopped = not out.ok
            rows.append(row)
        _name_components(rows[len(rows) - len(steps) :], steps)
    return _fold_groups(rows)


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _preconditions_rows(definition: dict[str, Any] | None) -> list[tuple[str, str]]:
    # The grouped shape BE-0452, BE-0469, and BE-0470 introduced; a stored plan from before is upgraded on load.
    pre = _mapping((definition or {}).get("preconditions"))
    subject = _mapping(pre.get("subject"))
    launch = _mapping(subject.get("launch"))
    rows: list[tuple[str, str]] = []
    if subject.get("reinstall"):
        rows.append(("reinstall", str(subject["reinstall"])))
    if launch.get("deeplink"):
        rows.append(("deeplink", str(launch["deeplink"])))
    rows.extend(
        ("locale", str(block["locale"]))
        for block in _mapping(pre.get("device")).values()
        if _mapping(block).get("locale")
    )
    rows += [(str(k), str(v)) for k, v in _mapping(launch.get("env")).items()]
    if launch.get("args"):
        rows.append(("launch args", " ".join(launch["args"])))
    return rows


def _visual_row(ev: Any, ok: bool) -> dict[str, Any] | None:
    """The baseline/actual/diff image strip for a `visual` expectation.

    `ev` is the AssertionResult.visual evidence (run-dir-relative image paths). The Approve button
    (functional only under `serve`) is offered whenever the comparison did not pass.
    """
    if ev is None:
        return None
    sid = ev.actual.rsplit("/", 1)[0] if "/" in ev.actual else ""
    return {
        "baseline": ev.baseline,
        "actual": ev.actual,
        "diff": ev.diff,
        "diff_pct": f"{ev.diff_pct:.2f}%" if ev.diff_pct is not None else None,
        "missing": ev.missing,
        "approvable": not ok,
        "baseline_name": ev.baseline_name,
        "sid": sid,
        "engine": ev.engine,
        "element_scoped": ev.element_scoped,  # comparison cropped to one element (BE-0171)
        "masked_selectors": ev.masked_selectors,  # selectors that masked a region (BE-0171)
    }


def _expects_data(r: RunResult, definition: dict[str, Any] | None) -> dict[str, Any] | None:
    planned = (definition or {}).get("expect") or []
    if r.expect_results:
        rows: list[dict[str, Any]] = []
        for i, a in enumerate(r.expect_results):
            if i < len(planned):
                kind, target, comp = _assert_parts(planned[i])
            else:
                kind, target, comp = a.kind, [("", a.detail)], []
            cls = "ok" if a.ok else "ng"
            rows.append(
                {
                    "rowcls": cls,
                    "stcls": cls,
                    "status": "PASS" if a.ok else "FAIL",
                    "kind": kind,
                    "target": target,
                    "comp": comp,
                    "reason": a.reason if not a.ok else None,
                    "visual": _visual_row(a.visual, a.ok),
                }
            )
        return {
            "label": "expectations",
            "rows": rows,
            "alerts": _alert_rows(r.expect_alerts),
            "actuations": _actuation_rows(r.expect_actuations),
            "dropped_expect_actuations": r.dropped_expect_actuations,
            "warnings": r.expect_warnings,
        }
    if not planned and not r.expect_warnings:
        return None
    rows = []
    for a in planned:
        kind, target, comp = _assert_parts(a)
        rows.append(
            {
                "rowcls": "skip",
                "stcls": "",
                "status": "—",
                "kind": kind,
                "target": target,
                "comp": comp,
                "reason": None,
            }
        )
    # An `expect` read that faulted leaves no result, but the page may still have said why.
    return {"label": "expectations (not evaluated)", "rows": rows, "warnings": r.expect_warnings}
