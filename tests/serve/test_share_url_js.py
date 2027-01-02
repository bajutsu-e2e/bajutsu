"""The share URL's reading, writing, and carrying across a sign-in (BE-0544).

`serve.share.mjs` imports nothing, so node runs the shipped module itself.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bajutsu import serve as srv

_MODULE = Path(srv.__file__).parents[1] / "templates" / "serve.share.mjs"

# A Web Storage stand-in, and a way to name it that throws as a blocked sessionStorage does.
_PRELUDE = """
const m = await import(process.argv[1]);
const store = () => {
  const d = new Map();
  const s = {getItem: k => d.has(k) ? d.get(k) : null, setItem: (k, v) => d.set(k, v),
             removeItem: k => d.delete(k)};
  return () => s;
};
const blocked = () => { throw new Error('SecurityError'); };
"""


def _node(expression: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = f"{_PRELUDE}\nconsole.log(JSON.stringify({expression}));"
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, _MODULE.as_uri()],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def test_a_url_round_trips_through_the_parser() -> None:
    url = _node(
        "m.shareUrl('https://h.test', {run: 'r1', scenario: 'webkit/00-決済', step: 'main-3', org: 'acme'})"
    )
    assert url.startswith("https://h.test/?tab=evidence&run=r1&")
    assert _node(f"m.parseShareQuery(new URL({json.dumps(url)}).search)") == {
        "run": "r1",
        "scenario": "webkit/00-決済",
        "step": "main-3",
        "org": "acme",
        "compare": None,
        "collection": None,
    }


def test_a_comparison_link_names_its_second_run() -> None:
    query = _node("m.shareQuery({run: 'r1', compare: 'r2'})")
    assert query == "?tab=evidence&run=r1&compare=r2"
    assert _node(f"m.parseShareQuery({json.dumps(query)})")["compare"] == "r2"
    # The second run is fetched by id, so one that is no run id is dropped, not followed.
    assert _node("m.parseShareQuery('?tab=evidence&run=r1&compare=../x')")["compare"] is None


def test_a_step_without_a_scenario_is_dropped() -> None:
    assert _node("m.shareQuery({run: 'r1', step: 'main-0'})") == "?tab=evidence&run=r1"
    assert _node("m.parseShareQuery('?tab=evidence&run=r1&step=main-0')")["step"] is None


@pytest.mark.parametrize(
    "search",
    ["", "?tab=evidence", "?run=r1", "?tab=history&run=r1", "?tab=evidence&run=..%2Fapi"],
)
def test_a_query_that_names_no_run_is_not_a_link(search: str) -> None:
    assert _node(f"m.parseShareQuery({json.dumps(search)})") is None


def test_the_query_is_restored_once_after_a_sign_in() -> None:
    assert _node(
        "(() => { const s = store(); m.stashReturnQuery(s, '?tab=evidence&run=r1');"
        " const at = {pathname: '/', search: ''};"
        " return [m.takeReturnQuery(s, at), m.takeReturnQuery(s, at)]; })()"
    ) == ["?tab=evidence&run=r1", None]


@pytest.mark.parametrize(
    ("stored", "at"),
    [
        ("https://evil.example/", "{pathname: '/', search: ''}"),  # not a query string
        ("?tab=evidence&run=r1", "{pathname: '/', search: '?tab=history'}"),  # a newer destination
        ("?tab=evidence&run=r1", "{pathname: '/index.html', search: ''}"),
        ("", "{pathname: '/', search: ''}"),
    ],
)
def test_nothing_else_is_restored(stored: str, at: str) -> None:
    assert (
        _node(
            f"(() => {{ const s = store(); m.stashReturnQuery(s, {json.dumps(stored)});"
            f" return m.takeReturnQuery(s, {at}); }})()"
        )
        is None
    )


def test_blocked_storage_does_not_stop_the_sign_in() -> None:
    assert (
        _node(
            "(m.stashReturnQuery(blocked, '?a=1'),"
            " m.takeReturnQuery(blocked, {pathname: '/', search: ''}))"
        )
        is None
    )


def test_a_run_set_link_names_its_group() -> None:
    assert _node("m.parseGroupQuery('?tab=history&group=0f3a9c')") == "0f3a9c"


@pytest.mark.parametrize(
    "search",
    ["", "?group=g1", "?tab=evidence&group=g1", "?tab=history&group=..%2Fapi", "?tab=history"],
)
def test_a_query_that_names_no_group_is_not_a_run_set_link(search: str) -> None:
    assert _node(f"m.parseGroupQuery({json.dumps(search)})") is None


def test_a_settings_or_admin_address_names_its_screen_and_section() -> None:
    query = _node("m.screenQuery('settings', 'ai')")
    assert query == "?tab=settings&section=ai"
    assert _node(f"m.parseScreenQuery({json.dumps(query)})") == {
        "screen": "settings",
        "section": "ai",
    }
    assert _node("m.parseScreenQuery('?tab=admin&section=design')") == {
        "screen": "admin",
        "section": "design",
    }
    # No section, or one that is no section id, leaves the screen to open its first entry.
    assert _node("m.parseScreenQuery('?tab=admin')") == {"screen": "admin", "section": None}
    assert _node("m.parseScreenQuery('?tab=settings&section=%3Cscript%3E')")["section"] is None
    assert _node("m.screenQuery('admin', null)") == "?tab=admin"


@pytest.mark.parametrize("search", ["", "?tab=evidence&run=r1", "?tab=orgs", "?section=ai"])
def test_a_query_that_names_neither_screen_is_not_a_screen_address(search: str) -> None:
    assert _node(f"m.parseScreenQuery({json.dumps(search)})") is None


@pytest.mark.parametrize(
    ("view", "kwargs", "tab"),
    [
        pytest.param("replay", "", "run", id="replay"),
        pytest.param("crawl", "", "run", id="crawl"),
        pytest.param("coverage", "", "insights", id="coverage"),
        pytest.param("trash", "", "trash", id="trash"),
        pytest.param("authoring", "{mode: 'edit'}", "authoring", id="authoring"),
    ],
)
def test_a_daily_view_address_round_trips_through_the_parser(
    view: str, kwargs: str, tab: str
) -> None:
    query = _node(f"m.viewQuery('{view}', {kwargs or '{}'})")
    parsed = _node(f"m.parseViewQuery({json.dumps(query)})")
    assert parsed["tab"] == tab
    assert parsed["view"] == view


def test_a_run_and_an_insights_address_name_their_section() -> None:
    assert _node("m.parseViewQuery('?tab=run&section=record')")["view"] == "record"
    assert _node("m.parseViewQuery('?tab=insights&section=usage')")["view"] == "usage"
    assert _node("m.parseViewQuery('?tab=authoring&mode=enrich')")["mode"] == "enrich"
    assert _node("m.parseViewQuery('?tab=evidence&kind=crawls')")["kind"] == "crawls"


@pytest.mark.parametrize(
    "search",
    ["", "?tab=settings", "?tab=nowhere", "?section=usage"],
)
def test_a_query_that_names_no_daily_view_is_not_one(search: str) -> None:
    assert _node(f"m.parseViewQuery({json.dumps(search)})") is None


def test_an_unknown_section_or_mode_names_no_leaf() -> None:
    assert _node("m.parseViewQuery('?tab=run&section=bogus')")["view"] is None
    assert _node("m.parseViewQuery('?tab=authoring&mode=bogus')")["mode"] is None


def test_a_collection_address_round_trips_and_carries_no_run() -> None:
    query = _node("m.collectionQuery({slug: 'release-1', org: 'acme'})")
    assert query == "?tab=evidence&collection=release-1&org=acme"
    assert _node(f"m.parseCollectionQuery({json.dumps(query)})") == {
        "slug": "release-1",
        "org": "acme",
    }
    assert _node("m.collectionUrl('https://h.test', {slug: 'a'})") == (
        "https://h.test/?tab=evidence&collection=a"
    )


def test_a_slug_that_is_not_one_opens_no_collection() -> None:
    for slug in ("Bad", "a/b", "..", "-x"):
        assert _node(f"m.parseCollectionQuery('?tab=evidence&collection={slug}')") is None
    assert _node("m.parseCollectionQuery('?tab=history&collection=a')") is None


def test_a_members_address_keeps_its_collection_and_opens_the_run_not_the_page() -> None:
    link = "?tab=evidence&run=r1&collection=rel"
    assert _node(f"m.parseCollectionQuery({json.dumps(link)})") is None
    assert _node(f"m.parseShareQuery({json.dumps(link)})")["collection"] == "rel"
    assert _node("m.shareQuery({run: 'r1', collection: 'rel', org: 'acme'})") == (
        "?tab=evidence&run=r1&collection=rel&org=acme"
    )
    assert _node("m.parseShareQuery('?tab=evidence&run=r1&collection=Bad')")["collection"] is None
