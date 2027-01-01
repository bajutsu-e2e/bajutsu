"""Common Test Report Format (CTRF) export (BE-0161).

A pure, deterministic projection of the run's result model into a CTRF document
(https://ctrf.io/) — the same input as `junit_xml()`, a richer output beside it. CTRF is an
open-standard JSON schema (`reportFormat: "CTRF"`, a `results` object of `tool` / `summary` /
`tests`) that a growing ecosystem — PR-comment reporters, dashboards, flaky-test analytics —
reads without per-tool adapters, so Bajutsu's structured extras (steps, engine, device,
attachments) survive the trip in a way JUnit XML can't carry.

Being a post-verdict serialization of already-decided results, it sits outside the
determinism-first contract by construction: no LLM, and writing it can't move the verdict.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from bajutsu import __version__
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report.identity_view import identity_extra
from bajutsu.common.report.manifest import (
    ABORTED_TEST_NAME,
    NOT_FOUND_MESSAGE,
    RerunRecord,
    _details,
    _matrix,
    not_applicable_name,
    not_found_name,
    result_test_name,
    run_matrix,
)
from bajutsu.common.run_meta.id import parse_run_id_timestamp
from bajutsu.common.run_meta.object_store import content_type_for

# The CTRF spec version this projection targets; the vendored test schema is pinned to it.
SPEC_VERSION = "0.0.0"

# Artifact `kind` → MIME content type. Unknown kinds fall back to a safe octet-stream, so a new
# evidence kind still exports (as an opaque attachment) rather than breaking the document.
_ARTIFACT_MIME = {
    "screenshot": "image/png",
    "deviceLog": "text/plain",
    "elements": "application/json",
    "network": "application/json",
    "appTrace": "application/json",
}
_DEFAULT_MIME = "application/octet-stream"


def _content_type(kind: str, name: str) -> str:
    # `video` has no fixed MIME: the file's real extension names its actual container (mp4 for
    # simctl/adb, webm for Playwright — see `_interval_filename`), so it is derived the same way
    # `bajutsu serve` derives a served artifact's Content-Type, rather than assumed from the kind.
    if kind in ("video", "webcam"):
        return content_type_for(name)
    return _ARTIFACT_MIME.get(kind, _DEFAULT_MIME)


def _run_started(run_id: str) -> datetime | None:
    """The run's start parsed from the runId, or None if it isn't a timestamp.

    Delegates to the shared run-id contract (BE-0200) so the format lives in one place. None
    (e.g. a test runId) leaves the derived `start`/`stop`/`timestamp` at their fallbacks rather
    than fabricating a value.
    """
    return parse_run_id_timestamp(run_id)


def _ms(seconds: float) -> int:
    """Seconds → whole milliseconds (CTRF's duration unit)."""
    return int(seconds * 1000)


def _status(ok: bool) -> str:
    """The two states an executed run takes; only a not-applicable record is `skipped` (BE-0452)."""
    return "passed" if ok else "failed"


def _test_name(r: RunResult) -> str:
    """The scenario name, suffixed with the engine on a cross-browser cell (BE-0076).

    A run formed by `runsOn` conditions appends its coordinates too, so one scenario's runs keep
    unique test names (BE-0452).
    """
    return result_test_name(r)


def _device_label(device_name: str, device_runtime: str) -> str:
    """One device's model + runtime label, e.g. `iPhone 15 (iOS 17.2)`."""
    if device_name and device_runtime:
        return f"{device_name} ({device_runtime})"
    return device_name or device_runtime


def _device(r: RunResult) -> str:
    """The label for the CTRF `device` field.

    CTRF names one device per test, and a multi-target scenario ran on several (BE-0428), so those
    are joined into one label rather than dropped — an importer reading the field still learns
    every device involved, and `extra.targets` below carries them apart.
    """
    if r.target_devices:
        labels = [_device_label(d.device_name, d.device_runtime) for d in r.target_devices.values()]
        return ", ".join(label for label in labels if label)
    return _device_label(r.device_name, r.device_runtime)


def _step(s: StepOutcome) -> dict[str, object]:
    """One CTRF step — name/status only at the top level, everything richer into `extra`.

    A CTRF step allows just `{name, status, extra}`, so Bajutsu's duration / reason / per-step
    assertions / artifacts (all richer than the schema's top level) are preserved under `extra`.
    """
    extra: dict[str, object] = {"index": s.index, "duration": _ms(s.duration_s)}
    if s.target:
        extra["target"] = s.target
    if s.reason:
        extra["reason"] = s.reason
    if s.assertion_results:
        extra["assertions"] = [
            {"ok": a.ok, "kind": a.kind, "detail": a.detail, "reason": a.reason}
            for a in s.assertion_results
        ]
    if s.artifacts:
        extra["artifacts"] = [{"name": a.name, "kind": a.kind} for a in s.artifacts]
    return {"name": s.action, "status": _status(s.ok), "extra": extra}


def _attachments(r: RunResult) -> list[dict[str, object]]:
    """Scenario-level artifacts as CTRF attachments, MIME-typed by kind.

    Paths stay run-directory relative, matching how `manifest.json` records them.
    """
    return [
        {"name": a.name, "contentType": _content_type(a.kind, a.name), "path": a.name}
        for a in r.artifacts
    ]


def _test_extra(r: RunResult) -> dict[str, object]:
    """Bajutsu surplus with no first-class CTRF home, kept under the test's `extra`."""
    extra: dict[str, object] = {"backend": r.backend}
    if r.target_devices:
        # A multi-target scenario has no single backend (BE-0428): one entry per declared target
        # instead, so an importer can still attribute a failure to a platform.
        extra["targets"] = {
            name: {
                "backend": d.backend,
                "device": d.device,
                "deviceName": d.device_name,
                "deviceRuntime": d.device_runtime,
                **({"engine": d.engine} if d.engine else {}),
            }
            for name, d in r.target_devices.items()
        }
    if r.sid:
        extra["sid"] = r.sid
    if r.run_coordinates:
        # The run's coordinates per target (BE-0452), so an importer can group one scenario's runs.
        extra["coordinates"] = r.run_coordinates
    # The lifecycle phases (BE-0392) sit beside `steps` rather than inside it, so a consumer reading
    # only `steps` would miss a run whose sole failure was in setup or teardown. CTRF has one `steps`
    # array per test and no phase concept, so they ride `extra` the way `expect` already does.
    if r.before_outcomes:
        extra["setup"] = [_step(s) for s in r.before_outcomes]
    if r.after_outcomes:
        extra["cleanup"] = [_step(s) for s in r.after_outcomes]
    if r.expect_results:
        extra["expect"] = [
            {"ok": a.ok, "kind": a.kind, "detail": a.detail, "reason": a.reason}
            for a in r.expect_results
        ]
    if r.expect_alerts:
        extra["expectAlerts"] = [{"label": a.label, "kind": a.kind} for a in r.expect_alerts]
    if r.skipped_captures:
        extra["skippedCaptures"] = [
            {"kind": c.kind, "reason": c.reason} for c in r.skipped_captures
        ]
    if r.ignored_settings:
        extra["ignoredSettings"] = [
            {"target": g.target, "key": g.key, "reason": g.reason} for g in r.ignored_settings
        ]
    if r.injected_contexts:
        extra["injectedContexts"] = [
            {"target": c.target, "cookies": c.cookies, "storageState": c.storage_state}
            for c in r.injected_contexts
        ]
    return extra


def _test(r: RunResult) -> dict[str, object]:
    test: dict[str, object] = {
        "name": _test_name(r),
        "status": _status(r.ok),
        "duration": _ms(r.duration_s),
        "steps": [_step(s) for s in r.steps],
        "extra": _test_extra(r),
    }
    if not r.ok:
        test["message"] = r.failure or "failed"
        test["trace"] = _details(r)
    if r.engine:
        test["browser"] = r.engine
    if device := _device(r):
        test["device"] = device
    if attachments := _attachments(r):
        test["attachments"] = attachments
    return test


def _not_applicable_test(record: Mapping[str, str]) -> dict[str, object]:
    """A not-applicable record as a CTRF `skipped` test, CTRF's state for neither pass nor fail."""
    return {
        "name": not_applicable_name(record),
        "status": "skipped",
        "duration": 0,
        "message": f"not applicable: {record.get('reason', '')}",
        "extra": {"notApplicable": True, "target": record.get("target", "")},
    }


def _environment(provenance: dict[str, object] | None) -> dict[str, object] | None:
    """The run environment, drawn only from stored data so the export stays reproducible.

    The commit and the build identity from provenance — no live host info, which would make
    `ctrf.json` vary across machines and re-renders of the same run. CTRF's `environment` rejects a
    key it does not define, and defines none for a per-target build identity, so it goes in `extra`.
    None when there's nothing to record, so the optional block is omitted rather than emitted empty.
    """
    environment: dict[str, object] = {}
    if provenance and (commit := provenance.get("gitRevision")):
        environment["commit"] = commit
    if extra := identity_extra(provenance):
        environment["extra"] = extra
    return environment or None


def _unconfirmed_test(record: Mapping[str, str], message: str) -> dict[str, object]:
    """A rerun's cell that did not run, as a CTRF `failed` test: the run could not confirm it."""
    return {
        "name": not_found_name(record),
        "status": "failed",
        "duration": 0,
        "message": message,
        "extra": {"rerun": True, "target": record.get("target", "")},
    }


def _summary(
    started: datetime | None, results: list[RunResult], skipped: int, unconfirmed: int = 0
) -> dict[str, object]:
    passed = sum(1 for r in results if r.ok)
    # Convert the summed seconds to ms once (not per-scenario), so the total isn't undercounted by
    # the per-scenario truncation each `tests[].duration` incurs.
    duration = _ms(sum(r.duration_s for r in results))
    start = int(started.timestamp() * 1000) if started else 0
    return {
        "tests": len(results) + skipped + unconfirmed,
        "passed": passed,
        "failed": len(results) - passed + unconfirmed,
        "skipped": skipped,
        "pending": 0,
        "other": 0,
        "start": start,
        "stop": start + duration,
        "duration": duration,
    }


def ctrf_json(
    run_id: str,
    results: list[RunResult],
    *,
    provenance: dict[str, object] | None = None,
    not_applicable: Sequence[Mapping[str, str]] = (),
    rerun: RerunRecord | None = None,
    aborted: str | None = None,
) -> dict[str, object]:
    """Project the run's result model into a CTRF document (BE-0161).

    Reads the same in-memory model the JUnit/HTML reporters build, so iOS, web, and future
    backends export identically with no per-app branching. The output is a pure function of the
    stored run — no live host state — so `bajutsu report` regenerates it byte-for-byte (BE-0068).
    `provenance` is the manifest's run-identity stamp (BE-0049); its `toolVersion` / `gitRevision`
    feed `tool.version` and `environment.commit`, its build identity (BE-0506) feeds
    `environment.extra`, and it is None for a run without the stamp.

    Args:
        run_id: The run's `YYYYmmdd-HHMMSS` id (UTC), used for `summary.start` and `timestamp`.
        results: One `RunResult` per scenario — or per engine x scenario cell on a matrix run,
            each becoming a CTRF test with the engine in its name and `browser`.
        provenance: The manifest provenance block, or None.
        not_applicable: The manifest's not-applicable records (BE-0452), each a `skipped` test.
        rerun: Set for a `run --rerun-failed` run (BE-0531), where each not-found record and each
            not-applicable one is a `failed` test, so the export agrees with the run's verdict.
        aborted: The run-level reason a run aborted, added as one `failed` test.

    Returns:
        The CTRF document as a plain dict, ready to serialize beside `manifest.json`.
    """
    started = _run_started(run_id)
    not_found = rerun.not_found if rerun is not None else ()
    skipped = [] if rerun is not None else list(not_applicable)
    unconfirmed = [_unconfirmed_test(record, NOT_FOUND_MESSAGE) for record in not_found] + [
        _unconfirmed_test(record, f"not applicable: {record.get('reason', '')}")
        for record in (not_applicable if rerun is not None else ())
    ]
    if aborted:
        unconfirmed.append(
            {"name": ABORTED_TEST_NAME, "status": "failed", "duration": 0, "message": aborted}
        )
    tool: dict[str, object] = {"name": "bajutsu"}
    tool["version"] = (provenance or {}).get("toolVersion") or __version__
    inner: dict[str, object] = {
        "tool": tool,
        "summary": _summary(started, results, len(skipped), len(unconfirmed)),
        "tests": [_test(r) for r in results]
        + [_not_applicable_test(record) for record in skipped]
        + unconfirmed,
    }
    # Environment is optional; include it only when there is stored data to record.
    if (environment := _environment(provenance)) is not None:
        inner["environment"] = environment
    # The engine x scenario matrix (BE-0076) has no first-class CTRF home; carry the aggregate under
    # `results.extra`, omitted for a single-engine / iOS run (which keeps the plain shape).
    extra: dict[str, object] = {}
    if (matrix := _matrix(results)) is not None:
        extra["matrix"] = matrix
    # Likewise the scenario x coordinates grid of the runs `runsOn` conditions formed (BE-0452).
    if (grid := run_matrix(results, not_applicable)) is not None:
        extra["runMatrix"] = grid
    if extra:
        inner["extra"] = extra
    doc: dict[str, object] = {
        "reportFormat": "CTRF",
        "specVersion": SPEC_VERSION,
        "generatedBy": "bajutsu",
        "results": inner,
    }
    # `timestamp` (RFC 3339) is derived from the run's UTC start, not wall-clock now, so a re-render
    # stays reproducible; omitted when the runId isn't a timestamp rather than fabricated.
    if started is not None:
        doc["timestamp"] = started.isoformat()
    return doc
