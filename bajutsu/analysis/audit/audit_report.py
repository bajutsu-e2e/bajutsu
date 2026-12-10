"""A scenario's determinism score and the findings behind it, the audit's per-scenario verdict."""

from __future__ import annotations

from dataclasses import dataclass

from .finding import Finding


@dataclass(frozen=True)
class AuditReport:
    """The per-scenario determinism score, parallel to doctor's id-coverage score."""

    scenario: str
    selectors: int  # selectors graded
    stable: int  # resolve by a unique id (id / idMatches)
    moderate: int  # resolve by label / traits / value (auxiliary, no id)
    fragile: int  # rely on index or css (the flaky last resorts)
    stability: float  # stable / selectors (1.0 when no selectors)
    grade: str  # "Stable" | "Moderate" | "Fragile"
    findings: list[Finding]
    # How many selectors use the BE-0525 `css` escape hatch, so a team can track and retire them.
    css: int = 0
    # How many selectors address an element by `tag` (BE-0577), graded moderate beside `traits`, so a
    # team can count them across runs and move each to an id as the app gains one.
    tag: int = 0
