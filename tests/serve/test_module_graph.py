"""The serve.*.mjs import graph has no cycle (BE-0560 unit 4, rule 8 of BE-0560).

The split of serve.core.mjs only holds if imports keep pointing one way — pure at the bottom,
components and theme above it, the one shared module (core) above those, sections above core,
and serve.author.mjs as the entry that may import all. A cycle would silently restore the old
arrangement, where a binding was safe only because it was read at call time. This parses every
module's import statements as text and asserts the directed graph is acyclic; no JavaScript runs.

The same text scraping guards the section-hook registry core dispatches through: dispatch reads
a name with the throwing `hook('…')` accessor, and a name no section registered would throw at
runtime — this asserts statically that every dispatched name is a registered one, so the throw
stays a guard against future wiring mistakes rather than a live failure. The name set alone
cannot catch ordering, so a further test pins that the entry module registers its own hooks
before the boot block dispatches synchronously.
"""

from __future__ import annotations

import re

from bajutsu.serve._paths import TEMPLATES_DIR

_IMPORT = re.compile(r"(?:from\s+|import\s+)['\"]\./(serve\.[\w-]+\.mjs)['\"]")


def _graph() -> dict[str, set[str]]:
    graph: dict[str, set[str]] = {}
    for path in sorted(TEMPLATES_DIR.glob("serve.*.mjs")):
        graph[path.name] = set(_IMPORT.findall(path.read_text(encoding="utf-8")))
    return graph


def test_every_module_is_in_the_graph_and_imports_only_served_modules() -> None:
    graph = _graph()
    assert len(graph) >= 12
    for name, deps in graph.items():
        # A typo'd target would be a module the server never serves (handler._JS_MODULES).
        assert deps <= set(graph), (name, deps - set(graph))


def test_the_import_graph_is_acyclic() -> None:
    graph = _graph()
    visiting: list[str] = []
    done: set[str] = set()

    def visit(node: str) -> None:
        assert node not in visiting, f"import cycle: {' -> '.join([*visiting, node])}"
        if node in done:
            return
        visiting.append(node)
        for dep in graph[node]:
            visit(dep)
        visiting.pop()
        done.add(node)

    for name in graph:
        visit(name)


def test_the_pure_layer_and_components_import_no_shared_module() -> None:
    # Rule 8's load-bearing edges: the pure layer imports nothing at all, and a component imports
    # only the pure layer — that is what lets node import the catalog with no DOM or fetch shim.
    graph = _graph()
    assert graph["serve.pure.mjs"] == set()
    assert graph["serve.components.mjs"] == {"serve.pure.mjs"}
    assert "serve.core.mjs" not in graph["serve.theme.mjs"]
    # Core is the shared module: it imports no section module, only the layers below it and share.
    sections = {
        "serve.panels.mjs",
        "serve.crawl.mjs",
        "serve.metrics.mjs",
        "serve.orgs.mjs",
        "serve.runset.mjs",
        "serve.evidence.mjs",
        "serve.design.mjs",
        "serve.settings.mjs",
        "serve.tiling.mjs",
        "serve.author.mjs",
        "serve.components.mjs",
    }
    assert not (graph["serve.core.mjs"] & sections), graph["serve.core.mjs"]


_HOOK_READ = re.compile(r"hook\('(\w+)'\)")
_REGISTER_CALL = re.compile(r"registerHooks\(\{(.*?)\}\);", re.DOTALL)
_REGISTERED_KEY = re.compile(r"(?:^|[,{])\s*([A-Za-z_$][\w$]*)\s*(?=[:,}]|$)")


def _hook_names() -> tuple[set[str], set[str]]:
    dispatched: set[str] = set()
    registered: set[str] = set()
    for path in sorted(TEMPLATES_DIR.glob("serve.*.mjs")):
        src = path.read_text(encoding="utf-8")
        dispatched.update(_HOOK_READ.findall(src))
        for block in _REGISTER_CALL.findall(src):
            registered.update(_REGISTERED_KEY.findall(block))
    return dispatched, registered


def test_every_dispatched_hook_name_is_registered() -> None:
    dispatched, registered = _hook_names()
    # Floors, so the subset check cannot pass vacuously if either scrape breaks.
    assert len(dispatched) >= 30
    assert len(registered) >= 30
    assert dispatched <= registered, dispatched - registered


def test_entry_registers_hooks_before_the_boot_block() -> None:
    # The boot dispatches synchronously while the entry module's body is still evaluating:
    # ?tab=authoring reaches hook('authorInit')() in showView before a registerHooks call left
    # at the end of the module would have run, so the throw would abort the boot and the page
    # would load with no config, no targets, and no version. The boot block opens on the
    # evidence library first, so the registration must precede that line. (The showView
    # inside authorOpenAt is a function body, not a boot dispatch, so it is not the anchor.)
    src = (TEMPLATES_DIR / "serve.author.mjs").read_text(encoding="utf-8")
    assert src.index("registerHooks({") < src.index("showView('evidence');")
