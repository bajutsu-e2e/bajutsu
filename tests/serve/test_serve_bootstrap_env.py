"""The environment parsers `bajutsu serve` reads at boot refuse a bad value by naming its variable."""

from __future__ import annotations

import pytest

from bajutsu.serve import bootstrap


def test_a_concurrency_cap_that_is_not_a_number_names_its_variable() -> None:
    with pytest.raises(ValueError, match="BAJUTSU_MAX_PENDING_PER_ORG must be a whole number"):
        bootstrap._max_pending_from_env("many")


def test_run_retention_defaults_parses_and_refuses_a_non_number() -> None:
    assert bootstrap._run_retention_from_env(None) == 30
    assert bootstrap._run_retention_from_env("0") == 0
    with pytest.raises(ValueError, match="BAJUTSU_RUN_RETENTION_DAYS"):
        bootstrap._run_retention_from_env("a week")
