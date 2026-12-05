"""The serve Web UI's layout file: its schema, its names, and how it renders (BE-XXXX).

The schema is checked in Python. The registries (components, icons, predicates, actions) are
JavaScript, so a Node.js script imports `serve.layout.mjs` itself and prints what it holds; this
compares that with the file and with the Python mirrors.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from typing import Any

import pytest

from bajutsu.serve import layout as lay
from bajutsu.serve._paths import TEMPLATES_DIR

_MJS = TEMPLATES_DIR / "serve.layout.mjs"


def _node(expression: str, layout: dict[str, Any] | None = None) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "const m = await import(process.argv[1]);"
        "const layout = JSON.parse(process.argv[2]);"
        f"console.log(JSON.stringify({expression}));"
    )
    done = subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            script,
            _MJS.as_uri(),
            json.dumps(layout or lay.load_layout()),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def render_screen(screen_id: str) -> str:
    """The HTML the browser builds for one screen (shared with the page tests)."""
    html: str = _node(f"m.renderScreen(layout.screens.find(s => s.id === {json.dumps(screen_id)}))")
    return html


def test_the_shipped_file_is_valid() -> None:
    assert [s["id"] for s in lay.load_layout()["screens"]] == ["settings", "admin", "insights"]


def test_layout_json_is_safe_inside_a_script_element() -> None:
    assert "<" not in lay.layout_json()


def _mutated(change: Any) -> dict[str, Any]:
    data = copy.deepcopy(lay.load_layout())
    change(data)
    return data


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda d: d["screens"][0]["sections"][2]["groups"][0]["children"][0].update(use="nope"),
            "unknown component",
        ),
        (lambda d: d["screens"][0]["sections"][0].update(icon="nope"), "unknown icon"),
        (lambda d: d["screens"][0]["sections"][0].update(when="nope"), "unknown predicate"),
        (lambda d: d["screens"][0]["sections"][0].update(groups=[]), "exactly one of"),
        (
            lambda d: d["screens"][0]["sections"][2]["groups"].append({"use": "hint"}),
            "component never sits",
        ),
        (lambda d: d["screens"][0]["sections"][0].update(extra=1), "unknown key"),
        (lambda d: d["screens"][0]["sections"][0].update(slot="setpanel-config"), "legacy:<id>"),
        (lambda d: d["screens"][1].update(id="settings"), "duplicate"),
        (
            lambda d: d["screens"][0]["sections"][2]["groups"][0]["children"][2].update(
                testid="settings.scnsecrets-empty"
            ),
            "duplicate testid",
        ),
    ],
)
def test_a_malformed_layout_is_refused(change: Any, message: str) -> None:
    with pytest.raises(lay.LayoutError, match=message):
        lay.validate(_mutated(change))


def test_groups_nest_one_level_only() -> None:
    def nest(d: dict[str, Any]) -> None:
        inner = {"id": "b", "children": [{"id": "c", "children": [{"id": "d", "children": []}]}]}
        d["screens"][0]["sections"][2]["groups"][0]["children"].append(inner)

    with pytest.raises(lay.LayoutError, match="one level"):
        lay.validate(_mutated(nest))


def test_python_mirrors_equal_the_browser_registries() -> None:
    held = _node(
        "{use: Object.keys(m.COMPONENTS), icons: Object.keys(m.ICONS), when: Object.keys(m.PREDICATES)}"
    )
    assert set(held["use"]) == lay.COMPONENTS
    assert set(held["icons"]) == lay.ICONS
    assert set(held["when"]) == lay.PREDICATES


def test_every_name_in_the_file_is_registered_and_every_action_is_used() -> None:
    used = _node(
        "(() => { const u = m.namesUsed(layout); return Object.fromEntries(Object.entries(u).map(([k, v]) => [k, [...v]])); })()"
    )
    held = _node(
        "{use: Object.keys(m.COMPONENTS), icons: Object.keys(m.ICONS), when: Object.keys(m.PREDICATES), on: [...m.ACTIONS.keys()]}"
    )
    assert set(used["use"]) <= set(held["use"])
    assert set(used["icon"]) <= set(held["icons"])
    assert set(used["when"]) <= set(held["when"])
    # A handler cannot outlive its button, and a button cannot name a handler nothing registers.
    assert set(used["on"]) == set(held["on"])


def test_every_slot_names_a_block_of_the_template() -> None:
    html = (TEMPLATES_DIR / "serve.html.j2").read_text(encoding="utf-8")
    slots = re.findall(
        r"legacy:([\w-]+)", (TEMPLATES_DIR / "serve.layout.yaml").read_text(encoding="utf-8")
    )
    assert slots
    for name in slots:
        assert f'id="{name}"' in html, name
    # The reverse: no block left in the legacy container that no slot claims.
    container = html[html.index('id="legacy-slots"') : html.index('id="layout-data"')]
    top = re.findall(
        r'^<div (?:class="[\w-]+" )?id="([\w-]+)"', container, re.MULTILINE
    ) + re.findall(
        r'^\s*<div (?:class="insightpanel" )?id="((?:view|setpanel)-[\w-]+)"',
        container,
        re.MULTILINE,
    )
    assert set(top) == set(slots)


def test_a_screen_renders_with_the_test_ids_the_tests_and_demos_use() -> None:
    settings = render_screen("settings")
    assert re.findall(r'data-section="([a-z-]+)"', settings) == ["config", "ai", "secrets", "debug"]
    for testid in (
        "view.settings",
        "settings.tabs",
        "settings.tab-config",
        "settings.panel-secrets",
        "debug.outlines",
        "settings.scnsecrets-list",
    ):
        assert f'data-testid="{testid}"' in settings
    admin = render_screen("admin")
    assert re.findall(r'data-section="([a-z-]+)"', admin) == ["server", "design", "orgs"]
    assert 'data-testid="admin.tab-orgs" hidden' in admin  # revealed only by a list answer
    assert 'data-testid="admin.serverinfo-rows"' in admin
    insights = render_screen("insights")
    assert re.findall(r'data-view="([a-z]+)"', insights) == [
        "stats",
        "flaky",
        "coverage",
        "metrics",
        "usage",
    ]
    assert 'data-testid="nav.metrics" hidden' in insights
    assert 'data-group="insights"' in insights


def test_the_first_section_is_selected_and_the_rest_are_hidden() -> None:
    settings = render_screen("settings")
    assert settings.count("is-selected") == 1
    assert (
        '<div id="setpanel-secrets" data-section-panel="secrets" data-testid="settings.panel-secrets" hidden>'
        in settings
    )
    assert '<div data-slot="setpanel-config"></div>' in settings


def test_an_action_runs_through_a_delegated_listener() -> None:
    got = _node(
        "(() => { const calls = []; m.registerAction('t.go', (el, e) => calls.push(el.id));"
        " const listeners = {}; const el = {id: 'b', dataset: {on: 'click:t.go'}};"
        " const root = {querySelectorAll: () => [el], addEventListener: (ev, fn) => { listeners[ev] = fn; }};"
        " m.bindActions(root, {}); listeners.click({target: {closest: () => el}}); return calls; })()"
    )
    assert got == ["b"]


def test_a_button_carries_its_binding_as_data() -> None:
    html = _node(
        "m.renderScreen({id: 'x', title: 'X', sections: [{id: 's', title: 'S', icon: 'file', groups: [{id: 'g', title: 'G', children:"
        " [{use: 'button', testid: 'x.go', props: {label: 'Go'}, on: {click: 'x.go'}}]}]}]})"
    )
    assert 'data-on="click:x.go"' in html
    assert '<div class="bj-group setsection">' in html


def test_a_group_inside_a_group_holds_components() -> None:
    def nest(d: dict[str, Any]) -> None:
        inner = {
            "id": "inner",
            "title": "Inner",
            "children": [{"use": "hint", "props": {"text": "x"}}],
        }
        d["screens"][0]["sections"][2]["groups"][0]["children"].append(inner)

    lay.validate(_mutated(nest))


def test_a_section_testid_must_be_unique_across_the_page() -> None:
    with pytest.raises(lay.LayoutError, match="duplicate testid"):
        lay.validate(_mutated(lambda d: d["screens"][2]["sections"][1].update(testid="nav.stats")))
    with pytest.raises(lay.LayoutError, match="duplicate panel_testid"):
        lay.validate(
            _mutated(
                lambda d: d["screens"][0]["sections"][3].update(
                    panel_testid="settings.scnsecrets-empty"
                )
            )
        )


def test_every_leaf_component_honors_when_hidden_and_on() -> None:
    node = "{{use: '{u}', dom_id: 'a', testid: 'x.a', when: 'multi-target', on: {{click: 'x.go'}}, props: {{label: 'L', text: 'T', hidden: true}}}}"
    for use in ("hint", "block", "checkbox", "button"):
        html = _node(
            "m.renderScreen({id: 'x', title: 'X', sections: [{id: 's', title: 'S', icon: 'file', groups:"
            " [{id: 'g', title: 'G', children: [" + node.format(u=use) + "]}]}]})"
        )
        at = html.index('data-testid="x.a"')
        own = html[html.rindex("<", 0, at) : html.index(">", at) + 1]
        label = html[html.rindex("<label", 0, at) : at] if use == "checkbox" else ""
        assert " hidden" in own + label, use
        assert 'data-on="click:x.go"' in html, use


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # A default tab id (`settings.tab-config`) taken by an explicit one.
        (
            lambda d: d["screens"][2]["sections"][0].update(testid="settings.tab-config"),
            "duplicate testid",
        ),
        # A default panel id (`settings.panel-secrets`) taken by an explicit one.
        (
            lambda d: d["screens"][1]["sections"][0]["groups"][0].update(
                testid="settings.panel-secrets"
            ),
            "duplicate testid",
        ),
        (lambda d: d["screens"][1].update(nav_testid="settings.tabs"), "duplicate nav_testid"),
        (
            lambda d: d["screens"][1].update(back_testid="settings.back-to-list"),
            "duplicate back_testid",
        ),
        (
            lambda d: d["screens"][1]["sections"][0].update(testid="view.settings"),
            "duplicate testid",
        ),
    ],
)
def test_every_rendered_test_id_including_defaults_is_unique(change: Any, message: str) -> None:
    with pytest.raises(lay.LayoutError, match=message):
        lay.validate(_mutated(change))
