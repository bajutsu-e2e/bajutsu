"""What `run --rerun-failed` reruns: the cells an earlier run left without a pass (BE-0531).

Reads the earlier run's `manifest.json` and never writes to that run. The selection is pure name
and coordinate matching over recorded verdicts, so no model call sits anywhere on this path.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

from bajutsu.common.report.manifest import run_provenance
from bajutsu.common.run_meta.id import valid_run_id
from bajutsu.common.run_meta.object_store import ObjectStore, store_target_from_uri
from bajutsu.common.scenario import (
    Scenario,
    dump_scenario_file,
    load_scenario_file,
    redact_totp_secrets,
)

MANIFEST = "manifest.json"
SNAPSHOT = "scenario.yaml"


class RerunError(Exception):
    """The earlier run cannot be read, or its cells cannot be mapped without guessing."""


@dataclass(frozen=True)
class RerunCell:
    """One scenario run the earlier run recorded: its name and where in the matrix it ran.

    `engine` is set for a `--browsers` run and `coordinates` for a run `runsOn` conditions formed.
    Both are empty for a run with no matrix.
    """

    scenario: str
    engine: str = ""
    coordinates: str = ""

    def label(self) -> str:
        """The cell as the console and the report name it."""
        where = self.engine or self.coordinates
        return f"{self.scenario} [{where}]" if where else self.scenario

    def record(self) -> dict[str, str]:
        """The manifest's `notFound` entry for this cell, without its empty fields."""
        fields = {"scenario": self.scenario, "engine": self.engine, "coordinates": self.coordinates}
        return {key: value for key, value in fields.items() if value}


@dataclass(frozen=True)
class EarlierRun:
    """What a rerun needs from the run it reruns."""

    run_id: str
    # None for a manifest that records no target, such as one written before BE-0404.
    target: str | None
    cells: tuple[RerunCell, ...]
    # The earlier run's `scenario.yaml`, or None when the run kept none.
    snapshot: str | None
    # Whether the run stopped before its own report, so its failure may sit in no scenario.
    aborted: bool = False

    @property
    def engines(self) -> list[str]:
        """The engines the cells ran on, in recorded order; empty when the run had no engine axis."""
        return list(dict.fromkeys(c.engine for c in self.cells if c.engine))


@dataclass(frozen=True)
class Selection:
    """The current suite narrowed to an earlier run's cells."""

    scenarios: list[Scenario]
    not_found: list[RerunCell]


def read_earlier_run(
    ref: str,
    runs_dir: Path,
    *,
    open_store: Callable[[str], tuple[ObjectStore, str]] = store_target_from_uri,
) -> EarlierRun:
    """Read the run *ref* names and collect the cells that did not pass or did not apply.

    Args:
        ref: A run id under *runs_dir*, or an evidence-store URI such as
            ``s3://bucket/runs/<runId>`` (BE-0110).
        runs_dir: Where a bare run id resolves.
        open_store: Builds the object store and key prefix a store URI names.

    Raises:
        RerunError: *ref* is not a safe run id, the run or its `manifest.json` is missing, or the
            manifest cannot be read as one.
    """
    if "://" in ref:
        name, manifest, snapshot = _read_store(ref, open_store)
    else:
        name, manifest, snapshot = _read_local(ref, runs_dir)
    try:
        data = json.loads(manifest)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise RerunError(f"{ref}: {MANIFEST} is not valid JSON ({e})") from None
    if not isinstance(data, dict) or not isinstance(data.get("scenarios"), list):
        raise RerunError(f"{ref}: {MANIFEST} is not a run manifest")
    target = data.get("target")
    cells = _collect(data)
    if any(c.engine for c in cells) and not all(c.engine for c in cells):
        # A cell without an engine would run in no engine pass, and so drop out of the rerun.
        raise RerunError(f"{ref}: {MANIFEST} records an engine on some scenarios and not others")
    return EarlierRun(
        # The ref actually read, not the manifest's own `runId`: a copied or restored run directory
        # keeps its old `runId`, and `rerunOf` must name the run whose cells were collected.
        run_id=name,
        target=target if isinstance(target, str) and target else None,
        cells=cells,
        snapshot=snapshot,
        aborted=bool(data.get("aborted")),
    )


def _read_local(ref: str, runs_dir: Path) -> tuple[str, bytes, str | None]:
    if not valid_run_id(ref):
        raise RerunError(f"--rerun-failed takes a run id or a store URI, not {ref!r}")
    run_dir = runs_dir / ref
    if not run_dir.is_dir():
        raise RerunError(f"no run {ref} under {runs_dir}")
    manifest = run_dir / MANIFEST
    if not manifest.is_file():
        # The per-scenario result.json files are not a fallback: they cover the finished scenarios
        # alone, so a rerun built from them could report green with a scenario unrun (BE-0531).
        raise RerunError(
            f"run {ref} has no {MANIFEST} ({manifest}): it stopped before it finished, "
            "so what it left unrun is unknown"
        )
    snapshot = run_dir / SNAPSHOT
    try:
        return (
            ref,
            manifest.read_bytes(),
            snapshot.read_text(encoding="utf-8") if snapshot.is_file() else None,
        )
    except (OSError, UnicodeDecodeError) as e:
        raise RerunError(f"run {ref} could not be read: {e}") from None


def _read_store(
    uri: str, open_store: Callable[[str], tuple[ObjectStore, str]]
) -> tuple[str, bytes, str | None]:
    try:
        store, prefix = open_store(uri)
    except (ValueError, ImportError) as e:
        raise RerunError(str(e)) from None
    name = prefix.rstrip("/").rpartition("/")[2]
    if not name:
        raise RerunError(f"store URI {uri!r} names no run: end it with the run id")
    manifest = store.get_bytes(prefix + MANIFEST)
    if manifest is None:
        raise RerunError(f"{uri} has no {MANIFEST}: the run stopped before it finished")
    snapshot = store.get_bytes(prefix + SNAPSHOT)
    try:
        return name, manifest, None if snapshot is None else snapshot.decode("utf-8")
    except UnicodeDecodeError:
        return name, manifest, None


def _collect(manifest: Mapping[str, object]) -> tuple[RerunCell, ...]:
    """Every cell that did not pass, then every not-applicable one, each once in recorded order."""

    def text(entry: Mapping[str, object], key: str) -> str:
        value = entry.get(key)
        return value if isinstance(value, str) else ""

    cells: dict[RerunCell, None] = {}
    scenarios = manifest.get("scenarios")
    for entry in scenarios if isinstance(scenarios, list) else []:
        # Anything but a recorded pass counts, so a damaged entry is rerun rather than trusted.
        if isinstance(entry, dict) and entry.get("ok") is not True and text(entry, "scenario"):
            cells[
                RerunCell(
                    text(entry, "scenario"), text(entry, "engine"), text(entry, "coordinates")
                )
            ] = None
    not_applicable = manifest.get("notApplicable")
    for entry in not_applicable if isinstance(not_applicable, list) else []:
        if isinstance(entry, dict) and text(entry, "scenario"):
            cells[RerunCell(text(entry, "scenario"), coordinates=text(entry, "coordinates"))] = None
    return tuple(cells)


def select(scenarios: Sequence[Scenario], cells: Sequence[RerunCell]) -> Selection:
    """Keep the expanded *scenarios* whose name a collected cell recorded.

    A data row matches on its full recorded name, so a row whose values changed is not found
    rather than paired with whichever row took its index.

    Raises:
        RerunError: A recorded name matches more than one current scenario. Nothing keeps names
            unique across files, and choosing one would be a guess.
    """
    wanted: dict[str, list[RerunCell]] = {}
    for cell in cells:
        wanted.setdefault(cell.scenario, []).append(cell)
    matches: dict[str, list[Scenario]] = {}
    for s in scenarios:
        if s.name in wanted:
            matches.setdefault(s.name, []).append(s)
    ambiguous = {name: found for name, found in matches.items() if len(found) > 1}
    if ambiguous:
        lines = [
            f"  {name}: {', '.join(_origin(s) for s in found)}" for name, found in ambiguous.items()
        ]
        raise RerunError(
            "more than one current scenario has a name the earlier run recorded, "
            "so the rerun cannot tell which one ran:\n" + "\n".join(lines)
        )
    return Selection(
        scenarios=[s for s in scenarios if s.name in wanted],
        not_found=[cell for cell in cells if cell.scenario not in matches],
    )


def _origin(s: Scenario) -> str:
    return f"{s.source_stem}.yaml" if s.source_stem else "(unknown file)"


def definition_hash(s: Scenario) -> str:
    """A scenario's hash in a form an evidence snapshot can reproduce.

    The run's own per-scenario hash also folds in fixture digests, which a snapshot has dropped
    (BE-0535), so both sides of the comparison hash the reloaded YAML alone.
    """
    # An earlier run's snapshot may hold a scenario today's loader would refuse to run.
    reloaded = load_scenario_file(
        dump_scenario_file([redact_totp_secrets(s)]), check_nonempty=False
    ).scenarios
    return str(run_provenance(dump_scenario_file(reloaded), git_revision=None)["scenarioHash"])


def snapshot_hashes(snapshot: str | None) -> dict[str, str] | None:
    """Each scenario's `definition_hash` in an earlier run's snapshot, or None when it has none.

    None also covers a snapshot today's loader no longer reads: the comparison is a warning, so it
    is skipped rather than allowed to stop the rerun.
    """
    if snapshot is None:
        return None
    try:
        scenarios = load_scenario_file(snapshot, check_nonempty=False).scenarios
        return {s.name: definition_hash(s) for s in scenarios}
    except (ValueError, TypeError, yaml.YAMLError):
        return None


def changed_definitions(scenarios: Sequence[Scenario], earlier: Mapping[str, str]) -> list[str]:
    """The names of *scenarios* whose definition hashes differently than the earlier run's."""
    return [
        s.name for s in scenarios if s.name in earlier and definition_hash(s) != earlier[s.name]
    ]


def engine_indexes(
    scenarios: Sequence[Scenario], cells: Sequence[RerunCell], engines: Sequence[str]
) -> dict[str, list[int]]:
    """For each engine, the indexes into *scenarios* of those that did not pass on it.

    A scenario that passed on one engine and not on another runs on the second alone.
    """
    return {
        engine: [
            i
            for i, s in enumerate(scenarios)
            if any(c.scenario == s.name and c.engine == engine for c in cells)
        ]
        for engine in engines
    }


def allowed_coordinates(cells: Sequence[RerunCell]) -> dict[str, set[str]]:
    """Per scenario name, the coordinates its not-passing runs recorded: what `plan` may form.

    Empty for a run no `runsOn` condition multiplied, so an unconditioned rerun keeps `plan` as is.
    """
    allowed: dict[str, set[str]] = {}
    for cell in cells:
        if cell.coordinates:
            allowed.setdefault(cell.scenario, set()).add(cell.coordinates)
    return allowed


def unformed_cells(cells: Sequence[RerunCell], formed: set[tuple[str, str]]) -> list[RerunCell]:
    """The cells with coordinates that no run *formed* now, as (scenario, coordinates) pairs.

    The suite or the device pool changed since the earlier run, so the cell has nothing to rerun.
    It is reported as not found, never dropped: a rerun that ran less than asked must not read green.
    """
    return [c for c in cells if c.coordinates and (c.scenario, c.coordinates) not in formed]
