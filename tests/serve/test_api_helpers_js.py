"""The one way the serve UI writes to the API, and the one way it escapes markup.

Node runs the shipped modules and functions against stubs; the classic report.js cannot import, so
its copy of `esc` is held equal to the module's.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR

_PURE = (TEMPLATES_DIR / "serve.pure.mjs").as_uri()


def _source(module: str) -> str:
    return (TEMPLATES_DIR / module).read_text(encoding="utf-8")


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


def _post(fetch: str) -> Any:
    helpers = "".join(
        found.group(0)
        for name in ("sendRequest", "sendJSON", "postJSON")
        if (
            found := re.search(
                rf"^(async )?function {name}\(.*?\n}}\n|^function {name}\(.*}}\n",
                _source("serve.core.mjs"),
                re.DOTALL | re.MULTILINE,
            )
        )
    )
    return _node(
        f"import {{writeResult}} from {json.dumps(_PURE)};\n"
        f"const fetch={fetch};\n{helpers}"
        "console.log(JSON.stringify(await postJSON('/api/x',{a:1})));"
    )


def _response(status: int, body: str) -> str:
    ok = "true" if status < 400 else "false"
    return f"async()=>({{ok:{ok},status:{status},json:async()=>({body})}})"


@pytest.mark.parametrize(
    ("fetch", "want"),
    [
        (_response(200, "{jobId:'1'}"), {"jobId": "1"}),
        (_response(200, "{refused:'no element'}"), {"refused": "no element"}),
        (_response(409, "{error:'busy',held:true}"), {"error": "busy", "held": True}),
        (_response(500, "{ok:false}"), {"ok": False, "error": "request failed (HTTP 500)"}),
        (
            "async()=>({ok:false,status:502,json:async()=>{throw new SyntaxError('html')}})",
            {"error": "request failed (HTTP 502)", "unreadable": True},
        ),
        (
            "async()=>({ok:true,status:200,json:async()=>{throw new SyntaxError('html')}})",
            {"error": "request failed (HTTP 200)", "unreadable": True},
        ),
        ("async()=>{throw new TypeError('offline')}", {"error": "request failed", "unsent": True}),
    ],
)
def test_a_write_resolves_with_an_error_whenever_it_did_not_succeed(
    fetch: str, want: dict[str, Any]
) -> None:
    assert _post(fetch) == want


def _esc_line(name: str) -> str:
    found = re.search(r"^ *function esc\(s\)\{.*\}$", _source(name), re.MULTILINE)
    assert found is not None
    return found.group(0).strip()


def test_the_report_escapes_with_the_same_definition_as_the_app() -> None:
    assert _esc_line("report.js") == _esc_line("serve.pure.mjs")


def test_only_the_shared_helpers_write_a_request_content_type() -> None:
    written = {
        path.name: path.read_text(encoding="utf-8").count("'Content-Type'")
        for path in TEMPLATES_DIR.glob("*js")
    }
    # core: the token POST (it must bypass the sign-in wrapper), sendJSON, postFile. report.js is a
    # classic script that can import nothing.
    assert {name: n for name, n in written.items() if n} == {"serve.core.mjs": 3, "report.js": 1}
