"""The self-host backup scripts (BE-0519), run against stand-in `docker` and `mc` executables."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_DEPLOY = Path(__file__).resolve().parents[1] / "deploy" / "self-host"

# Logs each call, then answers the few whose output or status a script reads.
_FAKE_DOCKER = """#!/usr/bin/env bash
# One line per call, even for a query written over several.
call="$*"
echo "${call//$'\\n'/ }" >>"$CALLS"
if [[ -n ${FAIL_ON:-} && $* == *"$FAIL_ON"* ]]; then echo partial; exit 1; fi
case "$*" in
  *"ps --services"*) printf '%s\\n' ${RUNNING:-} ;;
  *information_schema*) echo "${TABLES:-0}" ;;
  *pg_control_system*) echo db-1 ;;
  *"backup latest"*) echo bajutsu-20260102T000000Z.dump ;;
  *pg_dump*|*"backup cat"*) echo dump-bytes ;;
  *pg_restore*) cat >/dev/null ;;
esac
"""

_FAKE_MC = """#!/bin/sh
echo "$*" >>"$CALLS"
if [ "$1" = "${FAIL_ON:-}" ]; then echo "mc: $1 failed" >&2; exit 1; fi
case "$1" in
  cat) case "$2" in */database-id) printf '%s' "${RECORDED:-}" ;; esac ;;
  pipe) cat >/dev/null ;;
  alias) echo "Added successfully." ;;
  ls) printf '%s' "${LISTING:-}" ;;
esac
"""


def _executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


class _Stack:
    def __init__(self, root: Path) -> None:
        self.dir = root / "self-host"
        self.dir.mkdir()
        for name in ("backup.sh", "restore.sh", "object-backup.sh"):
            shutil.copy(_DEPLOY / name, self.dir / name)
        (self.dir / ".env").write_text("BACKUP_RETENTION_DAYS=7\n")
        self.bin = root / "bin"
        self.bin.mkdir()
        _executable(self.bin / "docker", _FAKE_DOCKER)
        _executable(self.bin / "mc", _FAKE_MC)
        self.log = root / "calls"

    def run(self, script: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.dir / script), *args],
            capture_output=True,
            text=True,
            check=False,
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "CALLS": str(self.log),
                **env,
            },
        )

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def old_dump(self) -> Path:
        backups = self.dir / "backups"
        backups.mkdir(exist_ok=True)
        dump = backups / "bajutsu-20200101T000000Z.dump"
        dump.write_text("old")
        os.utime(dump, (0, 0))
        return dump


@pytest.fixture
def stack(tmp_path: Path) -> _Stack:
    return _Stack(tmp_path)


def test_backup_dumps_then_pushes_then_prunes(stack: _Stack) -> None:
    old = stack.old_dump()

    result = stack.run("backup.sh")

    assert result.returncode == 0, result.stderr
    _identity, dump, push = stack.calls()
    assert "pg_dump" in dump
    [kept] = (stack.dir / "backups").iterdir()
    assert push.endswith(f"backup push {kept.name} 7 db-1")
    assert kept.read_text() == "dump-bytes\n"
    assert kept.stat().st_mode & 0o077 == 0
    assert not old.exists()


@pytest.mark.parametrize("failing", ["pg_dump", "backup push"])
def test_a_failed_backup_prunes_nothing_and_leaves_no_partial_file(
    stack: _Stack, failing: str
) -> None:
    old = stack.old_dump()

    result = stack.run("backup.sh", FAIL_ON=failing)

    assert result.returncode != 0
    assert old.exists()
    assert not list((stack.dir / "backups").glob("*.part"))
    if failing == "pg_dump":
        assert not any("backup push" in call for call in stack.calls())


@pytest.mark.parametrize("value", ['"7"', "'7'", "7  # one week"])
def test_backup_reads_the_retention_as_compose_does(stack: _Stack, value: str) -> None:
    (stack.dir / ".env").write_text(f"BACKUP_RETENTION_DAYS={value}\n")

    result = stack.run("backup.sh")

    assert result.returncode == 0, result.stderr
    assert stack.calls()[-1].endswith(" 7 db-1")


@pytest.mark.parametrize("retention", ["0", "two weeks"])
def test_backup_refuses_a_bad_retention_before_touching_the_stack(
    stack: _Stack, retention: str
) -> None:
    (stack.dir / ".env").write_text(f"BACKUP_RETENTION_DAYS={retention}\n")

    result = stack.run("backup.sh")

    assert result.returncode != 0
    assert "BACKUP_RETENTION_DAYS" in result.stderr
    assert stack.calls() == []


def test_restore_loads_the_newest_dump_then_the_bucket(stack: _Stack) -> None:
    result = stack.run("restore.sh")

    assert result.returncode == 0, result.stderr
    calls = stack.calls()
    # `backup cat` and `pg_restore` are two ends of one pipe, so their log order is not fixed.
    restore = next(i for i, call in enumerate(calls) if "pg_restore" in call)
    pull = next(i for i, call in enumerate(calls) if call.endswith("backup pull"))
    assert restore < pull
    # A rehearsal shares the live node's target, so a restore only reads from it.
    assert not any(call.endswith(("backup forget", "backup push")) for call in calls)
    assert any(call.endswith("backup cat bajutsu-20260102T000000Z.dump") for call in calls)


def test_restore_takes_a_named_dump(stack: _Stack) -> None:
    result = stack.run("restore.sh", "bajutsu-20250101T000000Z.dump")

    assert result.returncode == 0, result.stderr
    assert not any("backup latest" in call for call in stack.calls())
    assert any(call.endswith("backup cat bajutsu-20250101T000000Z.dump") for call in stack.calls())


@pytest.mark.parametrize(
    ("env", "message"),
    [({"RUNNING": "postgres bajutsu"}, "stop the server first"), ({"TABLES": "12"}, "fresh")],
)
def test_restore_refuses_to_write_over_a_live_or_filled_stack(
    stack: _Stack, env: dict[str, str], message: str
) -> None:
    result = stack.run("restore.sh", **env)

    assert result.returncode != 0
    assert message in result.stderr
    assert not any("pg_restore" in call or "backup pull" in call for call in stack.calls())


_STORE_ENV = {
    "BAJUTSU_SERVER_STORE": "s3://artifacts/prefix",
    "AWS_ACCESS_KEY_ID": "key",
    "AWS_SECRET_ACCESS_KEY": "secret",
    "BACKUP_S3_ENDPOINT": "https://backup.example",
    "BACKUP_S3_ACCESS_KEY": "target-key",
    "BACKUP_S3_SECRET_KEY": "target-secret",
    "BACKUP_S3_PATH": "vault/bajutsu",
}


def test_push_mirrors_the_bucket_before_it_uploads_the_dump(stack: _Stack) -> None:
    result = stack.run("object-backup.sh", "push", "x.dump", "7", "db-1", **_STORE_ENV)

    assert result.returncode == 0, result.stderr
    assert stack.calls()[2:] == [
        "ls target/vault/bajutsu/",
        "mirror --overwrite node/artifacts target/vault/bajutsu/bucket",
        "cp /backups/x.dump target/vault/bajutsu/postgres/x.dump",
        "pipe target/vault/bajutsu/database-id",
        "rm --recursive --force --older-than 7d target/vault/bajutsu/postgres/",
    ]


def test_a_bare_run_prints_the_usage(stack: _Stack) -> None:
    result = stack.run("object-backup.sh", **_STORE_ENV)

    assert result.returncode == 2
    assert "usage:" in result.stderr


_RECORD = "[2026-01-01 00:00:00 UTC]  20B STANDARD database-id\n"


def test_a_failed_mirror_uploads_no_dump_and_prunes_nothing(stack: _Stack) -> None:
    result = stack.run(
        "object-backup.sh", "push", "x.dump", "7", "db-1", FAIL_ON="mirror", **_STORE_ENV
    )

    assert result.returncode != 0
    assert not any(call.startswith(("cp ", "pipe ", "rm ")) for call in stack.calls())


@pytest.mark.parametrize(("recorded", "accepted"), [("db-1", True), ("db-0", False)])
def test_push_refuses_a_database_the_earlier_dumps_did_not_come_from(
    stack: _Stack, recorded: str, accepted: bool
) -> None:
    result = stack.run(
        "object-backup.sh",
        "push",
        "x.dump",
        "7",
        "db-1",
        LISTING=_RECORD,
        RECORDED=recorded,
        **_STORE_ENV,
    )

    assert (result.returncode == 0) is accepted
    assert any(call.startswith("rm ") for call in stack.calls()) is accepted
    assert any(call.startswith(("cp ", "mirror ")) for call in stack.calls()) is accepted


@pytest.mark.parametrize(
    ("listing", "removes"), [(_RECORD, ["rm target/vault/bajutsu/database-id"]), ("", [])]
)
def test_forget_removes_the_record_only_when_there_is_one(
    stack: _Stack, listing: str, removes: list[str]
) -> None:
    result = stack.run("object-backup.sh", "forget", LISTING=listing, **_STORE_ENV)

    assert result.returncode == 0, result.stderr
    assert stack.calls()[3:] == removes


def test_latest_prints_only_the_newest_dump_name(stack: _Stack) -> None:
    listing = (
        "[2026-01-01 00:00:00 UTC]  1KiB STANDARD bajutsu-20260101T000000Z.dump\n"
        "[2026-01-02 00:00:00 UTC]  1KiB STANDARD bajutsu-20260102T000000Z.dump\n"
    )

    result = stack.run("object-backup.sh", "latest", LISTING=listing, **_STORE_ENV)

    assert result.stdout == "bajutsu-20260102T000000Z.dump\n"


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        # Copies what the bucket lacks, never over what it has, and never toward the backup.
        (("pull",), "mirror target/vault/bajutsu/bucket node/artifacts"),
        (("cat", "x.dump"), "cat target/vault/bajutsu/postgres/x.dump"),
    ],
)
def test_restoring_reads_from_the_target_with_a_clean_stdout(
    stack: _Stack, args: tuple[str, ...], expected: str
) -> None:
    result = stack.run("object-backup.sh", *args, **_STORE_ENV)

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert stack.calls()[2:] == [expected]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"BACKUP_S3_PATH": ""}, "BACKUP_S3_PATH"),
        ({"BAJUTSU_SERVER_STORE": "gs://artifacts"}, "s3://bucket"),
        ({"BAJUTSU_S3_ENDPOINT": "https://r2.example"}, "bundled MinIO"),
        ({}, "no dump under"),
    ],
)
def test_the_object_half_fails_loudly(
    stack: _Stack, overrides: dict[str, str], message: str
) -> None:
    result = stack.run("object-backup.sh", "latest", **{**_STORE_ENV, **overrides})

    assert result.returncode != 0
    assert message in result.stderr
