"""report.js parses as a classic script, and keeps the classic-script contract (BE-0560 unit 6).

``make lint-js`` runs ``node --check`` only over the ``serve.*.mjs`` modules and the roadmap
dashboard script; report.js is a template those globs never reach, so nothing else syntax-checks
the file the report page and the serve embed inline. report.js is written in the app modules'
ES style but executes as a classic script in both hosts, so it must stay free of module syntax:
no import/export, no top-level await, and no `var` left from its ES5 form.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR

_REPORT_JS = TEMPLATES_DIR / "report.js"


def test_report_js_parses_as_a_classic_script() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    done = subprocess.run(
        [node, "--check", str(_REPORT_JS)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_report_js_stays_a_self_contained_classic_script() -> None:
    src = _REPORT_JS.read_text(encoding="utf-8")
    # The header states why: both hosts inline the file as a classic <script>.
    assert "CLASSIC <script>" in src
    assert not re.search(r"^\s*(?:import|export)\b", src, flags=re.MULTILINE)
    assert not re.search(r"\bvar\s", src)


def test_every_global_listener_in_report_js_is_abortable() -> None:
    # The serve embed redraws a report many times in one document, so a listener on `document` or
    # `window` without the signal outlives its report.
    src = _REPORT_JS.read_text(encoding="utf-8")
    calls = re.findall(r"\b(?:document|window)\.addEventListener\(", src)
    assert calls
    assert src.count("{signal: SIGNAL}") == len(calls)
