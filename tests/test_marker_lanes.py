"""Every marker-gated test file is named by a lane that runs it, or is listed as manual-only.

`pyproject.toml` deselects `web`, `ondevice`, `live`, `postgres` and `mcp_wire` from the default gate, so such a file runs
only where a workflow or Makefile names it. A file nobody names stays green everywhere while its
real-browser or real-device pin rots, so this test fails until the file is wired into a lane or
added to `MANUAL_ONLY` with the reason it is not.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKER = re.compile(r"pytest\.mark\.(?:web|ondevice|live|postgres|mcp_wire)\b")

# Files that no lane names, and why. A lane picking one up makes its entry stale (and fails below).
MANUAL_ONLY: dict[str, str] = {
    "test_alert_fixtures_ondevice.py": "captures the committed BE-0308 alert fixtures by hand on a Mac",
    "test_real_model_smoke.py": "billable live model call; opt in with `-m live`",
    "test_real_model_fixtures.py": "billable live model call; opt in with `-m live`",
    "test_real_model_triage_smoke.py": "billable live model call; opt in with `-m live`",
    "test_real_model_triage_fixtures.py": "billable live model call; opt in with `-m live`",
}

# Where a lane can name a test file: CI workflows and the Makefiles/scripts they call.
LANE_GLOBS = (
    ".github/**/*.yml",
    ".github/**/*.yaml",
    "Makefile",
    "scripts/**/*",
    "demos/**/Makefile",
    "demos/**/*.mk",
)


def _named(path: Path, lanes: str) -> bool:
    # A lane names the file, or selects its directory with the marker (serve-db.yml runs
    # `pytest tests/serve -m postgres`). `tests` itself is too broad to match on.
    rel = path.relative_to(ROOT)
    dirs = [str(d) for d in rel.parents if d not in (Path("tests"), Path())]
    # Match the directory as a whole path argument, on a lane line that also selects one of the
    # file's markers: a mention of a file under it, a `paths:` filter entry like `tests/serve/**`,
    # and a directory run under another `-m` all run nothing. Shell continuations are rejoined first,
    # since a long `pytest` command is wrapped at the backslash.
    markers = {
        m.group(0).rsplit(".", 1)[-1] for m in MARKER.finditer(path.read_text(encoding="utf-8"))
    }
    return path.name in lanes or any(
        re.search(rf"(?<![\w/]){re.escape(d)}(?![\w/])", line) and marker in line
        for line in re.sub(r"\\\n\s*", " ", lanes).splitlines()
        for d in dirs
        for marker in markers
    )


def _gated_files() -> list[Path]:
    return sorted(
        p
        for p in (ROOT / "tests").rglob("*.py")
        if p != Path(__file__).resolve() and MARKER.search(p.read_text(encoding="utf-8"))
    )


def _lane_text() -> str:
    chunks = [
        p.read_text(encoding="utf-8", errors="ignore")
        for pattern in LANE_GLOBS
        for p in ROOT.glob(pattern)
        if p.is_file()
    ]
    # A file named in prose runs nowhere: workflow headers name test files to explain them, so
    # drop comment lines and match only against what a lane actually invokes.
    return "\n".join(
        line for chunk in chunks for line in chunk.splitlines() if not line.lstrip().startswith("#")
    )


def test_every_marker_gated_file_is_run_by_a_lane() -> None:
    lanes = _lane_text()
    unnamed = [
        str(p.relative_to(ROOT))
        for p in _gated_files()
        if not _named(p, lanes) and p.name not in MANUAL_ONLY
    ]
    assert not unnamed, (
        "marker-gated test files that no workflow/Makefile names (add them to a lane, or to "
        f"MANUAL_ONLY with a reason): {unnamed}"
    )


def test_manual_only_entries_are_not_stale() -> None:
    lanes = _lane_text()
    gated = {p.name for p in _gated_files()}
    stale = [name for name in MANUAL_ONLY if name not in gated or name in lanes]
    assert not stale, f"MANUAL_ONLY entries that are gone or now run by a lane: {stale}"
