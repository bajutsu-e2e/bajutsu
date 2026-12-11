"""The step hash chain (BE-0581 unit 3): computed over the manifest's steps and evidence files."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import manifest_dict, write_report
from bajutsu.common.run_identity.step_chain import (
    MISSING,
    NOT_RETAINED,
    SEED,
    check_chain,
    compute_chain,
    file_digest,
    next_hash,
    step_hashes,
)


def _manifest(run_dir: Path, *, shots: int = 2) -> dict[str, object]:
    steps = []
    for i in range(shots):
        (run_dir / f"s{i}.png").write_bytes(b"png%d" % i)
        steps.append(
            StepOutcome(index=i, action="tap", artifacts=[Artifact(f"s{i}.png", "screenshot", "t")])
        )
    result = RunResult(scenario="s", ok=True, steps=steps)
    return manifest_dict("r", [result], provenance={})


def _with_chain(manifest: dict[str, object], run_dir: Path) -> dict[str, object]:
    manifest["provenance"] = {"chain": compute_chain(manifest, run_dir).to_dict()}
    return manifest


def test_an_empty_run_heads_at_the_seed(tmp_path: Path) -> None:
    chain = compute_chain(manifest_dict("r", [], provenance={}), tmp_path)
    assert (chain.algorithm, chain.length, chain.head) == ("sha256", 0, SEED)


def test_each_hash_covers_the_one_before_it() -> None:
    first = next_hash(SEED, {"a": 1}, [])
    assert next_hash(first, {"a": 2}, []) != next_hash(SEED, {"a": 2}, [])


def test_key_order_does_not_change_a_hash() -> None:
    assert next_hash(SEED, {"a": 1, "b": 2}, []) == next_hash(SEED, {"b": 2, "a": 1}, [])


def test_the_chain_is_deterministic(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    assert compute_chain(m, tmp_path) == compute_chain(copy.deepcopy(m), tmp_path)


def test_every_phase_is_chained_in_run_order(tmp_path: Path) -> None:
    result = RunResult(
        scenario="s",
        ok=True,
        before_outcomes=[StepOutcome(index=0, action="launch")],
        steps=[StepOutcome(index=0, action="tap")],
        after_outcomes=[StepOutcome(index=0, action="terminate")],
    )
    assert len(step_hashes(manifest_dict("r", [result], provenance={}), tmp_path)) == 3


def test_a_dropped_step_changes_the_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    before = compute_chain(m, tmp_path)
    m["scenarios"][0]["steps"].pop(0)  # type: ignore[index]
    after = compute_chain(m, tmp_path)
    assert after.length == before.length - 1
    assert after.head != before.head


def test_an_edited_step_changes_every_later_hash(tmp_path: Path) -> None:
    m = _manifest(tmp_path, shots=3)
    before = step_hashes(m, tmp_path)
    m["scenarios"][0]["steps"][1]["action"] = "swipe"  # type: ignore[index]
    after = step_hashes(m, tmp_path)
    assert after[0] == before[0]
    assert after[1] != before[1] and after[2] != before[2]


def test_a_reordered_step_changes_the_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    head = compute_chain(m, tmp_path).head
    m["scenarios"][0]["steps"].reverse()  # type: ignore[index]
    assert compute_chain(m, tmp_path).head != head


def test_a_changed_evidence_file_changes_the_head(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    head = compute_chain(m, tmp_path).head
    (tmp_path / "s0.png").write_bytes(b"swapped")
    assert compute_chain(m, tmp_path).head != head


def test_a_missing_evidence_file_is_recorded_not_skipped(tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    head = compute_chain(m, tmp_path).head
    (tmp_path / "s1.png").unlink()
    assert compute_chain(m, tmp_path).head != head


def test_a_name_outside_the_run_directory_reads_as_missing(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    (tmp_path / "secret").write_text("x")
    assert file_digest(run, "../secret") == MISSING
    assert file_digest(run, "") == MISSING
    assert file_digest(run, None) == MISSING


def test_a_failed_expect_is_part_of_the_chain(tmp_path: Path) -> None:
    from bajutsu.common.assertions import AssertionResult

    ok = RunResult(scenario="s", ok=True, steps=[])
    bad = RunResult(
        scenario="s",
        ok=False,
        steps=[],
        expect_results=[AssertionResult(kind="visible", ok=False, detail="gone")],
    )
    assert (
        compute_chain(manifest_dict("r", [ok], provenance={}), tmp_path).head
        != compute_chain(manifest_dict("r", [bad], provenance={}), tmp_path).head
    )


def test_check_accepts_a_matching_chain(tmp_path: Path) -> None:
    assert check_chain(_with_chain(_manifest(tmp_path), tmp_path), tmp_path).ok


def test_check_names_a_manifest_without_a_chain(tmp_path: Path) -> None:
    check = check_chain(_manifest(tmp_path), tmp_path)
    assert not check.ok and "no step chain" in check.reason


def test_check_rejects_an_unknown_algorithm(tmp_path: Path) -> None:
    m = _with_chain(_manifest(tmp_path), tmp_path)
    m["provenance"]["chain"]["algorithm"] = "md5"  # type: ignore[index]
    assert "unsupported" in check_chain(m, tmp_path).reason


def test_check_rejects_a_step_added_after_the_chain(tmp_path: Path) -> None:
    m = _with_chain(_manifest(tmp_path), tmp_path)
    m["scenarios"][0]["steps"].append({"index": 9, "action": "tap", "artifacts": []})  # type: ignore[index]
    assert "steps" in check_chain(m, tmp_path).reason


def test_check_rejects_an_edited_step(tmp_path: Path) -> None:
    m = _with_chain(_manifest(tmp_path), tmp_path)
    m["scenarios"][0]["steps"][0]["ok"] = False  # type: ignore[index]
    assert "head hash" in check_chain(m, tmp_path).reason


def test_write_report_records_a_chain_that_verifies_from_disk(tmp_path: Path) -> None:
    (tmp_path / "s0.png").write_bytes(b"png")
    result = RunResult(
        scenario="s",
        ok=True,
        steps=[
            StepOutcome(index=0, action="tap", artifacts=[Artifact("s0.png", "screenshot", "t")])
        ],
    )
    path = write_report(tmp_path, "r", [result], provenance={"toolVersion": "x"})
    on_disk = json.loads(path.read_text())
    assert on_disk["provenance"]["chain"]["length"] == 1
    assert check_chain(on_disk, tmp_path).ok
    (tmp_path / "s0.png").write_bytes(b"tampered")
    assert not check_chain(on_disk, tmp_path).ok


def test_a_credential_the_write_masks_does_not_break_the_chain(tmp_path: Path) -> None:
    # The credential-shape backstop rewrites the text after the structure is built; the chain must
    # cover what reaches the disk.
    secret = "AKIA" + "A" * 16
    result = RunResult(
        scenario="s", ok=False, steps=[StepOutcome(index=0, action="tap", ok=False, reason=secret)]
    )
    path = write_report(tmp_path, "r", [result], provenance={"toolVersion": "x"})
    on_disk = json.loads(path.read_text())
    assert secret not in path.read_text()
    assert check_chain(on_disk, tmp_path).ok


def test_a_type_an_import_drops_digests_the_same_with_or_without_the_file(tmp_path: Path) -> None:
    # An import deletes every type outside `DIGEST_SUFFIXES`; an untouched run must still verify.
    (tmp_path / "hierarchy.raw.xml").write_text("<a/>")
    m = _with_chain(
        manifest_dict(
            "r",
            [
                RunResult(
                    scenario="s",
                    ok=True,
                    steps=[
                        StepOutcome(
                            index=0,
                            action="tap",
                            artifacts=[Artifact("hierarchy.raw.xml", "rawTree", "t")],
                        )
                    ],
                )
            ],
            provenance={},
        ),
        tmp_path,
    )
    assert file_digest(tmp_path, "hierarchy.raw.xml") == NOT_RETAINED
    (tmp_path / "hierarchy.raw.xml").unlink()
    assert file_digest(tmp_path, "hierarchy.raw.xml") == NOT_RETAINED
    assert check_chain(m, tmp_path).ok


def test_a_visual_assertions_images_are_bound_by_content(tmp_path: Path) -> None:
    from bajutsu.common.assertions import AssertionResult
    from bajutsu.common.assertions.visual import VisualEvidence

    for name in ("actual.png", "diff.png"):
        (tmp_path / name).write_bytes(name.encode())
    evidence = VisualEvidence(baseline_name="home", actual="actual.png", diff="diff.png")
    result = RunResult(
        scenario="s",
        ok=False,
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
    head = compute_chain(m, tmp_path).head
    (tmp_path / "diff.png").write_bytes(b"swapped")
    assert compute_chain(m, tmp_path).head != head


def test_a_scenarios_own_evidence_is_bound_by_content(tmp_path: Path) -> None:
    (tmp_path / "video.mp4").write_bytes(b"video")
    result = RunResult(
        scenario="s", ok=True, steps=[], artifacts=[Artifact("video.mp4", "video", "t")]
    )
    m = manifest_dict("r", [result], provenance={})
    head = compute_chain(m, tmp_path).head
    (tmp_path / "video.mp4").write_bytes(b"replaced")
    assert compute_chain(m, tmp_path).head != head


def test_write_report_leaves_the_callers_stamp_alone(tmp_path: Path) -> None:
    stamp: dict[str, object] = {"toolVersion": "x"}
    write_report(tmp_path, "r", [RunResult(scenario="s", ok=True, steps=[])], provenance=stamp)
    assert "chain" not in stamp


def test_a_malformed_manifest_yields_a_failed_check_not_an_exception(tmp_path: Path) -> None:
    # The manifest is untrusted input when a chain is checked.
    m = {
        "provenance": {"chain": {"algorithm": "sha256", "length": 1, "head": "x"}},
        "scenarios": [
            {"steps": [{"assertion_results": 1, "artifacts": "x", "visual": 3}], "artifacts": 4}
        ],
    }
    assert not check_chain(m, tmp_path).ok
