"""The flakiness ranking scores each scenario of a multi-scenario file on its own verdict.

A run stamps one `scenarioHash` over its whole file, so keying on the run-level verdict and the first
scenario's name blamed a flaky B on A. The key is (hash, scenario name), as in `audit --history`.
"""

from __future__ import annotations

from bajutsu.analysis.flakiness import rank_flakiness, records_from_manifests


def _manifest(run_id: str, *, a_ok: bool, b_ok: bool) -> dict[str, object]:
    return {
        "runId": run_id,
        "ok": a_ok and b_ok,
        "provenance": {"scenarioHash": "sha256:file"},
        "scenarios": [
            {"scenario": "A", "ok": a_ok, "device_runtime": "iOS 18.2"},
            {"scenario": "B", "ok": b_ok, "device_runtime": "iOS 18.2"},
        ],
    }


def test_multi_scenario_file_is_ranked_per_scenario() -> None:
    manifests = [
        _manifest("20260101-000001", a_ok=True, b_ok=True),
        _manifest("20260102-000001", a_ok=True, b_ok=False),
        _manifest("20260103-000001", a_ok=True, b_ok=True),
        _manifest("20260104-000001", a_ok=True, b_ok=False),
    ]
    report = rank_flakiness(records_from_manifests(manifests))
    by_name = {s.name: s for s in report.scenarios}
    assert set(by_name) == {"A", "B"}
    assert by_name["A"].classification == "deterministic"
    assert by_name["A"].failed == 0
    assert by_name["B"].classification == "flaky"
    assert (by_name["B"].passed, by_name["B"].failed) == (2, 2)
    # The representative failing run is one where B failed, and B ranks first.
    assert by_name["B"].representative_fail_run_id == "20260104-000001"
    assert report.scenarios[0].name == "B"


def test_a_runs_on_scenario_counts_once_per_run() -> None:
    """One run of a scenario on two conditions is one observation, failing if either failed."""

    def manifest(run_id: str, oks: tuple[bool, bool]) -> dict[str, object]:
        return {
            "runId": run_id,
            "ok": all(oks),
            "provenance": {"scenarioHash": "sha256:file"},
            "scenarios": [{"scenario": "login", "ok": ok} for ok in oks],
        }

    report = rank_flakiness(
        records_from_manifests(
            [manifest("20260101-000001", (True, True)), manifest("20260102-000001", (True, False))]
        )
    )
    (login,) = report.scenarios
    assert (login.runs, login.passed, login.failed) == (2, 1, 1)
