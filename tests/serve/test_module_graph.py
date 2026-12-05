"""The serve.*.mjs import graph has no cycle (BE-0560 unit 4, rule 8 of BE-0560).

The split of serve.core.mjs only holds if imports keep pointing one way — pure at the bottom,
components and theme above it, the one shared module (core) above those, sections above core,
and serve.author.mjs as the entry that may import all. A cycle would silently restore the old
arrangement, where a binding was safe only because it was read at call time. This parses every
module's import statements as text and asserts the directed graph is acyclic; no JavaScript runs.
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
        "serve.author.mjs",
        "serve.components.mjs",
    }
    assert not (graph["serve.core.mjs"] & sections), graph["serve.core.mjs"]
