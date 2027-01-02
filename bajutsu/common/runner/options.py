"""The bundles the run pipeline's entry points take in place of long argument lists."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bajutsu.common.report import RerunRecord, ScenarioPlanSource
from bajutsu.common.run_identity.stamp import RunIdentity


@dataclass(frozen=True)
class ReportMeta:
    """What a report records about where its run came from. None of it reaches a verdict.

    Attributes:
        source_name: Recorded in the report.
        description: Recorded in the report.
        plan_sources: Keyed by declared scenario name (`run/cli.py`'s `_load_scenarios`); feeds the
            report's verbatim YAML / per-step line numbers.
        config_source: The Git source the config came from (BE-0063), or None for a local config,
            stamped into the manifest's provenance so a branch-based run states the exact commit it
            executed.
        identity: Which app builds and sources the run exercised (BE-0506).
        command_executions: Every governed command the run met (BE-0492).
        unbound_secrets: The declared secret names the worker's policy left unbound.
        label: The run-history partition (BE-0404 unit 2).
        rerun: The run this one reran and the cells it could not find (BE-0531).
    """

    source_name: str | None = None
    description: str | None = None
    plan_sources: Mapping[str, ScenarioPlanSource] | None = None
    config_source: dict[str, str] | None = None
    identity: RunIdentity | None = None
    command_executions: list[dict[str, Any]] | None = None
    unbound_secrets: list[dict[str, str]] | None = None
    label: str | None = None
    rerun: RerunRecord | None = None


NO_META = ReportMeta()
