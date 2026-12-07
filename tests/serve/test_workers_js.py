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


def _node(expression: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = f"const m = await import(process.argv[1]);\nconsole.log(JSON.stringify({expression}));"
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, _MODULE.as_uri()],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def _parse(*tokens: str) -> Any:
    return _node(f"m.parseCapabilities({json.dumps(list(tokens))})")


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


def test_a_dotted_name_sits_under_its_prefix_after_the_plain_names() -> None:
    rows = [
        {"name": "deviceControl.permissions.camera", "routes": ["web"]},
        {"name": "query", "routes": ["web"]},
    ]
    assert _node(f"m.capabilityRows({json.dumps(rows)})") == [
        {"head": "", "members": [{"label": "query", "routes": ["web"]}]},
        {"head": "deviceControl", "members": [{"label": "permissions.camera", "routes": ["web"]}]},
    ]


def test_no_unheaded_group_when_every_name_is_dotted() -> None:
    rows = [{"name": "pressKey.Enter", "routes": ["web"]}]
    assert [g["head"] for g in _node(f"m.capabilityRows({json.dumps(rows)})")] == ["pressKey"]


def test_known_axes_fill_named_sections_and_the_rest_go_to_other() -> None:
    tokens = json.dumps(["platform:ios", "ios18", "host:darwin", "future-axis:x"])
    got = _node(f"m.sectionAxes(m.parseCapabilities({tokens}))")
    named = {s["title"]: [e[:2] for e in s["entries"]] for s in got["sections"]}
    assert named == {
        "Runs on": [["Platforms", ["ios"]], ["Device families", ["ios18"]]],
        "Machine": [["Host OS", ["darwin"]]],
    }
    assert got["other"] == [["future-axis", ["x"]]]
