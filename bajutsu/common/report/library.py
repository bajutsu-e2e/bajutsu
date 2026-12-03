"""What the serve evidence library reads from a stored run (BE-0554).

Two read-only derivations from `manifest.json`: the facts a library row shows before anyone opens
the report, and the step-by-step comparison of two runs of one scenario. Neither decides anything.
The comparison sets recorded outcomes side by side and never says which run is right (prime
directive 1). A manifest that lacks a fact yields no value for it, never a guessed one.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from itertools import zip_longest
from typing import Any, cast

from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report.load import results_from_manifest
from bajutsu.common.report.panels import evidence_dir

# The evidence kinds a row badges, in display order. `crash` is a step's `app_crashed` flag rather
# than an artifact kind, since the crash files themselves stay out of the manifest.
EVIDENCE_KINDS = ("video", "network", "deviceLog", "crash")
_ARTIFACT_BADGES = frozenset(EVIDENCE_KINDS) - {"crash"}


def _results(manifest: Mapping[str, Any]) -> list[RunResult]:
    # A malformed stored manifest costs the row its extra facts, never the whole list.
    try:
        return results_from_manifest(dict(manifest))
    except (TypeError, ValueError, KeyError, AttributeError):
        return []


def _phases(r: RunResult) -> Iterator[tuple[str, StepOutcome]]:
    """Each step with the phase name the report's `data-step` uses, in the order the steps ran."""
    for phase, steps in (
        ("setup", r.before_outcomes),
        ("main", r.steps),
        ("cleanup", r.after_outcomes),
    ):
        for step in steps:
            yield phase, step


def _evidence(results: list[RunResult]) -> list[str]:
    found: set[str] = set()
    for r in results:
        for a in r.artifacts:
            if a.kind in _ARTIFACT_BADGES:
                found.add(a.kind)
        for _, step in _phases(r):
            found.update(a.kind for a in step.artifacts if a.kind in _ARTIFACT_BADGES)
            if step.app_crashed:
                found.add("crash")
    return [k for k in EVIDENCE_KINDS if k in found]


def _first_failure(results: list[RunResult]) -> tuple[RunResult, str, StepOutcome] | None:
    for r in results:
        if r.ok:
            continue
        for phase, step in _phases(r):
            if not step.ok:
                return r, phase, step
    return None


def _screenshot(step: StepOutcome, moment: str | None = None) -> str | None:
    for a in step.artifacts:
        if a.kind == "screenshot" and (moment is None or a.name.endswith(f"/{moment}.png")):
            return a.name
    return None


def _thumbnail(results: list[RunResult], failure: StepOutcome | None) -> str | None:
    """The failing step's `after.png`, else the first screenshot the run took."""
    if failure is not None and (shot := _screenshot(failure, "after")):
        return shot
    for r in results:
        for _, step in _phases(r):
            if shot := _screenshot(step):
                return shot
    return None


def library_summary(manifest: Mapping[str, Any]) -> dict[str, object]:
    """The facts a library row shows beyond the history row: failing step, evidence, thumbnail.

    Every key is omitted when the manifest does not record its fact, so a run stored before a field
    existed shows no badge or thumbnail rather than a wrong one, and the history row's own shape is
    unchanged for it.

    Returns:
        Any of `platform` (the actuator backend), `fingerprint` (`provenance.scenarioHash`),
        `evidence` (the kinds in `EVIDENCE_KINDS` the run holds), `failingStep` (the first step that
        did not pass: its scenario, the evidence directory a share URL names, the report's step id,
        the action, and the reason), and `thumbnail` (a path relative to the run directory).
    """
    out: dict[str, object] = {}
    backend = manifest.get("backend")
    if isinstance(backend, str) and backend:
        out["platform"] = backend
    prov = manifest.get("provenance")
    fingerprint = prov.get("scenarioHash") if isinstance(prov, Mapping) else None
    if isinstance(fingerprint, str) and fingerprint:
        out["fingerprint"] = fingerprint
    results = _results(manifest)
    if evidence := _evidence(results):
        out["evidence"] = evidence
    failure = _first_failure(results)
    if failure is not None:
        r, phase, step = failure
        out["failingStep"] = {
            "scenario": r.scenario,
            "dir": evidence_dir(r),
            "step": f"{phase}-{step.index}",
            "action": step.action,
            "reason": step.reason,
        }
    if thumbnail := _thumbnail(results, failure[2] if failure else None):
        out["thumbnail"] = thumbnail
    return out


def _step_row(phase: str, step: StepOutcome) -> dict[str, object]:
    return {
        "step": f"{phase}-{step.index}",
        "action": step.action,
        "ok": step.ok,
        "duration": round(step.duration_s, 3),
        "reason": step.reason,
    }


def _scenario(results: list[RunResult], name: str | None) -> RunResult | None:
    if name is None:
        return results[0] if len(results) == 1 else None
    return next((r for r in results if name in (evidence_dir(r), r.scenario)), None)


def compare_runs(
    a: Mapping[str, Any], b: Mapping[str, Any], *, scenario: str | None = None
) -> dict[str, object]:
    """Align two runs' steps of one scenario by position, for the library's comparison view.

    The runs compare only when both carry the same `provenance.scenarioHash`, so a difference in the
    table is never an edit to the scenario. Positions run setup, then main, then cleanup, as the
    report lists them.

    Args:
        a: The first run's parsed manifest.
        b: The second run's parsed manifest.
        scenario: The scenario's evidence directory (as a share URL names it), or its name. None
            picks the only scenario of a single-scenario run.

    Returns:
        `{"error": ...}` when the runs cannot be compared, else `scenario` and `rows`. Each row holds
        the step id, `a` and `b` (each that run's step, or None past its last step), the duration
        difference `b - a` in seconds, and `differs`, set when the two outcomes are not the same.
    """
    hashes = [library_summary(m).get("fingerprint") for m in (a, b)]
    if hashes[0] is None or hashes[0] != hashes[1]:
        return {"error": "The two runs did not execute the same scenario content."}
    ra, rb = _scenario(_results(a), scenario), _scenario(_results(b), scenario)
    if ra is None or rb is None:
        return {"error": "Choose a scenario both runs executed."}
    steps_a, steps_b = list(_phases(ra)), list(_phases(rb))
    rows: list[dict[str, object]] = []
    for pa, pb in zip_longest(steps_a, steps_b):
        # zip_longest pads only the shorter side, so one of the two is always a step.
        phase, step = cast("tuple[str, StepOutcome]", pa or pb)
        delta = None
        if pa is not None and pb is not None:
            delta = round(pb[1].duration_s - pa[1].duration_s, 3)
        rows.append(
            {
                "step": f"{phase}-{step.index}",
                "a": _step_row(*pa) if pa else None,
                "b": _step_row(*pb) if pb else None,
                "delta": delta,
                "differs": pa is None or pb is None or pa[1].ok != pb[1].ok,
            }
        )
    return {"scenario": evidence_dir(ra) or ra.scenario, "rows": rows}
