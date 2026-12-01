"""Tests for `bajutsu bundle`, the reproducible project zip a CI dispatch names (BE-0530).

A bundle's sha256 is the key a pipeline probes with `exists` before it uploads, so the same tree
must zip to the same bytes on every checkout. Pure packaging over a temporary tree: no server, no
device, no AI.
"""

from __future__ import annotations

import hashlib
import os
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bajutsu.cli import app
from bajutsu.common.project_bundle import write_bundle

_CONFIG = (
    "targets:\n"
    "  demo:\n"
    "    platform: ios\n"
    "    subject: {id: com.example.demo, path: ./build/Demo.app}\n"
    "    paths: {scenarios: ./scenarios}\n"
)


def _project(root: Path, *, config: str = _CONFIG, name: str = "bajutsu.config.yaml") -> Path:
    (root / "scenarios").mkdir(parents=True)
    (root / "scenarios" / "smoke.yaml").write_text("- name: a\n  steps: []\n", encoding="utf-8")
    (root / "fixtures").mkdir()
    (root / "fixtures" / "data.json").write_text("{}", encoding="utf-8")
    (root / "build" / "Demo.app").mkdir(parents=True)
    (root / "build" / "Demo.app" / "Demo").write_bytes(b"\x7fELF")
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("ref", encoding="utf-8")
    (root / ".env").write_text("SECRET=1", encoding="utf-8")
    cfg = root / name
    cfg.write_text(config, encoding="utf-8")
    return cfg


def _names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        return zf.namelist()


def test_the_same_tree_zips_to_the_same_bytes_whatever_its_times_and_modes(tmp_path: Path) -> None:
    first = _project(tmp_path / "a")
    second = _project(tmp_path / "b")
    for path in (p for p in (tmp_path / "b").rglob("*") if p.is_file()):
        os.utime(path, (1_900_000_000, 1_900_000_000))
        path.chmod(0o600)

    one = write_bundle(first, tmp_path / "one.zip")
    two = write_bundle(second, tmp_path / "two.zip")

    assert one == two
    assert (tmp_path / "one.zip").read_bytes() == (tmp_path / "two.zip").read_bytes()
    assert one == hashlib.sha256((tmp_path / "one.zip").read_bytes()).hexdigest()


def test_the_executable_bit_is_the_one_mode_bit_the_bytes_keep(tmp_path: Path) -> None:
    cfg = _project(tmp_path / "p")
    before = write_bundle(cfg, tmp_path / "before.zip")
    (tmp_path / "p" / "fixtures" / "data.json").chmod(0o755)
    assert write_bundle(cfg, tmp_path / "after.zip") != before


def test_the_bundle_carries_the_whole_directory_but_the_excluded_paths(tmp_path: Path) -> None:
    cfg = _project(tmp_path / "p")
    write_bundle(cfg, tmp_path / "out.zip")
    assert _names(tmp_path / "out.zip") == [
        "bajutsu.config.yaml",
        "build/Demo.app/Demo",
        "fixtures/data.json",
        "scenarios/smoke.yaml",
    ]


@pytest.mark.parametrize(
    ("old", "new"),
    [("./scenarios", "./tmp/scenarios"), ("./build/Demo.app", "./node_modules/Demo.app")],
)
def test_a_path_field_under_an_excluded_directory_fails_and_names_it(
    tmp_path: Path, old: str, new: str
) -> None:
    cfg = _project(tmp_path / "p", config=_CONFIG.replace(old, new))
    with pytest.raises(ValueError, match=f"demo.*{new.removeprefix('./')}"):
        write_bundle(cfg, tmp_path / "out.zip")
    assert not (tmp_path / "out.zip").exists()


@pytest.mark.parametrize(
    ("extra", "named"),
    [
        ("    runsOn: {ios: {seedPhotos: [./tmp/photo.jpg]}}\n", "tmp/photo.jpg"),
        (
            "    driver: {runner: {testRunner: ./_xcuitest_runner/R.xctestrun}}\n",
            "_xcuitest_runner",
        ),
    ],
)
def test_every_rebased_path_field_under_an_excluded_directory_fails(
    tmp_path: Path, extra: str, named: str
) -> None:
    cfg = _project(tmp_path / "p", config=_CONFIG + extra)
    with pytest.raises(ValueError, match=f"demo.*{named}"):
        write_bundle(cfg, tmp_path / "out.zip")


def test_a_source_root_under_an_excluded_directory_fails(tmp_path: Path) -> None:
    config = _CONFIG.replace(
        "path: ./build/Demo.app", "path: ./build/Demo.app, sourceRoot: ./tmp/app"
    )
    cfg = _project(tmp_path / "p", config=config)
    with pytest.raises(ValueError, match=r"demo.*tmp/app"):
        write_bundle(cfg, tmp_path / "out.zip")


def test_a_path_only_passing_through_an_excluded_name_bundles(tmp_path: Path) -> None:
    cfg = _project(tmp_path / "p", config=_CONFIG.replace("./scenarios", "./tmp/../scenarios"))
    write_bundle(cfg, tmp_path / "out.zip")
    assert "scenarios/smoke.yaml" in _names(tmp_path / "out.zip")


def test_no_app_takes_an_app_under_an_excluded_directory(tmp_path: Path) -> None:
    cfg = _project(tmp_path / "p", config=_CONFIG.replace("./build/", "./tmp/"))
    write_bundle(cfg, tmp_path / "out.zip", no_app=True)
    assert "scenarios/smoke.yaml" in _names(tmp_path / "out.zip")


def test_no_app_leaves_out_each_targets_app(tmp_path: Path) -> None:
    cfg = _project(tmp_path / "p")
    with_app = write_bundle(cfg, tmp_path / "with.zip")
    without = write_bundle(cfg, tmp_path / "without.zip", no_app=True)
    assert "build/Demo.app/Demo" not in _names(tmp_path / "without.zip")
    # A new build changes nothing the bundle holds, so its digest holds across builds.
    (tmp_path / "p" / "build" / "Demo.app" / "Demo").write_bytes(b"\x7fELF-next")
    assert write_bundle(cfg, tmp_path / "again.zip", no_app=True) == without != with_app


def test_the_config_lands_at_the_root_under_the_conventional_name(tmp_path: Path) -> None:
    cfg = _project(tmp_path / "p", name="showcase.config.yaml")
    write_bundle(cfg, tmp_path / "out.zip")
    names = _names(tmp_path / "out.zip")
    assert "bajutsu.config.yaml" in names
    assert "showcase.config.yaml" not in names
    with zipfile.ZipFile(tmp_path / "out.zip") as zf:
        assert zf.read("bajutsu.config.yaml").decode() == _CONFIG


def test_a_path_field_leaving_the_directory_fails_and_names_it(tmp_path: Path) -> None:
    config = _CONFIG.replace("./scenarios", "../elsewhere")
    cfg = _project(tmp_path / "p", config=config)
    with pytest.raises(ValueError, match="demo"):
        write_bundle(cfg, tmp_path / "out.zip")
    assert not (tmp_path / "out.zip").exists()


def test_the_command_prints_the_sha256(tmp_path: Path) -> None:
    cfg = _project(tmp_path / "p")
    out = tmp_path / "out.zip"
    result = CliRunner().invoke(app, ["bundle", str(cfg), "--out", str(out), "--no-app"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == hashlib.sha256(out.read_bytes()).hexdigest()


def test_the_command_fails_on_an_escaping_path(tmp_path: Path) -> None:
    cfg = _project(tmp_path / "p", config=_CONFIG.replace("./scenarios", "/etc"))
    result = CliRunner().invoke(app, ["bundle", str(cfg), "--out", str(tmp_path / "out.zip")])
    assert result.exit_code == 2
    assert "demo" in result.output


def test_the_command_fails_on_a_missing_config(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app, ["bundle", str(tmp_path / "nope.yaml"), "--out", str(tmp_path / "out.zip")]
    )
    assert result.exit_code == 2
