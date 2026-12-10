"""What the serve evidence library reads from a stored run (BE-0554).

The facts a library row shows before anyone opens the report, derived read-only from
`manifest.json`. They decide nothing, and a manifest that lacks a fact yields no value for it, never
a guessed one. The comparison of two runs is drawn in the browser (`serve.compare.mjs`), which reads
both manifests through the same org-scoped mount the report comes from.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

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
