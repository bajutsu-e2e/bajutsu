"""A scenario's `redact` widens the config's masking and never lowers it (issue #2845)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from bajutsu.common.scenario import Redact, Scenario


def test_extended_by_adds_without_dropping_config_entries() -> None:
    cfg = Redact(labels=["Email"], headers=["x-a"])
    merged = cfg.extended_by(Redact(labels=["Card number", "Email"], fields=["pan"]))
    assert merged.labels == ["Email", "Card number"]
    assert merged.headers == ["x-a"]
    assert merged.fields == ["pan"]


def test_extended_by_none_is_identity() -> None:
    cfg = Redact(labels=["Email"])
    assert cfg.extended_by(None) is cfg


def test_extended_by_keeps_config_unmask_and_patterns() -> None:
    cfg = Redact(unmaskHeaders=["cookie"])
    assert cfg.extended_by(Redact(labels=["x"])).unmask_headers == ["cookie"]


@pytest.mark.parametrize(
    "redact",
    [{"unmaskHeaders": ["cookie"]}, {"unmaskSecureFields": True}, {"unmaskCredentialNames": True}],
)
def test_a_scenario_cannot_unmask(redact: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="can only add masking"):
        Scenario.model_validate({"name": "s", "steps": [], "redact": redact})


def test_a_scenario_may_add_labels() -> None:
    s = Scenario.model_validate({"name": "s", "steps": [], "redact": {"labels": ["Card number"]}})
    assert s.redact is not None and s.redact.labels == ["Card number"]
