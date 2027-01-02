"""Deterministic checks on each E2E lane's required aggregator job (BE-0305).

Every E2E lane carries one always-reporting aggregator — `E2E (iOS)` / `E2E (android)` /
`E2E (web)` — and those three job names, not the path-gated device jobs, are what `main`'s
branch-protection ruleset pins. So the aggregator is the one place on the lane where a wiring
mistake is invisible *and* consequential: it reports green, the merge goes through, and nothing
says the lane never ran.

The wiring has two halves that must agree — the jobs the aggregator `needs:`, and the results its
check step actually reads — and nothing but these tests holds them together. BE-0305 found the halves
already apart on the iOS lane: `changes` sat in `needs:` while the step read only the macOS jobs, so a
failed `changes` would skip all of them as a *dependency* failure and the gate would count that as the
path-skip pass. Android and web guarded it; iOS did not. That is a class of defect, not one typo — the
same slip lands every time a job joins `needs:` and its result is left unread — so the first test below
pins the agreement itself rather than any one job's name.

Agreement alone is too weak to rest on, because both halves can be edited together: dropping a job
from `needs:` *and* from the step reads consistently, and reinstates the same green-having-run-nothing
gap the first test was written for. So membership is pinned per lane as well — the exact job set each
gate depends on — making the removal of a gating job a test change a reviewer sees rather than a
silent edit.

Both of those are structural, and neither says the verdict script actually converts a red dependency
into a red gate. Rewriting the loop body to compare against a value no job ever reports would leave a
permanently green required check that satisfies every structural assertion, so the last test runs the
real script under `bash` and pins the outcome it produces for each result value a dependency can
carry.

Removal is not the only way in. Two further routes reach the same outcome by addition rather than by
edit: a lane added later that nothing here ever reads, and a `continue-on-error` that disarms a red —
on a gated job, where it hands `needs:` a `success` the job never earned, or on the aggregator's own
verdict step, where it reports the required check green over a script that exited non-zero. Both are
pinned as well: the lane set against the workflow directory, and that key against every gated job,
the aggregator, and the verdict step itself.

The rest pin what BE-0305 shipped: both fault-injection lanes, promoted out of per-PR-signal status
into their aggregators' `needs:` once measured stable, so a regression in the retry and crash-recovery
detection those lanes exercise for real can no longer merge as an ignorable red signal. Silently
dropping either back out would restore exactly the gap BE-0305 exists to close, and would otherwise
leave no trace.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"

# Every lane's aggregator carries the job id `e2e`; the display name is what the ruleset pins.
LANES = {"ios": "E2E (iOS)", "android": "E2E (android)", "web": "E2E (web)"}

# Exactly what each gate depends on. Deliberately spelled out rather than derived from the workflow:
# a derived expectation would follow the file wherever it was edited, which is the one thing this must
# not do. Widening a gate is welcome and only costs a line here; narrowing one now needs a reviewer.
# The jobs each lane deliberately leaves OFF its gate — a host-specific pixel baseline, a golden that
# upstream drift can move, a lane still proving itself — are documented at the aggregator itself.
GATED = {
    "ios": {
        "changes",
        "build",
        "run",
        "codegen",
        "bundled-runner",
        "conformance",
        "fault-injection",
    },
    # The smoke shards are separate job ids, each named here (BE-0561).
    "android": {
        "changes",
        "smoke-compose-a",
        "smoke-compose-b",
        "smoke-views",
        "conformance",
        "network",
        "fault-injection",
    },
    "web": {
        "changes",
        "web-e2e",
        "serve-ui-dogfood",
        "web-conformance",
        "web-network",
        "web-codegen",
    },
}

# What a dependency can report, and whether the gate must go red for it. A `skipped` dependency is a
# pass on purpose: the device jobs are path-gated, so a PR that cannot affect a lane skips it
# legitimately. That is exactly why `failure` must be told apart from it.
# The verdict calls the capacity classifier when a job was cancelled and a token is present; these tests
# judge the verdict alone, so they hold the token empty rather than let a developer's own `GH_TOKEN`
# reach the real API from the suite.
_NO_API = {"GH_TOKEN": ""}

RESULTS = {"success": False, "skipped": False, "failure": True, "cancelled": True}

# `${{ needs.<job>.result }}`, the only form the aggregators use to read a dependency's outcome. The
# job id may carry hyphens (`bundled-runner`, `fault-injection`), which GitHub allows in a context path.
_NEEDS_RESULT = re.compile(r"^\$\{\{\s*needs\.([A-Za-z0-9_-]+)\.result\s*\}\}$")

# The `for result in "$A" "$B" …; do` header that decides the gate's verdict.
_LOOP = re.compile(r"for\s+result\s+in\s+(?P<vars>.+?);\s*do")


def _jobs(lane: str) -> dict[str, Any]:
    """Every job in the lane's workflow, keyed by job id."""
    parsed = yaml.safe_load((WORKFLOWS / f"{lane}-e2e.yml").read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    jobs: dict[str, Any] = parsed["jobs"]
    return jobs


def _aggregator(lane: str) -> dict[str, Any]:
    job = _jobs(lane)["e2e"]
    assert isinstance(job, dict)
    assert job["name"] == LANES[lane], (lane, job["name"])
    return job


def _check_step(job: dict[str, Any]) -> dict[str, Any]:
    """The aggregator's verdict step, selected by the loop every caller here actually needs.

    Selecting on "carries `env:` and `run:`" would instead pick up any second such step — a
    `$GITHUB_STEP_SUMMARY` line, a debug `echo` over a `needs.*` value — and redden most of this file
    at once over an addition that changed nothing about the gate.
    """
    steps = [
        step for step in job["steps"] if "env" in step and _LOOP.search(str(step.get("run", "")))
    ]
    assert len(steps) == 1, f"expected one verdict step, found {len(steps)}"
    step = steps[0]
    assert isinstance(step, dict)
    return step


def _read_jobs(step: dict[str, Any]) -> dict[str, str]:
    """The dependency each env var reads, keyed by env var name."""
    read = {}
    for name, value in step["env"].items():
        match = _NEEDS_RESULT.match(str(value))
        if match:
            read[name] = match.group(1)
    return read


def _looped_vars(step: dict[str, Any]) -> set[str]:
    """The env var names the verdict loop iterates over.

    All three spellings (`"$A"`, `$A`, `${A}`) count: a `needs.*.result` is always one bare word, so
    they behave identically here, and pinning one of them would redden the suite with a wrong
    diagnosis on a reformat that changed no wiring.
    """
    match = _LOOP.search(step["run"])
    assert match, f"no verdict loop found in:\n{step['run']}"
    return set(re.findall(r"\$\{?([A-Za-z0-9_]+)\}?", match.group("vars")))


def _disarms_its_own_failure(node: dict[str, Any]) -> bool:
    """Whether a job or a step declares its own failure not to count.

    Read as text rather than compared against `True`: importing `bajutsu` narrows PyYAML's bool
    resolver process-wide (`bajutsu/common/_yaml.py`), so under this suite the value arrives as the string
    `"true"` and an `is True` check would never fire — itself the never-firing assertion this file
    exists to rule out. Text holds whichever way it parses, and counts a `${{ }}` expression as
    disarming too, since nothing on the verdict path has business making its own red conditional.
    """
    return str(node.get("continue-on-error", False)).lower() != "false"


@pytest.mark.parametrize("lane", [pytest.param(lane, id=str(lane)) for lane in LANES])
def test_every_needed_job_reaches_the_verdict(lane: str) -> None:
    """A job in `needs:` whose result is never read makes the gate pass on its failure.

    A failed dependency skips the jobs downstream of it, and a skip is the aggregator's *pass* — that
    is deliberate, since a path-gated lane legitimately skips. So the only thing separating "nothing
    ran because this PR can't affect the lane" from "nothing ran because a dependency broke" is that
    every job in `needs:` has its own result inspected.
    """
    step = _check_step(_aggregator(lane))
    read = _read_jobs(step)
    needed = set(_aggregator(lane)["needs"])
    assert set(read.values()) == needed, (
        f"{lane}: jobs in `needs:` but never read: {sorted(needed - set(read.values()))}; "
        f"read but not needed: {sorted(set(read.values()) - needed)}"
    )
    assert set(read) == _looped_vars(step), (
        f"{lane}: env vars never checked by the verdict loop: "
        f"{sorted(set(read) - _looped_vars(step))}"
    )


@pytest.mark.parametrize("lane", [pytest.param(lane, id=str(lane)) for lane in LANES])
def test_every_aggregator_always_reports(lane: str) -> None:
    """A required check that can be skipped stays pending forever and blocks the merge instead."""
    assert _aggregator(lane)["if"] == "always()", lane


@pytest.mark.parametrize(
    "lane",
    [
        pytest.param("ios", id="ios"),
        pytest.param("android", id="android"),
    ],
)
def test_the_fault_injection_lanes_are_on_the_gate(lane: str) -> None:
    """BE-0305's promotion: a real-fault regression must block a merge, not surface as a signal.

    Both lanes landed as per-PR signals — they break the device on purpose — and were promoted once
    measured stable. Dropping either back out would leave the retry and crash-recovery mechanisms
    with no CI consequence for failing the real condition they exist to survive.
    """
    assert "fault-injection" in _aggregator(lane)["needs"], lane


@pytest.mark.parametrize(
    ("lane", "expected"),
    [pytest.param(lane, expected, id=str(lane)) for lane, expected in GATED.items()],
)
def test_each_gate_depends_on_the_jobs_it_is_supposed_to(lane: str, expected: set[str]) -> None:
    """Dropping a job from `needs:` and from the step reads consistently, and gates nothing.

    `test_every_needed_job_reaches_the_verdict` only holds the two halves in agreement, so an edit
    that removes a job from both stays green there while quietly narrowing what the required check
    covers — including a removal of `changes`, which reinstates the original defect exactly.
    """
    assert set(_aggregator(lane)["needs"]) == expected, (
        f"{lane}: no longer gates {sorted(expected - set(_aggregator(lane)['needs']))}; "
        f"newly gates {sorted(set(_aggregator(lane)['needs']) - expected)}"
    )


def test_every_e2e_lane_is_pinned_here() -> None:
    """A lane added later must not ship unpinned — the defect class above repeats once per lane.

    `LANES` is a closed literal, so a fourth lane (Flutter is the next backend planned) could land its
    own aggregator listing `changes` in `needs:` and never reading it, and every test here would pass,
    never having opened that file. Deriving the lane set would defeat the point; failing until the new
    lane is listed puts the wiring in front of its author.
    """
    on_disk = {path.name.removesuffix("-e2e.yml") for path in WORKFLOWS.glob("*-e2e.yml")}
    assert on_disk == set(LANES), f"lanes not pinned: {sorted(on_disk - set(LANES))}"
    assert set(GATED) == set(LANES), f"no gate pinned for: {sorted(set(LANES) - set(GATED))}"


@pytest.mark.parametrize("lane", [pytest.param(lane, id=str(lane)) for lane in LANES])
def test_nothing_on_the_verdict_path_disarms_itself_with_continue_on_error(lane: str) -> None:
    """`continue-on-error` reports success for a failure, and no assertion above would notice.

    On a gated job it hands `needs:` a `success` the job never earned; on the aggregator, or on the
    aggregator's own verdict step, it reports the required check green over a script that exited
    non-zero. Any of the three leaves every other assertion here intact while the gate stops meaning
    anything — the permanently green required check this file exists to rule out, reached from the
    other side, and a plausible one-line edit under pressure to unblock a merge. Nothing on the
    verdict path sets the key today; the step-level ones that exist sit on diagnostics steps, whose
    failure is beside the point of the job they run in.
    """
    jobs = _jobs(lane)
    aggregator = _aggregator(lane)
    for job_id in aggregator["needs"]:
        assert not _disarms_its_own_failure(jobs[job_id]), (lane, job_id)
    assert not _disarms_its_own_failure(aggregator), lane
    assert not _disarms_its_own_failure(_check_step(aggregator)), lane


@pytest.mark.parametrize("lane", [pytest.param(lane, id=str(lane)) for lane in LANES])
def test_the_verdict_script_reddens_the_gate_for_every_dependency(lane: str) -> None:
    """Run the real script: each dependency's failure must exit non-zero, and a skip must not.

    The structural tests above are satisfied by a loop comparing against a value no job ever reports
    — a permanently green required check. This one asks the script itself, once per dependency per
    result, which is also what proves a newly-gated job is wired into the verdict rather than merely
    named in `env:`.

    Run under `-e`, because that is the shell Actions gives a `run:` step (`bash -e {0}`; none of the
    three lanes overrides `shell:`). Without it the fidelity this layer rests on is one-directional in
    the dangerous direction: a later verdict script whose intermediate command can fail would exit
    non-zero on every real run while still passing here.

    Extend the real environment rather than replacing it, for the same reason: Actions hands a `run:`
    step the runner's whole environment plus the step's `env:`, which is what `os.environ | env`
    models. Passing `env` alone leaves the script with no `PATH` — bash then falls back to a
    compiled-in default that happens to resolve `grep` and `jq`, but not a tool installed anywhere
    else, and that carries `.` on the search path where the runner's does not.
    """
    step = _check_step(_aggregator(lane))
    for var in _read_jobs(step):
        for result, must_redden in RESULTS.items():
            env = dict.fromkeys(_read_jobs(step), "success") | {var: result}
            completed = subprocess.run(
                ["bash", "-e", "-c", step["run"]],
                env=os.environ | _NO_API | env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert (completed.returncode != 0) is must_redden, (
                f"{lane}: with {var}={result} the gate exited {completed.returncode}, "
                f"expected {'non-zero' if must_redden else 'zero'}\n{completed.stdout}"
            )


# --- The signal tier and the context-aware verdict (BE-0561) -------------------------------------
# Each on-device lane's non-gating jobs live in `<lane>-e2e-signals.yml`. A skip used to pass the gate
# outright, so a mistake in a gate job's `if:` that skipped it on a relevant change read as green. The
# verdict now also checks that every gate job ran whenever its own `if:` was true; the tests below tie
# that table to each job's real `if:`, so the two cannot drift apart.

SIGNAL_LANES = ("ios", "android")

# The conjuncts a gate job's `if:` may be built from. Anything else in a guard is a condition the
# verdict's table does not model, so the drift test refuses it rather than guessing.
_RELEVANT = "needs.changes.outputs.relevant == 'true'"
_SHARED = "needs.changes.outputs.shared == 'true'"
_TIER_EXCLUSION = re.compile(r"needs\.changes\.outputs\.tier != '([\w-]+)'")
_LANES_EXCLUSION = re.compile(r"inputs\.lanes != '(\w+)'")
_AFFECTED = re.compile(r"contains\(fromJSON\(needs\.changes\.outputs\.affected\), '([\w-]+)'\)")


def _signal_jobs(lane: str) -> dict[str, Any]:
    parsed = yaml.safe_load((WORKFLOWS / f"{lane}-e2e-signals.yml").read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    jobs: dict[str, Any] = parsed["jobs"]
    return jobs


def _parse_guard(job_id: str, guard: str) -> tuple[bool, set[str], set[str]]:
    """Whether the guard narrows on `affected`, and the `lanes` and `tier` values it excludes."""
    keyed = set(_AFFECTED.findall(guard))
    assert keyed <= {job_id}, (job_id, keyed)
    assert _RELEVANT in guard, f"{job_id}: its `if:` does not require `relevant`"
    if keyed:
        assert _SHARED in guard, f"{job_id}: narrows on `affected` without the `shared` escape"
    rest = _AFFECTED.sub("", _LANES_EXCLUSION.sub("", _TIER_EXCLUSION.sub("", guard)))
    rest = rest.replace(_RELEVANT, "")
    rest = rest.replace(_SHARED, "")
    assert set(rest) <= set("&|() \n"), f"{job_id}: an `if:` conjunct the verdict does not model"
    return bool(keyed), set(_LANES_EXCLUSION.findall(guard)), set(_TIER_EXCLUSION.findall(guard))


def _contexts() -> list[dict[str, str]]:
    affected = ("[]", '["run"]', '["codegen", "run"]', '["bundled-runner", "run"]', '["actuation"]')
    contexts = [{"RELEVANT": "false", "SHARED": "false", "AFFECTED": "[]", "LANES": ""}]
    contexts += [
        {"RELEVANT": "true", "SHARED": "true", "AFFECTED": "[]", "LANES": lanes}
        for lanes in ("", "all", "measure", "extend")
    ]
    contexts += [
        {"RELEVANT": "true", "SHARED": "false", "AFFECTED": value, "LANES": ""}
        for value in affected
    ]
    contexts += [
        {"RELEVANT": "true", "SHARED": "true", "AFFECTED": "[]", "LANES": "", "TIER": tier}
        for tier in ("full", "core", "post-merge")
    ]
    return contexts


@pytest.mark.parametrize("lane", [pytest.param(lane, id=str(lane)) for lane in SIGNAL_LANES])
def test_the_verdict_reddens_a_gate_job_skipped_while_its_own_if_was_true(lane: str) -> None:
    """Run the real script with one gate job skipped, under each context its `if:` can see.

    The gate must go red exactly when that job's guard was true — the job should have run — and stay
    green when the guard was false, which is the only legitimate skip. The guard is read from the job
    itself, so a change to an `if:` that the verdict's table does not follow fails here.
    """
    jobs = _jobs(lane)
    step = _check_step(_aggregator(lane))
    read = _read_jobs(step)
    for var, job_id in read.items():
        if job_id == "changes":
            continue
        keyed, excluded, tiers = _parse_guard(job_id, str(jobs[job_id].get("if", "")))
        for context in _contexts():
            should_run = (
                context["RELEVANT"] == "true"
                and (context["LANES"] or "all") not in excluded
                and context.get("TIER") not in tiers
                and (
                    not keyed or context["SHARED"] == "true" or f'"{job_id}"' in context["AFFECTED"]
                )
            )
            env = dict.fromkeys(read, "success") | {var: "skipped"} | context
            completed = subprocess.run(
                ["bash", "-e", "-c", step["run"]],
                env=os.environ | _NO_API | env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert (completed.returncode != 0) is should_run, (
                f"{lane}: {job_id} skipped under {context} exited {completed.returncode}, "
                f"expected {'non-zero' if should_run else 'zero'}\n{completed.stdout}"
            )


@pytest.mark.parametrize("lane", [pytest.param(lane, id=str(lane)) for lane in SIGNAL_LANES])
def test_no_signal_job_takes_a_required_check_name(lane: str) -> None:
    """A ruleset pins `E2E (...)` by name; a signal job carrying one would gate as a twin."""
    for job_id, job in _signal_jobs(lane).items():
        assert not str(job.get("name", "")).startswith("E2E"), (lane, job_id)


@pytest.mark.parametrize("lane", [pytest.param(lane, id=str(lane)) for lane in SIGNAL_LANES])
def test_the_signal_workflows_never_share_the_gates_concurrency_group(lane: str) -> None:
    """A shared group would let a label or a dispatch cancel the gate run on the same ref."""
    gate = yaml.safe_load((WORKFLOWS / f"{lane}-e2e.yml").read_text(encoding="utf-8"))
    signals = yaml.safe_load((WORKFLOWS / f"{lane}-e2e-signals.yml").read_text(encoding="utf-8"))
    assert signals["concurrency"]["group"].startswith(f"{lane}-e2e-signals-"), lane
    assert gate["concurrency"]["group"].startswith(f"{lane}-e2e-$"), lane
    # An unrelated `labeled` event must not cancel the signal run already in flight.
    assert "-noop-" in signals["concurrency"]["group"], lane


@pytest.mark.parametrize("lane", [pytest.param(lane, id=str(lane)) for lane in SIGNAL_LANES])
def test_report_failures_needs_every_other_signal_job(lane: str) -> None:
    """A job left out of `needs:` would never appear in the failure report it feeds."""
    jobs = _signal_jobs(lane)
    report = jobs["report-failures"]
    assert set(report["needs"]) == set(jobs) - {"report-failures"}, lane
    assert report["steps"][-1]["env"]["LANE"] == lane


def test_the_ios_signal_workflow_mirrors_the_gates_env() -> None:
    """Every macOS job reads the workflow-level env, so the two copies must stay equal."""
    gate = yaml.safe_load((WORKFLOWS / "ios-e2e.yml").read_text(encoding="utf-8"))
    signals = yaml.safe_load((WORKFLOWS / "ios-e2e-signals.yml").read_text(encoding="utf-8"))
    assert gate["env"] == signals["env"]


def test_the_android_conformance_contract_covers_every_api_level_once() -> None:
    """The gate runs API 34 and the signal job the older levels (BE-0537, BE-0561)."""
    gate = _jobs("android")["conformance"]
    older = _signal_jobs("android")["conformance-older-api"]
    assert "strategy" not in gate
    assert gate["name"] == "conformance (adb, api 34)"
    levels = older["strategy"]["matrix"]["api-level"]
    env = yaml.safe_load((WORKFLOWS / "android-e2e.yml").read_text(encoding="utf-8"))["env"]
    assert sorted([env["ANDROID_API_LEVEL"], *levels], reverse=True) == [34, 33, 32]
    assert older["strategy"]["fail-fast"] is False


def test_the_android_smoke_shards_share_one_step_list() -> None:
    """Each shard differs only in its `env`, so a fix to one shard reaches all three (BE-0561)."""
    jobs = _jobs("android")
    shards = {
        "smoke-compose-a": "compose-a",
        "smoke-compose-b": "compose-b",
        "smoke-views": "views",
    }
    steps = [jobs[job_id]["steps"] for job_id in shards]
    assert steps[0] == steps[1] == steps[2]
    for job_id, shard in shards.items():
        assert jobs[job_id]["env"]["SMOKE_SHARD"] == shard
        assert shard.startswith(jobs[job_id]["env"]["SMOKE_TOOLKIT"])


# --- The runner-capacity classifier on the iOS gate (BE-0579) ------------------------------------
# The gate names a cancelled job that GitHub never started for lack of a hosted runner. It only
# explains: the verdict stays red whatever the classifier does. Two things can silently rot — the
# job-name table the call hands the classifier, and the red verdict when the classifier misbehaves.

_COLLECT = re.compile(r'^\s*collect\s+"(?P<name>[^"]+)"\s+"\$(?P<var>[A-Z_]+)"\s*$', re.MULTILINE)


def test_every_ios_gate_job_is_handed_to_the_classifier_by_its_display_name() -> None:
    """The jobs API reports a job's `name:`, never its workflow key, so a stale name never matches.

    A `collect` line that names a job its variable does not read, or that misses a job in `needs:`,
    would leave a capacity cancellation reported as a bare `E2E failed` with nothing failing here.
    """
    job = _aggregator("ios")
    step = _check_step(job)
    jobs = _jobs("ios")
    collected = {m["var"]: m["name"] for m in _COLLECT.finditer(step["run"])}
    read = _read_jobs(step)
    assert set(collected) == set(read), sorted(set(read) ^ set(collected))
    for var, job_id in read.items():
        assert collected[var] == jobs[job_id]["name"], (job_id, collected[var])


def test_a_classifier_that_fails_or_prints_nothing_never_greens_the_gate(tmp_path: Path) -> None:
    """Run the real script with a stub classifier: it is handed the cancelled names, and red stays red."""
    step = _check_step(_aggregator("ios"))
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "ci_capacity_cancel.py").write_text("", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "python3"
    stub.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/args"\nexit 3\n', encoding="utf-8"
    )
    stub.chmod(0o755)
    env = dict.fromkeys(_read_jobs(step), "success") | {
        "CODEGEN": "cancelled",
        "RUN": "failure",
        "GH_TOKEN": "t",
        "REPO": "o/r",
        "RUN_ID": "9",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
    }
    completed = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env=os.environ | env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert "E2E failed" in completed.stdout
    assert (tmp_path / "args").read_text(encoding="utf-8").splitlines() == [
        "scripts/ci_capacity_cancel.py", "--repo", "o/r", "--run-id", "9", "codegen (xcuitest)",
    ]  # fmt: skip


def test_the_codegen_cache_key_avoids_the_hashfiles_timeout() -> None:
    """`hashFiles` fails the whole job after 120 s on a loaded runner (#2888, #3182)."""
    steps = _jobs("ios")["codegen"]["steps"]
    names = [step.get("name") for step in steps]
    key_at, cache_at = (
        names.index("Compute DerivedData cache key"),
        names.index("Cache DerivedData"),
    )
    # Below the cache step, `steps.dd-key.outputs.hash` is empty and the key never changes.
    assert key_at < cache_at
    cache = steps[cache_at]
    assert "hashFiles" not in cache["with"]["key"]
    assert "steps.dd-key.outputs.hash" in cache["with"]["key"]
    run = steps[key_at]["run"]
    assert "git ls-files -s" in run
    assert "test -n" in run
    for spec in (
        "Package.swift",
        "BajutsuKit/Sources/*.swift",
        "demos/showcase/ios/swiftui/Sources/*.swift",
        "demos/showcase/ios/swiftui/UITests/*.swift",
        "demos/showcase/ios/swiftui/project.yml",
    ):
        assert f"'{spec}'" in run
