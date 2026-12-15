"""Every module imports on a base install, apart from the ones that are an extra's own code.

The gate's environment carries every extra, so a top-level `import` of an optional package passes
there and fails only for a user who ran a plain `pip install bajutsu`. This imports each module in a
child interpreter that refuses the optional packages, which is that user's environment as far as
imports go.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent

# The import name of each optional distribution, where it differs from the distribution's name.
_IMPORT_NAMES = {
    "pillow": "PIL",
    "psycopg": "psycopg",
    "google-cloud-storage": "google.cloud",
}

# Modules that are an extra's own implementation: each is reached only once its extra is asked for
# (`bajutsu mcp`, a `visual` assertion), and that path reports the missing extra by name.
_NEEDS_AN_EXTRA = {
    "bajutsu.mcp.resources": "fastmcp",
    "bajutsu.mcp.tools": "fastmcp",
    "bajutsu.common.evidence.visual": "PIL",
}

_CHILD = """
import importlib, importlib.abc, pkgutil, sys

BLOCKED = set({blocked!r})

class Refuse(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name in BLOCKED or any(name.startswith(b + ".") for b in BLOCKED):
            raise ModuleNotFoundError(f"No module named {{name!r}}", name=name)
        return None

sys.meta_path.insert(0, Refuse())
import bajutsu

for info in pkgutil.walk_packages(bajutsu.__path__, "bajutsu."):
    try:
        importlib.import_module(info.name)
    except ModuleNotFoundError as exc:
        print(f"{{info.name}}\\t{{exc.name}}")
"""


def _distribution(requirement: str) -> str:
    """The distribution a requirement string names, without its extras or version bounds."""
    for stop in "[<>=!~; ":
        requirement = requirement.split(stop, 1)[0]
    return requirement.strip().lower()


def _optional_imports() -> set[str]:
    """The import names of the packages only an extra installs."""
    project = tomllib.loads((_ROOT / "pyproject.toml").read_text())["project"]
    base = {_distribution(r) for r in project["dependencies"]}
    optional = (
        {_distribution(r) for extra in project["optional-dependencies"].values() for r in extra}
        - base
        - {"bajutsu"}
    )
    names = {name: _IMPORT_NAMES.get(name, name.replace("-", "_")) for name in optional}
    # A distribution installed here whose import name resolves to nothing is one whose import name
    # differs from its own: blocked under a name no module asks for, it would leave that extra
    # untested with nothing to say so. One that is not installed (the `web` and `docs` extras stay
    # out of the gate's environment) cannot be checked this way.
    unmapped = sorted(
        dist
        for dist, name in names.items()
        if _installed(dist) and importlib.util.find_spec(name.split(".")[0]) is None
    )
    assert not unmapped, f"map these to their import name in _IMPORT_NAMES: {unmapped}"
    return set(names.values())


def _installed(distribution: str) -> bool:
    try:
        importlib.metadata.distribution(distribution)
    except importlib.metadata.PackageNotFoundError:
        return False
    return True


def _failures(blocked: set[str]) -> dict[str, str]:
    """Each module that fails to import with `blocked` refused, and the package it asked for."""
    result = subprocess.run(
        [sys.executable, "-c", _CHILD.format(blocked=sorted(blocked))],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return dict(line.split("\t") for line in result.stdout.splitlines())


def test_only_an_extras_own_modules_need_an_optional_package() -> None:
    optional = _optional_imports()
    # The extras this test was written against; a rename there must not empty the block list.
    assert {"anthropic", "playwright", "PIL", "fastmcp", "boto3"} <= optional

    failures = _failures(optional)

    unexpected = {m: pkg for m, pkg in failures.items() if m not in _NEEDS_AN_EXTRA}
    assert not unexpected, (
        f"these modules import an optional package at module load: {unexpected}. "
        "Import it inside the function that needs it, so a base install can still load the module."
    )
    # An entry that imports cleanly is a stale exemption, which would hide the next regression there.
    assert failures == _NEEDS_AN_EXTRA
