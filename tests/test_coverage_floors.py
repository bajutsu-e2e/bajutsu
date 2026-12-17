"""Tests for the per-file coverage ratchet (scripts/coverage_floors.py, BE-0385).

The point of the snapshot is that it only ever moves *up* on its own: a drop fails the gate, a rise
passes without anyone touching the file, and the snapshot is rewritten only by the deliberate
`--write` run. These tests pin each of those, plus the two shapes that must not fail — a file with
no floor yet, and a floor whose file is no longer measured.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

_MODULE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "coverage_floors.py"
_spec = importlib.util.spec_from_file_location("coverage_floors", _MODULE_PATH)
assert _spec and _spec.loader
cf = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = cf
_spec.loader.exec_module(cf)


def _report(files: dict[str, tuple[float, int]]) -> dict[str, Any]:
    """A coverage.py JSON report carrying just the fields the script reads."""
    return {
        "files": {
            name: {"summary": {"percent_covered": percent, "num_statements": statements}}
            for name, (percent, statements) in files.items()
        },
        "totals": {"percent_covered": 90.0},
    }


def _write(path: Path, payload: dict[str, Any]) -> Path:
    path.write_text(json.dumps(payload))
    return path


def _snapshot(path: Path, floors: dict[str, float]) -> Path:
    path.write_text(json.dumps({"min_statements": cf.MIN_STATEMENTS, "files": floors}))
    return path


def test_truncate_never_rounds_a_floor_above_what_was_measured() -> None:
    # Rounding 65.999 up to 66.0 would record a floor the very run that produced it falls short of.
    assert cf.truncate(65.999) == 65.99
    assert cf.truncate(100.0) == 100.0
    assert cf.truncate(0.0) == 0.0


def test_measured_skips_files_below_the_statement_threshold() -> None:
    # `bajutsu/__main__.py`'s four never-imported lines are the case this excludes: a floor there
    # would swing by 25 points per statement.
    data = _report({"big.py": (80.0, cf.MIN_STATEMENTS), "tiny.py": (0.0, cf.MIN_STATEMENTS - 1)})
    assert cf.measured(data) == {"big.py": 80.0}


def test_compare_reports_a_drop_and_stays_quiet_on_a_rise() -> None:
    drops, unrecorded, stale = cf.compare(
        {"a.py": 79.99, "b.py": 91.0}, {"a.py": 80.0, "b.py": 90.0}
    )
    assert len(drops) == 1
    assert "a.py" in drops[0]
    assert unrecorded == [] and stale == []


def test_compare_separates_an_unrecorded_file_from_a_stale_entry() -> None:
    drops, unrecorded, stale = cf.compare({"new.py": 50.0}, {"gone.py": 90.0})
    assert drops == []
    assert unrecorded == ["new.py"]
    assert stale == ["gone.py"]


def test_check_fails_on_a_drop_and_names_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (70.0, 40)}))
    snapshot = _snapshot(tmp_path / "floors.json", {"a.py": 80.0})

    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot)]) == 1
    err = capsys.readouterr().err
    assert "a.py" in err
    assert "70.00%" in err and "80.00%" in err
    assert "make coverage-floors" in err
    # Check-only: the failing run must not have moved the bar it just enforced.
    assert json.loads(snapshot.read_text())["files"] == {"a.py": 80.0}


def test_check_passes_when_coverage_rose_without_the_snapshot_moving(tmp_path: Path) -> None:
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (95.0, 40)}))
    snapshot = _snapshot(tmp_path / "floors.json", {"a.py": 80.0})
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot)]) == 0


def test_check_fails_when_the_snapshot_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Deleting the snapshot must not read as "every file passes" — there would be no floor at all.
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (10.0, 40)}))
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(tmp_path / "absent.json")]) == 1
    assert "unenforceable" in capsys.readouterr().err


def test_check_fails_when_the_snapshot_records_no_floors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # An empty snapshot disables the gate exactly as a deleted one does, and the success line would
    # otherwise claim files were checked when none had a floor.
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (10.0, 40)}))
    snapshot = _snapshot(tmp_path / "floors.json", {})
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot)]) == 1
    assert "records no floors" in capsys.readouterr().err


def _pyproject(path: Path, fail_under: int = 90) -> Path:
    path.write_text(f"[tool.coverage.report]\nfail_under = {fail_under}\n")
    return path


def test_check_fails_on_a_file_the_snapshot_has_not_recorded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without this a new file lands at any coverage: nothing compares it to anything.
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (10.0, 40), "b.py": (95.0, 40)}))
    snapshot = _snapshot(tmp_path / "floors.json", {"a.py": 10.0})
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot)]) == 1
    err = capsys.readouterr().err
    assert "b.py: no recorded floor" in err
    assert "make coverage-floors-new" in err


def test_check_fails_on_a_recorded_floor_whose_file_is_gone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (95.0, 40)}))
    snapshot = _snapshot(tmp_path / "floors.json", {"a.py": 95.0, "old.py": 70.0})
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot)]) == 1
    assert "old.py: recorded floor but no longer measured" in capsys.readouterr().err


def test_check_reports_a_drop_and_an_unrecorded_file_in_one_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (50.0, 40), "b.py": (95.0, 40)}))
    snapshot = _snapshot(tmp_path / "floors.json", {"a.py": 80.0})
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot)]) == 1
    err = capsys.readouterr().err
    assert "a.py: 50.00% is below its recorded floor" in err
    assert "b.py: no recorded floor" in err


def _write_args(tmp_path: Path, coverage: Path, snapshot: Path, *flags: str) -> list[str]:
    pyproject = _pyproject(tmp_path / "pyproject.toml")
    return [
        "--coverage",
        str(coverage),
        "--snapshot",
        str(snapshot),
        "--pyproject",
        str(pyproject),
        *flags,
    ]


def test_write_new_records_and_prunes_without_moving_an_existing_floor(tmp_path: Path) -> None:
    coverage = _write(
        tmp_path / "coverage.json",
        _report({"up.py": (95.0, 40), "down.py": (60.0, 40), "new.py": (92.0, 40)}),
    )
    snapshot = _snapshot(
        tmp_path / "floors.json", {"up.py": 80.0, "down.py": 70.0, "gone.py": 50.0}
    )

    assert cf.main(_write_args(tmp_path, coverage, snapshot, "--write-new")) == 0

    # `up.py` keeps 80 and `down.py` keeps 70: a risen floor is not ratcheted and a drop is not
    # accepted, so the check still fails on `down.py` afterwards.
    assert json.loads(snapshot.read_text())["files"] == {
        "up.py": 80.0,
        "down.py": 70.0,
        "new.py": 92.0,
    }
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot)]) == 1


@pytest.mark.parametrize("mode", ["--write", "--write-new"])
def test_a_write_refuses_a_new_file_below_the_total_floor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], mode: str
) -> None:
    coverage = _write(
        tmp_path / "coverage.json", _report({"a.py": (95.0, 40), "new.py": (40.0, 40)})
    )
    snapshot = _snapshot(tmp_path / "floors.json", {"a.py": 95.0})
    before = snapshot.read_text()

    assert cf.main(_write_args(tmp_path, coverage, snapshot, mode)) == 1

    assert "new.py: 40.00% is below the 90% minimum for a new file" in capsys.readouterr().err
    assert snapshot.read_text() == before


def test_allow_below_minimum_records_a_low_new_file(tmp_path: Path) -> None:
    coverage = _write(
        tmp_path / "coverage.json", _report({"a.py": (95.0, 40), "new.py": (40.0, 40)})
    )
    snapshot = _snapshot(tmp_path / "floors.json", {"a.py": 95.0})
    args = _write_args(tmp_path, coverage, snapshot, "--write-new", "--allow-below-minimum")
    assert cf.main(args) == 0
    assert json.loads(snapshot.read_text())["files"]["new.py"] == 40.0


def test_an_existing_low_floor_is_not_a_new_file(tmp_path: Path) -> None:
    coverage = _write(tmp_path / "coverage.json", _report({"old.py": (45.0, 40)}))
    snapshot = _snapshot(tmp_path / "floors.json", {"old.py": 40.0})
    assert cf.main(_write_args(tmp_path, coverage, snapshot, "--write")) == 0
    assert json.loads(snapshot.read_text())["files"] == {"old.py": 45.0}


def test_a_write_fails_when_the_minimum_cannot_be_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (95.0, 40)}))
    snapshot = _snapshot(tmp_path / "floors.json", {"a.py": 95.0})
    args = [
        "--coverage",
        str(coverage),
        "--snapshot",
        str(snapshot),
        "--pyproject",
        str(tmp_path / "absent.toml"),
        "--write",
    ]
    assert cf.main(args) == 1
    assert "no `fail_under`" in capsys.readouterr().err


def test_the_new_file_minimum_is_the_repositorys_total_floor() -> None:
    root = _MODULE_PATH.parent.parent
    expected = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["coverage"]["report"]
    assert cf.load_minimum(root / "pyproject.toml") == float(expected["fail_under"])


def test_write_seeds_a_snapshot_that_does_not_exist_yet(tmp_path: Path) -> None:
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (88.0, 40)}))
    snapshot = tmp_path / "floors.json"
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot), "--write"]) == 0
    assert json.loads(snapshot.read_text())["files"] == {"a.py": 88.0}


def test_write_rewrites_the_snapshot_and_reports_rises_and_drops(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    coverage = _write(
        tmp_path / "coverage.json",
        _report({"up.py": (95.0, 40), "down.py": (60.0, 40), "new.py": (96.0, 40)}),
    )
    snapshot = _snapshot(
        tmp_path / "floors.json", {"up.py": 80.0, "down.py": 70.0, "gone.py": 50.0}
    )

    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot), "--write"]) == 0

    written = json.loads(snapshot.read_text())
    assert written["files"] == {"up.py": 95.0, "down.py": 60.0, "new.py": 96.0}
    assert written["min_statements"] == cf.MIN_STATEMENTS

    out = capsys.readouterr().out
    assert "↑ up.py" in out
    # An accepted drop is called out by name, so a human sees it before committing the rewrite.
    assert "↓ down.py" in out and "accepted drop" in out
    assert "+ new.py" in out
    assert "- gone.py" in out


def test_write_leaves_a_stable_diff(tmp_path: Path) -> None:
    snapshot = tmp_path / "floors.json"
    cf.save_snapshot(snapshot, {"b.py": 90.0, "a.py": 80.0})
    text = snapshot.read_text()
    assert text.endswith("\n")
    assert text.index('"a.py"') < text.index('"b.py"')
    assert cf.load_snapshot(snapshot) == {"a.py": 80.0, "b.py": 90.0}


def test_missing_coverage_report_fails_with_an_actionable_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cf.main(["--coverage", str(tmp_path / "absent.json")]) == 1
    assert "make test" in capsys.readouterr().err


@pytest.mark.parametrize("payload", ["{ not json", '{"files": {"a.py": {}}}'])
def test_unreadable_coverage_report_fails_rather_than_passing_quietly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], payload: str
) -> None:
    coverage = tmp_path / "coverage.json"
    coverage.write_text(payload)
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(tmp_path / "absent.json")]) == 1
    assert "unreadable coverage report" in capsys.readouterr().err


def test_unreadable_snapshot_fails_rather_than_seeding_an_empty_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (70.0, 40)}))
    snapshot = tmp_path / "floors.json"
    snapshot.write_text('{"files": "not a mapping"}')
    assert cf.main(["--coverage", str(coverage), "--snapshot", str(snapshot)]) == 1
    assert "unreadable snapshot" in capsys.readouterr().err


def test_committed_snapshot_matches_the_scripts_own_format() -> None:
    """The tracked snapshot must stay loadable by the gate that reads it on every run."""
    snapshot = Path(__file__).resolve().parent.parent / "coverage-floors.json"
    data = json.loads(snapshot.read_text())
    assert data["min_statements"] == cf.MIN_STATEMENTS
    assert data["files"]
    assert all(0.0 <= value <= 100.0 for value in data["files"].values())


def test_lowered_names_a_lowered_floor_and_a_low_new_one() -> None:
    base = {"a.py": 80.0, "b.py": 70.0}
    floors = {"a.py": 75.0, "b.py": 72.0, "new.py": 40.0, "fine.py": 95.0}
    assert cf.lowered(base, floors, 90.0) == [
        "a.py: floor lowered from 80.00% to 75.00%",
        "new.py: new floor 40.00% is below the 90% minimum for a new file",
    ]


def test_lowered_lets_a_rename_keep_a_low_floor() -> None:
    assert cf.lowered({"old.py": 40.0}, {"new.py": 40.0}, 90.0) == []
    # A rename does not license a lower floor than the file it replaces.
    assert cf.lowered({"old.py": 40.0}, {"new.py": 30.0}, 90.0) != []


def test_one_removed_entry_covers_one_low_new_floor() -> None:
    found = cf.lowered({"old.py": 40.0}, {"n1.py": 40.0, "n2.py": 40.0}, 90.0)
    assert found == ["n2.py: new floor 40.00% is below the 90% minimum for a new file"]
    # Each new floor takes the highest removed entry that fits, so both renames pair up.
    assert cf.lowered({"a.py": 30.0, "b.py": 50.0}, {"x.py": 55.0, "y.py": 35.0}, 90.0) == []


def _git(repo: Path, *argv: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        check=True,
        capture_output=True,
    )


def _repo_with_base(tmp_path: Path, floors: dict[str, float]) -> Path:
    """A git repository whose `HEAD` commit records `floors` in `floors.json`."""
    _git(tmp_path, "init", "-q")
    _snapshot(tmp_path / "floors.json", floors)
    _git(tmp_path, "add", "floors.json")
    _git(tmp_path, "commit", "-q", "-m", "base")
    (tmp_path / "pyproject.toml").write_text("[tool.coverage.report]\nfail_under = 90\n")
    return tmp_path


def _base_args(repo: Path, coverage: Path, *extra: str) -> list[str]:
    return [
        "--coverage",
        str(coverage),
        "--snapshot",
        str(repo / "floors.json"),
        "--pyproject",
        str(repo / "pyproject.toml"),
        "--base",
        "HEAD",
        *extra,
    ]


def test_base_fails_a_floor_the_branch_lowered(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo_with_base(tmp_path, {"a.py": 80.0})
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (70.0, 40)}))
    # The branch's own check passes, because the branch lowered the floor to what it measures.
    _snapshot(repo / "floors.json", {"a.py": 70.0})
    assert cf.main(_base_args(repo, coverage)[:-2]) == 0

    assert cf.main(_base_args(repo, coverage)) == 1
    err = capsys.readouterr().err
    assert "a.py: floor lowered from 80.00% to 70.00%" in err
    assert "accept-coverage-drop" in err


def test_base_passes_a_raised_or_added_floor(tmp_path: Path) -> None:
    repo = _repo_with_base(tmp_path, {"a.py": 80.0})
    coverage = _write(
        tmp_path / "coverage.json", _report({"a.py": (85.0, 40), "new.py": (95.0, 40)})
    )
    _snapshot(repo / "floors.json", {"a.py": 85.0, "new.py": 95.0})
    assert cf.main(_base_args(repo, coverage)) == 0


def test_base_fails_a_new_floor_recorded_below_the_minimum(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo_with_base(tmp_path, {"a.py": 95.0})
    coverage = _write(
        tmp_path / "coverage.json", _report({"a.py": (95.0, 40), "new.py": (40.0, 40)})
    )
    _snapshot(repo / "floors.json", {"a.py": 95.0, "new.py": 40.0})
    assert cf.main(_base_args(repo, coverage)) == 1
    assert "new.py: new floor 40.00% is below the 90% minimum" in capsys.readouterr().err


def test_accept_drop_reports_instead_of_failing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo_with_base(tmp_path, {"a.py": 80.0})
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (70.0, 40)}))
    _snapshot(repo / "floors.json", {"a.py": 70.0})
    assert cf.main(_base_args(repo, coverage, "--accept-drop")) == 0
    assert "a.py: floor lowered from 80.00% to 70.00%" in capsys.readouterr().out


def test_accept_drop_does_not_excuse_a_drop_below_the_snapshot(tmp_path: Path) -> None:
    repo = _repo_with_base(tmp_path, {"a.py": 80.0})
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (70.0, 40)}))
    assert cf.main(_base_args(repo, coverage, "--accept-drop")) == 1


def test_an_unknown_base_fails_rather_than_passing_every_floor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo_with_base(tmp_path, {"a.py": 80.0})
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (80.0, 40)}))
    args = _base_args(repo, coverage)
    args[-1] = "no-such-rev"
    assert cf.main(args) == 1
    assert "unknown revision 'no-such-rev'" in capsys.readouterr().err


def test_a_snapshot_absent_at_the_base_counts_every_floor_as_new(tmp_path: Path) -> None:
    repo = _repo_with_base(tmp_path, {"a.py": 80.0})
    (repo / "other.txt").write_text("x")
    _git(repo, "add", "other.txt")
    _git(repo, "rm", "-q", "--cached", "floors.json")
    _git(repo, "commit", "-q", "-m", "drop the snapshot")
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (95.0, 40)}))
    _snapshot(repo / "floors.json", {"a.py": 95.0})
    assert cf.main(_base_args(repo, coverage)) == 0
    _snapshot(repo / "floors.json", {"a.py": 50.0})
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (50.0, 40)}))
    assert cf.main(_base_args(repo, coverage)) == 1


def test_ci_re_runs_the_gate_when_a_label_changes() -> None:
    """Removing the label after a green run must not leave a lowered floor approved."""
    import yaml

    ci = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml"
    # YAML resolves the bare `on:` key to the boolean True.
    on = yaml.safe_load(ci.read_text(encoding="utf-8"))[True]
    assert {"labeled", "unlabeled", "opened", "synchronize", "reopened"} <= set(
        on["pull_request"]["types"]
    )


def test_an_unreadable_snapshot_at_the_base_fails_rather_than_passing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A resolvable commit whose snapshot blob is missing must not read as an empty base."""
    repo = _repo_with_base(tmp_path, {"a.py": 80.0})
    blob = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD:floors.json"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    coverage = _write(tmp_path / "coverage.json", _report({"a.py": (70.0, 40)}))
    _snapshot(repo / "floors.json", {"a.py": 70.0})
    assert cf.main(_base_args(repo, coverage)) == 1
    assert "cannot read floors.json at HEAD" in capsys.readouterr().err
