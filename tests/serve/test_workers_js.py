"""How the Workers page sorts a worker's routing tokens (BE-0558).

`serve.pure.mjs` imports nothing, so node runs the shipped module itself.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bajutsu import serve as srv

_MODULE = Path(srv.__file__).parents[1] / "templates" / "serve.pure.mjs"


def _parse(*tokens: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "const m = await import(process.argv[1]);\n"
        f"console.log(JSON.stringify(m.parseCapabilities({json.dumps(list(tokens))})));"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, _MODULE.as_uri()],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def test_cap_and_setting_tokens_become_a_name_by_route_matrix() -> None:
    got = _parse(
        "cap:web:query",
        "cap:ios-simulator:query",
        "cap:ios-simulator:deviceControl.push",
        "setting:web:erase",
    )
    assert got["cap"] == {
        "routes": ["ios-simulator", "web"],
        "rows": [
            {"name": "deviceControl.push", "routes": ["ios-simulator"]},
            {"name": "query", "routes": ["ios-simulator", "web"]},
        ],
    }
    assert got["setting"] == {"routes": ["web"], "rows": [{"name": "erase", "routes": ["web"]}]}


def test_every_other_token_lists_under_its_axis_or_as_bare() -> None:
    got = _parse("platform:ios", "platform:web", "cap:routing", "ios18", "future-axis:a:b")
    assert got["axes"] == [
        ["platform", ["ios", "web"]],
        ["cap", ["routing"]],
        ["future-axis", ["a:b"]],
    ]
    assert got["bare"] == ["ios18"]
    assert got["cap"] == {"routes": [], "rows": []}


def test_a_token_naming_an_object_property_is_plain_text() -> None:
    got = _parse("__proto__:x", "constructor:web:y", "cap:web:__proto__")
    assert got["axes"] == [["__proto__", ["x"]], ["constructor", ["web:y"]]]
    assert got["cap"]["rows"] == [{"name": "__proto__", "routes": ["web"]}]
