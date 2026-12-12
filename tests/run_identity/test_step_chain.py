"""The step hash chain (BE-0581 unit 3): one chain per scenario, over fixed step records."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path

from bajutsu.common.assertions import AssertionResult
from bajutsu.common.assertions.visual import VisualEvidence
from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import manifest_dict, write_report
from bajutsu.common.run_identity.step_chain import (
    CHAIN_LINE_PREFIX,
    MISSING,
    NOT_RETAINED,
    RESTART,
    ScenarioChainEmitter,
    StdoutChainReporter,
    check_chain,
    compute_chain,
    file_digest,
    first_difference,
    next_hash,
    parse_chain_line,
    record_hashes,
    scenario_key,
    seed,
    step_record,
)


def _manifest(run_dir: Path, *, shots: int = 2) -> dict[str, object]:
    steps = []
    for i in range(shots):
        (run_dir / f"s{i}.png").write_bytes(b"png%d" % i)
        steps.append(
            StepOutcome(index=i, action="tap", artifacts=[Artifact(f"s{i}.png", "screenshot", "t")])
        )
    result = RunResult(scenario="s", ok=True, steps=steps, sid="00-s")
    return manifest_dict("r", [result], provenance={})


def _with_chain(manifest: dict[str, object], run_dir: Path) -> dict[str, object]:
    manifest["provenance"] = {"chain": compute_chain(manifest, run_dir).to_dict()}
    return manifest


def _steps(m: dict[str, object]) -> list[dict[str, object]]:
    return m["scenarios"][0]["steps"]  # type: ignore[index,no-any-return]


def _head(m: dict[str, object], run_dir: Path) -> str:
    return compute_chain(m, run_dir).scenarios[0].head


def test_a_run_without_scenarios_has_an_empty_chain(tmp_path: Path) -> None:
    chain = compute_chain(manifest_dict("r", [], provenance={}), tmp_path)
    assert (chain.algorithm, chain.scenarios) == ("sha256", ())


def test_each_hash_covers_the_one_before_it() -> None:
    first = next_hash(seed("k"), {"a": 1})
    assert next_hash(first, {"a": 2}) != next_hash(seed("k"), {"a": 2})


def test_key_order_does_not_change_a_hash() -> None:
    assert next_hash(seed("k"), {"a": 1, "b": 2}) == next_hash(seed("k"), {"b": 2, "a": 1})


def test_the_seed_binds_the_scenario_key() -> None:
    assert seed("a/00-x") != seed("b/00-x")


def test_the_chain_is_deterministic(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    assert compute_chain(m, tmp_path) == compute_chain(copy.deepcopy(m), tmp_path)


def test_a_dropped_step_changes_the_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    before = compute_chain(m, tmp_path).scenarios[0]
    _steps(m).pop(0)
    after = compute_chain(m, tmp_path).scenarios[0]
    assert after.length == before.length - 1
    assert after.head != before.head


def test_an_edited_step_changes_the_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    head = _head(m, tmp_path)
    _steps(m)[1]["action"] = "swipe"
    assert _head(m, tmp_path) != head


def test_a_flipped_verdict_changes_the_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    head = _head(m, tmp_path)
    m["scenarios"][0]["ok"] = False  # type: ignore[index]
    assert _head(m, tmp_path) != head


def test_a_reordered_step_changes_the_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    head = _head(m, tmp_path)
    _steps(m).reverse()
    assert _head(m, tmp_path) != head


def test_free_text_does_not_enter_the_chain(tmp_path: Path) -> None:
    # A later redaction pass may rewrite a reason, so the chain must not depend on it.
    m = _manifest(tmp_path)
    head = _head(m, tmp_path)
    _steps(m)[0]["reason"] = "rewritten by a later pass"
    assert _head(m, tmp_path) == head


def test_a_changed_evidence_file_changes_the_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    head = _head(m, tmp_path)
    (tmp_path / "s0.png").write_bytes(b"swapped")
    assert _head(m, tmp_path) != head


def test_a_renamed_evidence_file_keeps_the_head(tmp_path: Path) -> None:
    # A matrix pass renames evidence after the run; the content is what the chain binds.
    m = _manifest(tmp_path)
    head = _head(m, tmp_path)
    (tmp_path / "s0.png").rename(tmp_path / "moved.png")
    _steps(m)[0]["artifacts"][0]["name"] = "moved.png"  # type: ignore[index]
    assert _head(m, tmp_path) == head


def test_a_missing_evidence_file_is_recorded_not_skipped(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    head = _head(m, tmp_path)
    (tmp_path / "s1.png").unlink()
    assert _head(m, tmp_path) != head


def test_a_name_outside_the_run_directory_reads_as_missing(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    (tmp_path / "secret").write_text("x")
    assert file_digest(run, "../secret") == MISSING
    assert file_digest(run, "") == MISSING
    assert file_digest(run, None) == MISSING


def test_a_type_an_import_drops_digests_the_same_with_or_without_the_file(tmp_path: Path) -> None:
    (tmp_path / "hierarchy.raw.xml").write_text("<a/>")
    assert file_digest(tmp_path, "hierarchy.raw.xml") == NOT_RETAINED
    (tmp_path / "hierarchy.raw.xml").unlink()
    assert file_digest(tmp_path, "hierarchy.raw.xml") == NOT_RETAINED


def test_a_failed_expect_is_part_of_the_chain(tmp_path: Path) -> None:
    ok = RunResult(scenario="s", ok=True, steps=[], sid="00-s")
    bad = RunResult(
        scenario="s",
        ok=True,
        steps=[],
        sid="00-s",
        expect_results=[AssertionResult(kind="visible", ok=False, detail="gone")],
    )
    assert _head(manifest_dict("r", [ok], provenance={}), tmp_path) != _head(
        manifest_dict("r", [bad], provenance={}), tmp_path
    )


def test_a_visual_assertions_images_are_bound_by_content(tmp_path: Path) -> None:
    for name in ("actual.png", "diff.png"):
        (tmp_path / name).write_bytes(name.encode())
    evidence = VisualEvidence(baseline_name="home", actual="actual.png", diff="diff.png")
    result = RunResult(
        scenario="s",
        ok=False,
        sid="00-s",
        steps=[
            StepOutcome(
                index=0,
                action="assert",
                assertion_results=[
                    AssertionResult(kind="visual", ok=False, detail="d", visual=evidence)
                ],
            )
        ],
        expect_results=[AssertionResult(kind="visual", ok=False, detail="d", visual=evidence)],
    )
    m = manifest_dict("r", [result], provenance={})
    head = _head(m, tmp_path)
    (tmp_path / "diff.png").write_bytes(b"swapped")
    assert _head(m, tmp_path) != head


def test_a_scenarios_own_evidence_is_bound_by_content(tmp_path: Path) -> None:
    (tmp_path / "video.mp4").write_bytes(b"video")
    result = RunResult(
        scenario="s", ok=True, steps=[], sid="00-s", artifacts=[Artifact("video.mp4", "video", "t")]
    )
    m = manifest_dict("r", [result], provenance={})
    head = _head(m, tmp_path)
    (tmp_path / "video.mp4").write_bytes(b"replaced")
    assert _head(m, tmp_path) != head


def test_two_passes_of_one_scenario_keep_separate_chains(tmp_path: Path) -> None:
    a = RunResult(scenario="s", ok=True, steps=[], sid="00-s", evidence_prefix="chromium")
    b = RunResult(scenario="s", ok=True, steps=[], sid="00-s", evidence_prefix="firefox")
    chain = compute_chain(manifest_dict("r", [a, b], provenance={}), tmp_path)
    assert [s.key for s in chain.scenarios] == ["chromium/00-s", "firefox/00-s"]
    assert chain.scenarios[0].head != chain.scenarios[1].head


def test_a_finished_step_builds_the_record_the_manifest_does(tmp_path: Path) -> None:
    # The runner builds a record from the step it just finished; a checker builds it from the
    # manifest. Both must produce the same bytes.
    (tmp_path / "s0.png").write_bytes(b"png")
    outcome = StepOutcome(
        index=3,
        action="assert",
        target="app",
        ok=False,
        reason="gone",
        artifacts=[Artifact("s0.png", "screenshot", "t")],
        assertion_results=[AssertionResult(kind="visible", ok=False, detail="gone")],
    )
    in_manifest = _steps(
        manifest_dict("r", [RunResult(scenario="s", ok=False, steps=[outcome])], provenance={})
    )[0]
    assert step_record("steps", asdict(outcome), tmp_path) == step_record(
        "steps", in_manifest, tmp_path
    )


def test_scenario_key_tolerates_a_missing_prefix_and_sid() -> None:
    assert scenario_key({}) == "/"


def test_check_accepts_a_matching_chain(tmp_path: Path) -> None:
    assert check_chain(_with_chain(_manifest(tmp_path), tmp_path), tmp_path).ok


def test_check_names_a_manifest_without_a_chain(tmp_path: Path) -> None:
    check = check_chain(_manifest(tmp_path), tmp_path)
    assert not check.ok and "no step chain" in check.reason


def test_check_rejects_an_unknown_algorithm(tmp_path: Path) -> None:
    m = _with_chain(_manifest(tmp_path), tmp_path)
    m["provenance"]["chain"]["algorithm"] = "md5"  # type: ignore[index]
    assert "unsupported" in check_chain(m, tmp_path).reason


def test_check_rejects_a_dropped_scenario(tmp_path: Path) -> None:
    m = _with_chain(_manifest(tmp_path), tmp_path)
    m["scenarios"] = []
    assert "scenarios" in check_chain(m, tmp_path).reason


def test_check_names_the_scenario_whose_chain_differs(tmp_path: Path) -> None:
    m = _with_chain(_manifest(tmp_path), tmp_path)
    _steps(m)[0]["ok"] = False
    assert "'/00-s'" in check_chain(m, tmp_path).reason


def test_a_malformed_manifest_yields_a_failed_check_not_an_exception(tmp_path: Path) -> None:
    m = {
        "provenance": {"chain": {"algorithm": "sha256", "scenarios": [{"key": "x"}]}},
        "scenarios": [
            {"steps": [{"assertion_results": 1, "artifacts": "x", "visual": 3}], "artifacts": 4}
        ],
    }
    assert not check_chain(m, tmp_path).ok


def test_write_report_records_a_chain_that_verifies_from_disk(tmp_path: Path) -> None:
    (tmp_path / "s0.png").write_bytes(b"png")
    result = RunResult(
        scenario="s",
        ok=True,
        sid="00-s",
        steps=[
            StepOutcome(index=0, action="tap", artifacts=[Artifact("s0.png", "screenshot", "t")])
        ],
    )
    path = write_report(tmp_path, "r", [result], provenance={"toolVersion": "x"})
    on_disk = json.loads(path.read_text())
    assert on_disk["provenance"]["chain"]["scenarios"][0]["length"] == 2
    assert check_chain(on_disk, tmp_path).ok
    (tmp_path / "s0.png").write_bytes(b"tampered")
    assert not check_chain(on_disk, tmp_path).ok


def test_a_credential_the_write_masks_does_not_break_the_chain(tmp_path: Path) -> None:
    secret = "AKIA" + "A" * 16
    result = RunResult(
        scenario="s",
        ok=False,
        sid="00-s",
        steps=[StepOutcome(index=0, action="tap", ok=False, reason=secret)],
    )
    path = write_report(tmp_path, "r", [result], provenance={"toolVersion": "x"})
    assert secret not in path.read_text()
    assert check_chain(json.loads(path.read_text()), tmp_path).ok


def test_write_report_leaves_the_callers_stamp_alone(tmp_path: Path) -> None:
    stamp: dict[str, object] = {"toolVersion": "x"}
    write_report(tmp_path, "r", [RunResult(scenario="s", ok=True, steps=[])], provenance=stamp)
    assert "chain" not in stamp


def test_swapping_the_target_of_an_expect_assertion_changes_the_head(tmp_path: Path) -> None:
    # Two failed assertions that differ only in the target they ran against must not be
    # interchangeable.
    result = RunResult(
        scenario="s",
        ok=False,
        sid="00-s",
        steps=[],
        expect_results=[
            AssertionResult(kind="visible", ok=False, detail="d", target="iphone"),
            AssertionResult(kind="visible", ok=True, detail="d", target="ipad"),
        ],
    )
    m = manifest_dict("r", [result], provenance={})
    head = _head(m, tmp_path)
    expect = m["scenarios"][0]["expect_results"]  # type: ignore[index]
    expect[0]["target"], expect[1]["target"] = expect[1]["target"], expect[0]["target"]
    assert _head(m, tmp_path) != head


def test_record_hashes_end_at_the_scenarios_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    scenario = m["scenarios"][0]  # type: ignore[index]
    hashes = record_hashes(scenario, tmp_path)
    assert len(hashes) == compute_chain(m, tmp_path).scenarios[0].length
    assert hashes[-1] == _head(m, tmp_path)


def test_first_difference_names_the_lowest_index_that_disagrees() -> None:
    assert first_difference({0: "a", 1: "b"}, ["a", "b", "c"]) is None
    assert first_difference({0: "a", 1: "x", 2: "c"}, ["a", "b", "c"]) == 1


def test_a_dropped_record_reads_as_a_difference_where_the_chain_ends() -> None:
    assert first_difference({0: "a", 1: "b", 2: "c"}, ["a", "b"]) == 2


def test_an_index_nobody_reported_is_not_compared() -> None:
    assert first_difference({0: "a", 2: "c"}, ["a", "b", "c"]) is None


def test_a_printed_chain_line_parses_back_and_a_forged_one_does_not() -> None:
    lines: list[str] = []
    StdoutChainReporter(lines.append).send("/00-a", 3, "ff" * 32)
    assert parse_chain_line(lines[0]) == ("/00-a", 3, "ff" * 32)
    assert parse_chain_line("plain") is None
    assert parse_chain_line(CHAIN_LINE_PREFIX + '{"key":"k","i":-2,"h":"x"}') is None
    assert parse_chain_line(CHAIN_LINE_PREFIX + "[1]") is None


def test_a_failing_send_never_reaches_the_step(tmp_path: Path) -> None:
    def boom(_k: str, _i: int, _h: str) -> None:
        raise RuntimeError("serve is down")

    emitter = ScenarioChainEmitter("/k", tmp_path, lambda item: item, boom)
    emitter.record("steps", {"index": 0, "action": "tap"})


def test_an_app_crash_outcome_with_raw_bytes_keeps_the_chain_in_step() -> None:
    from bajutsu.common.orchestrator.loop._emitting_outcomes import _EmittingOutcomes

    sent: list[tuple[str, int, str]] = []
    emitter = ScenarioChainEmitter(
        "/k", Path(), lambda item: json.loads(json.dumps(item)), lambda *a: sent.append(a)
    )
    outcomes = _EmittingOutcomes(emitter=emitter, phase="steps")
    crashed = StepOutcome(index=0, action="tap", ok=False)
    crashed.app_crash_artifacts = (("crash.ips", b"\x00raw"),)
    outcomes.append(crashed)
    outcomes.append(StepOutcome(index=1, action="tap"))
    assert [i for _, i, _ in sent] == [RESTART, 0, 1]


def test_a_record_that_cannot_be_hashed_ends_the_scenarios_chain_instead_of_skewing_it() -> None:
    sent: list[int] = []

    def view(item: Mapping[str, object]) -> Mapping[str, object]:
        if item.get("index") == 1:
            raise TypeError("not JSON")
        return item

    emitter = ScenarioChainEmitter("/k", Path(), view, lambda _k, i, _h: sent.append(i))
    for index in range(3):
        emitter.record("steps", {"index": index})
    assert sent == [RESTART, 0]
