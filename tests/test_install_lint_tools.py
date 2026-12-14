"""Tests for scripts/install-lint-tools.sh.

The script installs the two gate tools uv cannot provide. Its Linux branches never run on the macOS
machines that develop it, so these tests drive the real script against a fake `uname`, `curl`,
`tar`, and `sha256sum` on a restricted PATH, and assert the paths a developer would otherwise only
find in a cloud session: the architecture pick, the loud failure when the install directory is off
PATH, and the refusal on an unsupported host. A last test holds the x86_64 pins equal to CI's.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "install-lint-tools.sh"
CI = ROOT / ".github" / "workflows" / "ci.yml"

_FAKE_UNAME = """#!/bin/bash
case "$1" in
-s) echo "$FAKE_OS" ;;
-m) echo "$FAKE_ARCH" ;;
esac
"""
_FAKE_CURL = """#!/bin/bash
out=""
while [ $# -gt 0 ]; do
	[ "$1" = "-o" ] && out="$2"
	url="$1"
	shift
done
echo "$url" >>"$FAKE_LOG"
case "$url" in
*download-actionlint.bash) printf '#!/bin/bash\\ntouch actionlint\\n' >"$out" ;;
*) : >"$out" ;;
esac
"""
_FAKE_TAR = """#!/bin/bash
while [ $# -gt 0 ]; do
	[ "$1" = "-C" ] && dir="$2"
	shift
done
touch "$dir/gitleaks"
"""
_FAKE_SHA = "#!/bin/bash\ncat >/dev/null\n"


def _bin_dir(tmp_path: Path, **tools: str) -> Path:
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    for name, body in tools.items():
        tool = bin_dir / name
        tool.write_text(body, encoding="utf-8")
        tool.chmod(0o755)
    return bin_dir


def _run(
    tmp_path: Path, bin_dir: Path, *, os_name: str, arch: str, extra_path: str = ""
) -> tuple[subprocess.CompletedProcess[str], Path]:
    log = tmp_path / "curl.log"
    install = tmp_path / "installed"
    path = os.pathsep.join(p for p in (str(bin_dir), extra_path, "/usr/bin", "/bin") if p)
    env = {
        "PATH": path,
        "HOME": str(tmp_path),
        "FAKE_OS": os_name,
        "FAKE_ARCH": arch,
        "FAKE_LOG": str(log),
        "LINT_TOOLS_DIR": str(install),
    }
    proc = subprocess.run(
        ["bash", str(SCRIPT)], env=env, capture_output=True, text=True, check=False
    )
    return proc, log


@pytest.mark.parametrize(
    ("os_name", "extra_tools"),
    [("Linux", []), ("Darwin", ["swiftlint"])],
)
def test_noop_when_every_tool_is_present(
    tmp_path: Path, os_name: str, extra_tools: list[str]
) -> None:
    present = dict.fromkeys(["gitleaks", "actionlint", *extra_tools], "#!/bin/bash\n")
    bin_dir = _bin_dir(tmp_path, uname=_FAKE_UNAME, **present)
    proc, _ = _run(tmp_path, bin_dir, os_name=os_name, arch="x86_64")
    assert proc.returncode == 0
    assert "already installed" in proc.stderr


def test_unsupported_linux_arch_fails(tmp_path: Path) -> None:
    bin_dir = _bin_dir(tmp_path, uname=_FAKE_UNAME)
    proc, _ = _run(tmp_path, bin_dir, os_name="Linux", arch="riscv64")
    assert proc.returncode == 1
    assert "riscv64" in proc.stderr


def test_macos_without_homebrew_fails(tmp_path: Path) -> None:
    bin_dir = _bin_dir(tmp_path, uname=_FAKE_UNAME)
    proc, _ = _run(tmp_path, bin_dir, os_name="Darwin", arch="arm64")
    assert proc.returncode == 1
    assert "Homebrew" in proc.stderr


@pytest.mark.parametrize(
    ("arch", "asset"),
    [("x86_64", "linux_x64"), ("aarch64", "linux_arm64")],
)
def test_linux_install_picks_the_matching_release(tmp_path: Path, arch: str, asset: str) -> None:
    bin_dir = _bin_dir(
        tmp_path,
        uname=_FAKE_UNAME,
        curl=_FAKE_CURL,
        tar=_FAKE_TAR,
        sha256sum=_FAKE_SHA,
    )
    proc, log = _run(
        tmp_path, bin_dir, os_name="Linux", arch=arch, extra_path=str(tmp_path / "installed")
    )
    assert proc.returncode == 0, proc.stderr
    assert asset in log.read_text(encoding="utf-8")
    assert (tmp_path / "installed" / "gitleaks").exists()
    assert (tmp_path / "installed" / "actionlint").exists()


def test_install_dir_off_path_fails_loudly(tmp_path: Path) -> None:
    bin_dir = _bin_dir(
        tmp_path,
        uname=_FAKE_UNAME,
        curl=_FAKE_CURL,
        tar=_FAKE_TAR,
        sha256sum=_FAKE_SHA,
    )
    proc, _ = _run(tmp_path, bin_dir, os_name="Linux", arch="x86_64")
    assert proc.returncode == 1
    assert "not on PATH" in proc.stderr


def _pin(text: str, name: str) -> str:
    match = re.search(rf'^{name}="([^"]+)"', text, re.MULTILINE)
    assert match, f"{name} missing from install-lint-tools.sh"
    return match.group(1)


@pytest.mark.parametrize(
    "name",
    [
        "GITLEAKS_VERSION",
        "GITLEAKS_SHA256_X64",
        "ACTIONLINT_VERSION",
        "ACTIONLINT_INSTALLER_SHA",
        "ACTIONLINT_SHA256_X64",
    ],
)
def test_x86_64_pins_match_ci(name: str) -> None:
    """A one-sided bump would make local `make check` and the CI gate run different tools."""
    value = _pin(SCRIPT.read_text(encoding="utf-8"), name)
    assert value in CI.read_text(encoding="utf-8")
