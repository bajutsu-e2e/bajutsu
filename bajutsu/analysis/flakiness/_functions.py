from __future__ import annotations

import dataclasses
import functools
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from bajutsu.analysis.audit import canonical_os, classify_stability, unknown_os_note
from bajutsu.common.devices import os as device_os
from bajutsu.common.devices.os import DeviceOS
from bajutsu.common.devices.runs import coordinates_from_manifest
from bajutsu.common.report.manifest import scenario_cancelled, scenario_unfinished
from bajutsu.common.run_meta.id import parse_run_id_timestamp
from bajutsu.serve.server.db import RunRecord

from .flakiness_report import FlakinessReport
from .flaky_scenario import FlakyScenario

_TEMPLATE_DIR = Path(__file__).resolve().parent.parent.parent / "templates"


def _as_utc(dt: datetime) -> datetime:
    """Return dt as a UTC-aware datetime. SQLite (the gate backend) hands back naive datetimes for
    ``DateTime(timezone=True)`` columns; assume UTC when tzinfo is absent, mirroring db._as_utc."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _scenario_name(record: RunRecord) -> str:
    """A representative scenario name from a run's summary, or empty when it lists none."""
    summary = record.summary
    scenarios = summary.get("scenarios")
    if isinstance(scenarios, list) and scenarios and scenarios[0]:
        return str(scenarios[0])
    return ""


def _scenario_results(record: RunRecord) -> list[tuple[str, bool | None]]:
    """The per-scenario (name, ok) verdicts a run's summary carries, or empty for a legacy row.

    `ok` is None for a scenario a cancel stopped, or an aborted run never finished: neither judged
    anything.
    """
    raw = record.summary.get("scenarioResults")
    return [
        (name, None if item.get("cancelled") or item.get("unfinished") else bool(item.get("ok")))
        for item in (raw if isinstance(raw, list) else [])
        if isinstance(item, Mapping) and isinstance(name := item.get("name"), str) and name
    ]


def _recency_key(record: RunRecord) -> tuple[bool, datetime | None]:
    """Sort key ordering newest-first while keeping records with no timestamp last (never comparing
    a datetime against None). Normalises to UTC-aware to avoid naive/aware comparison errors from
    SQLite-backed runs."""
    return (
        record.created_at is not None,
        _as_utc(record.created_at) if record.created_at is not None else None,
    )


def rank_flakiness(
    records: Iterable[RunRecord],
    *,
    window_runs: int | None = None,
    since: datetime | None = None,
    include_reruns: bool = False,
) -> FlakinessReport:
    """Rank scenarios by cross-run flakiness over the DB run history.

    Groups runs by `scenario_hash`, scenario name, parsed device OS, target, and run coordinates,
    reuses `audit --history`'s classification,
    and orders the flaky scenarios to the top. A run with no `scenario_hash` (pre-provenance) or no
    recorded verdict (`ok is None`, e.g. still queued or errored before a verdict) can't contribute
    and is counted in `skipped`, mirroring `audit --history`.

    Args:
        records: Run records to mine, in any order. A record whose `device_runtime` is absent or
            unrecognized groups under a distinct unknown-OS key rather than joining any version's
            history — the same rule `audit --history` applies.
        window_runs: Keep only each *history's* newest this-many runs (by `created_at`) — per
            scenario per OS, since that is the group being scored (BE-0358); unbounded when None.
            Windowing per scenario instead would evict an older OS's history once the newest runs
            had all moved to a newer one, masking the cross-version finding. Must be a positive
            integer when set — zero or negative is caller-invalid and raises ValueError.
        since: Drop runs created before this instant (and any run with no `created_at`) when set.
        include_reruns: Count the runs `run --rerun-failed` started (BE-0531). They are skipped by
            default, and not counted in `skipped`: a deliberate rerun after an environment repair
            reads as a flip from fail to pass, which would raise the score of a scenario that did
            not change. The run it reran stays counted either way.

    Returns:
        The ranked scenarios (flaky first, then descending flip rate, then run count) plus the count
        of runs skipped for lacking a fingerprint or verdict.
    """
    if window_runs is not None and window_runs <= 0:
        raise ValueError(f"window_runs must be a positive integer, got {window_runs!r}")
    groups: dict[tuple[str, str, DeviceOS | None, str | None, str], list[RunRecord]] = {}
    skipped = 0
    for record in records:
        if record.rerun_of and not include_reruns:
            continue
        if since is not None and (
            record.created_at is None or _as_utc(record.created_at) < _as_utc(since)
        ):
            continue  # outside the window — not counted, not skipped
        if not isinstance(record.scenario_hash, str) or record.ok is None:
            skipped += 1
            continue
        # The target and the run's coordinates join the key (BE-0452), so one scenario's runs on
        # two models, or two targets, are two histories rather than one flaky one.
        # A run stamps one hash over its whole file, so a multi-scenario file is scored per
        # scenario name on that scenario's own verdict, as `audit --history` does. A row without
        # per-scenario results (recorded before they were stored) keeps its run-level verdict
        # under its first scenario's name.
        results = _scenario_results(record)
        if not results and not record.summary.get("cancelled"):
            results = [(_scenario_name(record), record.ok)]
        # A `runsOn` scenario carries one result per condition, so fold them to one verdict per
        # name: a run is one observation of a scenario, and it passed only if every condition did.
        # A condition a cancel stopped leaves the name unobserved unless another one really failed.
        per_name: dict[str, bool | None] = {}
        for name, ok in results:
            seen = per_name.get(name, True)
            per_name[name] = False if seen is False or ok is False else (seen and ok)
        for name, ok in per_name.items():
            if ok is None:
                continue
            key = (
                record.scenario_hash,
                name,
                device_os.parse(record.device_runtime),
                record.target,
                # A row recorded before the column existed could carry no condition, so it reads
                # as the empty key and its history continues.
                record.run_coordinates or "",
            )
            groups.setdefault(key, []).append(dataclasses.replace(record, ok=ok))

    scenarios = [
        _score(
            scenario_hash,
            name,
            os,
            _window(runs, window_runs),
            target=target,
            coordinates=coords,
        )
        for (scenario_hash, name, os, target, coords), runs in groups.items()
    ]
    # Flaky first (the findings to act on), then flakiest by flip rate, then the most-observed. The
    # OS closes the tie two rows that differ only by it would otherwise leave to input order.
    scenarios.sort(
        key=lambda s: (
            s.classification != "flaky",
            -s.flip_rate,
            -s.runs,
            s.scenario_hash,
            s.name,
            device_os.ordering_key(s.device_os),
            s.target or "",
            s.coordinates or "",
        )
    )
    return FlakinessReport(scenarios=scenarios, skipped=skipped)


def _window(runs: list[RunRecord], window_runs: int | None) -> list[RunRecord]:
    """A scenario's runs newest-first, trimmed to the window when one is set."""
    ordered = sorted(runs, key=_recency_key, reverse=True)
    return ordered[:window_runs] if window_runs is not None else ordered


def _score(
    scenario_hash: str,
    name: str,
    os: DeviceOS | None,
    runs: list[RunRecord],
    *,
    target: str | None = None,
    coordinates: str = "",
) -> FlakyScenario:
    """Tally one scenario's windowed runs on one OS and coordinates into a classified, ranked entry."""
    passed = sum(1 for r in runs if r.ok)
    failed = len(runs) - passed
    total = len(runs)
    representatives = _representatives(runs)
    return FlakyScenario(
        scenario_hash=scenario_hash,
        name=name,
        device_os=canonical_os(os),
        runs=total,
        passed=passed,
        failed=failed,
        flip_rate=2 * min(passed, failed) / total if total else 0.0,
        classification=classify_stability(passed, total),
        representative_pass_run_id=representatives[0],
        representative_fail_run_id=representatives[1],
        target=target,
        coordinates=coordinates,
    )


def _representatives(runs: list[RunRecord]) -> tuple[str | None, str | None]:
    """The newest passing and newest failing run ids, for linking a row to both evidences.

    Assumes *runs* is already newest-first — true for the only caller (_score, via _window).
    """
    passing = next((r.id for r in runs if r.ok), None)
    failing = next((r.id for r in runs if not r.ok), None)
    return passing, failing


def records_from_manifests(manifests: Iterable[Mapping[str, object]]) -> list[RunRecord]:
    """Build the minimal `RunRecord`s the flakiness score reads from parsed run manifests.

    The provenance stamp lives on the DB record (BE-0220 prerequisite), so the DB surface groups
    straight from it; the file-backed `--history` CLI form and a local (no-database) serve have only
    the runs' `manifest.json` to read. This reduces each manifest to the same shape — the run-level
    verdict, the `provenance.scenarioHash` grouping key, a representative scenario name, and the run
    id (as both the identity and, parsed, the `created_at` used for windowing) — so all three inputs
    feed `rank_flakiness` identically. That includes the run's device OS (BE-0358): the DB row carries
    it as a column, and this fills the same field from the manifest's per-scenario `device_runtime`,
    or these two callers would group every run under the unknown OS and keep the misclassification
    while the other surfaces are fixed. Read-only: it carries over recorded verdicts, deciding none.

    Args:
        manifests: Parsed `manifest.json` mappings, in any order. A manifest with no run-level `ok`
            or no `provenance.scenarioHash` still yields a record — `rank_flakiness` counts it in
            `skipped`, exactly as it does a pre-provenance DB row.
    """
    return [_record_from_manifest(m) for m in manifests]


def _record_from_manifest(manifest: Mapping[str, object]) -> RunRecord:
    """Reduce one parsed manifest to the fields the flakiness score reads (see records_from_manifests)."""
    run_id = manifest.get("runId")
    run_id = run_id if isinstance(run_id, str) else ""
    raw_ok = manifest.get("ok")
    prov = manifest.get("provenance")
    scenario_hash = prov.get("scenarioHash") if isinstance(prov, Mapping) else None
    scenarios = manifest.get("scenarios")
    entries = [
        s
        for s in (scenarios if isinstance(scenarios, list) else [])
        if isinstance(s, Mapping) and s.get("scenario")
    ]
    names = [s["scenario"] for s in entries]
    run_os = device_os.from_manifest(manifest)
    return RunRecord(
        id=run_id,
        org_id="",
        status="",
        ok=raw_ok if isinstance(raw_ok, bool) else None,
        created_at=parse_run_id_timestamp(run_id),
        summary={
            "scenarios": names,
            "scenarioResults": [
                {"name": s["scenario"], "ok": bool(s.get("ok"))}
                | ({"cancelled": True} if scenario_cancelled(s) else {})
                | ({"unfinished": True} if scenario_unfinished(manifest, s) else {})
                for s in entries
            ],
        },
        scenario_hash=scenario_hash if isinstance(scenario_hash, str) else None,
        # "" — determined, no single OS — rather than None, which marks a row whose OS was never
        # determined and which the hosted backfill is still free to repair (BE-0358).
        device_runtime=run_os.label if run_os is not None else "",
        target=target if isinstance(target := manifest.get("target"), str) else None,
        run_coordinates=coordinates_from_manifest(manifest),
        rerun_of=rerun if isinstance(rerun := manifest.get("rerunOf"), str) and rerun else None,
    )


def render(report: FlakinessReport) -> str:
    """The CLI text form of the ranked report — flaky scenarios first, one block each.

    The `--json` form emits the report verbatim (`dataclasses.asdict`); this is the human-readable
    counterpart, mirroring `audit --history`'s `render_longitudinal`. Read-only, no verdict.
    """
    if not report.scenarios:
        body = ["no runs with a scenario fingerprint to rank"]
    else:
        body = [_render_scenario(s) for s in report.scenarios]
    if unknown := sum(1 for s in report.scenarios if s.device_os is None):
        body.append(unknown_os_note(unknown))
    if report.skipped:
        body.append(f"skipped {report.skipped} run(s) with no fingerprint or verdict")
    return "\n".join(body)


def _render_scenario(s: FlakyScenario) -> str:
    """One scenario's text block: its OS, class, verdict tally, flip rate, and representative runs."""
    where = device_os.describe(s.device_os)
    if s.coordinates:
        where += f" [{s.coordinates}]"
    head = f"{s.name or s.scenario_hash} on {where}: {s.classification} "
    head += f"({s.runs} runs · {s.passed} passed / {s.failed} failed · flip {s.flip_rate:.0%})"
    evidence = " · ".join(
        part
        for part in (
            f"pass {s.representative_pass_run_id}" if s.representative_pass_run_id else "",
            f"fail {s.representative_fail_run_id}" if s.representative_fail_run_id else "",
        )
        if part
    )
    return f"{head}\n  {evidence}" if evidence else head


@functools.lru_cache(maxsize=1)
def _env() -> Environment:
    # autoescape so a stray "<" in a scenario name can never inject markup into the page.
    return Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=True)


def render_html(report: FlakinessReport) -> str:
    """The serve panel: a self-contained HTML page ranking the suite by flakiness (BE-0220, Half 1).

    Inline CSS, no JS, no external asset — like the stats dashboard (BE-0102), so it renders inside
    the serve tab's shadow root and opens straight from disk. Each row links to the representative
    passing and failing runs' evidence under the existing `/runs/<id>/...` mount. Read-only and
    AI-free: it displays the ranking, computing and gating nothing.
    """
    return (
        _env()
        .get_template("flakiness.html.j2")
        .render(
            report=report,
            unknown_os=sum(1 for s in report.scenarios if s.device_os is None),
            # Shared with the text form (and with `stats`) so every surface names an OS — and the
            # unknown one — with the same words (BE-0358).
            describe_os=device_os.describe,
            unknown_os_note=unknown_os_note,
        )
    )
