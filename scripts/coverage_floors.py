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

``--base <rev>`` (check mode; ``make lint-coverage-floors`` passes the branch point, CI the pull
request's base) also compares the snapshot with the one at ``<rev>``. A check against the
branch's own snapshot cannot see a floor the same branch lowered, so this fails an existing floor
set lower than at ``<rev>``, and a new floor below the total floor unless an entry the same change
removed sat no higher (a rename). ``--accept-drop`` reports those instead of failing; CI sets it
from the ``accept-coverage-drop`` label, which also keeps the pull request out of the automatic
approval lane, so a person approves every accepted drop.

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
import subprocess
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


def lowered(base: dict[str, float], floors: dict[str, float], minimum: float) -> list[str]:
    """The snapshot changes since `base` that lower the bar: a lowered floor or a low new one.

    A new floor below `minimum` passes when an entry the same change removed sat no higher, which
    is what a rename of an already-low file looks like. Each removed entry covers one new floor, so
    deleting one low file cannot license any number of low new ones.
    """
    found = [
        f"{name}: floor lowered from {base[name]:.2f}% to {value:.2f}%"
        for name, value in sorted(floors.items())
        if name in base and value < base[name]
    ]
    spare = sorted(value for name, value in base.items() if name not in floors)
    for name, value in sorted(floors.items()):
        if name in base or value >= minimum:
            continue
        # The highest spare entry that still fits, so a lower one stays for a lower new floor.
        match = max((old for old in spare if old <= value), default=None)
        if match is None:
            found.append(
                f"{name}: new floor {value:.2f}% is below the {minimum:g}% minimum for a new file"
            )
        else:
            spare.remove(match)
    return found


def load_base(snapshot: Path, rev: str) -> dict[str, float]:
    """The floors the snapshot recorded at `rev`; empty when the file did not exist there."""

    def git(*argv: str) -> subprocess.CompletedProcess[str]:
        command = ["git", "-C", str(snapshot.parent), *argv]
        return subprocess.run(command, capture_output=True, text=True, check=False)

    # An unknown revision is an error, never an empty base that would let every floor through.
    verified = git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    if verified.returncode != 0:
        raise OSError(f"unknown revision {rev!r}")
    # Absence is told apart from a failed read, so a missing blob (a partial clone) cannot turn the
    # comparison into a silent pass.
    listed = git("ls-tree", "--name-only", rev, "--", f"./{snapshot.name}")
    if listed.returncode != 0:
        raise OSError(f"cannot list {snapshot.name} at {rev}: {listed.stderr.strip()}")
    if not listed.stdout.strip():
        return {}
    shown = git("show", f"{rev}:./{snapshot.name}")
    if shown.returncode != 0:
        raise OSError(f"cannot read {snapshot.name} at {rev}: {shown.stderr.strip()}")
    data = json.loads(shown.stdout)
    return {str(name): float(value) for name, value in data["files"].items()}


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
        "--base",
        metavar="REV",
        help="also fail a floor lowered, or a new floor recorded low, since the snapshot at REV",
    )
    parser.add_argument(
        "--accept-drop",
        action="store_true",
        help="with --base, report a lowered floor instead of failing on it",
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

    result = _check(current, floors)
    if args.base:
        result = max(result, _check_base(args, floors))
    return result


def _check_base(args: argparse.Namespace, floors: dict[str, float]) -> int:
    """Fail on a floor the change lowered against `--base`, unless the drop is accepted."""
    try:
        base = load_base(args.snapshot, args.base)
        minimum = load_minimum(args.pyproject)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        print(f"coverage-floors: cannot compare with {args.base}: {exc}", file=sys.stderr)
        return 1
    found = lowered(base, floors, minimum)
    if not found:
        return 0
    if args.accept_drop:
        print("coverage-floors: accepted drops (a person approves this pull request):")
        for line in found:
            print(f"  {line}")
        return 0
    print(f"coverage-floors: the snapshot lowers the bar against {args.base}:", file=sys.stderr)
    for line in found:
        print(f"  {line}", file=sys.stderr)
    print(
        "  Add tests to keep the floor. To accept the drop, label the pull request "
        "`accept-coverage-drop`, which re-runs the check; a person then has to approve it. "
        "Locally, ACCEPT_COVERAGE_DROP=1 reports the drop instead of failing.",
        file=sys.stderr,
    )
    return 1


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
