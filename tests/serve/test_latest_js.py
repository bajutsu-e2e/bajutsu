"""The guards that keep a slow earlier response from overwriting a newer one.

`serve.pure.mjs` imports nothing, so node runs the shipped module itself. The screens that use the
guards are driven in a browser by `test_stale_responses_web.py`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR


def _node(script: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    done = subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            "const m = await import(process.argv[1]);\n" + script,
            (TEMPLATES_DIR / "serve.pure.mjs").as_uri(),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def test_latest_holds_only_for_the_newest_turn_of_its_own_guard() -> None:
    got = _node(
        "const one = m.latest(), two = m.latest();\n"
        "const a = one(), other = two(), b = one();\n"
        "console.log(JSON.stringify([a(), b(), other()]));"
    )
    assert got == [False, True, True]


def test_a_sequence_draws_in_request_order_and_never_backwards() -> None:
    got = _node(
        "const turn = m.sequence();\n"
        "const first = turn(), second = turn(), third = turn();\n"
        # The first answer is drawn although two later requests are out; once the third has drawn,
        # the second is stale.
        "console.log(JSON.stringify([first(), third(), second()]));"
    )
    assert got == [True, True, False]
