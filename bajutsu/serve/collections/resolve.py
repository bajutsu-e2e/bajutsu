"""Fold a collection's recorded runs into one view: rerun chains, latest outcomes, consistency.

Everything here is a deterministic read of stored manifests. It runs no device, calls no model, and
computes no verdict: a cell's outcome is the `ok` its own run recorded (BE-0574).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from bajutsu.common.report.manifest import scenario_cancelled
from bajutsu.run.rerun import snapshot_hashes

from ._functions import RUN, protection_of

# `read(run_id, rel)` returns a run file's bytes, or None when the run or file is absent.
Reader = Callable[[str, str], bytes | None]

PASSED, FAILED, NOT_APPLICABLE = "passed", "failed", "notApplicable"
CANCELLED = "cancelled"
MISMATCH, UNCHECKED, CONSISTENT = "mismatch", "unchecked", "consistent"


def _text(entry: Mapping[str, Any], key: str) -> str:
    value = entry.get(key)
    return value if isinstance(value, str) else ""


def _manifest(read: Reader, run: str) -> dict[str, Any] | None:
    raw = read(run, "manifest.json")
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _failing_step(entry: Mapping[str, Any]) -> dict[str, Any] | None:
    for phase in ("before_outcomes", "steps", "after_outcomes"):
        outcomes = entry.get(phase)
        for step in outcomes if isinstance(outcomes, list) else ():
            if isinstance(step, dict) and step.get("ok") is False:
                return {
                    "phase": {"before_outcomes": "setup", "steps": "main"}.get(phase, "cleanup"),
                    "index": step.get("index"),
                    "action": step.get("action"),
                    "reason": step.get("reason"),
                }
    return None


def _cells(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One cell per scenario run the manifest recorded, then per not-applicable one."""
    out: list[dict[str, Any]] = []
    scenarios = manifest.get("scenarios")
    for entry in scenarios if isinstance(scenarios, list) else ():
        if not isinstance(entry, dict) or not _text(entry, "scenario"):
            continue
        evidence = "/".join(p for p in (_text(entry, "evidence_prefix"), _text(entry, "sid")) if p)
        cancelled = scenario_cancelled(entry)
        failed = entry.get("ok") is not True
        out.append(
            {
                "scenario": _text(entry, "scenario"),
                "engine": _text(entry, "engine"),
                "coordinates": _text(entry, "coordinates"),
                "outcome": CANCELLED if cancelled else FAILED if failed else PASSED,
                "failure": entry.get("failure") if failed else None,
                # A cancel judged no step, so none is named as the failing one.
                "failingStep": _failing_step(entry) if failed and not cancelled else None,
                "dir": evidence,
            }
        )
    not_applicable = manifest.get("notApplicable")
    out.extend(
        {
            "scenario": _text(entry, "scenario"),
            "engine": "",
            "coordinates": _text(entry, "coordinates"),
            "outcome": NOT_APPLICABLE,
            "failure": None,
            "failingStep": None,
            "dir": "",
        }
        for entry in (not_applicable if isinstance(not_applicable, list) else ())
        if isinstance(entry, dict) and _text(entry, "scenario")
    )
    return out


def _has_step(manifest: Mapping[str, Any], scenario: str, step: str) -> bool:
    """Whether the run recorded *scenario*'s step *step* (``main-3``: phase and index)."""
    phase, _, index = step.partition("-")
    key = {"setup": "before_outcomes", "main": "steps", "cleanup": "after_outcomes"}.get(phase)
    if key is None:  # a hand-edited member names no phase; it reads as absent, not as an error
        return False
    # A matrix run records the scenario once per engine or coordinates, so any entry may hold it.
    scenarios = manifest.get("scenarios")
    for entry in scenarios if isinstance(scenarios, list) else ():
        outcomes = entry.get(key) if isinstance(entry, dict) else None
        if (
            isinstance(entry, dict)
            and entry.get("scenario") == scenario
            and isinstance(outcomes, list)
            and any(isinstance(o, dict) and str(o.get("index")) == index for o in outcomes)
        ):
            return True
    return False


def _chains(manifests: Mapping[str, dict[str, Any]]) -> list[list[str]]:
    """The runs grouped by rerun chain, each chain oldest to newest.

    A chain is a root run plus every run that names it (directly or through another rerun) in
    `rerunOf`. A run whose original is not among the collection's runs is its own root.
    """

    def parent(run: str) -> str | None:
        of = manifests[run].get("rerunOf")
        return of if isinstance(of, str) and of in manifests and of != run else None

    def depth_and_root(run: str) -> tuple[int, str]:
        seen = {run}
        depth, cur = 0, run
        while (up := parent(cur)) is not None and up not in seen:
            seen.add(up)
            depth, cur = depth + 1, up
        return depth, cur

    by_root: dict[str, list[tuple[int, str]]] = {}
    for run in manifests:
        depth, root = depth_and_root(run)
        by_root.setdefault(root, []).append((depth, run))
    return [[run for _, run in sorted(members)] for _, members in sorted(by_root.items())]


def _app_hashes(manifest: Mapping[str, Any]) -> dict[str, tuple[str, str]]:
    """Each target's recorded app `(hash, hashKind)`; a gap contributes nothing."""
    prov = manifest.get("provenance")
    targets = prov.get("targets") if isinstance(prov, Mapping) else None
    out: dict[str, tuple[str, str]] = {}
    for name, stamp in targets.items() if isinstance(targets, Mapping) else ():
        app = stamp.get("app") if isinstance(stamp, Mapping) else None
        digest = app.get("hash") if isinstance(app, Mapping) else None
        if isinstance(name, str) and isinstance(digest, str) and digest:
            kind = app.get("hashKind") if isinstance(app, Mapping) else None
            out[name] = (digest, kind if isinstance(kind, str) else "")
    return out


def _differing(groups: Mapping[str, Mapping[str, list[str]]]) -> list[dict[str, Any]]:
    """The keys whose runs recorded more than one distinct hash, with who carries which."""
    return [
        {
            "key": key,
            "hashes": [{"hash": h, "runs": sorted(runs)} for h, runs in sorted(by_hash.items())],
        }
        for key, by_hash in sorted(groups.items())
        if len(by_hash) > 1
    ]


def _scenario_groups(chains: list[list[str]], read: Reader) -> dict[str, dict[str, list[str]]]:
    """Per chain and scenario name, which runs carry which definition hash in their snapshot."""
    scenarios: dict[str, dict[str, list[str]]] = {}
    for chain in chains:
        snapshots: dict[str, dict[str, str]] = {}
        for run in chain:
            raw = read(run, "scenario.yaml")
            try:
                text = raw.decode("utf-8") if raw is not None else None
            except UnicodeDecodeError:
                text = None
            if (hashes := snapshot_hashes(text)) is not None:
                snapshots[run] = hashes
        for name in {n for h in snapshots.values() for n in h}:
            for run, hashes in snapshots.items():
                if name in hashes:
                    scenarios.setdefault(f"{chain[0]}\0{name}", {}).setdefault(
                        hashes[name], []
                    ).append(run)
    return scenarios


def _consistency(
    manifests: Mapping[str, dict[str, Any]], chains: list[list[str]], read: Reader
) -> dict[str, Any]:
    apps: dict[str, dict[str, list[str]]] = {}
    kinds: dict[str, str] = {}
    unreadable = False
    for run, manifest in sorted(manifests.items()):
        stamps = _app_hashes(manifest)
        unreadable = unreadable or not stamps
        for target, (digest, kind) in stamps.items():
            apps.setdefault(target, {}).setdefault(digest, []).append(run)
            kinds.setdefault(target, kind)
    scenarios = _scenario_groups(chains, read)
    app_diffs = [
        {"target": d["key"], "hashKind": kinds.get(d["key"], ""), "hashes": d["hashes"]}
        for d in _differing(apps)
    ]
    scenario_diffs = []
    for d in _differing(scenarios):
        chain_root, name = d["key"].split("\0", 1)
        scenario_diffs.append({"chain": chain_root, "scenario": name, "hashes": d["hashes"]})
    if app_diffs or scenario_diffs:
        state = MISMATCH
    elif unreadable or not manifests:
        state = UNCHECKED
    else:
        state = CONSISTENT
    return {"state": state, "apps": app_diffs, "scenarios": scenario_diffs}


def resolve(doc: Mapping[str, Any], read: Reader) -> dict[str, Any]:
    """The resolved view of collection *doc*: members, rerun chains, and consistency."""
    raw_members = doc.get("members")
    # A hand-edited file is not trusted: one that is damaged must not hide every collection.
    members = [
        m
        for m in (raw_members if isinstance(raw_members, list) else [])
        if isinstance(m, dict) and isinstance(m.get("run"), str)
    ]
    runs = sorted({str(m["run"]) for m in members})
    manifests = {r: m for r in runs if (m := _manifest(read, r)) is not None}
    # A scenario or step member narrows its run to that scenario; a whole-run member to everything.
    whole = {str(m["run"]) for m in members if m.get("kind") == RUN}
    picked: dict[str, set[str]] = {}
    for m in members:
        if m.get("kind") != RUN:
            picked.setdefault(str(m["run"]), set()).add(str(m.get("scenario")))

    out_members = []
    for m in members:
        manifest = manifests.get(str(m["run"]))
        missing = manifest is None
        if manifest is not None and m.get("kind") != RUN:
            missing = not any(c["scenario"] == m.get("scenario") for c in _cells(manifest))
            if not missing and m.get("step"):
                missing = not _has_step(manifest, str(m["scenario"]), str(m["step"]))
        out_members.append({**m, "missing": missing})

    protection = protection_of(doc)
    chains = _chains(manifests)
    out_chains = []
    for chain in chains:
        cells: dict[tuple[str, str, str], dict[str, Any]] = {}
        history: dict[tuple[str, str, str], list[dict[str, str]]] = {}
        for run in chain:  # oldest to newest, so a later run overwrites the cell's latest
            for cell in _cells(manifests[run]):
                if run not in whole and cell["scenario"] not in picked.get(run, set()):
                    continue
                key = (cell["scenario"], cell["engine"], cell["coordinates"])
                if key in cells:
                    history.setdefault(key, []).append(
                        {
                            "run": cells[key]["run"],
                            "outcome": cells[key]["outcome"],
                            "dir": cells[key]["dir"],
                        }
                    )
                cells[key] = {**cell, "run": run}
        rows = [{**cell, "history": history.get(key, [])} for key, cell in cells.items()]
        out_chains.append(
            {
                "id": chain[0],
                "runs": chain,
                "passing": sum(1 for r in rows if r["outcome"] == PASSED),
                "total": sum(1 for r in rows if r["outcome"] != NOT_APPLICABLE),
                "notApplicable": sum(1 for r in rows if r["outcome"] == NOT_APPLICABLE),
                "cells": rows,
            }
        )
    return {
        "slug": doc.get("slug"),
        "title": doc.get("title"),
        "note": doc.get("note", ""),
        "protection": protection.as_dict() if protection is not None else None,
        "createdAt": doc.get("createdAt"),
        "updatedAt": doc.get("updatedAt"),
        "members": out_members,
        "chains": out_chains,
        "consistency": _consistency(manifests, chains, read),
    }
