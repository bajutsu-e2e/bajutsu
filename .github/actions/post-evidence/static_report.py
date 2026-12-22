"""Render a finished Bajutsu run as one self-contained HTML page that needs no JavaScript.

A pull request artifact page takes no attachments and does not run ``<script>`` blocks, so
``report.html`` shows neither its screenshots nor its tabs there. This page inlines a few
screenshots as ``data:`` URIs and folds with ``<details>``. Standard library only, like
``post_evidence``, whose manifest reader it shares.

Usage: ``static_report.py <run-dir> <output.html>``
"""

from __future__ import annotations

import base64
import html
import sys
from pathlib import Path
from typing import Any

import post_evidence as pe
from pr_artifact import _last_screenshot

# GitHub documents no body limit; this stays well under the sizes reported to be accepted.
MAX_PAGE_BYTES = 3_000_000

CSS = """
:root{color-scheme:light dark;--ink:light-dark(#1f2328,#e6edf3);--sub:light-dark(#656d76,#8d96a0);
--bg:light-dark(#fff,#0d1117);--line:light-dark(#d0d7de,#30363d);--soft:light-dark(#f6f8fa,#161b22);
--ok:light-dark(#1a7f37,#3fb950);--ng:light-dark(#cf222e,#f85149)}
body{margin:0;padding:20px;background:var(--bg);color:var(--ink);
font:14px/1.6 -apple-system,"Segoe UI","Hiragino Sans","Noto Sans JP",sans-serif}
h1{font-size:20px;margin:0 0 4px}h2{font-size:14px;color:var(--sub);margin:24px 0 8px}
.ok{color:var(--ok)}.ng{color:var(--ng)}.sub{color:var(--sub)}
details{border:1px solid var(--line);border-radius:6px;margin-bottom:6px}
details.ng{border-color:var(--ng)}
summary{cursor:pointer;padding:8px 12px;background:var(--soft);display:flex;gap:10px;
align-items:center;color:var(--ink)}
summary b{flex:1;font-weight:600}
.body{display:flex;flex-wrap:wrap;gap:16px;padding:12px;color:var(--ink)}
table{border-collapse:collapse;align-self:flex-start}
td{padding:3px 10px 3px 0;border-bottom:1px solid var(--line);vertical-align:top}
tr.ng td{color:var(--ng)}
.reason{color:var(--ng);flex-basis:100%;margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
figure{margin:0;max-width:100%}
figure img{display:block;width:240px;max-width:100%;border:1px solid var(--line);cursor:zoom-in}
figure input{display:none}
figure input:checked+label img{width:auto;cursor:zoom-out}
figcaption{color:var(--sub);font-size:12px;margin-bottom:4px}
"""


def _data_uri(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _target(step: dict[str, Any]) -> str:
    for actuation in step.get("actuations") or []:
        if actuation.get("target"):
            return str(actuation["target"])
    return str(step.get("target") or "")


def _steps(scenario: pe.ScenarioView) -> str:
    rows = []
    for step in scenario.steps:
        cls = ' class="ng"' if step.get("ok") is False else ""
        mark = "✗" if step.get("ok") is False else "✓"
        duration = step.get("duration_s")
        cells = (
            str(step.get("index", "")),
            mark,
            str(step.get("action") or ""),
            _target(step),
            f"{duration:.2f}s" if isinstance(duration, int | float) else "",
        )
        rows.append(f"<tr{cls}>" + "".join(f"<td>{html.escape(c)}</td>" for c in cells) + "</tr>")
    return f"<table>{''.join(rows)}</table>"


def _figure(key: str, path: Path, caption: str) -> str:
    return (
        f"<figure><figcaption>{html.escape(caption)}</figcaption>"
        f'<input type="checkbox" id="{key}"><label for="{key}">'
        f'<img src="{_data_uri(path)}" alt="{html.escape(caption)}"></label></figure>'
    )


def _scenario(run: pe.RunView, scenario: pe.ScenarioView, key: str, budget: int) -> str:
    parts = []
    if not scenario.ok:
        step = scenario.failed_step()
        reason = (step or {}).get("reason") or scenario.failure or "no reason recorded"
        parts.append(f'<p class="reason">{html.escape(str(reason))}</p>')
    parts.append(_steps(scenario))
    # A failed `expect` has no failed step, so its screen is the one the scenario ended on.
    at_step = None if scenario.ok else scenario.screenshot()
    name = at_step or _last_screenshot(scenario)
    if name and name.endswith(".png") and (run.path / name).is_file():
        path = run.path / name
        caption = "Screen at the failed step" if at_step else "Last screen"
        if path.stat().st_size * 4 // 3 <= budget:
            parts.append(_figure(key, path, caption))
        else:
            parts.append(f'<p class="sub">Screenshot omitted: {html.escape(name)}</p>')
    cls, attr = ("ok", "") if scenario.ok else ("ng", " open")
    mark = "PASS" if scenario.ok else "FAIL"
    return (
        f'<details class="{cls}"{attr}><summary><span class="{cls}">{mark}</span>'
        f"<b>{html.escape(scenario.name)}</b>"
        f'<span class="sub">{len(scenario.steps)} steps</span></summary>'
        f'<div class="body">{"".join(parts)}</div></details>'
    )


def _notices(runs: list[pe.RunView]) -> list[str]:
    """Why the counts may not cover the whole run, so a partial one never reads as a clean pass."""
    if not runs:
        return ["No results found."]
    notes = []
    for run in runs:
        if run.manifest is None:
            notes.append(f"The run did not complete: {run.key} has no manifest.json.")
        elif not run.schema_ok:
            notes.append(
                f"{run.key} has an unsupported manifest schema; its scenarios are omitted."
            )
    return notes


def render(runs: list[pe.RunView]) -> str:
    """The whole page: verdict, failed scenarios opened first, then the passing ones folded."""
    pairs = [(r, s) for r in runs if r.schema_ok for s in r.scenarios]
    failed = [p for p in pairs if not p[1].ok]
    passed = [p for p in pairs if p[1].ok]
    notices = _notices(runs)
    incomplete = '<span class="ng">incomplete</span> · ' if notices else ""
    body = [
        f'<h1>{incomplete}<span class="ng">{len(failed)} failed</span> · '
        f'<span class="ok">{len(passed)} passed</span></h1>',
        *(f'<p class="reason">{html.escape(note)}</p>' for note in notices),
        '<div class="sub">Click a screenshot to see it full size.</div>',
    ]
    size = len(CSS)
    for index, (title, group) in enumerate((("Failed", failed), ("Passed", passed))):
        if group:
            body.append(f"<h2>{title}</h2>")
        for number, (run, scenario) in enumerate(group):
            section = _scenario(run, scenario, f"s{index}-{number}", MAX_PAGE_BYTES - size)
            size += len(section.encode("utf-8"))
            body.append(section)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Bajutsu run</title><style>{CSS}</style></head><body>{''.join(body)}</body></html>"
    )


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(render(pe.load_runs(Path(sys.argv[1]))), encoding="utf-8")
