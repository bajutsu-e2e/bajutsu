"""Each step writes its evidence to a directory of its own, whatever it is named."""

from __future__ import annotations

from pathlib import Path

from _fakes.elements import el
from _orch import FakeClock, _scenario

from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import FileSink
from bajutsu.common.orchestrator import RunResult, run_scenario
from bajutsu.common.orchestrator.types import step_dir_name


def _run(run_dir: Path, names: list[str]) -> RunResult:
    steps = [{"tap": {"id": "a"}, "name": name} for name in names]
    return run_scenario(
        FakeDriver([el("a", "A", ["button"])]),
        _scenario({"name": "x", "steps": steps}),
        clock=FakeClock(),
        sink=FileSink(run_dir),
    )


def _trees(result: RunResult) -> list[str]:
    # The fake driver writes no screenshot bytes, so the tree is the file that reaches disk.
    return [
        a.name for step in result.steps for a in step.artifacts if a.name.endswith("elements.json")
    ]


def test_two_steps_of_one_name_keep_their_own_evidence(tmp_path: Path) -> None:
    result = _run(tmp_path, ["save", "save"])
    assert result.ok
    assert _trees(result) == ["x/000-save/elements.json", "x/001-save/elements.json"]
    assert all((tmp_path / name).is_file() for name in _trees(result))


def test_only_the_scenarios_own_steps_record_a_declared_position(tmp_path: Path) -> None:
    body = {"name": "save", "tap": {"id": "a"}}
    loop = {"forEach": {"sel": {"idMatches": "row.*"}, "as": "rowId", "steps": [body]}}
    result = run_scenario(
        FakeDriver([el("a", "A", ["button"]), el("row.1", ""), el("row.2", "")]),
        _scenario({"name": "x", "steps": [loop, body]}),
        clock=FakeClock(),
        sink=FileSink(tmp_path),
    )
    assert result.ok
    # Outcomes land as they finish, so the loop's two body steps precede the loop itself.
    assert [(o.index, o.declared_index) for o in result.steps] == [
        (1, None),
        (2, None),
        (0, 0),
        (3, 1),
    ]


def test_a_300_byte_japanese_name_runs_to_the_end(tmp_path: Path) -> None:
    name = "あ" * 100
    result = _run(tmp_path, [name])
    assert result.ok
    [tree] = _trees(result)
    assert (tmp_path / tree).is_file()


def test_a_cut_name_stays_distinct_and_within_the_byte_cap() -> None:
    first, second = step_dir_name("あ" * 40 + "1", 0), step_dir_name("あ" * 40 + "2", 0)
    assert first != second
    # `000-`, 99 bytes of whole characters, `-`, and the eight-digit hash.
    assert len(first.encode()) == 4 + 99 + 9
    assert step_dir_name("a" * 100, 1) == "001-" + "a" * 100
