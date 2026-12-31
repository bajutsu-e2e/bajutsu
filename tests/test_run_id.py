"""Tests for the run-id contract (BE-0200).

The run-id format is a cross-surface contract: the Web UI sorts run history lexicographically
(chronological *only because* ids are zero-padded UTC timestamps) and `report/ctrf.py` parses
the shape back into a start time. These pin that contract — mint, parse, and the
lexicographic-equals-chronological property — so a format change can't silently break either.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

from bajutsu.common.run_meta.id import (
    RUN_ID_FORMAT,
    claim_run_id,
    new_run_id,
    parse_run_id_timestamp,
    reserve_run_id,
    unused_run_id,
)


def test_format_constant_is_the_pinned_shape() -> None:
    # Pin the literal shape: the Web UI's lexicographic sort and ctrf's parse both depend on this
    # exact zero-padded UTC form, so any change here must be a deliberate, reviewed edit — not one
    # that slips through while the property tests below keep passing.
    assert RUN_ID_FORMAT == "%Y%m%d-%H%M%S"


def test_mint_parses_back_to_the_minting_instant() -> None:
    # Bound the parsed time between wall-clock reads taken around the mint (floored to the second,
    # since ids carry no sub-second field) rather than a fixed slack — robust under a slow CI pause.
    before = datetime.now(tz=UTC).replace(microsecond=0)
    started = parse_run_id_timestamp(new_run_id())
    after = datetime.now(tz=UTC)
    assert started is not None
    assert started.tzinfo is UTC
    assert before <= started <= after


def test_lexicographic_order_equals_chronological_order() -> None:
    # The property the Web UI relies on: sorting ids as strings orders runs by time. Spanning a
    # day/month/year rollover guards against a separator or field-width regression.
    base = datetime(2026, 12, 31, 23, 59, 58, tzinfo=UTC)
    times = [base + timedelta(seconds=i) for i in (0, 1, 2, 3, 90_000)]
    ids = [t.strftime(RUN_ID_FORMAT) for t in times]
    assert sorted(ids) == ids


def test_parse_round_trips_to_the_second() -> None:
    t = datetime(2026, 6, 13, 15, 30, 45, tzinfo=UTC)
    assert parse_run_id_timestamp(t.strftime(RUN_ID_FORMAT)) == t


def test_prefixed_and_non_timestamp_ids_do_not_parse() -> None:
    # A prefixed id (audit) is deliberately not a bare timestamp, so ctrf gets None rather than a
    # fabricated start — same for any non-timestamp id.
    assert new_run_id("audit-").startswith("audit-")
    assert parse_run_id_timestamp(new_run_id("audit-")) is None
    assert parse_run_id_timestamp("not-a-timestamp") is None
    assert parse_run_id_timestamp("") is None


def test_reserve_run_id_gives_same_second_runs_distinct_dirs(tmp_path: Path) -> None:
    # Two runs minted in one second must not share a directory (they would overwrite each
    # other's manifest and evidence); the second keeps the timestamp prefix plus a counter.
    with mock.patch("bajutsu.common.run_meta.id.new_run_id", return_value="20260613-153045"):
        first = reserve_run_id(tmp_path)
        second = reserve_run_id(tmp_path)
        third = reserve_run_id(tmp_path)
    assert [first, second, third] == ["20260613-153045", "20260613-153045-02", "20260613-153045-03"]
    for run_id in (first, second, third):
        assert (tmp_path / run_id).stat().st_mode & 0o777 == 0o700
    assert parse_run_id_timestamp(second) == datetime(2026, 6, 13, 15, 30, 45, tzinfo=UTC)


def test_reserve_run_id_creates_the_runs_dir(tmp_path: Path) -> None:
    run_id = reserve_run_id(tmp_path / "nested" / "runs", "audit-")
    assert run_id.startswith("audit-")
    assert (tmp_path / "nested" / "runs" / run_id).is_dir()


def test_reserve_run_id_follows_a_symlinked_runs_root_and_keeps_its_mode(tmp_path: Path) -> None:
    real = tmp_path / "bigdisk"
    real.mkdir(mode=0o755)
    real.chmod(0o755)
    link = tmp_path / "runs"
    link.symlink_to(real, target_is_directory=True)
    run_id = reserve_run_id(link)
    assert (real / run_id).stat().st_mode & 0o777 == 0o700
    assert real.stat().st_mode & 0o777 == 0o755  # the shared root is not tightened


def test_claim_run_id_refuses_a_taken_directory(tmp_path: Path) -> None:
    claim_run_id(tmp_path / "runs", "20300101-000000")
    with pytest.raises(FileExistsError):
        claim_run_id(tmp_path / "runs", "20300101-000000")


def test_unused_run_id_suffixes_past_taken_ids() -> None:
    assert unused_run_id(lambda run_id: not run_id.endswith("-03")).endswith("-03")
