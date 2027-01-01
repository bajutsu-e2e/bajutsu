"""The Evidence view's middle pane shows the run report or a collection's page, never both (#3249).

Both are `.evbody` elements, switched by the `hidden` attribute. An author `display` outranks the
browser's `[hidden]` rule, so the stylesheet has to restate it. Only a browser can observe the
layout, so this pins the declaration the fix rests on.
"""

from __future__ import annotations

import re
from pathlib import Path

import bajutsu

_TEMPLATES = Path(bajutsu.__file__).parent / "templates"


def test_a_hidden_middle_pane_body_takes_no_space() -> None:
    css = (_TEMPLATES / "serve.views.css").read_text(encoding="utf-8")
    shell = (_TEMPLATES / "serve.html.j2").read_text(encoding="utf-8")
    for element_id in ("ev-report", "ev-collection"):
        tag = re.search(rf'<div[^>]*\bid="{element_id}"[^>]*>', shell)
        assert tag and re.search(r'\bclass="[^"]*\bevbody\b', tag.group())
    assert re.search(r"(?m)^\.evbody\[hidden\]\s*\{\s*display\s*:\s*none\s*[;}]", css)


def test_the_crawl_paths_close_an_open_collection_page() -> None:
    """Crawls draw into `#ev-report`, which an open collection page leaves hidden."""
    evidence = (_TEMPLATES / "serve.evidence.mjs").read_text(encoding="utf-8")
    close = r"\s*hook\('closeCollectionPage'\)\(\);"
    assert re.search(r"async function openCrawl\(r\)\{" + close, evidence)
    # The Runs and Crawls tabs go through showList.
    assert "pushAddress(()=>showList(b.dataset.kind));" in evidence
    assert re.search(r"function showList\(kind\)\{" + close, evidence)
