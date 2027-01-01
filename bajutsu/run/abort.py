"""What a run leaves on disk when it does not reach its own report.

`run.json` is written as the run starts, so a killed run still says what it was to run. A run that
aborts where the process can still act rebuilds its results from the finished scenarios'
`result.json` files (a scenario that raised before its verdict leaves one with the reason and no
steps) and fails every scenario without one, so the caller can write a failing `manifest.json`.
`manifest.json` keeps its meaning: it exists only once the run has ended.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from bajutsu import __version__
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.report.load import rebake, result_from_entry
from bajutsu.common.report.manifest import SCHEMA_VERSION, UNFINISHED_FAILURE, git_revision
from bajutsu.common.runner import evidence_sid, reroot_evidence
from bajutsu.common.scenario import Redact, RedactPattern, Scenario

_logger = logging.getLogger(__name__)

RUN_START = "run.json"


@dataclass(frozen=True)
class Slot:
    """One result an aborting run was to produce, and where its `result.json` would be."""

    # The scenario's index in the run's whole list, which the report pairs its definition by.
    index: int
    scenario: Scenario
    # The pass's subdirectory (`<engine>` or `run-NN`), and the scenario's position in that pass;
    # a None position is a result no pass runs, such as one no device fits.
    prefix: str = ""
    position: int | None = None
    engine: str = ""
    coordinates: str = ""
    run_coordinates: dict[str, dict[str, str]] | None = None
    # The reason already settled before any pass, used when no `result.json` exists.
    failure: str | None = None


def write_run_start(
    run_dir: Path,
    *,
    run_id: str,
    scenarios: Sequence[Scenario],
    target: str,
    source_name: str | None,
    label: str,
    config_source: dict[str, str] | None,
    secret_values: list[str],
    patterns: Sequence[RedactPattern],
) -> None:
    """Write `run.json`: the planned scenarios and the run's provenance, before the first one runs.

    A record beside the verdict, never part of it, so a failed write only warns.
    """
    provenance: dict[str, object] = {"toolVersion": __version__}
    if (revision := git_revision()) is not None:
        provenance["gitRevision"] = revision
    if config_source is not None:
        provenance["configSource"] = config_source
    document: dict[str, object] = {
        "schemaVersion": SCHEMA_VERSION,
        "runId": run_id,
        "target": target,
        "sourceName": source_name,
        "label": label,
        "scenarios": [s.name for s in scenarios],
        "provenance": provenance,
    }
    try:
        redactor = Redactor(Redact(patterns=list(patterns)), values=secret_values)
        RunArtifactWriter(run_dir, redactor).write_json(RUN_START, document)
    except (OSError, TypeError) as e:
        _logger.warning("writing %s failed (%s)", RUN_START, e)


def abort_reason(error: BaseException, mask: Callable[[str], str]) -> str:
    """The run-level reason an abort records: the error's type, and its message masked."""
    message = mask(str(error))
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def fail_written_report(run_dir: Path, reason: str) -> bool:
    """Turn a report written before the abort, such as before a failing teardown, into a failed one.

    Returns False when the manifest could not be rewritten.
    """
    path = run_dir / "manifest.json"
    try:
        # Its content was redacted when written, and *reason* arrives masked.
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest.update(ok=False, aborted=reason)
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError, AttributeError) as e:
        _logger.warning("could not mark the written report as aborted (%s)", type(e).__name__)
        return False
    try:
        rebake(run_dir)
    except (OSError, ValueError) as e:
        _logger.warning("could not re-render the aborted run's report (%s)", type(e).__name__)
    return True


def recover_results(run_dir: Path, slots: Sequence[Slot], reason: str) -> list[RunResult]:
    """One result per slot: the finished scenario's own, else a failure naming the abort.

    A missing or unreadable `result.json` fails its slot, so a partial run cannot read as a pass.
    """
    results: list[RunResult] = []
    for slot in slots:
        result = None
        if slot.position is not None:
            sid = evidence_sid(slot.position, slot.scenario)
            result = _read_result(run_dir / slot.prefix / sid / "result.json")
            if result is not None and slot.prefix:
                reroot_evidence(result, slot.prefix)
        if result is None:
            result = RunResult(
                scenario=slot.scenario.name,
                ok=False,
                steps=[],
                failure=slot.failure or f"{UNFINISHED_FAILURE} ({reason})",
            )
        result.engine = slot.engine
        result.coordinates = slot.coordinates
        result.run_coordinates = dict(slot.run_coordinates or {})
        results.append(result)
    return results


def _read_result(path: Path) -> RunResult | None:
    """The stored result, or None when it is absent or cannot be trusted."""
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))["scenario"]
        if not isinstance(entry["ok"], bool):
            return None
        return result_from_entry(entry)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        if not isinstance(e, FileNotFoundError):
            _logger.warning("could not read %s (%s)", path.name, type(e).__name__)
        return None
