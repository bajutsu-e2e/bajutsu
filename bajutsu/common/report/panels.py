"""Panel data for the report tabs.

Result, Network, Device Log, App Trace, plus the per-scenario assembly that ties the rows and
panels together.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from bajutsu.common.cancellation import is_cancelled_failure
from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.report.format import (
    _LOG_MAX_LINES,
    _fmt_duration,
    _read_json,
    _read_lines,
    _status_class,
    _truncate,
    video_seconds,
)
from bajutsu.common.report.rows import (
    _anchor_for,
    _cleanup_rows,
    _expects_data,
    _merged_rows,
    _phase_rows,
    _preconditions_rows,
)
from bajutsu.common.report.tree_store import TreeStore
from bajutsu.common.run_meta.object_store import content_type_for

# --- panel data (Result / Network / Device Log / App Trace) ---


def _exchange_host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _domain_allowed(host: str, domains: list[str]) -> bool:
    """No filter -> every exchange; otherwise the host must equal a listed domain or be a subdomain.

    `api.example.com` is allowed by `example.com`.
    """
    if not domains:
        return True
    host = host.lower()
    return any(host == d.lower() or host.endswith("." + d.lower()) for d in domains)


def _video_skip_reason(r: RunResult) -> str | None:
    """Why no video artifact reached this result, when the run itself disclosed one (BE-0020).

    Distinguishes a scenario a backend simply never records video for (no disclosure — the media
    area's ordinary "no recording") from one where a recording was expected but lost, e.g. to a
    mid-run backend crash — so the report says why instead of looking like a plain miss. Read
    run-wide rather than per target: `SkippedCapture` carries no target of its own (BE-0428 never
    extended it), so a gap on one declared target's recording is disclosed the same way regardless
    of how many targets recorded successfully.
    """
    return next((sc.reason for sc in r.skipped_captures if sc.kind == "video"), None)


def _videos(r: RunResult) -> list[dict[str, Any]]:
    """Every scenario-wide video this result carries (the primary's own plus every other target's).

    Each carries the small *offset* (seconds) its own recording started at relative to the first
    video in this list, so the report's sync script can turn any one recording's current position
    into every other one's without doing that arithmetic itself.

    Deliberately not each video's raw anchor: an absolute epoch instant looks enough like an
    ordinary `data-t` seconds-into-the-recording value that leaking one into the page risks it
    being fed to `currentTime` somewhere and seeking a player to a moment billions of seconds past
    its end (the same reasoning `video_seconds` and the HTML/JS sync script never expose one
    either). The two videos' anchors already fix their difference, so the offset carries everything
    the sync needs while the epoch itself never reaches the page.
    """

    def anchor_of(a: Artifact) -> float:
        return (
            r.video_anchor_s
            if not a.target
            else r.target_video_anchors.get(a.target, r.video_anchor_s)
        )

    video_arts = [a for a in r.artifacts if a.kind == "video"]
    webcam_arts = [a for a in r.artifacts if a.kind == "webcam"]
    if not video_arts and not webcam_arts:
        return []
    # The webcam starts on its own schedule, so it is one more recording in the sync group with an
    # offset against the first screen recording — or against itself when there is no screen one.
    reference = anchor_of(video_arts[0]) if video_arts else r.webcam_anchor_s
    # The primary's own video carries no `target` (only an extra target's does), but the primary
    # is still one named target of a multi-target run: `target_devices` is keyed primary first
    # (`{s.target_names[0]: lz, **others}` in the runner's pipeline), so its first key names it.
    # Only a stack of two or more videos needs the name, to tell the recordings apart.
    primary = next(iter(r.target_devices), "") if len(video_arts) > 1 else ""
    screens = [
        {
            "kind": "video",
            "target": a.target,
            "label": a.target or primary,
            "src": a.name,
            "offset": anchor_of(a) - reference,
            # Named by the artifact's real extension (mp4 for simctl/adb, webm for Playwright —
            # see `_interval_filename`), so the template can declare each `<video>`'s actual
            # container instead of a browser guessing it from a possibly-wrong Content-Type.
            "type": content_type_for(a.name),
            "approximate": False,
        }
        for a in video_arts
    ]
    # The webcam owns no step rows, so it carries no target: a row click seeks the recording that
    # owns the row and the group carries the webcam to the same instant through its offset.
    cams = [
        {
            "kind": "webcam",
            "target": "",
            "label": "webcam",
            "src": a.name,
            "offset": r.webcam_anchor_s - reference,
            "type": content_type_for(a.name),
            "approximate": r.webcam_anchor_approximate,
        }
        for a in webcam_arts[:1]
    ]
    return screens + cams


def _note_red_step(rows: list[dict[str, Any]], notes: list[str]) -> bool:
    """Hang the device notes on the first step row that failed; False when there is none (BE-0520)."""
    for row in rows:
        if notes and row.get("rowcls") == "srow ng":
            row["device_notes"] = notes
            return True
    return False


# How much of a step exchange's masked response body its row previews (BE-0524).
_HTTP_PREVIEW_LINES = 3
_HTTP_PREVIEW_CHARS = 300


def _http_summary(d: dict[str, Any], position: int, video_anchor_s: float) -> dict[str, Any]:
    """A step row's view of its `http` exchange: the status, the duration, and the body's start.

    *position* is the exchange's place in the Network panel, which the row's link opens.
    """
    item = _network_item(d, video_anchor_s)
    body = d.get("responseBody")
    preview = ""
    if isinstance(body, str) and body:
        lines = body.splitlines()
        preview = "\n".join(lines[:_HTTP_PREVIEW_LINES])[:_HTTP_PREVIEW_CHARS]
        if len(lines) > _HTTP_PREVIEW_LINES or len(preview) < len(body):
            preview += "…"
    return {
        "status": item["status"],
        "status_cls": item["status_cls"],
        "dur": item["dur"],
        "error": str(d.get("error") or ""),
        "attempts": d.get("attempts"),
        "preview": preview,
        "nx": position,
    }


def _http_items(
    exchanges: list[dict[str, Any]], video_anchor_s: float
) -> dict[tuple[str, int], dict[str, Any]]:
    """Each `http` step's summary, keyed by its (`phase`, `stepIndex`) pair (BE-0524).

    Each phase numbers its outcomes from zero, so the index alone would put a setup exchange on
    a main step's row.
    """
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for position, d in enumerate(exchanges):
        index = d.get("stepIndex")
        if d.get("source") == "step" and isinstance(index, int) and not isinstance(index, bool):
            out[(str(d.get("phase") or ""), index)] = _http_summary(d, position, video_anchor_s)
    return out


def _attach_http(
    rows: list[dict[str, Any]],
    phase: str,
    items: dict[tuple[str, int], dict[str, Any]] | None,
) -> None:
    if not items:
        return
    for row in rows:
        index = row.get("index")
        if isinstance(index, int) and (phase, index) in items:
            row["http"] = items[(phase, index)]


def _evidence_target(r: RunResult, art: Artifact) -> str:
    """Which declared target's evidence *art* is, or "" when it names no single target.

    A run that declares a second target nests every target's files under `<sid>/<name>/`, which is
    the only record a `network.json` carries of its target; a run that declares at most one keeps
    them at bare `<sid>/`, where the artifact's own `target` is the only answer. A `shared` file
    holds several targets' evidence, so its directory credits none of them.
    """
    if art.shared:
        return ""
    parts = art.name.split("/")
    nested = parts[parts.index(r.sid) + 1 : -1] if r.sid and r.sid in parts else []
    return "/".join(nested) or art.target


def _per_target(r: RunResult, kind: str) -> list[tuple[str, Artifact]]:
    """Every artifact of *kind*, each with its target, in the order the run recorded them."""
    return [(_evidence_target(r, a), a) for a in r.artifacts if a.kind == kind]


def _labeled(panel: dict[str, Any], target: str, position: int) -> dict[str, Any]:
    """Name *panel*'s target on its tab, and keep a later panel's key apart from the first's."""
    if position:
        panel["key"] = f"{panel['key']}-{position}"
    if target:
        panel["label"] = f"{panel['label']} ({target})"
    return panel


def _result_panel(
    r: RunResult,
    definition: dict[str, Any] | None,
    source: str | None,
    exchanges: list[tuple[str, dict[str, Any]]],
    run_dir: Path | None,
    trees: TreeStore,
    step_lines: list[int] | None,
    http_items: dict[tuple[str, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    plan = (definition or {}).get("steps") or []
    # The lifecycle phases render as their own blocks (BE-0392), never folded into the numbered
    # steps: a reviewer can tell setup and teardown from the scenario under test at a glance,
    # which a `preconditions.setup` prelude spliced into `steps` gives no way to do.
    setuprows = _phase_rows(
        r.before_outcomes, (definition or {}).get("setup") or [], r, run_dir, trees
    )
    steprows = _merged_rows(r, plan, exchanges, run_dir, trees, step_lines)
    cleanuprows = _cleanup_rows(r, (definition or {}).get("cleanup") or [], run_dir, trees)
    for phase, rows in (("setup", setuprows), ("", steprows), ("cleanup", cleanuprows)):
        _attach_http(rows, phase, http_items)
    noted = _note_red_step(setuprows + steprows + cleanuprows, r.device_notes)
    return {
        "kind": "result",
        "key": "steps",
        "label": "Result",
        "source": source,
        "preconditions": _preconditions_rows(definition),
        "setuprows": setuprows,
        "steprows": steprows,
        "cleanuprows": cleanuprows,
        # Only what no step row could carry: an `expect` failure, or a result with no step at all.
        "devicenotes": [] if noted else r.device_notes,
        # The setup blocks and cleanup rules the run skipped for their `when` (BE-0513).
        "skippedblocks": (definition or {}).get("skippedBlocks") or [],
        "expects": _expects_data(r, definition),
    }


def _device_rows(
    backend: str, device_name: str, runtime: str, udid: str, engine: str = ""
) -> list[tuple[str, str]]:
    """One device's environment rows: device / OS / actuator / engine / udid.

    Unknown fields (e.g. the fake driver names no device) are omitted, so an unresolvable value
    leaves its row out rather than showing a blank one. `engine` is a web target's own fixed
    rendering engine (BE-0428); empty for a non-web target, so it drops out the same way.
    """
    rows = [
        ("device", device_name),
        ("OS", runtime),
        ("actuator", backend),
        ("engine", engine),
        ("udid", udid),
    ]
    return [(label, value) for label, value in rows if value]


def _environment_panel(r: RunResult) -> dict[str, Any]:
    """The device(s) the scenario ran on — model / OS / actuator / udid — shown beside Result.

    A multi-target scenario has no single device to name, so it lists one group per declared
    target — its own name as a sub-heading over its own unprefixed rows — instead of the run's
    singular fields, which are empty there (BE-0428). A target that resolved no device at all
    (a web lane before it opens, a crashed lease) contributes an empty group, dropped here rather
    than shown as a bare name with nothing under it.
    """
    if r.target_devices:
        sim = [
            {"name": name, "rows": rows}
            for name, info in r.target_devices.items()
            if (
                rows := _device_rows(
                    info.backend, info.device_name, info.device_runtime, info.device, info.engine
                )
            )
        ]
    else:
        rows = _device_rows(r.backend, r.device_name, r.device_runtime, r.device)
        sim = [{"name": "", "rows": rows}] if rows else []
    skips = [{"kind": sc.kind, "reason": sc.reason} for sc in r.skipped_captures]
    ignored = [
        {"target": ig.target, "key": ig.key, "reason": ig.reason} for ig in r.ignored_settings
    ]
    injected = [
        {"target": c.target, "cookies": ", ".join(c.cookies), "storage_state": c.storage_state}
        for c in r.injected_contexts
    ]
    return {
        "kind": "env",
        "key": "env",
        "label": "Environment",
        "sim": sim,
        "skips": skips,
        "ignored": ignored,
        "injected": injected,
    }


def _network_item(d: dict[str, Any], video_anchor_s: float) -> dict[str, Any]:
    """One exchange's panel entry.

    `video_anchor_s` turns the exchange's absolute `startedAt` into the recording-relative `at`
    label the Result timeline also shows (BE-0348).
    """
    method = str(d.get("method") or "")
    status = d.get("status")
    target = str(d.get("path") or d.get("url") or "")
    dur = d.get("durationMs")
    started = d.get("startedAt")
    sections: list[dict[str, Any]] = []
    url = str(d.get("url") or "")
    if url and url != target:
        sections.append({"kind": "line", "label": "url", "text": url, "cls": ""})
    rh = d.get("requestHeaders")
    if isinstance(rh, dict) and rh:
        sections.append({"kind": "kv", "label": "request headers", "pairs": list(rh.items())})
    rb = d.get("requestBody")
    if isinstance(rb, str) and rb:
        sections.append({"kind": "pre", "label": "request body", "text": _truncate(rb)})
    sh = d.get("responseHeaders")
    if isinstance(sh, dict) and sh:
        sections.append({"kind": "kv", "label": "response headers", "pairs": list(sh.items())})
    sb = d.get("responseBody")
    if isinstance(sb, str) and sb:
        sections.append({"kind": "pre", "label": "response body", "text": _truncate(sb)})
    err = d.get("error")
    if err:
        sections.append({"kind": "line", "label": "error", "text": str(err), "cls": "err"})
    return {
        "method": method,
        "target": target,
        "at": f"{video_seconds(float(started), video_anchor_s=video_anchor_s):.1f}s"
        if isinstance(started, (int, float)) and not isinstance(started, bool)
        else "",
        "status": str(status) if status is not None else "—",
        "status_cls": _status_class(status),
        "dur": f"{float(dur):.0f} ms"
        if isinstance(dur, (int, float)) and not isinstance(dur, bool)
        else "",
        "mocked": bool(d.get("mocked")),
        "step": d.get("source") == "step",
        "sections": sections,
    }


def _network_panel(art: Artifact, data: Any, video_anchor_s: float) -> dict[str, Any]:
    # `data` is the already-parsed network.json (or None) — read once in `_scenario_data` and
    # shared with the result timeline, so a body-carrying network.json isn't parsed twice.
    if not isinstance(data, list) or not data:
        return {
            "kind": "network",
            "key": "net",
            "label": "Network",
            "empty": True,
            "link": art.name,
        }
    items = [_network_item(d, video_anchor_s) for d in data if isinstance(d, dict)]
    return {
        "kind": "network",
        "key": "net",
        "label": "Network",
        "empty": False,
        "link": art.name,
        "count": len(items),
        "plural": "exchange" if len(items) == 1 else "exchanges",
        "exchanges": items,
    }


def _log_panel(run_dir: Path | None, art: Artifact) -> dict[str, Any]:
    lines, total = _read_lines(run_dir, art.name, _LOG_MAX_LINES) if run_dir else (None, 0)
    if lines is None:
        return {"kind": "log", "key": "log", "label": "Device Log", "link": art.name, "lines": None}
    shown = len(lines)
    note = f"showing last {shown} of {total} lines · " if total > shown else ""
    return {
        "kind": "log",
        "key": "log",
        "label": "Device Log",
        "link": art.name,
        "lines": lines,
        "shown": shown,
        "note": note,
    }


def _trace_panel(run_dir: Path | None, art: Artifact) -> dict[str, Any]:
    data = _read_json(run_dir, art.name) if run_dir else None
    if not isinstance(data, list) or not data:
        return {
            "kind": "trace",
            "key": "trace",
            "label": "App Trace",
            "link": art.name,
            "empty": True,
        }
    rows = [
        (
            str(d.get("name", "")),
            str(d.get("durationMs", "")),
            str(d.get("begin", "")),
            str(d.get("end", "")),
        )
        for d in data
        if isinstance(d, dict)
    ]
    return {
        "kind": "trace",
        "key": "trace",
        "label": "App Trace",
        "link": art.name,
        "empty": False,
        "rows": rows,
    }


def evidence_dir(r: RunResult) -> str | None:
    """The scenario's evidence directory inside the run, which a share URL names (BE-0544).

    A `--browsers` pass or a `runsOn` run nests `<sid>` under its own directory, which only the
    re-rooted artifact paths record. None when the directory cannot be told apart from a sibling's.
    """
    if not r.sid:
        return None
    nested = bool(r.engine or r.coordinates)
    # A scenario that stopped in `setup` has artifacts in no other list.
    phases = (*r.steps, *r.before_outcomes, *r.after_outcomes)
    for a in itertools.chain(r.artifacts, *(step.artifacts for step in phases)):
        parts = a.name.split("/")
        if r.sid in parts[:-1]:
            directory = "/".join(parts[: parts.index(r.sid) + 1])
            # A stored matrix run may hold a phase path that was never re-rooted; it names no dir.
            if directory != r.sid or not nested:
                return directory
    if r.engine:
        return f"{r.engine}/{r.sid}"
    # Runs that `runsOn` conditions formed share one `sid`, so a bare one would be ambiguous.
    return None if r.coordinates else r.sid


def _scenario_data(
    r: RunResult,
    run_dir: Path | None,
    definition: dict[str, Any] | None,
    source: str | None,
    trees: TreeStore,
    source_file: str | None = None,
    step_lines: list[int] | None = None,
) -> dict[str, Any]:
    videos = _videos(r)
    net_filter = ((definition or {}).get("network") or {}).get("filter") or {}
    domains = net_filter.get("domains") or []
    step_exchanges: list[tuple[str, dict[str, Any]]] = []
    http_items: dict[tuple[str, int], dict[str, Any]] = {}
    network_panels: list[dict[str, Any]] = []
    for position, (target, net) in enumerate(_per_target(r, "network")):
        net_data = _read_json(run_dir, net.name) if run_dir is not None else None
        all_exchanges = (
            [d for d in net_data if isinstance(d, dict)] if isinstance(net_data, list) else []
        )
        # The target's own recording is what its times are shown against, as its steps' are.
        anchor = _anchor_for(r, target)
        panel = _labeled(_network_panel(net, net_data, anchor), target, position)
        network_panels.append(panel)
        # An `http` step's own exchange stays off the interleaved timeline: its step row already
        # summarizes it, and a setup or cleanup one does not belong among the main steps (BE-0524).
        step_exchanges += [
            (target, d)
            for d in all_exchanges
            if d.get("source") != "step"
            and _domain_allowed(_exchange_host(str(d.get("url") or "")), domains)
        ]
        for key, item in _http_items(all_exchanges, anchor).items():
            http_items[key] = {**item, "panel": panel["key"]}
    panels: list[dict[str, Any]] = [
        _result_panel(
            r, definition, source, step_exchanges, run_dir, trees, step_lines, http_items
        ),
        _environment_panel(r),
        *network_panels,
    ]
    for position, (target, dev) in enumerate(_per_target(r, "deviceLog")):
        panels.append(_labeled(_log_panel(run_dir, dev), target, position))
    for position, (target, trace) in enumerate(_per_target(r, "appTrace")):
        panels.append(_labeled(_trace_panel(run_dir, trace), target, position))
    return {
        "name": r.scenario,
        "evidence_dir": evidence_dir(r),
        # The run's coordinates when `runsOn` conditions formed it (BE-0452), shown beside the name
        # so one scenario's runs read apart; empty for a run no condition formed.
        "coordinates": r.coordinates,
        "ok": r.ok,
        # Shown in the header: a failure that no step or assertion row carries (a crash, an
        # unsupported step, a cancel) would otherwise be nowhere on the page.
        "failure": None if r.ok else r.failure,
        "cancelled": not r.ok and is_cancelled_failure(r.failure),
        # A multi-target scenario's chips name every declared target's backend and device rather
        # than one of them (BE-0428); the singular fields are empty there.
        "backend": r.backend
        or ", ".join(dict.fromkeys(d.backend for d in r.target_devices.values() if d.backend)),
        "device": r.device
        or ", ".join(dict.fromkeys(d.device for d in r.target_devices.values() if d.device)),
        "open": not r.ok,
        "description": (definition or {}).get("description"),
        "source_file": source_file,
        "duration": _fmt_duration(r.duration_s),
        "videos": videos,
        "video_note": None if any(v["kind"] == "video" for v in videos) else _video_skip_reason(r),
        "panels": panels,
    }
