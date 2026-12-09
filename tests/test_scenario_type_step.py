"""The `type` step takes only `text` and `into`; a field no backend reads fails at load."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from bajutsu.common.scenario.models.actions.type_text import TypeText


def test_type_step_accepts_text_and_into() -> None:
    step = TypeText.model_validate({"text": "shoes", "into": {"id": "search"}})
    assert step.text == "shoes"


def test_type_step_rejects_submit_because_nothing_reads_it() -> None:
    with pytest.raises(ValidationError, match="submit"):
        TypeText.model_validate({"text": "shoes", "submit": True})
