"""The catalog's direct-import surface renders exactly what CATALOG renders (BE-0560 unit 1).

Screens import a single component's entry (`component(id)` / `COMPONENTS[id]`) and its declared
states; the Design tab iterates CATALOG. Both surfaces must be the same entries, or a screen can
drift from the catalog the Design tab exercises and no test would notice. This runs the shipped
module under node the way test_compare_js.py does and renders every entry in every declared
state through both surfaces.

Since the core split (BE-0560 unit 4) `serve.components.mjs` imports only the pure layer, so
node imports it directly with no DOM or fetch shim — the first version of this test had to load
the whole app graph in entry order to reach the catalog at all.

Unit 7 adds the render-strength checks the item asks for: the modifier classes a component's
declared states pair with, and escaping at the data boundary. Both expectations derive from the
module itself — the state list comes from each entry's declared `states`, and the modifier
classes come from the `MOD` table parsed out of the module source — so a state or a mapping
added to the catalog is covered here with no second copy to keep in step.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bajutsu import serve as srv

_MODULE = Path(srv.__file__).parents[1] / "templates" / "serve.components.mjs"
_PURE = _MODULE.with_name("serve.pure.mjs")


def _node(expression: str, **data: Any) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "const m = await import(process.argv[1]);\n"
        f"const d = {json.dumps(data)};\n"
        f"console.log(JSON.stringify({expression}));"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, _MODULE.as_uri()],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def test_every_catalog_entry_is_reachable_through_the_direct_surface() -> None:
    got = _node(
        "({ids: m.CATALOG.map(c => c.id),"
        " viaMap: m.CATALOG.map(c => m.COMPONENTS[c.id] === c),"
        " viaFn: m.CATALOG.map(c => m.component(c.id) === c),"
        " unknown: m.component('no-such-component') === undefined})"
    )
    assert len(got["ids"]) >= 28
    assert all(got["viaMap"]) and all(got["viaFn"])
    assert got["unknown"] is True


def test_the_direct_surface_exposes_the_declared_states() -> None:
    got = _node("m.CATALOG.map(c => [c.id, m.component(c.id).states])")
    declared = _node("m.CATALOG.map(c => [c.id, c.states])")
    assert got == declared
    assert all(states for _cid, states in got)


def test_rendering_through_the_direct_surface_matches_catalog_rendering() -> None:
    # One [id, state, html] triple per declared state, rendered via component(id), and the same
    # via the CATALOG entry itself; the two lists must be identical, string for string.
    direct = _node(
        "m.CATALOG.flatMap(c => c.states.map(s => [c.id, s, m.component(c.id).render(s)]))"
    )
    via_catalog = _node("m.CATALOG.flatMap(c => c.states.map(s => [c.id, s, c.render(s)]))")
    assert direct == via_catalog
    assert direct and all(isinstance(html, str) and html for _cid, _s, html in direct)


def _mod_mapping() -> dict[str, str]:
    # The state → modifier-class table the module itself renders with, read out of its source so
    # this test tracks the mapping rather than restating a copy of it.
    src = _MODULE.read_text(encoding="utf-8")
    body = re.search(r"const MOD=\{([^}]*)\}", src)
    assert body is not None
    pairs = re.findall(r"(\w+):' (is-[\w-]+)'", body.group(1))
    assert pairs
    return dict(pairs)


def _all_classes(html: str) -> set[str]:
    out: set[str] = set()
    for attr in re.findall(r'class="([^"]*)"', html):
        out.update(attr.split())
    return out


def _group_states(rendered: list[list[str]]) -> list[tuple[str, dict[str, str]]]:
    grouped: dict[str, dict[str, str]] = {}
    for cid, state, html in rendered:
        grouped.setdefault(cid, {})[state] = html
    return list(grouped.items())


def test_declared_states_render_the_modifier_classes_the_module_pairs_with_them() -> None:
    mod = _mod_mapping()
    rendered = _node("m.CATALOG.flatMap(c => c.states.map(s => [c.id, s, c.render(s)]))")
    paired_components = 0
    for cid, states_group in _group_states(rendered):
        mapped = [s for s in states_group if s in mod]
        if not mapped:
            continue
        paired = [s for s in mapped if mod[s] in _all_classes(states_group[s])]
        # The module header documents the hover/focus pairing: each pseudo-class rule is paired
        # with a forced .is-hover / .is-focus class so the reference page can draw the state
        # without a pointer. A component that declares either state must emit its class.
        for s in mapped:
            if s in ("hover", "focus"):
                assert mod[s] in _all_classes(states_group[s]), (cid, s)
        # The remaining mapped states are a component's own state mechanism: an entry either
        # spends its state on a modifier class (and then pairs every mapped state it declares)
        # or spends it on content or color instead (and pairs none). A partial pairing is the
        # drift this test exists to catch.
        if paired:
            assert paired == mapped, (cid, paired, mapped)
            paired_components += 1
    # A floor, so the all-or-none check above cannot pass vacuously if the modifier helper were
    # ever stripped from the renders wholesale.
    assert paired_components >= 20


_EVIL = '<b class="x">&"EVIL"</b>'
_EVIL_ESCAPED = (
    _EVIL.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
)


def test_data_accepting_renders_escape_html_metacharacters() -> None:
    # Every render that takes caller data and escapes it itself (rule 5 of BE-0560): the button
    # and link labels, the pill and badge labels, the key-value pairs, the empty state's title
    # and text, the text field's value and placeholder, and the identity attributes every
    # data-accepting render stamps. The table is absent on purpose: its head/rows are cell
    # markup the caller renders first, as the module's own comment records.
    got: dict[str, str] = _node(
        "({"
        "buttons: ['button-primary', 'button-default', 'button-danger', 'button-ghost']"
        "  .map(id => m.component(id).render('normal', {label: d.evil})).join(''),"
        "icon: m.component('icon-button').render('normal', {label: d.evil, content: d.evil}),"
        "link: m.component('link-button').render('normal', {label: d.evil}),"
        "pill: m.component('status-pill').render('pass', {label: d.evil}),"
        "badge: m.component('evidence-badge').render('video', {label: d.evil}),"
        "kv: m.component('key-value').render('normal', {pairs: [[d.evil, d.evil]]}),"
        "empty: m.component('empty-state').render('normal', {title: d.evil, text: d.evil}),"
        "field: m.component('text-field').render('normal',"
        "  {value: d.evil, placeholder: d.evil}),"
        "attrs: m.component('button-primary').render('normal',"
        "  {label: 'ok', action: d.evil, testid: d.evil, id: d.evil, title: d.evil})"
        "})",
        evil=_EVIL,
    )
    assert got and all(got.values())
    for name, html in got.items():
        assert _EVIL_ESCAPED in html, name
        assert _EVIL not in html, name


def test_dattrs_stamps_identity_attributes_under_their_dom_names() -> None:
    # dattrs is the one place a data key becomes a DOM attribute name, and the mapping is a
    # contract the rest of the system is written against: the demos/serve-ui scenarios select
    # on data-testid, and the delegated listeners dispatch on data-action. Pin every key
    # dattrs owns, through two different components so the pin covers the shared helper
    # rather than one render, plus the disabled flag the button render adds on top of it
    # (dattrs itself does not own disabled).
    data = {
        "action": "save",
        "act": "row",
        "testid": "x.y",
        "id": "el-1",
        "title": "T",
        "idle": "Save",
    }
    got: dict[str, str] = _node(
        "({"
        "btn: m.component('button-primary').render('normal',"
        "  {...d.data, label: 'Save', disabled: true}),"
        "pill: m.component('status-pill').render('pass', {...d.data, label: 'pass'})"
        "})",
        data=data,
    )
    expected = (
        'data-action="save"',
        'data-act="row"',
        'data-testid="x.y"',
        'id="el-1"',
        'title="T"',
        'data-idle="Save"',
    )
    for html in got.values():
        for attr in expected:
            assert attr in html, (attr, html)
    assert " disabled" in got["btn"]
    assert " disabled" not in got["pill"]


def test_the_component_layer_imports_only_the_pure_layer_below_it() -> None:
    # The node tests above import the shipped component module by file URI with no shim; that
    # works only while the layering holds — components import the pure layer and nothing else,
    # and the pure layer imports nothing at all (rule 8 of BE-0560).
    components_src = _MODULE.read_text(encoding="utf-8")
    assert re.findall(r"^import .*? from '([^']+)'", components_src, flags=re.MULTILINE) == [
        "./serve.pure.mjs"
    ]
    assert "import(" not in components_src
    pure_src = _PURE.read_text(encoding="utf-8")
    assert not re.search(r"^import\b", pure_src, flags=re.MULTILINE)
    assert "import(" not in pure_src
