"""Tests for `bajutsu export` — archive an existing run to a zip (BE-0060)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bajutsu.cli import app

runner = CliRunner()


def _run_dir(tmp_path: Path, run_id: str = "20260101-120000") -> Path:
    run = tmp_path / "runs" / run_id
    run.mkdir(parents=True)
    (run / "report.html").write_text("<html></html>", encoding="utf-8")
    (run / "manifest.json").write_text("{}", encoding="utf-8")
    return run


def test_export_writes_zip_beside_the_run_by_default(tmp_path: Path) -> None:
    run = _run_dir(tmp_path)
    result = runner.invoke(app, ["export", str(run)])
    assert result.exit_code == 0
    out = run.parent / f"{run.name}.zip"
    assert out.is_file()
    with zipfile.ZipFile(io.BytesIO(out.read_bytes())) as zf:
        assert f"{run.name}/report.html" in zf.namelist()


def test_export_resolves_a_run_id_under_runs_root(tmp_path: Path) -> None:
    _run_dir(tmp_path, "r1")
    out = tmp_path / "r1.zip"
    result = runner.invoke(app, ["export", "r1", "--runs", str(tmp_path / "runs"), "-o", str(out)])
    assert result.exit_code == 0 and out.is_file()


def test_export_refuses_to_overwrite_without_force(tmp_path: Path) -> None:
    run = _run_dir(tmp_path)
    out = tmp_path / "out.zip"
    out.write_bytes(b"existing")
    blocked = runner.invoke(app, ["export", str(run), "-o", str(out)])
    assert blocked.exit_code == 2 and "refusing to overwrite" in blocked.output
    assert out.read_bytes() == b"existing"  # untouched
    forced = runner.invoke(app, ["export", str(run), "-o", str(out), "--force"])
    assert forced.exit_code == 0 and out.read_bytes() != b"existing"


def test_export_missing_run_exits_two(tmp_path: Path) -> None:
    result = runner.invoke(app, ["export", str(tmp_path / "nope"), "--runs", str(tmp_path)])
    assert result.exit_code == 2 and "run not found" in result.output


def test_export_treats_a_slashed_value_as_a_path_not_a_run_id(tmp_path: Path) -> None:
    # "runs/r1" (a path, missing here) must not be silently re-rooted under --runs as an id.
    result = runner.invoke(app, ["export", "runs/r1", "--runs", str(tmp_path / "runs")])
    assert result.exit_code == 2 and "run not found: runs/r1" in result.output


def test_export_sign_needs_a_signing_key_in_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _run_dir(tmp_path)
    monkeypatch.delenv("BAJUTSU_SIGNING_KEY", raising=False)
    result = runner.invoke(app, ["export", str(run), "--sign"])
    assert result.exit_code == 2
    assert "BAJUTSU_SIGNING_KEY" in result.output
    assert not (run.parent / f"{run.name}.zip").exists()


def test_export_sign_packs_a_signed_manifest_and_leaves_the_run_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from bajutsu.serve import api_keys

    key = api_keys.new_key()
    monkeypatch.setenv("BAJUTSU_SIGNING_KEY", key.signing_key)
    run = _run_dir(tmp_path)
    before = (run / "manifest.json").read_bytes()

    result = runner.invoke(app, ["export", str(run), "--sign"])

    assert result.exit_code == 0, result.output
    assert (run / "manifest.json").read_bytes() == before
    with zipfile.ZipFile(io.BytesIO((run.parent / f"{run.name}.zip").read_bytes())) as zf:
        executor = json.loads(zf.read(f"{run.name}/manifest.json"))["provenance"]["executor"]
    assert (executor["kind"], executor["keyId"]) == ("apiKey", key.id)
    assert executor["signature"]


def test_export_sign_refuses_a_run_without_a_readable_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.serve import api_keys

    monkeypatch.setenv("BAJUTSU_SIGNING_KEY", api_keys.new_key().signing_key)
    run = _run_dir(tmp_path)
    (run / "manifest.json").unlink()

    result = runner.invoke(app, ["export", str(run), "--sign"])

    assert result.exit_code == 2
    assert "no readable manifest.json" in result.output
    assert not (run.parent / f"{run.name}.zip").exists()


def _collection(tmp_path: Path, slug: str, members: list[str]) -> None:
    import json

    from bajutsu.serve.collections import LocalCollectionStore, new_document, parse_member

    doc = new_document(slug, slug, "")
    doc["members"] = [m for r in members if not isinstance(m := parse_member({"run": r}), str)]
    LocalCollectionStore(tmp_path / "collections").save(doc)
    assert json.loads((tmp_path / "collections" / f"{slug}.json").read_text())["slug"] == slug


def test_export_a_collection_packs_every_member_and_notes_a_missing_one(tmp_path: Path) -> None:
    _run_dir(tmp_path, "r1")
    _collection(tmp_path, "rel", ["r1", "gone"])
    result = runner.invoke(app, ["export", "--collection", "rel", "--runs", str(tmp_path / "runs")])
    assert result.exit_code == 0
    with zipfile.ZipFile(tmp_path / "rel.zip") as zf:
        names = set(zf.namelist())
    assert {"rel/collection.json", "rel/index.html", "rel/r1/report.html"} <= names


def test_export_warns_on_a_mismatch_and_still_writes(tmp_path: Path) -> None:
    import json

    for run, digest in (("r1", "a"), ("r2", "b")):
        d = _run_dir(tmp_path, run)
        (d / "manifest.json").write_text(
            json.dumps({"provenance": {"targets": {"app": {"app": {"hash": digest}}}}})
        )
    _collection(tmp_path, "rel", ["r1", "r2"])
    result = runner.invoke(app, ["export", "--collection", "rel", "--runs", str(tmp_path / "runs")])
    assert result.exit_code == 0
    assert "mismatch" in result.output and (tmp_path / "rel.zip").is_file()


def test_export_needs_exactly_one_of_a_run_or_a_collection(tmp_path: Path) -> None:
    assert runner.invoke(app, ["export"]).exit_code == 2
    _run_dir(tmp_path, "r1")
    both = runner.invoke(
        app, ["export", "r1", "--collection", "x", "--runs", str(tmp_path / "runs")]
    )
    assert both.exit_code == 2
    missing = runner.invoke(
        app, ["export", "--collection", "nope", "--runs", str(tmp_path / "runs")]
    )
    assert missing.exit_code == 2


def test_export_a_collection_refuses_to_overwrite_without_force(tmp_path: Path) -> None:
    _run_dir(tmp_path, "r1")
    _collection(tmp_path, "rel", ["r1"])
    args = ["export", "--collection", "rel", "--runs", str(tmp_path / "runs")]
    assert runner.invoke(app, args).exit_code == 0
    assert runner.invoke(app, args).exit_code == 2
    assert runner.invoke(app, [*args, "--force"]).exit_code == 0
