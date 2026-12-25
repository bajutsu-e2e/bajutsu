"""BE-0581: `bajutsu executor-key` makes the key pair on the machine and builds the signing token."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.common.run_identity.attestation import parse_executor_key, valid_public_key

_ID = "0123456789abcdef"


def test_new_writes_an_owner_only_seed_and_prints_the_public_key(tmp_path: Path) -> None:
    seed_file = tmp_path / "seed.key"
    result = CliRunner().invoke(app, ["executor-key", "new", "-o", str(seed_file)])

    assert result.exit_code == 0, result.output
    public = result.output.split("public key: ")[1].strip()
    assert valid_public_key(public)
    assert public not in seed_file.read_text()
    assert stat.S_IMODE(seed_file.stat().st_mode) == 0o600
    # The seed itself is never printed.
    assert seed_file.read_text().strip() not in result.output


def test_new_refuses_to_overwrite_a_seed_without_force(tmp_path: Path) -> None:
    seed_file = tmp_path / "seed.key"
    seed_file.write_text("keep me")
    result = CliRunner().invoke(app, ["executor-key", "new", "-o", str(seed_file)])

    assert result.exit_code == 2
    assert seed_file.read_text() == "keep me"
    assert (
        CliRunner().invoke(app, ["executor-key", "new", "-o", str(seed_file), "--force"]).exit_code
        == 0
    )


def test_token_builds_what_bajutsu_run_reads(tmp_path: Path) -> None:
    seed_file = tmp_path / "seed.key"
    CliRunner().invoke(app, ["executor-key", "new", "-o", str(seed_file)])
    result = CliRunner().invoke(
        app,
        [
            "executor-key",
            "token",
            str(seed_file),
            "--id",
            _ID,
            "--org",
            "acme",
            "--deployment",
            "prod",
        ],
    )

    assert result.exit_code == 0, result.output
    credential = parse_executor_key(result.output)
    assert credential is not None
    assert (credential.executor_id, credential.org_id, credential.deployment) == (
        _ID,
        "acme",
        "prod",
    )
    assert credential.seed == seed_file.read_text().strip()


def test_token_refuses_a_missing_seed_file_or_a_malformed_id(tmp_path: Path) -> None:
    runner = CliRunner()
    args = ["--org", "acme", "--deployment", "prod"]
    missing = runner.invoke(
        app, ["executor-key", "token", str(tmp_path / "no"), "--id", _ID, *args]
    )
    assert missing.exit_code == 2

    seed_file = tmp_path / "seed.key"
    runner.invoke(app, ["executor-key", "new", "-o", str(seed_file)])
    bad_id = runner.invoke(app, ["executor-key", "token", str(seed_file), "--id", "nope", *args])
    assert bad_id.exit_code == 2
    seed_file.write_text("not a seed")
    bad_seed = runner.invoke(app, ["executor-key", "token", str(seed_file), "--id", _ID, *args])
    assert bad_seed.exit_code == 2


def test_force_over_a_loose_file_makes_it_owner_only(tmp_path: Path) -> None:
    seed_file = tmp_path / "seed.key"
    seed_file.write_text("old")
    seed_file.chmod(0o644)

    result = CliRunner().invoke(app, ["executor-key", "new", "-o", str(seed_file), "--force"])

    assert result.exit_code == 0, result.output
    assert stat.S_IMODE(seed_file.stat().st_mode) == 0o600


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="the host has no O_NOFOLLOW")
def test_force_refuses_a_symlink_planted_after_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "target.txt"
    target.write_text("keep")
    link = tmp_path / "seed.key"
    link.symlink_to(target)
    # A link planted after the check is one the check never saw, so only the open can refuse it.
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)

    result = CliRunner().invoke(app, ["executor-key", "new", "-o", str(link), "--force"])

    assert result.exit_code == 2
    assert "cannot write" in result.output
    assert target.read_text() == "keep"


@pytest.mark.parametrize("flags", [[], ["--force"]])
@pytest.mark.parametrize("target_exists", [False, True])
def test_new_refuses_a_symlink_on_a_host_without_o_nofollow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: list[str], target_exists: bool
) -> None:
    # Native Windows has no O_NOFOLLOW, so the refusal cannot depend on the open call.
    monkeypatch.delattr("os.O_NOFOLLOW", raising=False)
    target = tmp_path / "target.txt"
    if target_exists:
        target.write_text("keep")
    link = tmp_path / "seed.key"
    link.symlink_to(target)

    result = CliRunner().invoke(app, ["executor-key", "new", "-o", str(link), *flags])

    assert result.exit_code == 2
    assert "symlink" in result.output
    assert link.is_symlink()
    if target_exists:
        assert target.read_text() == "keep"
    else:
        assert not target.exists()


def test_token_refuses_a_file_that_is_not_text(tmp_path: Path) -> None:
    seed_file = tmp_path / "seed.key"
    seed_file.write_bytes(b"\xff\xfe\x00\x80")
    result = CliRunner().invoke(
        app,
        [
            "executor-key",
            "token",
            str(seed_file),
            "--id",
            _ID,
            "--org",
            "acme",
            "--deployment",
            "p",
        ],
    )

    assert result.exit_code == 2
    assert "not text" in result.output


def test_a_failing_chmod_exits_cleanly_instead_of_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr("bajutsu.cli.commands.executor_key.os.fchmod", refuse)

    result = CliRunner().invoke(app, ["executor-key", "new", "-o", str(tmp_path / "seed.key")])

    assert result.exit_code == 2
    assert "cannot write" in result.output
