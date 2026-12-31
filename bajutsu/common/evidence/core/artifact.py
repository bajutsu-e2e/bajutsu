"""One captured file, tagged with how it was produced — the manifest's provenance record."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Artifact:
    """One captured file, tagged with how it was produced (manifest provenance)."""

    name: str
    kind: str
    provider: str
    # Which screen this file shows, as `"<driver>:<moment>"` — the driver whose read produced it,
    # and which side of the step's action it was taken on. Two artifacts describe the same screen
    # exactly when their `depicts` are equal, which is the entire contract: a consumer compares, and
    # never parses. `None` for a file that shows no screen (an interval recording, the wait
    # diagnostic) and for every run recorded before this field existed — where `step_view` falls
    # back to the pre-field choice rather than dropping frames a stored run has always shown.
    depicts: str | None = None
    # Which declared target this file belongs to (BE-0428) — e.g. a second target's own scenario-
    # wide video. Empty for the primary/run-level case (a single-target run's only video, a network
    # capture already named by its own per-target path prefix), matching every other "which target"
    # field's "empty means not applicable" convention (`RunResult.backend` and friends).
    target: str = ""
    # The artifact whose bytes this one copies instead of capturing its own, such as a `before.png`
    # taken from the previous step's `after.png` (BE-0588). `None` for every captured file.
    copied_from: str | None = None
    # Whether this file holds more than one declared target's evidence, as the one collector of a
    # device group does (BE-0447). The path still names one member, so a report must not credit it.
    shared: bool = False
