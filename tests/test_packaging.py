"""Tests for the provider-neutral packager (`bajutsu.common.packaging`).

Its archive's sha256 keys a project bundle (BE-0530) and a run-set's compat key (BE-0484), so these
tests pin both what enters the package and that the bytes depend on the content alone.
"""

from __future__ import annotations

import os
import stat
import time
import zipfile
from pathlib import Path

import pytest

from bajutsu.common.packaging import MissingPackageSource, build_package


def test_package_bundles_files_and_directories_under_their_arcnames(tmp_path: Path) -> None:
    (tmp_path / "showcase.config.yaml").write_text("targets: {}")
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    (scenarios / "smoke.yaml").write_text("scenarios: []")
    (scenarios / "nested").mkdir()
    (scenarios / "nested" / "deep.yaml").write_text("scenarios: []")
    out = tmp_path / "package.zip"

    build_package(
        [
            (tmp_path / "showcase.config.yaml", "showcase.config.yaml"),
            (scenarios, "scenarios"),
        ],
        out,
    )

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "showcase.config.yaml" in names
    assert "scenarios/smoke.yaml" in names
    assert "scenarios/nested/deep.yaml" in names


def test_package_raises_when_a_source_is_missing(tmp_path: Path) -> None:
    with pytest.raises(MissingPackageSource, match="not found"):
        build_package([(tmp_path / "ghost.whl", "ghost.whl")], tmp_path / "p.zip")


def test_package_skips_symlinks_under_a_packaged_directory(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "real.yaml").write_text("scenarios: []")
    # A symlink pointing at the real file must not be zipped (a link could point outside the tree).
    (src / "link.yaml").symlink_to(src / "real.yaml")
    out = tmp_path / "package.zip"

    build_package([(src, "src")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "src/real.yaml" in names
    assert "src/link.yaml" not in names


def test_package_excludes_vcs_and_build_noise_dirs(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.yaml").write_text("scenarios: []")
    # Noise dirs (VCS metadata, build caches, scratch output) must never reach the upload.
    (src / ".git").mkdir()
    (src / ".git" / "config").write_text("[core]")
    (src / "__pycache__").mkdir()
    (src / "__pycache__" / "x.pyc").write_bytes(b"\x00")
    (src / "runs").mkdir()
    (src / "runs" / "leftover.log").write_text("noise")
    out = tmp_path / "package.zip"

    build_package([(src, "src")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "src/keep.yaml" in names
    assert "src/.git/config" not in names
    assert "src/__pycache__/x.pyc" not in names
    assert "src/runs/leftover.log" not in names


def test_package_leaves_out_the_bundled_simulator_runner(tmp_path: Path) -> None:
    # A source checkout's `make runner-bundle` output: an XCTEST_UI package refuses a second .app.
    app = tmp_path / "bajutsu" / "_xcuitest_runner" / "Debug-iphonesimulator" / "Host.app"
    app.mkdir(parents=True)
    (app / "Host").write_bytes(b"\x00")
    (tmp_path / "bajutsu" / "__init__.py").write_text("")
    out = tmp_path / "package.zip"

    build_package([(tmp_path / "bajutsu", "bajutsu")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "bajutsu/__init__.py" in names
    assert not any("_xcuitest_runner" in n for n in names)


def test_package_excludes_credential_files(tmp_path: Path) -> None:
    # When the package root is the Bajutsu checkout, `.env`, `.env.local`, and `.aws/` can carry live
    # API keys that must never reach a shared Device Farm host. The build strips any path component
    # that starts with `.env` or `.aws`.
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.py").write_text("pass")
    (src / ".env").write_text("ANTHROPIC_API_KEY=sk-live")
    (src / ".env.local").write_text("SECRET=x")
    aws_dir = src / ".aws"
    aws_dir.mkdir()
    (aws_dir / "credentials").write_text("[default]")
    out = tmp_path / "package.zip"

    build_package([(src, ".")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "keep.py" in names
    assert ".env" not in names
    assert ".env.local" not in names
    assert ".aws/credentials" not in names


def test_package_root_arcname_places_contents_at_the_zip_root(tmp_path: Path) -> None:
    # `--package .=.` puts the repo (its real tests/ + pyproject.toml) at the zip root, which
    # Device Farm's APPIUM_PYTHON_TEST_PACKAGE validation requires: the tests/ directory must sit
    # at the root, and `pip install <root>` needs pyproject.toml there too.
    src = tmp_path / "repo"
    src.mkdir()
    (src / "pyproject.toml").write_text("[project]\nname = 'x'")
    (src / "tests").mkdir()
    (src / "tests" / "test_x.py").write_text("def test_x() -> None: ...")
    out = tmp_path / "package.zip"

    build_package([(src, ".")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "pyproject.toml" in names
    assert "tests/test_x.py" in names
    # Nothing is nested under a "./" or "repo/" prefix — contents land directly at the root.
    assert not any(n.startswith(("./", "repo/")) for n in names)


def test_package_writes_synthesized_extra_texts_at_their_arcnames(tmp_path: Path) -> None:
    # Device Farm's APPIUM_PYTHON_TEST_PACKAGE validation requires a root requirements.txt the repo
    # doesn't carry; build_package synthesizes it from `extra_texts` rather than a real file.
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.yaml").write_text("scenarios: []")
    out = tmp_path / "package.zip"

    build_package([(src, ".")], out, extra_texts={"requirements.txt": "# empty\n"})

    with zipfile.ZipFile(out) as zf:
        assert "requirements.txt" in set(zf.namelist())
        assert zf.read("requirements.txt").decode() == "# empty\n"


def test_package_bytes_do_not_depend_on_the_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The archive's sha256 keys a run-set's compat key (BE-0484), so unchanged inputs must hash alike.
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.yaml").write_text("scenarios: []")
    digests = []
    for i, now in enumerate((1_700_000_000.0, 1_800_000_000.0)):
        monkeypatch.setattr(time, "time", lambda now=now: now)
        out = tmp_path / f"p{i}.zip"
        build_package([(src, ".")], out, extra_texts={"requirements.txt": "# empty\n"})
        digests.append(out.read_bytes())

    assert digests[0] == digests[1]


def test_package_exclude_arcnames_skips_individual_file_entry(tmp_path: Path) -> None:
    # An individual-file source entry whose arcname is in exclude_arcnames must be omitted.
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text("targets: {}")
    out = tmp_path / "p.zip"

    build_package(
        [(config, "bajutsu.config.yaml")],
        out,
        exclude_arcnames={"bajutsu.config.yaml"},
    )

    with zipfile.ZipFile(out) as zf:
        assert "bajutsu.config.yaml" not in zf.namelist()


def test_package_never_zips_the_output_archive_into_itself(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.yaml").write_text("scenarios: []")
    # The output zip commonly lands inside the tree being packaged: `--out` defaults into the
    # repo root that `--package .=.` walks. Zipping the archive into itself reads back its
    # own growing bytes and blows the file up without bound, so it must be skipped.
    out = src / "package.zip"

    build_package([(src, "src")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "src/keep.yaml" in names
    assert "src/package.zip" not in names


# --- a reproducible package (BE-0530) ---


def _tree(root: Path) -> None:
    (root / "scenarios").mkdir(parents=True)
    (root / "scenarios" / "b.yaml").write_text("b", encoding="utf-8")
    (root / "scenarios" / "a.yaml").write_text("a", encoding="utf-8")
    (root / "tool.sh").write_text("#!/bin/sh\n", encoding="utf-8")


def test_build_package_writes_identical_bytes_whatever_the_files_times_and_modes(
    tmp_path: Path,
) -> None:
    first, second = tmp_path / "one", tmp_path / "two"
    _tree(first)
    _tree(second)
    for path in (p for p in second.rglob("*") if p.is_file()):
        os.utime(path, (1_900_000_000, 1_900_000_000))
        path.chmod(0o600)
    (first / "tool.sh").chmod(0o755)
    (second / "tool.sh").chmod(0o700)

    one = build_package([(first, ".")], tmp_path / "one.zip", extra_texts={"cfg.yaml": "x"})
    two = build_package([(second, ".")], tmp_path / "two.zip", extra_texts={"cfg.yaml": "x"})

    assert one.read_bytes() == two.read_bytes()


def test_build_package_pins_each_entrys_metadata_and_sorts_them(tmp_path: Path) -> None:
    _tree(tmp_path / "src")
    (tmp_path / "src" / "tool.sh").chmod(0o755)
    out = build_package(
        [(tmp_path / "src", ".")], tmp_path / "out.zip", extra_texts={"bajutsu.config.yaml": "x"}
    )

    with zipfile.ZipFile(out) as zf:
        infos = zf.infolist()
    assert [i.filename for i in infos] == [
        "bajutsu.config.yaml",
        "scenarios/a.yaml",
        "scenarios/b.yaml",
        "tool.sh",
    ]
    modes = {i.filename: stat.S_IMODE(i.external_attr >> 16) for i in infos}
    assert modes == {
        "bajutsu.config.yaml": 0o644,
        "scenarios/a.yaml": 0o644,
        "scenarios/b.yaml": 0o644,
        "tool.sh": 0o755,
    }
    for info in infos:
        assert info.date_time == (1980, 1, 1, 0, 0, 0)
        assert info.extra == b""
        assert info.compress_type == zipfile.ZIP_DEFLATED


def test_build_package_never_zips_an_earlier_archive_it_left_in_the_source(tmp_path: Path) -> None:
    # The walk now runs before the archive opens, so only an archive from an earlier build sits in
    # the tree; it must stay out, or every rebuild would nest the previous one.
    _tree(tmp_path / "src")
    out = tmp_path / "src" / "out.zip"
    first = build_package([(tmp_path / "src", ".")], out).read_bytes()
    second = build_package([(tmp_path / "src", ".")], out).read_bytes()
    assert first == second
    with zipfile.ZipFile(out) as zf:
        assert "out.zip" not in zf.namelist()
