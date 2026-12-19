"""The automation App wiring of the workflows that mint its token.

Each workflow gates on the App being configured and turns into a green no-op when the gate reads
empty, so a gate that reads one store while the token step reads another would go dormant
without a failure. These tests pin both reads to the same variable and secret.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

_WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
_CLIENT_ID = "${{ vars.AUTOMATION_BOT_CLIENT_ID }}"
_PRIVATE_KEY = "${{ secrets.AUTOMATION_BOT_PRIVATE_KEY }}"


def _steps(name: str) -> list[dict[str, Any]]:
    workflow = yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf-8"))
    return [step for job in workflow["jobs"].values() for step in job.get("steps", [])]


@pytest.mark.parametrize("name", ["proposal-id.yml", "refresh.yml", "roadmap-drift-check.yml"])
def test_gate_and_token_step_read_the_same_client_id_and_key(name: str) -> None:
    steps = _steps(name)
    gates = [s for s in steps if "CLIENT_ID" in s.get("env", {})]
    tokens = [
        s for s in steps if str(s.get("uses", "")).startswith("actions/create-github-app-token@")
    ]

    assert gates
    assert tokens
    for gate in gates:
        assert gate["env"]["CLIENT_ID"] == _CLIENT_ID
        assert gate["env"]["APP_KEY"] == _PRIVATE_KEY
    for token in tokens:
        assert token["with"] == {"client-id": _CLIENT_ID, "private-key": _PRIVATE_KEY}
