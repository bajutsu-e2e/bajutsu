"""The removal ledger: every line outside the `maestro` package that names Maestro.

The `maestro` actuator is an experiment built to come out cleanly, so its coupling to the rest of the
tree is pinned here. The test scans `bajutsu/` for the word, case-insensitively, outside
`bajutsu/common/drivers/maestro/`, and fails when the lines found differ from `LEDGER`. A new
reference fails the gate until someone records it here on purpose. To remove the actuator, delete the
package, the `tests/test_maestro_*.py` modules, the documentation sections, and the lines below, then
run `make check`. A module that branches on the host actuator calls `host_actuator` and needs no
entry.
"""

from __future__ import annotations

import re
from pathlib import Path

PACKAGE = Path("bajutsu/common/drivers/maestro")
# The flow translator is a separate feature that names Maestro as its input, not an actuator. Its
# own files are skipped whole. `run/cli.py` is skipped by line, because an actuator reference added
# there must still fail until it is recorded in `LEDGER` on purpose.
TRANSLATOR = (Path("bajutsu/maestro"), Path("bajutsu/run/maestro_source.py"))
TRANSLATOR_CLI = Path("bajutsu/run/cli.py")
TRANSLATOR_LINE = re.compile(
    r"--maestro|maestro_source|MaestroRun|maestro_run_or_exit|_maestro_or_dump"
    r"|maestro_(?:dump|timeout|while_max)|params(?:\[|\.get\()\"maestro\""
    r"|\bmaestro(?:: |=)|maestro\.translate|A Maestro flow stands in|run a Maestro flow file"
    r"|Maestro's documented wait|flow_run|^\s*maestro,\s*$"
)

# (path, stripped line). Line numbers are left out so an unrelated edit above a line keeps it.
LEDGER: list[tuple[str, str]] = [
    ("bajutsu/common/backends.py", '_EXECUTABLE = {"adb": "adb", "maestro": "maestro"}'),
    ("bajutsu/common/backends.py", 'if actuator == "maestro":'),
    ("bajutsu/common/backends.py", "from bajutsu.common.drivers.maestro import MaestroDriver"),
    ("bajutsu/common/backends.py", "return MaestroDriver.CAPABILITIES"),
    ("bajutsu/common/backends.py", 'if actuator == "maestro":'),
    ("bajutsu/common/backends.py", "from bajutsu.common.drivers.maestro import MaestroDriver"),
    ("bajutsu/common/backends.py", "return MaestroDriver.HOST_OS"),
    ("bajutsu/common/backends.py", 'if actuator == "maestro":'),
    (
        "bajutsu/common/backends.py",
        "# Reads and acts through Maestro, so none of the resident channel's endpoints apply.",
    ),
    (
        "bajutsu/common/backends.py",
        "from bajutsu.common.drivers.maestro import make_maestro_driver",
    ),
    (
        "bajutsu/common/backends.py",
        'raise ValueError("maestro backend requires the target\'s package (subject.id)")',
    ),
    ("bajutsu/common/backends.py", "return make_maestro_driver(udid, package=package)"),
    ("bajutsu/common/opt_in_actuators.py", '"maestro": ("android", "adb"),'),
    ("bajutsu/common/platform_lifecycle/factories.py", 'if actuator == "maestro":'),
    (
        "bajutsu/common/platform_lifecycle/factories.py",
        "# The Android environment without the resident server, which would contend with Maestro's",
    ),
    (
        "bajutsu/common/platform_lifecycle/factories.py",
        "from bajutsu.common.drivers.maestro.environment import MaestroEnvironment",
    ),
    (
        "bajutsu/common/platform_lifecycle/factories.py",
        "return MaestroEnvironment(actuator, udid, provision=provision)",
    ),
    (
        "bajutsu/common/provisioning/requirements/_shared.py",
        "# `maestro` (an opt-in Android actuator) needs `adb` and the `maestro` CLI, which Maestro ships",
    ),
    (
        "bajutsu/common/provisioning/requirements/_shared.py",
        "# through its own tap: Homebrew's core `maestro` formula is an unrelated product. `fake` needs nothing.",
    ),
    ("bajutsu/common/provisioning/requirements/_shared.py", '"maestro": Requirement('),
    (
        "bajutsu/common/provisioning/requirements/_shared.py",
        'Tool("maestro", Brew("mobile-dev-inc/tap/maestro")),',
    ),
]


def _references() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for path in sorted(Path("bajutsu").rglob("*")):
        if (
            not path.is_file()
            or path.is_relative_to(PACKAGE)
            or any(path.is_relative_to(part) for part in TRANSLATOR)
            or "__pycache__" in path.parts
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # a binary asset holds no reference worth tracking
        found += [
            (str(path), line.strip())
            for line in text.splitlines()
            if "maestro" in line.lower()
            and not (path == TRANSLATOR_CLI and TRANSLATOR_LINE.search(line))
        ]
    return found


def test_maestro_references_outside_the_package_match_the_ledger() -> None:
    assert _references() == LEDGER
