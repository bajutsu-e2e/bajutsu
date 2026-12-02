"""Which legs of a bound composition are missing, and which job kinds refuse for them (BE-0552).

A config-only bind leaves the scenarios and the binary unfilled. The report (`POST /api/compose`,
`GET /api/compose/current`, `GET /api/targets`) and the run gate read this one derivation, so the
UI and the dispatch refusal cannot disagree. It reads the bound config alone and stores nothing.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

import yaml

from bajutsu.serve.helpers import target_build_info
from bajutsu.serve.operations.composition import missing_legs

if TYPE_CHECKING:
    from bajutsu.serve.state import ConfigBinding

# The legs each job kind reads. `record` authors into the scenarios dir (created on demand), and
# `triage` reads scenarios alone, so a missing binary never refuses it.
JOB_LEGS: dict[str, tuple[str, ...]] = {
    "run": ("scenarios", "binary"),
    "run-set": ("scenarios", "binary"),
    "record": ("binary",),
    "crawl": ("binary",),
    "triage": ("scenarios",),
}
# Kinds whose single worker builds the app when the target declares `subject.build`. A fan-out
# never builds, so `run-set` is absent.
_BUILDS = frozenset({"run", "record", "crawl"})


def bound_missing(binding: ConfigBinding, *, strict: bool = False) -> list[dict[str, str]]:
    """The missing legs of *binding*, or none when it is not a composed bind (a legacy bundle, Git,
    or a file already carries its whole tree)."""
    upload = binding.upload
    if binding.config is None or upload is None or upload.artifact_shas is None:
        return []
    return missing_legs(binding.config, upload.artifact_shas, strict=strict)


def refusal(
    binding: ConfigBinding,
    target: str,
    kind: str,
    *,
    supplied: Collection[str] = (),
) -> str | None:
    """Why a *kind* job on *target* is refused for a missing leg, or None when it may dispatch.

    *supplied* names the legs a job-scoped override brings itself (BE-0431), which pass.
    """
    try:
        gaps = bound_missing(binding, strict=True)
    except (OSError, ValueError, KeyError, yaml.YAMLError):
        # Fail loudly (directive 2): a gap that cannot be read is not an absent gap.
        return (
            f"target '{target}': the bound config is unreadable, so its artifacts cannot be checked"
        )
    needed = [
        row["leg"]
        for row in gaps
        if row["target"] == target and row["leg"] in JOB_LEGS[kind] and row["leg"] not in supplied
    ]
    if (
        "binary" in needed
        and kind in _BUILDS
        and binding.config is not None
        and target_build_info(binding.config, target)[1]
    ):
        needed.remove("binary")
    if not needed:
        return None
    return f"target '{target}' needs a " + " and a ".join(f"{leg} artifact" for leg in needed)


def blocked_kinds(binding: ConfigBinding, target: str) -> dict[str, str]:
    """Each job kind that *target* would refuse with no override, mapped to its reason."""
    out = {}
    for kind in JOB_LEGS:
        if (why := refusal(binding, target, kind)) is not None:
            out[kind] = why
    return out
