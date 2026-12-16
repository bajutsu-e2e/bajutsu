from __future__ import annotations

from collections.abc import Iterator

from bajutsu.analysis.audit import (
    assertion_matchable_ids,
    scenario_matchable_ids,
    step_matchable_ids,
)
from bajutsu.analysis.coverage import referenced_requests, step_requests
from bajutsu.common.scenario import STEP_ACTIONS, RequestMatch, Scenario, Step
from bajutsu.common.scenario.fixture_refs import labelled_step_lists, numbered_screen_interrupts

from .affected_step import AffectedStep
from .changed_file import ChangedFile
from .impact_type import Impact
from .reference import Reference
from .reverse_index_type import ReverseIndex
from .step_ref import StepRef
from .touched_ref import TouchedRef

# The YAML key each action field serializes to, so a step's label reads as its author wrote it
# (`assert_` → `assert`). Derived from the model, like `STEP_ACTIONS`, so a new action needs no edit.
_ACTION_KEYS = {f: Step.model_fields[f].alias or f for f in STEP_ACTIONS}


def _step_label(step: Step, index: int) -> str:
    """A human label for a step: its `name`, else its action key, else its position."""
    if step.name:
        return step.name
    action = next((_ACTION_KEYS[f] for f in STEP_ACTIONS if getattr(step, f) is not None), None)
    return action or f"step {index}"


def _request_literals(requests: list[RequestMatch]) -> set[str]:
    """The endpoint literals a change could touch — exact `url` / `path` only.

    Regex forms (`urlMatches` / `pathMatches`) are patterns, not literals that appear verbatim in app
    source, so they are not string-matched against a diff.
    """
    return {v for r in requests for v in (r.url, r.path) if v}


def _indexed_steps(s: Scenario) -> Iterator[tuple[StepRef, Step]]:
    """Every top-level step of *s* with its ref: `steps` by position, the other phases at index 0.

    `setup`, `cleanup` and `interrupts` steps address the same ids as `steps`, so an id referenced
    only there must still select the scenario. They have no position in the step list, so they sit at
    the scenario level (index 0) under a label that names the phase.
    """
    for phase, steps in labelled_step_lists(s):
        for j, step in enumerate(steps, start=1):
            if phase == "steps":
                yield StepRef(s.name, j, _step_label(step, j)), step
            else:
                yield StepRef(s.name, 0, f"{phase}[{j}]: {_step_label(step, j)}"), step


def reverse_index(scenarios: list[Scenario]) -> ReverseIndex:
    """Invert the suite's static references into `literal → [step]`. Pure.

    For each scenario: stable ids and asserted endpoints are attributed per step; a `preconditions`
    screen (`deeplink`) and any scenario-level `expect` reference — which no single step
    owns — are attributed to a scenario-level `StepRef` (index 0). Reuses BE-0050's per-step selector
    and endpoint walks, so a new reference source is added in one place, not two.
    """
    by_ref: dict[Reference, set[StepRef]] = {}

    def add(kind: str, value: str, ref: StepRef) -> None:
        by_ref.setdefault(Reference(kind, value), set()).add(ref)

    for s in scenarios:
        step_ids: set[str] = set()
        step_endpoints: set[str] = set()
        for ref, step in _indexed_steps(s):
            for rid in step_matchable_ids(step):
                add("id", rid, ref)
                step_ids.add(rid)
            for ep in _request_literals(list(step_requests(step))):
                add("endpoint", ep, ref)
                step_endpoints.add(ep)

        # An interrupts `condition` holds the ids that detect the screen; no step owns them.
        for n, entry in numbered_screen_interrupts(s):
            cond_ref = StepRef(s.name, 0, f"interrupts[{n}]: condition")
            for rid in assertion_matchable_ids(entry.condition):
                add("id", rid, cond_ref)
                step_ids.add(rid)

        # Scenario-level screen: a `deeplink` reaches a screen before any step.
        if s.preconditions.subject.launch.deeplink:
            add("screen", s.preconditions.subject.launch.deeplink, StepRef(s.name, 0, "screen"))
        # Scenario-level `expect`: ids / endpoints referenced by no `steps` entry belong to the scenario
        # itself. That includes ids only `setup` / `cleanup` / interrupt steps use, so a change to one
        # still selects the scenario instead of going unattributable.
        expect_ref = StepRef(s.name, 0, "expect")
        for rid in scenario_matchable_ids(s) - step_ids:
            add("id", rid, expect_ref)
        for ep in _request_literals(referenced_requests(s)) - step_endpoints:
            add("endpoint", ep, expect_ref)

    entries = {ref: sorted(steps) for ref, steps in by_ref.items()}
    return ReverseIndex(entries=entries)


def impact(index: ReverseIndex, changed: list[ChangedFile]) -> Impact:
    """Select the steps a change affects by matching referenced literals against the diff. Pure.

    A reference is *touched* when its literal appears (plain substring) on any changed line — the
    match that keeps this app-agnostic (BE-0321). Each affected step carries the touched references
    that implicate it. A change the scan cannot vouch for is *unattributable*, and forces `complete`
    to False so a CI narrowing falls back to the full suite (the conservative fallback — over-selection
    is the safe direction, silent skipping is not). Two kinds are unattributable: a text change whose
    lines match no referenced literal, and a `binary` change (a binary hunk or an unreadable file) the
    string scan can never see into. A pure rename — no lines and not binary — altered no content and is
    neither attributed nor unattributable.
    """
    touched: list[TouchedRef] = []
    reasons_by_step: dict[StepRef, set[Reference]] = {}
    attributed_files: set[str] = set()
    for ref, steps in index.entries.items():
        files = [f.path for f in changed if any(ref.value in line for line in f.lines)]
        if not files:
            continue
        touched.append(TouchedRef(reference=ref, files=sorted(dict.fromkeys(files))))
        attributed_files.update(files)
        for step in steps:
            reasons_by_step.setdefault(step, set()).add(ref)

    affected = [
        AffectedStep(step=step, reasons=sorted(reasons))
        for step, reasons in reasons_by_step.items()
    ]
    unattributable = sorted(
        {f.path for f in changed if f.path not in attributed_files and (f.binary or f.lines)}
    )
    return Impact(
        affected=sorted(affected),
        touched=sorted(touched),
        unattributable=unattributable,
        complete=not unattributable,
    )


# The count folds in the nested `flush`, plus one arm per unified-diff line kind: a closed format,
# so the dispatch reads best as one chain over the shared per-file parse state (BE-0386).
def parse_diff(text: str) -> list[ChangedFile]:  # noqa: C901
    """Parse a unified (`git`) diff into per-file added/removed line bodies. Pure.

    Reads each file's path from its `+++ b/<path>` header (falling back to `--- a/<path>` for a
    deletion, whose new side is `/dev/null`), and collects the bodies of `+`/`-` lines **inside hunks**
    (after a `@@` header). Tracking the hunk boundary is what lets an added line whose own text starts
    with `+`/`-` (`++counter`) be collected rather than mistaken for a `+++`/`---` path header — the
    header lines precede the first `@@`, the content lines follow it. A `Binary files … differ` (or
    `GIT binary patch`) section marks the file `binary`, since a binary change cannot be string-matched
    and must count as unattributable. An unrecognized or empty diff yields no files rather than an
    error — the caller decides what an empty change means.
    """
    files: list[ChangedFile] = []
    path: str | None = None
    lines: list[str] = []
    binary = False
    in_hunk = False

    def flush() -> None:
        nonlocal path, lines, binary, in_hunk
        if path is not None:
            files.append(ChangedFile(path=path, lines=lines, binary=binary))
        path, lines, binary, in_hunk = None, [], False, False

    for line in text.splitlines():
        if line.startswith("diff --git "):
            flush()  # a new file section starts; commit the previous one
            # Seed the path from the header so a binary-only section (`GIT binary patch`, which
            # carries no `+++`/`---` lines) keys by its real path; a later `+++ b/…` overrides it.
            _, _, after_b = line.partition(" b/")
            if after_b:
                path = after_b
        elif line.startswith("@@"):
            in_hunk = True  # subsequent `+`/`-` lines are content, not path headers
        elif line.startswith(("Binary files ", "GIT binary patch")):
            binary = True
            path = path or _binary_path(line)
        elif not in_hunk and line.startswith("+++ "):
            new = _diff_header_path(line[4:])
            if new is not None:
                path = new
        elif not in_hunk and line.startswith("--- "):
            old = _diff_header_path(line[4:])
            if path is None and old is not None:  # deletion: new side is /dev/null, key by old path
                path = old
        elif in_hunk and line[:1] in ("+", "-"):
            lines.append(line[1:])  # an added / removed line body inside the hunk
    flush()
    return files


def _diff_header_path(raw: str) -> str | None:
    """The path from a `--- a/x` / `+++ b/x` header, stripping the `a/` `b/` prefix; None for /dev/null."""
    field = raw.split("\t", 1)[
        0
    ].strip()  # a rename/space path may carry a trailing tab-separated ts
    if field == "/dev/null":
        return None
    if field.startswith(("a/", "b/")):
        return field[2:]
    return field


def _binary_path(line: str) -> str | None:
    """The changed path from a `Binary files a/x and b/x differ` line (its new side, else the old)."""
    inner = line.removeprefix("Binary files ").removesuffix(" differ")
    a, _, b = inner.partition(" and ")
    return _diff_header_path(b) or _diff_header_path(a) or None


def render(report: Impact) -> str:
    """Human-readable summary: the affected steps and why, then the soundness signal."""
    n = len(report.affected)
    lines = [f"affected steps: {n}" + (" (none)" if n == 0 else "")]
    for a in report.affected:
        where = f"{a.step.scenario} > {a.step.label}" + (
            f" (step {a.step.index})" if a.step.index else ""
        )
        why = ", ".join(f"{r.kind}:{r.value}" for r in a.reasons)
        lines.append(f"  {where} — {why}")
    if report.complete:
        lines.append("complete: every analyzed change maps to a referenced literal")
    else:
        lines.append(
            "incomplete: unattributable change(s) — run the full suite "
            f"({len(report.unattributable)} file(s)): {report.unattributable}"
        )
    return "\n".join(lines)
