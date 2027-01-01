"""Jinja rendering.

Turn RunResults into a pure-data context and render the self-contained report.html (templates
live in bajutsu/templates/).
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader

from bajutsu.common.cancellation import is_cancelled_failure
from bajutsu.common.capability.route_tokens import (
    HOOKS_KEY,
    report_annotations,
    report_hook_phases,
    report_notices,
)
from bajutsu.common.evidence.patterns import DEFINITIONS, RUN_DOCUMENT, Scope
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.report.ctrf import ctrf_json
from bajutsu.common.report.format import _fmt_duration
from bajutsu.common.report.identity_view import identity_lines
from bajutsu.common.report.manifest import (
    NOT_FOUND_MESSAGE,
    REDACTION_RULES_KEY,
    RerunRecord,
    _matrix,
    _run_backend,
    junit_xml,
    manifest_dict,
    not_applicable_name,
    not_found_name,
    run_cancelled,
    run_matrix,
    run_ok,
)
from bajutsu.common.report.panels import _scenario_data
from bajutsu.common.report.tree_store import TreeStore
from bajutsu.common.run_identity.step_chain import CHAIN_KEY, compute_chain
from bajutsu.common.scenario import Scenario, declared_name, dump_scenarios, scenario_dict


@dataclass(frozen=True)
class ScenarioPlanSource:
    """Where one scenario's report plan should be read from.

    Recovered from its on-disk file before setup/component expansion can rewrite its `steps`.
    `text` is the scenario's own verbatim YAML (comments intact) — None when `run/cli.py` could
    not recover it (e.g. it fed the run some other way), in which case the report falls back to a
    structured re-dump with no comments, exactly as it always has. `step_lines` is each of the
    scenario's `steps` items' original 1-based line number in that file; empty once the caller's
    own expansion changed the step list's shape, since a wrong line is worse than none.
    """

    file_name: str
    text: str | None
    step_lines: list[int]


def scenario_render_inputs(
    scenarios: list[Scenario],
    plan_sources: Mapping[str, ScenarioPlanSource] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """The renderer's per-scenario plan inputs, aligned with the scenarios.

    Returns `definitions` (structured) and `sources` (raw YAML) — a scenario's own verbatim text
    (comments intact) when `plan_sources` recovers one for it, else the structured re-dump this
    always fell back to. Shared by the run pipeline (initial bake) and the offline re-render
    (BE-0068); an offline re-render passes no `plan_sources` (the original file's text was never
    persisted), so it keeps re-dumping exactly as before.
    """
    plan_sources = plan_sources or {}

    def source(s: Scenario) -> str:
        plan = plan_sources.get(declared_name(s.name))
        return plan.text if (plan is not None and plan.text is not None) else dump_scenarios([s])

    return [scenario_dict(s) for s in scenarios], [source(s) for s in scenarios]


def scenario_source_meta(
    scenarios: list[Scenario],
    plan_sources: Mapping[str, ScenarioPlanSource] | None = None,
) -> tuple[list[str | None], list[list[int] | None]]:
    """Each scenario's originating file name and its steps' original line numbers.

    Aligned with `scenarios` (and so with `scenario_render_inputs`'s `sources`). Both are absent
    for a scenario `plan_sources` has nothing for; `step_lines` is also absent when the scenario's
    raw text itself was unavailable or its own line numbers were dropped as unreliable.
    """
    plan_sources = plan_sources or {}
    files: list[str | None] = []
    lines: list[list[int] | None] = []
    for s in scenarios:
        plan = plan_sources.get(declared_name(s.name))
        files.append(plan.file_name if plan is not None else None)
        if plan is not None and plan.text is not None and plan.step_lines:
            lines.append(plan.step_lines)
        else:
            lines.append(None)
    return files, lines


_TEMPLATE_DIR = Path(__file__).resolve().parent.parent.parent / "templates"


def _marked_cell(cell: Mapping[str, object] | None) -> dict[str, object] | None:
    """A matrix cell with its cancel mark, kept out of the manifest's own cell shape."""
    if cell is None:
        return None
    return {**cell, "cancelled": is_cancelled_failure(cell.get("failure"))}


def _matrix_view(results: list[RunResult]) -> dict[str, Any] | None:
    """The engine x scenario grid for the report, or None for a single-engine run (BE-0076).

    Reuses `_matrix` (the manifest's aggregation) and reshapes its `cells` into ordered rows of
    booleans aligned with the engine columns, so the template renders a plain table with no JS.
    """
    matrix = _matrix(results)
    if matrix is None:
        return None
    engines = matrix["engines"]
    scenarios = matrix["scenarios"]
    cells = matrix["cells"]
    rows = [
        {"scenario": s, "cells": [_marked_cell(cells[s].get(e)) for e in engines]}
        for s in scenarios
    ]
    return {"engines": engines, "rows": rows}


def _run_matrix_view(
    results: list[RunResult], not_applicable: Sequence[Mapping[str, str]]
) -> dict[str, Any] | None:
    """The scenario x coordinates grid for the report, or None when no condition formed runs (BE-0452).

    Reshapes `run_matrix` (the manifest's aggregation) into rows aligned with its columns, as
    `_matrix_view` does for engines, so the template renders a plain table with no JS.
    """
    grid = run_matrix(results, not_applicable)
    if grid is None:
        return None
    columns = grid["columns"]
    scenarios = grid["scenarios"]
    cells = grid["cells"]
    rows = [
        {"scenario": s, "cells": [_marked_cell(cells[s].get(c)) for c in columns]}
        for s in scenarios
    ]
    return {"columns": columns, "rows": rows}


# --- Jinja rendering ---


def _url_path(path: str) -> str:
    """A run-relative evidence path as a URL: a `#`, `?`, or `%` in a step's name is not syntax."""
    return "/".join(quote(part, safe="", errors="surrogatepass") for part in path.split("/"))


@functools.lru_cache(maxsize=1)
def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=True)
    env.filters["urlpath"] = _url_path
    return env


@functools.lru_cache(maxsize=2)
def _asset(name: str) -> str:
    return (_TEMPLATE_DIR / name).read_text(encoding="utf-8")


def html_report(
    run_id: str,
    results: list[RunResult],
    run_dir: Path | None = None,
    definitions: list[dict[str, Any]] | None = None,
    sources: list[str] | None = None,
    source_name: str | None = None,
    description: str | None = None,
    source_files: list[str | None] | None = None,
    step_lines: list[list[int] | None] | None = None,
    not_applicable: Sequence[Mapping[str, str]] = (),
    notices: Sequence[str] = (),
    hook_phases: Sequence[Mapping[str, Any]] = (),
    identity: Sequence[Mapping[str, object]] = (),
    annotations: Sequence[Mapping[str, Any]] = (),
    rerun: RerunRecord | None = None,
    aborted: str | None = None,
    mask: Callable[[str], str] | None = None,
) -> str:
    """A self-contained interactive HTML report (inline CSS + JS, no external assets).

    When `run_dir` is given the captured logs/traces are embedded inline (so the report
    works opened directly from disk); otherwise only the structure renders.
    `definitions` (structured) and `sources` (raw YAML), both aligned with `results`,
    drive the merged Result tab and its Rich/YAML toggle. `source_files` names each scenario's
    own originating file (shown beside its name); `step_lines` gives each scenario's steps'
    original line numbers in that file (shown beside each executed step), when `scenario_source_meta`
    could recover them — both are omitted wherever their entry is None. `not_applicable` holds the
    manifest's not-applicable records (BE-0452): the report counts them beside the passes and
    failures, places them in the run matrix, and lists each one's reason apart; a run with nothing
    but them executed nothing, so it reports FAIL. `notices` are run-level notes from the
    manifest's provenance (`report_notices`), listed apart without changing the verdict.
    `hook_phases` are the target's external hook commands (BE-0491), each list its own block with a
    link to that entry's log — apart from the scenarios' numbered steps, the way `setup` and
    `cleanup` already are, so a reader can tell preparation and teardown from what was under test.
    `identity` is the header's per-target build line (`identity_lines`, BE-0506). `annotations`
    are the `report_annotations` rows (BE-0546): each shows in its scenario's section, and the rest
    at run level, in a panel that stays outside every pass and fail count. `rerun` is set for a
    `run --rerun-failed` run (BE-0531): the report names the run it reran, lists each cell it could
    not find, and counts those and any not-applicable run as failures, as the manifest's `ok` does.
    `aborted` is the reason the run stopped before its own report: the header reads FAIL and the
    reason leads the notices.
    `mask` scrubs the element trees, which travel compressed and so out of reach of any pass over
    the returned page.
    """
    passed = sum(1 for r in results if r.ok)
    cancelled = sum(1 for r in results if not r.ok and is_cancelled_failure(r.failure))
    # A rerun was asked to confirm every cell it collected, so a cell it did not run fails it.
    unconfirmed = (len(rerun.not_found) + len(not_applicable)) if rerun is not None else 0

    # `definitions` / `sources` carry one entry per scenario, but a cross-browser matrix run's
    # `results` is the per-engine passes concatenated (every engine runs the same scenarios in
    # order), so a result's plan is at `i % len(definitions)` — positional for a single-engine run,
    # cycling per engine for a matrix run (BE-0076).
    def _plan(seq: list[Any] | None, i: int) -> Any | None:
        return seq[i % len(seq)] if seq else None

    trees = TreeStore(mask)
    scenarios = [
        _scenario_data(
            r,
            run_dir,
            _plan(definitions, i),
            _plan(sources, i),
            trees,
            _plan(source_files, i),
            _plan(step_lines, i),
        )
        for i, r in enumerate(results)
    ]
    run_annotations = []
    for row in annotations:
        # A matrix run repeats each scenario id once per pass, so the evidence subtree picks.
        section = next(
            (
                scenarios[i]
                for i, r in enumerate(results)
                if r.sid == row["sid"] and r.evidence_prefix == row["prefix"]
            ),
            None,
        )
        if row["sid"] and section is not None:
            section.setdefault("annotations", []).append(row)
        else:
            run_annotations.append(row)
    # Ordered-unique device count. A multi-target scenario names one device per declared target
    # rather than one for itself (BE-0428), so those count too — otherwise a run every one of whose
    # scenarios was multi-target would report "0 devices".
    devices = dict.fromkeys(
        device
        for r in results
        for device in ([r.device] if r.device else [d.device for d in r.target_devices.values()])
        if device
    )
    total_duration = _fmt_duration(sum(r.duration_s for r in results))
    return (
        _env()
        .get_template("report.html.j2")
        .render(
            run_id=run_id,
            passed=passed,
            failed=len(results) - passed - cancelled + unconfirmed,
            cancelled=cancelled,
            run_cancelled=run_cancelled(results, not_applicable, rerun, aborted),
            overall=run_ok(results, not_applicable, rerun, aborted),
            rerun_of=rerun.of if rerun is not None else "",
            not_found=[
                {"name": not_found_name(record), "reason": NOT_FOUND_MESSAGE}
                for record in (rerun.not_found if rerun is not None else ())
            ],
            backend=_run_backend(results),
            device_count=len(devices),
            total_duration=total_duration,
            css=_asset("report.css"),
            js=_asset("report.js"),
            scenarios=scenarios,
            tree_blob=trees.blob(),
            matrix=_matrix_view(results),
            run_matrix=_run_matrix_view(results, not_applicable),
            not_applicable=[
                {
                    "target": record.get("target", ""),
                    "name": not_applicable_name(record),
                    "reason": record.get("reason", ""),
                }
                for record in not_applicable
            ],
            source_name=source_name,
            description=description,
            notices=[*([f"run aborted: {aborted}"] if aborted else []), *notices],
            hook_phases=list(hook_phases),
            identity=list(identity),
            annotations=run_annotations,
        )
    )


def _sink(run_dir: Path, writer: RunArtifactWriter | None) -> RunArtifactWriter:
    """The run's sink, or one built for `run_dir` when the caller has no secret values to mask.

    An offline re-render (BE-0068) reads a finished run and knows nothing of the values the original
    run bound, so it gets an inert redactor — the sink's pattern backstop still runs (BE-0331).
    """
    return writer if writer is not None else RunArtifactWriter(run_dir, Redactor(None))


# The annotation rows' own keys, which the report links or groups by; every other string is masked.
_ANNOTATIONS = Scope(leaves=frozenset({"name", "entry", "owner", "sid", "prefix", "log", "href"}))


def write_html_and_junit(
    run_dir: Path,
    run_id: str,
    results: list[RunResult],
    definitions: list[dict[str, Any]] | None = None,
    sources: list[str] | None = None,
    source_name: str | None = None,
    description: str | None = None,
    provenance: dict[str, object] | None = None,
    writer: RunArtifactWriter | None = None,
    source_files: list[str | None] | None = None,
    step_lines: list[list[int] | None] | None = None,
    not_applicable: Sequence[Mapping[str, str]] = (),
    rerun: RerunRecord | None = None,
    aborted: str | None = None,
) -> None:
    """Write (or rewrite) report.html + junit.xml + ctrf.json under run_dir, leaving manifest.json untouched.

    The renderable half of the report: the initial bake calls it after the manifest, and the
    offline re-render (BE-0068) calls it alone to refresh a finished run from its stored model.
    `provenance` (the manifest's run-identity stamp) feeds the CTRF export's tool/environment
    fields and the report's notices, hook blocks, and build lines; None omits them. `run_dir` is read (the report embeds the run's captured logs inline);
    every write goes through `writer`. `source_files` / `step_lines` / `not_applicable` are
    `html_report`'s own — see there; JUnit and CTRF list each not-applicable record as skipped.
    """
    sink = _sink(run_dir, writer)
    # CTRF is a structured artifact, so the sink applies its own rules to it; give it the inputs as
    # they are, and each match is counted once.
    sink.write_json(
        "ctrf.json",
        ctrf_json(
            run_id,
            results,
            provenance=provenance,
            not_applicable=not_applicable,
            rerun=rerun,
            aborted=aborted,
        ),
    )
    # The two rendered files take the `redact.patterns` rules on every input instead (BE-0539): a
    # rule run over the markup could break the page or the XML.
    red = sink.redactor
    shown = red.mask_tree(results, RUN_DOCUMENT)
    skipped = red.mask_tree(list(not_applicable), RUN_DOCUMENT)
    shown_rerun = (
        RerunRecord(rerun.of, tuple(red.mask_tree(list(rerun.not_found), RUN_DOCUMENT)))
        if rerun is not None
        else None
    )
    shown_aborted = red.mask_tree(aborted, Scope())
    sink.write_text(
        "junit.xml", junit_xml(shown, skipped, shown_rerun, shown_aborted), patterns=False
    )
    sink.write_text(
        "report.html",
        html_report(
            run_id,
            shown,
            run_dir,
            red.mask_tree(definitions, DEFINITIONS),
            red.mask_tree(sources, Scope()),
            red.mask_tree(source_name, Scope()),
            red.mask_tree(description, Scope()),
            red.mask_tree(source_files, Scope()),
            step_lines,
            skipped,
            red.mask_tree(report_notices(provenance), Scope()),
            red.mask_tree(report_hook_phases((provenance or {}).get(HOOKS_KEY)), RUN_DOCUMENT),
            red.mask_tree(identity_lines(provenance), Scope(leaves=frozenset({"target"}))),
            red.mask_tree(report_annotations((provenance or {}).get(HOOKS_KEY)), _ANNOTATIONS),
            shown_rerun,
            shown_aborted,
            mask=functools.partial(sink.mask_embedded, "report.html"),
        ),
        patterns=False,
    )


def write_report(
    run_dir: Path,
    run_id: str,
    results: list[RunResult],
    definitions: list[dict[str, Any]] | None = None,
    sources: list[str] | None = None,
    source_name: str | None = None,
    description: str | None = None,
    provenance: dict[str, object] | None = None,
    writer: RunArtifactWriter | None = None,
    target: str | None = None,
    label: str | None = None,
    source_files: list[str | None] | None = None,
    step_lines: list[list[int] | None] | None = None,
    not_applicable: list[dict[str, str]] | None = None,
    request_headers: list[dict[str, object]] | None = None,
    rerun: RerunRecord | None = None,
    aborted: str | None = None,
) -> Path:
    """Write manifest.json (the versioned render model), junit.xml, and report.html under run_dir.

    `definitions` / `sources`, aligned with `results`, feed the report's merged Result tab and its
    Rich/YAML toggle. `provenance` is the run-identity stamp (BE-0049). `writer` is the run's sink.
    `target` / `label` are the target the run ran and its history label, stamped into the
    manifest (BE-0404 units 2 and 3). `source_files` / `step_lines` are `html_report`'s own —
    see there. `not_applicable` holds the manifest's not-applicable records (BE-0452).

    Returns:
        The manifest.json path.
    """
    sink = _sink(run_dir, writer)
    manifest = sink.redact_document(
        manifest_dict(
            run_id,
            results,
            source_name=source_name,
            provenance=provenance,
            target=target,
            label=label,
            not_applicable=not_applicable,
            request_headers=request_headers,
            rerun=rerun,
            aborted=aborted,
        )
    )
    # Over the manifest as it lands on disk, which the value and credential-shape passes of the
    # write can still rewrite, so a later recomputation from `manifest.json` reproduces it.
    prov = manifest.get("provenance")
    if isinstance(prov, dict):
        on_disk = sink.serialized_view("manifest.json", manifest)
        # A copy: with no redaction configured `prov` is the caller's own stamp, which later
        # callers read for other run directories.
        manifest["provenance"] = {**prov, CHAIN_KEY: compute_chain(on_disk, run_dir).to_dict()}

    def write_manifest() -> Path:
        # `redactionRules` joins the already-redacted body, so no rule can rewrite a count and no
        # match counts twice (BE-0539).
        if (counts := sink.redactor.pattern_counts) is not None:
            manifest[REDACTION_RULES_KEY] = counts
        return sink.write_redacted_document("manifest.json", manifest)

    # Written first, so a render that raises still leaves a manifest, and again once every other
    # file of the report has added to the counts.
    manifest_path = write_manifest()
    write_html_and_junit(
        run_dir,
        run_id,
        results,
        definitions,
        sources,
        source_name,
        description,
        provenance,
        sink,
        source_files,
        step_lines,
        not_applicable or (),
        rerun,
        aborted,
    )
    if sink.redactor.pattern_counts is not None:
        write_manifest()
    return manifest_path
