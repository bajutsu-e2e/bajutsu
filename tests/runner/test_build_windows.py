"""How `subject.build` starts on native Windows: the logic on any host, and the spawn on Windows."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from bajutsu.common.runner import build
from bajutsu.common.runner.build import BuildError, build_app


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Fake native Windows and record the argv the build would spawn."""
    argvs: list[list[str]] = []

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        argvs.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(build, "is_native_windows", lambda: True)
    # A real Windows host would resolve `cmd` from its own PATH.
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(subprocess, "run", run)
    return argvs


def _build(command: str, cwd: Path = Path("C:/proj")) -> None:
    build_app(command, None, cwd=cwd, force=True)


@pytest.mark.parametrize(
    "program",
    [".\\tool.bat", "./tool.bat", "tools\\..\\tool.bat"],
)
def test_a_relative_program_resolves_against_the_config_directory(
    spawned: list[list[str]], program: str
) -> None:
    _build(f"{program} assembleDebug")
    assert spawned == [["C:\\proj\\tool.bat", "assembleDebug"]]


def test_an_absolute_program_is_kept(spawned: list[list[str]]) -> None:
    _build("D:\\sdk\\tool.exe")
    assert spawned == [["D:\\sdk\\tool.exe"]]


def test_backslashes_in_arguments_survive(spawned: list[list[str]]) -> None:
    _build("cmd /c .\\tool.bat")
    assert spawned == [["cmd", "/c", ".\\tool.bat"]]


@pytest.mark.parametrize("quote", ["'", '"'])
def test_a_quoted_argument_stays_one_argument(spawned: list[list[str]], quote: str) -> None:
    _build(f"cmd -o {quote}C:\\Program Files\\out\\{quote} # ''")
    assert spawned == [["cmd", "-o", "C:\\Program Files\\out\\", "#", ""]]


def test_an_unclosed_quote_fails_cleanly(spawned: list[list[str]]) -> None:
    with pytest.raises(BuildError, match="not valid shell syntax"):
        _build('tool "unclosed')
    assert spawned == []


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["tool.bat"], "tool.bat"),
        (["tool.cmd"], "tool.cmd"),
        (["tool.exe", "tool.bat"], "tool.exe"),
        ([], None),
    ],
)
def test_a_bare_name_is_looked_up_on_the_childs_path(
    spawned: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    files: list[str],
    expected: str | None,
) -> None:
    for name in files:
        (tmp_path / name).touch()
    # The relative entry would resolve from the parent's directory, so it is never searched.
    monkeypatch.setenv("PATH", "." + os.pathsep + str(tmp_path))
    _build("tool build")
    program = str(tmp_path / expected) if expected else "tool"
    assert spawned == [[program, "build"]]


def test_a_bare_name_with_a_suffix_is_left_to_windows(spawned: list[list[str]]) -> None:
    _build("gradlew.bat build")
    assert spawned == [["gradlew.bat", "build"]]


@pytest.mark.parametrize("windows", [True, False])
def test_an_empty_command_fails_cleanly(
    spawned: list[list[str]], monkeypatch: pytest.MonkeyPatch, windows: bool
) -> None:
    monkeypatch.setattr(build, "is_native_windows", lambda: windows)
    with pytest.raises(BuildError, match="is empty"):
        _build("  ")
    assert spawned == []


def test_a_quoted_path_entry_is_searched(
    spawned: list[list[str]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "tool.bat").touch()
    monkeypatch.setenv("PATH", f'"{tmp_path}"')
    _build("tool")
    assert spawned == [[str(tmp_path / "tool.bat")]]


@pytest.mark.skipif(sys.platform != "win32", reason="spawns a batch file through CreateProcess")
@pytest.mark.parametrize(
    "program",
    [".\\tool.bat", "./tool.bat", "cmd /c .\\tool.bat", "onpath", '".\\with space\\tool.bat"'],
)
def test_windows_starts_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, program: str
) -> None:
    script = '@echo off\necho %~1> "%~dp0ran"\n'  # text mode writes CRLF on Windows
    for directory in (tmp_path, tmp_path / "with space", tmp_path / "bin"):
        directory.mkdir(exist_ok=True)
        (directory / "tool.bat").write_text(script)
    (tmp_path / "bin" / "onpath.cmd").write_text(script)
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    build_app(f'{program} "a b"', None, cwd=tmp_path, force=True)
    ran_in = {"onpath": "bin", '".\\with space\\tool.bat"': "with space"}.get(program, ".")
    ran = list(tmp_path.rglob("ran"))
    assert [p.relative_to(tmp_path).parent.as_posix() for p in ran] == [ran_in]
    assert [p.read_text().strip() for p in ran] == ["a b"]
