"""Compare a run's step chain with the hashes its runner reported while it ran (BE-0581 unit 3).

The runner of a supervised run prints each step's hash as the step ends, and a worker relays them
to serve. A manifest is checked against that second copy, so a signer who dropped, edited, or
reordered a step after serve saw it is found at the first record that differs. A run nobody
supervised, or one whose reports serve never received, has nothing to compare with and is let
through: the hashes only ever add a refusal.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from bajutsu.common.run_identity.step_chain import first_difference, record_hashes, scenario_key
from bajutsu.serve.authz import _record_audit
from bajutsu.serve.state import ServeState

_logger = logging.getLogger(__name__)


def chain_mismatch(
    state: ServeState, org: str, run_id: str, manifest: dict[str, Any], run_dir: Path
) -> str | None:
    """Why *manifest* disagrees with the hashes reported for *run_id*, or None when it does not.

    Names the first record that differs. An index past the end of the manifest's chain, or a
    reported scenario the manifest no longer holds, means a step was dropped after serve saw it.
    """
    if state.repository is None:
        return None
    reported = state.repository.get_run_chain_hashes(run_id, org)
    if not reported:
        return None
    scenarios = manifest.get("scenarios")
    held = {
        scenario_key(s): s
        for s in (scenarios if isinstance(scenarios, list) else [])
        if isinstance(s, dict)
    }
    for key, hashes in reported.items():
        scenario = held.get(key)
        if scenario is not None and _failed_before_any_step(scenario):
            # A scenario the runner failed before its first step, after an earlier attempt had
            # reported some: the retry never started a chain, so the old hashes have no counterpart.
            continue
        if scenario is None:
            return f"scenario {key!r} reported its steps while the run executed, but the manifest has none"
        index = first_difference(hashes, record_hashes(scenario, run_dir))
        if index is not None:
            return (
                f"record {index} of scenario {key!r} does not match the step hash "
                "the runner reported while it ran"
            )
    return None


def _failed_before_any_step(scenario: dict[str, Any]) -> bool:
    phases = ("before_outcomes", "steps", "expect_results", "after_outcomes")
    return scenario.get("ok") is False and not any(scenario.get(p) for p in phases)


def audit_mismatch(state: ServeState, org: str, run_id: str, reason: str) -> None:
    """Record a mismatch found on a run that had already finished, which cannot be refused."""
    _logger.warning("run %s: %s", run_id, reason)
    try:
        _record_audit(state, None, org, "run.chain.mismatch", run_id, {"reason": reason})
    except Exception:
        _logger.error("found a step chain mismatch but could not audit it", exc_info=True)
