#!/usr/bin/env python3
"""Per-file coverage floors that only ever rise (BE-0385).

The gate's total-coverage floor (``fail_under`` in ``pyproject.toml``) is a single number over the
whole package, so it hides where coverage is weak: a file can fall from 65% to 40% while the total
stays comfortably above the floor, because the rest of the codebase absorbs the loss. This script
closes that blind spot with a checked-in snapshot — ``coverage-floors.json`` — recording the branch
coverage each source file was last measured at, and a gate step that fails when a file drops below
its own recorded number.

The snapshot and the measured files must also name the same set. A measured file with no recorded
floor fails the check, because a floor that only starts once someone remembers to record it lets a
new file land at any coverage; a recorded floor whose file is gone fails too, so a rename cannot
shed a floor without the diff showing it.

Check and write are separate modes, mirroring the ``format`` / ``format-check`` split so the gate
can never quietly move the bar it enforces:

Check mode (the default — no flag to pass; ``make check`` runs it as ``make lint-coverage-floors``)
    Compare ``coverage.json`` against the snapshot and fail on a drop, an unrecorded file, or a
    stale entry. Never writes.

``--write-new`` (``make coverage-floors-new``)
    Record a floor for each unrecorded file and drop each stale entry, leaving every existing floor
    as it is. This is what a change that adds, renames, or deletes a module runs: it touches only
    that change's own lines of the snapshot.

``--write`` (``make coverage-floors``)
    Rewrite the whole snapshot to what was just measured. A human runs this deliberately and commits
    the result — normally once coverage has risen, and occasionally to accept a drop they have
    decided to take. Drops are printed separately from rises so an accepted drop is visible before
    it is committed.

Both write modes refuse to record a *new* file below the total floor (``fail_under`` in
``pyproject.toml``): such a file pulls the total toward its floor from the day it lands.
``--allow-below-minimum`` records it anyway, for a rename of a file that was already below it.

A rise never fails: blocking a contributor's PR for having *improved* coverage would punish exactly
the behaviour the ratchet exists to encourage.

Deterministic and offline — plain arithmetic over two JSON files, with no model anywhere near the
verdict (prime directive 1).

Usage::

    python scripts/coverage_floors.py              # check against coverage-floors.json
    python scripts/coverage_floors.py --write-new  # record new files, drop stale entries
    python scripts/coverage_floors.py --write      # rewrite the snapshot to today's measurement
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tomllib
from pathlib import Path
from typing import Any

# Below this many statements a single missed branch swings a file's percentage by several points,
# so a floor there would fail the gate on measurement noise rather than on a regression. It is also
# what keeps `bajutsu/__main__.py` — four never-imported lines sitting at 0% — out of the snapshot.
MIN_STATEMENTS = 10

DEFAULT_COVERAGE = Path("coverage.json")
DEFAULT_SNAPSHOT = Path("coverage-floors.json")
DEFAULT_PYPROJECT = Path("pyproject.toml")


def truncate(percent: float) -> float:
    """The percentage a floor records: truncated to two decimals, never rounded up.

    Rounding could record a floor a hair above what was actually measured, which would fail the very
    run that produced it. Truncating keeps the recorded number at or below the measurement without
    handing the file a usable margin (BE-0385 rejects a slack margin outright).
    """
    return math.floor(percent * 100) / 100


def measured(data: dict[str, Any]) -> dict[str, float]:
    """Per-file coverage from a coverage.py JSON report, for the files a floor applies to."""
    return {
        name: truncate(float(info["summary"]["percent_covered"]))
        for name, info in sorted(data["files"].items())
        if int(info["summary"]["num_statements"]) >= MIN_STATEMENTS
    }


def compare(
    current: dict[str, float], floors: dict[str, float]
) -> tuple[list[str], list[str], list[str]]:
    """Split a measurement against recorded floors into (drops, unrecorded, stale).

    Each of the three fails the check. `unrecorded` names the measured files with no floor (new, or
    newly past `MIN_STATEMENTS`) and `stale` the recorded floors whose file is no longer measured
    (deleted, renamed, or shrunk below the threshold). Both are resolved by a deliberate write,
    never by the gate.
    """
    drops = [
        f"{name}: {current[name]:.2f}% is below its recorded floor of {floor:.2f}%"
        for name, floor in sorted(floors.items())
        if name in current and current[name] < floor
    ]
    unrecorded = sorted(name for name in current if name not in floors)
    stale = sorted(name for name in floors if name not in current)
    return drops, unrecorded, stale


def below_minimum(current: dict[str, float], floors: dict[str, float], minimum: float) -> list[str]:
    """The files a write would record for the first time below `minimum`.

    Empty when there are no floors yet: seeding a snapshot records the tree as it stands.
    """
    if not floors:
        return []
    return [
        f"{name}: {value:.2f}% is below the {minimum:g}% minimum for a new file"
        for name, value in sorted(current.items())
        if name not in floors and value < minimum
    ]


def load_minimum(pyproject: Path) -> float:
    """The total floor (`fail_under`), which doubles as the minimum a new file is recorded at."""
    data = tomllib.loads(pyproject.read_text())
    return float(data["tool"]["coverage"]["report"]["fail_under"])


def render(current: dict[str, float], floors: dict[str, float]) -> list[str]:
    """The rise/drop lines `--write` prints, so a human sees what they are about to commit."""
    lines = []
    for name, value in current.items():
        floor = floors.get(name)
        if floor is None:
            lines.append(f"  + {name}: recorded at {value:.2f}%")
        elif value > floor:
            lines.append(f"  ↑ {name}: {floor:.2f}% -> {value:.2f}%")
        elif value < floor:
            lines.append(f"  ↓ {name}: {floor:.2f}% -> {value:.2f}%  (accepted drop)")
    lines += [f"  - {name}: dropped (no longer measured)" for name in floors if name not in current]
    return lines


def load_snapshot(path: Path) -> dict[str, float]:
    """The recorded floors, or an empty mapping when the snapshot does not exist yet.

    Only ``--write`` may act on the empty mapping, seeding the snapshot from scratch. ``--check``
    refuses it (see `main`): a missing snapshot there would let every file through with no floor,
    turning a deleted file into a silently disabled gate.
    """
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return {str(name): float(value) for name, value in data["files"].items()}


def save_snapshot(path: Path, current: dict[str, float]) -> None:
    """Write the snapshot: sorted keys and a trailing newline, so its diff reads one file per line."""
    body = {"min_statements": MIN_STATEMENTS, "files": current}
    path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")


def _write(snapshot: Path, target: dict[str, float], floors: dict[str, float]) -> int:
    """Rewrite the snapshot to `target` and print how each floor moved against `floors`."""
    changes = render(target, floors)
    save_snapshot(snapshot, target)
    print(f"coverage-floors: wrote {len(target)} floor(s) to {snapshot}")
    for line in changes:
        print(line)
    if not changes:
        print("  (no change)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check or rewrite the per-file coverage floors.")
    parser.add_argument("--coverage", type=Path, default=DEFAULT_COVERAGE)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--pyproject", type=Path, default=DEFAULT_PYPROJECT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--write",
        action="store_true",
        help="rewrite the snapshot to the current measurement instead of checking against it",
    )
    mode.add_argument(
        "--write-new",
        action="store_true",
        help="record unrecorded files and drop stale entries, leaving existing floors untouched",
    )
    parser.add_argument(
        "--allow-below-minimum",
        action="store_true",
        help="let a write record a new file below the total floor (a rename of such a file)",
    )
    args = parser.parse_args(argv)
    writing = args.write or args.write_new

    try:
        data = json.loads(args.coverage.read_text())
        current = measured(data)
    except OSError:
        print(
            f"coverage-floors: no coverage report at {args.coverage} — run `make test` first.",
            file=sys.stderr,
        )
        return 1
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        print(
            f"coverage-floors: unreadable coverage report {args.coverage}: {exc}", file=sys.stderr
        )
        return 1

    if not writing and not args.snapshot.exists():
        # Failing loudly beats passing 278 unchecked files: without the snapshot there is no floor
        # to enforce, and a green gate would report otherwise.
        print(
            f"coverage-floors: no snapshot at {args.snapshot} — the per-file floors are "
            "unenforceable. Restore the committed file, or seed one with `make coverage-floors`.",
            file=sys.stderr,
        )
        return 1

    try:
        floors = load_snapshot(args.snapshot)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        print(f"coverage-floors: unreadable snapshot {args.snapshot}: {exc}", file=sys.stderr)
        return 1

    if not writing and not floors:
        # An existing-but-empty snapshot disables the gate exactly as a deleted one does — a botched
        # `--write` against a truncated report, or a merge that resolves `files` to `{}`.
        print(
            f"coverage-floors: {args.snapshot} records no floors — the per-file floors are "
            "unenforceable. Restore the committed file, or seed one with `make coverage-floors`.",
            file=sys.stderr,
        )
        return 1

    if writing:
        return _write_mode(args, current, floors)

    return _check(current, floors)


def _check(current: dict[str, float], floors: dict[str, float]) -> int:
    """Fail on a drop, an unrecorded file, or a stale entry, naming each."""
    drops, unrecorded, stale = compare(current, floors)
    if drops:
        print(
            "coverage-floors: per-file coverage dropped below its recorded floor:", file=sys.stderr
        )
        for drop in drops:
            print(f"  {drop}", file=sys.stderr)
        print(
            "  Add tests to restore it, or accept the drop deliberately with "
            "`make coverage-floors` and commit the rewritten snapshot.",
            file=sys.stderr,
        )
    if unrecorded or stale:
        print("coverage-floors: the snapshot and the measured files differ:", file=sys.stderr)
        for name in unrecorded:
            print(f"  {name}: no recorded floor", file=sys.stderr)
        for name in stale:
            print(f"  {name}: recorded floor but no longer measured", file=sys.stderr)
        print(
            "  Run `make coverage-floors-new` and commit the snapshot; it leaves every other "
            "floor as it is.",
            file=sys.stderr,
        )
    if drops or unrecorded or stale:
        return 1

    print(f"coverage-floors: {len(current)} file(s) at or above their recorded floor.")
    return 0


def _write_mode(
    args: argparse.Namespace, current: dict[str, float], floors: dict[str, float]
) -> int:
    """Run `--write` or `--write-new`, refusing a new file below the minimum unless allowed."""
    if not args.allow_below_minimum:
        try:
            minimum = load_minimum(args.pyproject)
        except (KeyError, OSError, TypeError, ValueError) as exc:
            print(f"coverage-floors: no `fail_under` in {args.pyproject}: {exc}", file=sys.stderr)
            return 1
        low = below_minimum(current, floors, minimum)
        if low:
            print("coverage-floors: refusing to record a new file this low:", file=sys.stderr)
            for line in low:
                print(f"  {line}", file=sys.stderr)
            print(
                "  Add tests, or pass ARGS=--allow-below-minimum when the file is a rename of "
                "one already below it. Nothing was written.",
                file=sys.stderr,
            )
            return 1
    if args.write:
        return _write(args.snapshot, current, floors)
    # Existing floors stay as recorded, so this never ratchets a file the change did not add.
    kept = {name: floors.get(name, value) for name, value in current.items()}
    return _write(args.snapshot, kept, floors)


if __name__ == "__main__":
    raise SystemExit(main())
