"""The CI `check` job runs every step of `make check`.

`ci.yml` lists its steps by hand, one `make <step>` each, so a step added to the Makefile's `check:`
target and forgotten there would be enforced on a contributor's machine and nowhere else: the
required check would stay green on a change the gate rejects.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parent.parent

# Steps of `make check` that CI runs as something other than `make <step>`, each with the text its
# `run:` must contain instead and why the make target does not fit there.
_RUN_DIRECTLY = {
    # CI installs its own pinned binary into the workspace rather than onto PATH.
    "lint-actions": "./actionlint",
    # The make target has `test` as a prerequisite, which would run the suite a second time.
    "lint-coverage-floors": "scripts/coverage_floors.py",
}

# Steps another workflow runs, because the `check` job's Linux runner cannot: the target skips off
# macOS, so listing it in `ci.yml` would check nothing.
_RUN_ELSEWHERE = {"lint-swift": ("swift.yml", "lint")}

# Steps that prepare a developer's machine and check nothing about the change.
_LOCAL_ONLY = {"hooks", "lint-tools"}


def _gate_steps() -> list[str]:
    makefile = (_ROOT / "Makefile").read_text()
    match = re.search(r"^check:(.*)$", makefile, re.MULTILINE)
    assert match, "the Makefile has no `check:` target"
    return match.group(1).split()


def _enforced(step: dict[str, object]) -> bool:
    """Whether a failing `step` fails the job: it always runs, and its result counts."""
    return not step.get("continue-on-error") and step.get("if", "always()") == "always()"


def _ci_runs(steps: list[dict[str, object]] | None = None) -> list[str]:
    """The `run:` text of each step the `check` job enforces."""
    if steps is None:
        workflow = yaml.safe_load((_ROOT / ".github/workflows/ci.yml").read_text())
        steps = workflow["jobs"]["check"]["steps"]
    return [str(step["run"]) for step in steps if "run" in step and _enforced(step)]


def test_ci_runs_every_step_of_the_gate() -> None:
    runs = _ci_runs()
    made = {target for run in runs for target in re.findall(r"\bmake ([a-z][a-z0-9-]*)", run)}
    missing = []
    for step in _gate_steps():
        if step in _LOCAL_ONLY or step in _RUN_ELSEWHERE:
            continue
        direct = _RUN_DIRECTLY.get(step)
        ran = any(direct in run for run in runs) if direct else step in made
        if not ran:
            missing.append(step)
    assert not missing, f"`make check` steps the CI `check` job never runs: {missing}"


def test_a_step_run_elsewhere_is_enforced_there() -> None:
    for step, (name, job) in _RUN_ELSEWHERE.items():
        workflow = yaml.safe_load((_ROOT / ".github/workflows" / name).read_text())
        assert f"make {step}" in _ci_runs(workflow["jobs"][job]["steps"])


def test_a_step_that_cannot_fail_the_job_does_not_count() -> None:
    # Running a gate step where its failure is ignored, or only on some events, enforces nothing.
    steps: list[dict[str, object]] = [
        {"run": "make lint"},
        {"run": "make lint-docs", "continue-on-error": True},
        {"run": "make typecheck", "if": "github.event_name == 'push'"},
        {"run": "make test", "if": "always()"},
    ]
    assert _ci_runs(steps) == ["make lint", "make test"]


def test_the_exception_lists_name_only_real_gate_steps() -> None:
    # A step renamed in the Makefile would otherwise leave a dead exemption behind.
    assert (_LOCAL_ONLY | set(_RUN_DIRECTLY) | set(_RUN_ELSEWHERE)) <= set(_gate_steps())


def test_zizmor_ignores_name_only_real_workflow_files() -> None:
    # A workflow renamed or deleted would otherwise leave its exemption behind, for a later file
    # of the same name to inherit unreviewed.
    config = yaml.safe_load((_ROOT / ".github/zizmor.yml").read_text())
    github = _ROOT / ".github"
    present = {
        path.name
        for pattern in ("workflows/*.yml", "actions/*/action.yml")
        for path in github.glob(pattern)
    }
    ignored = {name for rule in config["rules"].values() for name in rule.get("ignore", [])}
    assert ignored, "zizmor.yml lists no ignores; the test would pass vacuously"
    assert ignored <= present, f"dead zizmor ignores: {sorted(ignored - present)}"
