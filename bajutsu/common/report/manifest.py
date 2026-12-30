"""manifest.json (the run's single source of truth) and JUnit XML."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import TypedDict
from xml.etree import ElementTree as ET

from bajutsu import __version__
from bajutsu.common.assertions import AssertionResult
from bajutsu.common.orchestrator import RunResult, StepOutcome, scenario_slug
from bajutsu.common.run_identity.executor import (
    CHAIN_CHECK_KEY,
    CI_ATTESTATION_KEY,
    EXECUTOR_KEY,
    ORIGINAL_EXECUTOR_KEY,
    UPLOADER_KEY,
    Executor,
)
from bajutsu.common.run_identity.stamp import RunIdentity

# A run-history label longer than this is rejected at the boundary rather than truncated (BE-0404
# unit 2), so an operator learns the label was refused instead of finding a silently shortened one.
MAX_LABEL_LENGTH = 120


def git_revision() -> str | None:
    """The current git commit, or None when the run isn't inside a git checkout.

    Best-effort run provenance (BE-0049): any failure — not a repo, git absent — yields None so the
    stamp simply omits the revision rather than aborting the run.
    """
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607 — git resolved on PATH; any failure → None below
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    # A shimmed/aliased `git` could exit 0 with blank stdout; treat that as "unknown", not an empty stamp.
    return out.stdout.strip() or None


def _run_backend(results: list[RunResult]) -> str:
    """The actuator(s) that drove the run, joined ordered-unique.

    Usually a single name. BE-0240 resolves the actuator per scenario, so a multi-actuator platform
    could mix distinct per-scenario backends, which are joined here (e.g. ``"a, b"``); iOS is a
    single actuator today (XCUITest), so an iOS run reports one name.
    """
    names = dict.fromkeys(
        # A multi-target scenario leaves `backend` empty — no one actuator drove it — and names one
        # per declared target instead (BE-0428), so the run-level answer joins those rather than
        # reporting nothing at all for a run every one of whose scenarios was multi-target.
        backend
        for r in results
        for backend in (
            [r.backend] if r.backend else [d.backend for d in r.target_devices.values()]
        )
        if backend
    )  # ordered-unique
    return ", ".join(names)


# The render model's version. Bump when a field the report needs is added, so an older run can be
# detected and its newer-only sections shown as "not captured" rather than failing (BE-0068).
# v2 (BE-0005): optional top-level "idb" version provenance — retired with idb (BE-0290); no longer
#   written, but old manifests may still carry it (an unknown top-level key is ignored on load).
# v3 (BE-0049): optional top-level "provenance" block (scenario hash + tool/git version).
# v4 (BE-0076): optional top-level "matrix" block (engine x scenario aggregate of per-engine verdicts).
# v5: per-step "actuations" (and per-scenario "expect_actuations") — what the driver actually did to the
#   screen, the coordinate/geometry half of the `actionLog` evidence kind. An older run simply has none,
#   so the report shows no actuation row for it rather than failing to load.
# v6 (BE-0348): "started_at" (and network.json's "startedAt") are absolute wall-clock epoch seconds
#   rather than video-relative offsets, and the anchor to subtract from them — "video_anchor_s", now
#   itself absolute — is persisted instead of dropped. A v5-or-older run carries no anchor, so a
#   reader derives 0.0 for it and its already-relative timestamps render unchanged.
# v7 (BE-XXXX): an actuation may carry "substitution" — why the element actuated is not the one the
#   driver's default rule would have named. Absent on the ordinary path and on every older run, which
#   is the same thing a reader sees either way: no substitution happened.
# v8 (BE-0377): a step may carry "generated" — the value a `generate` step produced for `vars.*`.
#   Absent on every other action and on every older run, so a reader shows no generated-value row
#   for it rather than failing to load.
# v9: an artifact may carry "depicts" — which screen the file shows, as "<driver>:<moment>". A
#   reader pairs a step's screenshot with its element tree by comparing the two values, and draws no
#   element frames when they differ. Absent on every older run, where nothing recorded which side of
#   the action an artifact was taken on, so a reader falls back to the pre-field choice
#   (`evidence.step_view`) rather than dropping frames a stored run has always shown.
# v10 (BE-0404): optional top-level "target" and "label" — the target the run ran (so "the Android
#   target passes while the iOS target fails" is computable from stored data) and the run-history
#   partition an operator may set. Absent on every older run, which reads as "this run named
#   neither": it drops out of a per-target comparison and stays visible under any label filter.
# v11 (BE-0428): a step may carry "target" — which declared target ran it — and a scenario may
#   carry "target_devices", one device row per target a multi-target scenario declared, with the
#   singular "backend"/"device"/"device_name"/"device_runtime" left empty there because none of them
#   describes the whole scenario any more. Absent on every older run and on every single-target run,
#   where the singular fields still say everything there is to say.
# v12 (BE-0445): a step may carry "system_alert" — the button a `handleSystemAlert` step tapped
#   ("label") and the rule that chose it ("rule"). Absent on every other action and on every older
#   run, so a reader shows no tapped-button row for it rather than failing to load.
# v13: an actuation may carry "at" — the absolute epoch instant the driver handed it to its
#   transport, on the same footing as the step's "started_at". A report switches the highlighted step
#   row at it, since the recording only changes once the action lands. Absent on every older run,
#   which reads as "no actuation instant": the row switches at the step's own "started_at" as before.
# v14 (BE-0452): a scenario may carry "coordinates" and "run_coordinates" — the run's coordinates
#   when `runsOn` conditions form the scenario's runs — and the manifest may carry "notApplicable",
#   one record per run no available device fell in an open range for. Absent on every older run,
#   whose scenarios each ran once.
# v15 (BE-0452): optional top-level "runMatrix" — the scenario x coordinates grid of the runs
#   `runsOn` conditions formed, with each not-applicable record as its own cell. A pure aggregation
#   of "scenarios" and "notApplicable", absent whenever no run carried coordinates, so an
#   unconditioned run keeps the v14 shape.
# v16 (BE-0474): a step may carry "warnings" — non-fatal notes about how it ran, e.g. a `totp` step
#   whose window wait saw the wall clock jump. Empty on every step that has none; a step without the
#   field belongs to a run that predates it, which a reader treats as no warnings.
# v17 (BE-0467): a scenario carries "ignored_settings" — each setting a target's route could not
#   apply and the target declared under `runsOn.ignoredSettings`, with its reason. Absent on an older
#   run, which a reader treats as none ignored.
# v18: a scenario carries "channel_degraded" — why the read channel had fallen back when the scenario
#   ended, empty when healthy — and "channel_notes", what it did after the last step drained. A step's
#   own such notes join its "warnings". Absent on an older run, which a reader treats as healthy.
# v19: `provenance.targets.<name>` records which build and source each target ran — `app` (`hash` /
# `hashKind` / `version` / `buildNumber`) and `appSource` (`commit` / `uncommitted`) — and
# `provenance.toolSource` records Bajutsu's own commit. An unreadable value is null, named under a
# sibling `unavailable` mapping (BE-0506).
# v20 (BE-0520): a scenario carries "device_notes" — what the run observed about the device under a
# result that did not pass, e.g. a video recording that never confirmed it started. Evidence only.
# Absent on an older run, which a reader treats as nothing observed.
# v21 (BE-0522): a `parallel` step carries "parallel_exchanges" — per request, its position among
#   the children, its start offset and duration, and its status or the kind of its error. Evidence
#   only. Empty on every other step and absent on older runs, which a reader treats as none.
# v22 (BE-0527): an actuation may carry "key" and "count" — a `press` step's key name and repeat
# count. Absent on every older run and on every other gesture.
# v23 (BE-0539): optional top-level "redactionRules" — how often each `redact.patterns` rule matched
# in the run's artifacts, never what it matched. Absent on a run that configures no rule.
# v24 (BE-0546): a scenario carries "evidence_prefix", the run-dir subtree its matrix pass wrote
# under, so an offline re-render places each annotation in the pass that produced it.
# v25 (BE-0532): a web target that configures `subject.version` records `app.version` (and
# `appSource.commit`) under `provenance.targets.<name>`, with the same null-and-`unavailable` gap
# convention as v19.
# v26 (BE-0529): a scenario carries "injected_contexts" — per web target, the names of the cookies
#   its context block injected and whether a storage-state file seeded it, never a value. Absent on
#   an older run, which a reader treats as nothing injected.
# v27 (BE-0462): an actuation may carry "delivery" — whether its touch reached the app, from the iOS
#   Simulator's log — and an alert record "unconfirmed", when every touch made for it was dropped.
#   Absent on every older run, which a reader treats as unchecked.
# v28 (BE-0566): a `while` step carries "while_runs" — how many times its body ran — and
# "while_checks", the result of every condition check in order. Evidence only. Absent on older runs
# and null / empty on every other step, which a reader treats as none.
# v29 (BE-0531): a run started by `run --rerun-failed` records "rerunOf", the run it reran, and
# "notFound", the cells of that run the current suite could not match. Both are absent on every
# other run, and a rerun's `ok` is false while "notFound" or "notApplicable" is non-empty.
# v30 (BE-0572): every scenario carries "webcam_anchor_s", the absolute instant of its webcam clip's
# first frame (0.0 when it recorded none), and "webcam_anchor_approximate", true when neither the
# clip's duration nor a confirmed first frame placed it. Both are absent on an older run, which a
# reader treats as no webcam clip.
# v31 (BE-0576): provenance carries "executor", who the run is attributed to and how far that claim
# can be believed, and a signed run also "originalExecutor". Neither enters the scenario hash. Absent
# on every older run, which a reader treats as an unknown executor.
# v32 (BE-0581): provenance carries "chain", the step hash chain's algorithm, length, and head hash.
# It never enters the scenario hash or a verdict. Absent on every older run, which a reader treats as
# a run with no chain.
# v33 (BE-0492): provenance carries "unboundSecrets", the declared secret names the worker's policy
# left unbound, so a report can tell a refused name from one never declared. Absent on every older
# run, which a reader treats as a run that cannot say.
# v34 (BE-0588): a step may carry "before_screenshot" — "source" (`fresh` or `reused`) for its
# `before.png`, and "declined", why a previous step's `after.png` was not copied. Null on a step that
# wrote none, and absent on older runs, which a reader treats as unknown. Each artifact also carries
# "copied_from", the artifact whose bytes it copies, or null.
# v35: the scenario's own steps carry "declared_index", their position in its step list. Null on a
# nested, `setup`, or `cleanup` step, and absent on older runs, which a reader treats as unknown.
# v36 (BE-0447): each artifact carries "shared", true for a file holding more than one declared
# target's evidence. Absent on older runs, which a reader treats as false.
SCHEMA_VERSION = 36

REDACTION_RULES_KEY = "redactionRules"

# How the run matrix heads the column of a run no condition formed: a scenario without conditions,
# run in an invocation where other scenarios' conditions formed runs.
UNCONDITIONED_COLUMN = "any device"


class EngineMatrix(TypedDict):
    """The engine x scenario grid (BE-0076): every engine column and each scenario's per-engine cell."""

    engines: list[str]
    scenarios: list[str]
    cells: dict[str, dict[str, dict[str, object]]]


class RunMatrix(TypedDict):
    """The scenario x coordinates grid of the runs `runsOn` conditions formed (BE-0452)."""

    columns: list[str]
    scenarios: list[str]
    cells: dict[str, dict[str, dict[str, object]]]


def _matrix(results: list[RunResult]) -> EngineMatrix | None:
    """Aggregate engine-tagged results into the engine x scenario pass/fail matrix (BE-0076).

    Pure aggregation of the verdicts already in `results`: it derives the engine axis (first-seen
    order) and a `cells[scenario][engine]` view of every per-engine verdict, so a scenario green on
    one engine and red on another is the machine-detected incompatibility. None for a single-engine
    / iOS run (no result carries an `engine`), so that path keeps the v1 shape.

    A `.name` is not guaranteed unique across a multi-file run (`run/cli.py`'s
    `_visual_asserting_scenarios` hits the same trap and avoids it by keying on `id()` instead), so
    keying `cells` on the raw name would let a second same-named scenario silently overwrite the
    first's cell. Two same-named scenarios are told apart by their position among same-named results
    *within each engine's own ordering* — a `--browsers` pass runs every engine over the identical
    ordered scenario list, so the Nth "login" on chromium and the Nth "login" on webkit are the same
    source scenario. The first occurrence of a name keeps the bare name as its row label; a later
    occurrence gets a "(N)" suffix, bumped past any label already taken — including one a *different*
    scenario's literal name happens to equal — so it never collides with an already-assigned row.
    """
    if not any(r.engine for r in results):
        return None
    engines = list(dict.fromkeys(r.engine for r in results if r.engine))  # ordered-unique

    occurrence: dict[tuple[str, str], int] = {}  # (engine, name) -> next occurrence index
    label_of_occurrence: dict[tuple[str, int], str] = {}  # (name, occurrence index) -> row label
    used_labels: set[str] = set()  # every label already handed out, so a synthesized "(N)" suffix
    # can't collide with another scenario whose literal name happens to equal that suffixed string
    scenarios: list[str] = []
    cells: dict[str, dict[str, dict[str, object]]] = {}
    for r in results:
        idx = occurrence.get((r.engine, r.scenario), 0)
        occurrence[(r.engine, r.scenario)] = idx + 1
        occurrence_key = (r.scenario, idx)
        label = label_of_occurrence.get(occurrence_key)
        if label is None:
            label = r.scenario
            n = 1
            while label in used_labels:
                n += 1
                label = f"{r.scenario} ({n})"
            used_labels.add(label)
            label_of_occurrence[occurrence_key] = label
            scenarios.append(label)
            cells[label] = {}
        # The runner stamps `sid` with the dir it actually wrote (`NN-slug`), so the cell links to
        # the real `<engine>/<sid>` evidence; fall back to the slug only for a sid-less result.
        sid = r.sid or scenario_slug(r.scenario)
        cells[label][r.engine] = {
            "ok": r.ok,
            "sid": f"{r.engine}/{sid}",
            "failure": r.failure,
        }
    return EngineMatrix(engines=engines, scenarios=scenarios, cells=cells)


def run_matrix(
    results: list[RunResult], not_applicable: Sequence[Mapping[str, str]] = ()
) -> RunMatrix | None:
    """Aggregate the runs `runsOn` conditions formed into the scenario x coordinates grid (BE-0452).

    The same shape the `--browsers` matrix has (BE-0076), with a run's coordinates as the column.
    Each cell's `status` is `passed`, `failed`, or `not-applicable`, so a not-applicable record sits
    in the grid beside the runs that did execute rather than reading as a gap. None when no result
    carries coordinates and no record is not applicable, so an unconditioned run keeps its shape.

    A scenario name is not unique across a multi-file run; a second result for a cell already taken
    moves to a row suffixed "(N)", as `_matrix` labels its repeats.
    """
    if not any(r.coordinates for r in results) and not not_applicable:
        return None
    columns: list[str] = []
    scenarios: list[str] = []
    cells: dict[str, dict[str, dict[str, object]]] = {}

    def place(name: str, coordinates: str, cell: dict[str, object]) -> None:
        column = coordinates or UNCONDITIONED_COLUMN
        label, n = name, 1
        while column in cells.get(label, {}):
            n += 1
            label = f"{name} ({n})"
        if label not in cells:
            cells[label] = {}
            scenarios.append(label)
        if column not in columns:
            columns.append(column)
        cells[label][column] = cell

    for r in results:
        cell: dict[str, object] = {"status": "passed" if r.ok else "failed"}
        if r.sid:
            cell["sid"] = r.sid
        if not r.ok:
            cell["failure"] = r.failure
        place(r.scenario, r.coordinates, cell)
    for record in not_applicable:
        place(
            record.get("scenario", ""),
            record.get("coordinates", ""),
            {"status": "not-applicable", "reason": record.get("reason", "")},
        )
    return RunMatrix(columns=columns, scenarios=scenarios, cells=cells)


def run_provenance(
    scenario_yaml: str,
    *,
    git_revision: str | None,
    config_source: dict[str, str] | None = None,
    identity: RunIdentity | None = None,
    fixtures: Sequence[tuple[str, str]] = (),
    executor: Executor | None = None,
) -> dict[str, object]:
    """Stamp identifying the executed scenario and the tooling, for the longitudinal flakiness view.

    A stable fingerprint of the executed scenario plus the tool (and git) version lets accumulated
    runs be grouped by identity, so a verdict that flips while the fingerprint is unchanged is true
    flakiness — not an edited scenario (BE-0049). Pure metadata: it never enters a verdict.

    Args:
        scenario_yaml: The executed scenario's serialized form (the evidence snapshot). Its content
            is what the hash fingerprints — the logical scenario, so two runs of the same scenario
            share a hash and group together. The snapshot masks a literal `totp.secret` seed
            (BE-0152) and keeps `${secrets.*}` references, so identity stays stable regardless of
            which secrets a run resolved; the run-level secret-value scrub runs afterward and does
            not affect the fingerprint.
        git_revision: The current git revision (the working tree's HEAD), or None when the run isn't
            under git (the key is then omitted rather than recorded as null).
        config_source: When the config came from a Git source (BE-0063), the repo + resolved commit
            (`host` / `owner` / `repo` / `ref` / `sha`), so a branch-based run states the exact commit
            it executed. None for a local config (the key is then omitted).
        identity: Which build of which code the run exercised (BE-0506), read once per run. Adds
            `targets` and `toolSource`, each omitted when empty.
        fixtures: Each fixture file the scenario sends, as (authored ref, digest) in step order
            (BE-0535). Folded into the hash, so a changed fixture starts a new history while a
            moved checkout does not; none leaves the hash as the snapshot's alone.
        executor: Who the run is attributed to (BE-0576). Stored beside the hash, never inside it.
    """
    hashed = scenario_yaml + "".join(f"\nfixture {ref} {digest}" for ref, digest in fixtures)
    prov: dict[str, object] = {
        "scenarioHash": "sha256:" + hashlib.sha256(hashed.encode("utf-8")).hexdigest(),
        "toolVersion": __version__,
    }
    if git_revision is not None:
        prov["gitRevision"] = git_revision
    if config_source is not None:
        prov["configSource"] = config_source
    if identity is not None:
        if identity.targets:
            prov["targets"] = {name: dict(stamp) for name, stamp in identity.targets.items()}
        if identity.tool_source is not None:
            prov["toolSource"] = dict(identity.tool_source)
    if executor is not None:
        prov[EXECUTOR_KEY] = executor.to_dict()
    return prov


@dataclass(frozen=True)
class RerunRecord:
    """What a `run --rerun-failed` run records about the run it reran (BE-0531).

    `not_found` holds one record per cell of the earlier run that no current scenario matched, each
    a flat mapping of `scenario` and, where the cell had one, `engine` or `coordinates`.
    """

    of: str
    not_found: tuple[Mapping[str, str], ...] = ()


def run_ok(
    results: Sequence[RunResult],
    not_applicable: Sequence[Mapping[str, str]] = (),
    rerun: RerunRecord | None = None,
) -> bool:
    """The run's verdict: every result passed, and the run left nothing it was asked to run unrun.

    A run with no result executed nothing, so it is never `ok`. An ordinary run with passing results
    and a `notApplicable` record is `ok` (BE-0452). A rerun is stricter: a cell it could not find, or one no
    device took, is a cell it was asked to confirm and did not, so either fails the run. One
    definition serves the manifest, the report, and the exit code, so they cannot disagree.
    """
    passed = bool(results) and all(r.ok for r in results)
    if rerun is not None:
        return passed and not rerun.not_found and not not_applicable
    return passed


NOT_FOUND_MESSAGE = "not found in the current suite, so it did not run"


def is_rerun(manifest: Mapping[str, object]) -> bool:
    """Whether *manifest* is a `run --rerun-failed` run, which history views skip by default.

    A deliberate rerun after an environment repair reads as a verdict flip, which would raise the
    flakiness score of a scenario that did not change (BE-0531).
    """
    return bool(manifest.get("rerunOf"))


def not_found_name(record: Mapping[str, str]) -> str:
    """The test name a not-found record takes: the scenario, then its engine or coordinates."""
    return _junit_name(
        record.get("scenario", ""), record.get("engine") or record.get("coordinates", "")
    )


def manifest_dict(
    run_id: str,
    results: list[RunResult],
    *,
    source_name: str | None = None,
    provenance: dict[str, object] | None = None,
    target: str | None = None,
    label: str | None = None,
    not_applicable: list[dict[str, str]] | None = None,
    request_headers: list[dict[str, object]] | None = None,
    rerun: RerunRecord | None = None,
) -> dict[str, object]:
    """Build the manifest — the run's canonical, versioned render model (BE-0068).

    RunResult and its parts are dataclasses, so `_scenario_dict` captures step/expect outcomes
    verbatim — minus `wall_offset_s`, a same-process-only conversion constant with no meaning once
    persisted (BE-0348 kept `video_anchor_s`, an absolute instant, but not this one — see
    `_scenario_dict`). `backend` is the actuator that drove the run (each scenario also carries its
    own `backend`); `sourceName` is the label the report's YAML toggle shows, persisted here so a
    re-render can recover it.

    `provenance` is the run-identity stamp from `run_provenance` (BE-0049), never part of the verdict.
    `target` is the target the run ran (BE-0404 unit 3), recorded rather than injected: the runner
    already resolved it into the `Effective` config the run executed against. It is a run-level
    value, not a per-scenario one — one run resolves one target — so it sits at the top level
    beside `backend` rather than on each scenario. `label` is the run-history partition (unit 2),
    opaque operator free-text: never parsed, never matched against config, never authorized on.
    `not_applicable` lists the runs no available device fell in an open `runsOn` range for
    (BE-0452); they are neither passes nor failures, but a run with nothing else is not `ok`, so an
    invocation that executed nothing never reports green. `request_headers` names each header the
    run injected into web requests and its scope, never a value (BE-0565). `rerun` is set for a
    `run --rerun-failed` run (BE-0531): it adds `rerunOf` and `notFound`, and `run_ok` fails the run
    while either `notFound` or `notApplicable` holds a record.
    """
    manifest: dict[str, object] = {
        "schemaVersion": SCHEMA_VERSION,
        "runId": run_id,
        "ok": run_ok(results, not_applicable or (), rerun),
        "backend": _run_backend(results),
        "sourceName": source_name,
        "scenarios": [_scenario_dict(r) for r in results],
    }
    if target:
        manifest["target"] = target
    if label:
        manifest["label"] = label
    if provenance:
        manifest["provenance"] = provenance
    if request_headers:
        manifest["requestHeaders"] = request_headers
    # The engine x scenario matrix for a `--browsers` run (BE-0076), a pure aggregation of the
    # per-engine verdicts already in `scenarios`. Omitted for a single-engine / iOS run, which keeps
    # the v1 shape; `ok` above already aggregates every engine x scenario verdict (all-must-pass).
    if (matrix := _matrix(results)) is not None:
        manifest["matrix"] = matrix
    if not_applicable:
        manifest["notApplicable"] = not_applicable
    if rerun is not None:
        manifest["rerunOf"] = rerun.of
        if rerun.not_found:
            manifest["notFound"] = [dict(record) for record in rerun.not_found]
    if (grid := run_matrix(results, not_applicable or ())) is not None:
        manifest["runMatrix"] = grid
    return manifest


def stamped_app_versions(manifest: Mapping[str, object]) -> dict[str, str]:
    """Each target's recorded `app.version`, by target name; gaps and older runs contribute none."""
    prov = manifest.get("provenance")
    targets = prov.get("targets") if isinstance(prov, Mapping) else None
    out: dict[str, str] = {}
    for name, stamp in targets.items() if isinstance(targets, Mapping) else ():
        app = stamp.get("app") if isinstance(stamp, Mapping) else None
        version = app.get("version") if isinstance(app, Mapping) else None
        if isinstance(name, str) and isinstance(version, str) and version:
            out[name] = version
    return out


def history_summary(manifest: Mapping[str, object], *, vetted: bool = False) -> dict[str, object]:
    """The names and counts a run-history row shows, read from a stored manifest.

    *vetted* says serve checked the manifest's executor blocks (`executor_summary`).

    `scenarios` holds the names the run executed, which the serve UI also scopes its pickers by, so
    they stay bare. One scenario's runs formed by `runsOn` conditions (BE-0452) name it once, while
    `passed` and `total` count every run, and `notApplicable` counts the records no device fell in
    range for. A run with no such record carries no `notApplicable`, so a run no condition formed
    reads exactly as before.
    """
    raw = manifest.get("scenarios")
    scenarios = [s for s in (raw if isinstance(raw, list) else []) if isinstance(s, Mapping)]
    names = [str(s.get("scenario", "")) for s in scenarios]
    if any(s.get("coordinates") for s in scenarios):
        names = list(dict.fromkeys(names))
    summary: dict[str, object] = {
        "scenarios": names,
        "passed": sum(1 for s in scenarios if s.get("ok")),
        "total": len(scenarios),
        # Each scenario's own verdict, so the flakiness ranking scores per scenario rather than
        # by the file's run-level verdict.
        "scenarioResults": [
            {"name": str(s.get("scenario", "")), "ok": bool(s.get("ok"))} for s in scenarios
        ],
    }
    skipped = manifest.get("notApplicable")
    if isinstance(skipped, list) and skipped:
        summary["notApplicable"] = len(skipped)
    missing = manifest.get("notFound")
    if isinstance(missing, list) and missing:
        summary["notFound"] = len(missing)
    if versions := stamped_app_versions(manifest):
        summary["appVersions"] = versions
    summary.update(executor_summary(manifest, vetted=vetted))
    return summary


def executor_summary(manifest: Mapping[str, object], *, vetted: bool = False) -> dict[str, object]:
    """The executor blocks a history row shows (BE-0576), each only when well formed.

    A run recorded before the stamp has none, which a reader treats as an unknown executor.
    `uploader` is set only on an import, by the server that authenticated the uploader. A manifest
    no import vetted is only a claim, so its blocks read as `declared` and carry no signature or
    uploader, as the stored row does. The same holds for the two notes serve writes on an import
    (BE-0581): the verified CI job (`ciAttestation`, which carries the `bound` mark) and whether
    the step chain was compared with the reported hashes (`chainCheck`).
    """
    prov = manifest.get("provenance")
    if not isinstance(prov, Mapping):
        return {}
    shown: dict[str, object] = {}
    if vetted:
        shown.update(_serve_notes(prov))
    for key in (EXECUTOR_KEY, ORIGINAL_EXECUTOR_KEY, UPLOADER_KEY):
        if key == UPLOADER_KEY and not vetted:
            continue
        block = Executor.parse(prov.get(key))
        if block is None:
            continue
        shown[key] = (block if vetted else replace(block.unsigned(), trust="declared")).to_dict()
    return shown


_CI_NOTE_FIELDS = (
    "repository",
    "workflowRef",
    "ref",
    "environment",
    "sha",
    "runId",
    "checkRunId",
)


def _serve_notes(prov: Mapping[str, object]) -> dict[str, object]:
    """The `ciAttestation` and `chainCheck` blocks, each only when well formed."""
    notes: dict[str, object] = {}
    ci = prov.get(CI_ATTESTATION_KEY)
    if isinstance(ci, Mapping) and isinstance(ci.get("repository"), str):
        shown: dict[str, object] = {k: ci[k] for k in _CI_NOTE_FIELDS if isinstance(ci.get(k), str)}
        shown["bound"] = ci.get("bound") is True
        notes[CI_ATTESTATION_KEY] = shown
    chain = prov.get(CHAIN_CHECK_KEY)
    if isinstance(chain, Mapping) and chain.get("compared") is False:
        notes[CHAIN_CHECK_KEY] = {"compared": False}
    elif isinstance(chain, Mapping) and chain.get("compared") is True:
        records = chain.get("records")
        shown_chain: dict[str, object] = {"compared": True}
        if isinstance(records, int) and not isinstance(records, bool) and records > 0:
            shown_chain["records"] = records
        notes[CHAIN_CHECK_KEY] = shown_chain
    return notes


def result_test_name(r: RunResult) -> str:
    """The name a test report gives one result: the scenario, then its engine and coordinates.

    One scenario's runs share its name, so the engine of a `--browsers` cell (BE-0076) and the
    coordinates of a run `runsOn` formed (BE-0452) keep JUnit and CTRF test names unique.
    """
    suffix = ", ".join(part for part in (r.engine, r.coordinates) if part)
    return f"{r.scenario} [{suffix}]" if suffix else r.scenario


def scenario_result_dict(r: RunResult) -> dict[str, object]:
    """Build one finished scenario's `<sid>/result.json`, written the moment that scenario ends.

    The runner writes `manifest.json` only once every scenario has finished, so a run killed midway
    would otherwise leave no verdict for the scenarios it did complete. The entry is the same shape
    `manifest.json` carries for the scenario under `scenarios`, stamped with the manifest's
    `schemaVersion` so a reader knows which shape it holds. `manifest.json` stays the run's single
    source of truth; this file is the partial record a crashed run leaves behind.
    """
    return {"schemaVersion": SCHEMA_VERSION, "scenario": _scenario_dict(r)}


def _scenario_dict(r: RunResult) -> dict[str, object]:
    """`asdict(r)`, minus `wall_offset_s`, `derived_secrets`, and every outcome's `app_crash_artifacts`.

    `wall_offset_s` is `scenario_wall_start - scenario_start` — a delta that converts *this run's*
    `time.monotonic()` instants to wall-clock ones. It exists only for `pipeline.py` to carry a
    network exchange's monotonic receive time onto the same absolute footing as `video_anchor_s`
    while the run is still in-process; no monotonic instant survives into the manifest for a later
    reader to convert with it, so persisting it would be noise at best. `video_anchor_s`, by
    contrast, is itself already an absolute instant (BE-0348) and stays.

    `derived_secrets` (BE-0472) holds the raw values an `eval` step derived from a secret; it reaches
    the writers so they can mask those values, and writing it out would undo exactly that.

    `app_crash_artifacts` (BE-0424) is dropped for a harder reason: it holds raw `bytes`, which has no
    JSON encoding, and `write_json` carries no `default=` — so the first app-crash scenario would
    raise `TypeError` writing `manifest.json`, taking the whole run's manifest and HTML report down
    *after* the crash was correctly classified. It is nested inside every `StepOutcome` rather than a
    top-level field, so the three phase lists have to be walked instead of one `pop` reaching it. The
    crash itself still reports fully: `app_crashed` and `reason` are plain scalars and round-trip,
    and the durable copy of the bytes is the redacted one `pipeline.py` already wrote under
    `app-crash/` — these exist only to reach that write.
    """
    d = asdict(r)
    d.pop("wall_offset_s", None)
    d.pop("derived_secrets", None)
    for phase in ("steps", "before_outcomes", "after_outcomes"):
        for outcome in d.get(phase) or ():
            outcome.pop("app_crash_artifacts", None)
    return d


def _details(r: RunResult) -> str:
    """The failure body: every phase's outcomes in the order they ran.

    The lifecycle phases (BE-0392) are labeled rather than merged into the numbered `steps` — each
    counts from zero, so an unlabeled line would read as a second `step 0`. Without them a run that
    failed only in `setup` or `cleanup` would carry an empty `<failure>` body, since neither phase's
    outcomes live in `steps`.
    """

    def step_line(prefix: str, s: StepOutcome) -> str:
        return f"{prefix}step {s.index} {_step_label(s)}: {_status(s.ok)} {s.reason}".rstrip()

    def expect_line(a: AssertionResult) -> str:
        kind = f"{a.kind}@{a.target}" if a.target else a.kind
        return f"expect {kind}: {_status(a.ok)} {a.reason}".rstrip()

    return "\n".join(
        [
            *(step_line("setup ", s) for s in r.before_outcomes),
            *(step_line("", s) for s in r.steps),
            *(expect_line(a) for a in r.expect_results),
            *(step_line("cleanup ", s) for s in r.after_outcomes),
        ]
    )


def _status(ok: bool) -> str:
    return "ok" if ok else "FAIL"


def _step_label(s: StepOutcome) -> str:
    """The step's action, qualified by the target that ran it on a multi-target scenario (BE-0428).

    A `<failure>` body a CI log shows is often all a reviewer of a cross-platform scenario sees, so
    it has to say which platform the step ran on; a scenario declaring no targets is unchanged.
    """
    return f"{s.action}@{s.target}" if s.target else s.action


# What XML 1.0 `Char` excludes: C0 controls other than tab/LF/CR, lone surrogates, U+FFFE and U+FFFF.
_XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _xml_safe(text: str) -> str:
    """Replace characters XML 1.0 forbids with U+FFFD.

    `ElementTree` escapes markup but writes control characters verbatim, and one raw ESC from a
    tool's coloured stderr makes a strict parser reject the whole file, dropping every case with it.
    """
    return _XML_ILLEGAL.sub("\ufffd", text)


def _junit_name(scenario: str, coordinates: str) -> str:
    # The engine already keys the classname, so only the coordinates extend the case name.
    return f"{scenario} [{coordinates}]" if coordinates else scenario


def not_applicable_name(record: Mapping[str, str]) -> str:
    """The test name a not-applicable record takes: the scenario, then its coordinates (BE-0452)."""
    return _junit_name(record.get("scenario", ""), record.get("coordinates", ""))


def junit_xml(
    results: list[RunResult],
    not_applicable: Sequence[Mapping[str, str]] = (),
    rerun: RerunRecord | None = None,
) -> str:
    """One testcase per scenario; a failing scenario gets a <failure>.

    On a `--browsers` cross-engine run each result carries its `engine`, so the case is keyed by it
    (`classname="bajutsu.<engine>"`) — CI then sees `chromium.login` and `webkit.login` as distinct
    cases and attributes a per-engine failure without reading the manifest (BE-0076). A single-engine
    result has no `engine`, so its classname stays `bajutsu`.

    Each not-applicable record (BE-0452) is a `<skipped>` case: JUnit's own word for a test that
    neither passed nor failed, so CI counts it apart. The suite's `skipped` count appears only
    when there is one, so a run no condition formed keeps its exact shape.

    A rerun (BE-0531) has no such word for what it could not confirm: each cell it did not find, and
    each one no device took, is a `<failure>` case, so the file agrees with the run's verdict.
    """
    not_found = rerun.not_found if rerun is not None else ()
    skipped = () if rerun is not None else not_applicable
    failures = sum(0 if r.ok else 1 for r in results) + len(not_found)
    if rerun is not None:
        failures += len(not_applicable)
    suite = ET.Element(
        "testsuite",
        name="bajutsu",
        tests=str(len(results) + len(not_applicable) + len(not_found)),
        failures=str(failures),
    )
    if skipped:
        suite.set("skipped", str(len(skipped)))
    for r in results:
        classname = f"bajutsu.{r.engine}" if r.engine else "bajutsu"
        case = ET.SubElement(
            suite,
            "testcase",
            name=_junit_name(r.scenario, r.coordinates),
            classname=classname,
        )
        # JUnit has no field for a setting the run went without (BE-0467) or a sign-in it started
        # with (BE-0529), so each rides a property CI tooling can read without the manifest; the
        # verdict never reads them.
        disclosed: list[tuple[str, list[object]]] = [
            ("bajutsu.ignoredSettings", [asdict(g) for g in r.ignored_settings]),
            ("bajutsu.injectedContexts", [asdict(c) for c in r.injected_contexts]),
        ]
        if any(entries for _, entries in disclosed):
            props = ET.SubElement(case, "properties")
            for name, entries in disclosed:
                if entries:
                    ET.SubElement(props, "property", name=name, value=json.dumps(entries))
        if not r.ok:
            failure = ET.SubElement(case, "failure", message=r.failure or "failed")
            failure.text = _details(r)
    for record in not_applicable:
        case = ET.SubElement(
            suite, "testcase", name=not_applicable_name(record), classname="bajutsu"
        )
        message = f"not applicable: {record.get('reason', '')}"
        ET.SubElement(case, "failure" if rerun is not None else "skipped", message=message)
    for record in not_found:
        case = ET.SubElement(suite, "testcase", name=not_found_name(record), classname="bajutsu")
        ET.SubElement(case, "failure", message=NOT_FOUND_MESSAGE)
    # Once on the whole document, so an attribute added later cannot reopen the hole.
    return _xml_safe(ET.tostring(suite, encoding="unicode"))
