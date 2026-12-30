"""What the serve UI shows when a request it was waiting on fails.

The section modules need a DOM to import, so node runs the shipped function's own source against
stubs for the few names it reaches.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR


def _function(module: str, name: str) -> str:
    source = (TEMPLATES_DIR / module).read_text(encoding="utf-8")
    found = re.search(rf"^async function {name}\(.*?\n}}\n", source, re.DOTALL | re.MULTILINE)
    assert found is not None
    return found.group(0)


def _node(script: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    done = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


@pytest.mark.parametrize(
    ("fetch", "label"),
    [
        ("async()=>{throw new TypeError('offline')}", "Stop failed"),
        ("async()=>({ok:false,status:500})", "Stop failed"),
        ("async()=>({ok:false,status:404})", "Job not reachable"),
    ],
)
def test_a_cancel_that_does_not_land_restores_the_stop_button(fetch: str, label: str) -> None:
    got = _node(
        f"const fetch={fetch};\n"
        + _function("serve.core.mjs", "cancelJob")
        + "const stop={disabled:false,textContent:'Stop'};\n"
        "await cancelJob('j1',stop);\n"
        "console.log(JSON.stringify(stop));"
    )
    assert got == {"disabled": False, "textContent": label}


@pytest.mark.parametrize(
    "fetch",
    [
        "async()=>{throw new TypeError('offline')}",
        "async()=>({json:async()=>{throw new SyntaxError('not JSON')}})",
        "async()=>({json:async()=>({error:'not found'})})",
    ],
)
def test_an_authored_scenario_that_cannot_be_loaded_is_reported(fetch: str) -> None:
    got = _node(
        f"const fetch={fetch};\n"
        "const state={},els={};\n"
        "const $=s=>els[s]??={value:'',dataset:{}};\n"
        "const setStatus=(el,t,c)=>{el.textContent=t;el.className='status '+c};\n"
        + _function("serve.panels.mjs", "loadGenerated")
        + "await loadGenerated('scenarios/a.yaml');\n"
        "console.log(JSON.stringify($('#rec-status')));"
    )
    assert got["textContent"] == "authored, but the generated YAML could not be loaded"
    assert got["className"] == "status ng"


def test_a_loaded_scenario_leaves_the_run_status_alone() -> None:
    got = _node(
        "const fetch=async()=>({json:async()=>({yaml:'- name: s'})});\n"
        "const state={},els={};\n"
        "const $=s=>els[s]??={value:'',dataset:{}};\n"
        "const setStatus=(el,t)=>{el.textContent=t};\n"
        + _function("serve.panels.mjs", "loadGenerated")
        + "await loadGenerated('scenarios/a.yaml');\n"
        "console.log(JSON.stringify([$('#rec-status').textContent??null,$('#rec-yaml').value]));"
    )
    assert got == [None, "- name: s"]
