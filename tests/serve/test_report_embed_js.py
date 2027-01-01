"""The transforms the serve UI applies to a report it embeds in a shadow root."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR

_PURE = (TEMPLATES_DIR / "serve.pure.mjs").as_uri()


def _pure(expression: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = f"import * as m from {json.dumps(_PURE)};console.log(JSON.stringify({expression}));"
    done = subprocess.run(
        [node, "--input-type=module", "-e", script], capture_output=True, text=True, check=True
    )
    return json.loads(done.stdout)


def test_only_relative_asset_urls_resolve_against_the_run() -> None:
    html = (
        '<img src="a/b.png"><a href="#x">x</a><a href="/y">y</a>'
        '<a href="https://example.com/z">z</a><video poster="p.png">'
    )
    got = _pure(f"m.resolveAssetURLs({json.dumps(html)},'/runs/r1/')")
    assert got == html.replace('"a/b.png"', '"/runs/r1/a/b.png"').replace(
        '"p.png"', '"/runs/r1/p.png"'
    )


def test_the_dark_media_query_follows_the_given_query() -> None:
    got = _pure("m.followAppearance('@media (prefers-color-scheme: dark){a{}}','not all')")
    assert got == "@media not all{a{}}"


@pytest.mark.parametrize("name", ["report.css", "_report_base.css"])
def test_every_document_level_rule_also_names_the_shadow_host(name: str) -> None:
    # A shadow root has no `:root` or `body`, and one `:host` elsewhere in the file stops the rewrite.
    css = re.sub(r"/\*.*?\*/", "", (TEMPLATES_DIR / name).read_text(encoding="utf-8"), flags=re.S)
    selectors = [found.strip() for found in re.findall(r"([^{};]+)\{", css)]
    document_level = [s for s in selectors if re.search(r"(^|,)\s*(:root|body)(?![\w-])", s)]

    assert document_level
    assert [s for s in document_level if ":host" not in s] == []


@pytest.mark.parametrize("name", ["report.css", "_report_base.css"])
@pytest.mark.parametrize("embed", ["true", "false"])
def test_current_report_css_needs_no_rewrite(name: str, embed: str) -> None:
    css = (TEMPLATES_DIR / name).read_text(encoding="utf-8")
    assert _pure(f"m.legacyShadowCSS({json.dumps(css)},{embed})") == css


def test_a_stored_report_without_host_selectors_is_retargeted() -> None:
    css = ":root{--bg:#fff}\nbody{margin:0}\n.body{padding:0}"
    assert _pure(f"m.legacyShadowCSS({json.dumps(css)},false)") == (
        ":host{--bg:#fff}\n:host{margin:0}\n.body{padding:0}"
    )
    assert _pure(f"m.legacyShadowCSS({json.dumps(css)},true)") == (
        "\n:host{margin:0}\n.body{padding:0}"
    )
