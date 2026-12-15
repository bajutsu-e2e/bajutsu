"""YAML loading that keeps on/off/yes/no as strings.

YAML 1.1 (what PyYAML implements) resolves on/off/yes/no to booleans, which would
turn the capturePolicy `on:` trigger key into True. We keep only true/false as
booleans so `on:` stays a string key.
"""

from __future__ import annotations

import re
from typing import Any, cast

import yaml

_BOOL_TAG = "tag:yaml.org,2002:bool"


# The most nodes a file's aliases may add once every alias is followed. Composing shares an
# aliased node, but validation, linting and re-dumping walk it once per reference, so nested aliases
# multiply the work per level while the text stays a few hundred bytes. A hand-written file that
# reuses anchored steps across many scenarios stays in the low thousands; validation walks this many
# nodes in tens of milliseconds.
MAX_ALIAS_EXPANSION = 100_000


class AliasExpansionError(yaml.MarkedYAMLError, ValueError):
    """A file whose aliases expand past `MAX_ALIAS_EXPANSION`, or never stop expanding.

    Also a `ValueError`, so a caller that treats a scenario it cannot validate as malformed treats
    this one the same way.
    """


def _expanded_size(node: yaml.Node, sizes: dict[int, int], open_nodes: set[int]) -> int:
    """Nodes under *node* counting each aliased subtree once per reference."""
    key = id(node)
    known = sizes.get(key)
    if known is not None:
        return known
    if key in open_nodes:
        # A recursive alias has no finite expansion, and a consumer that walks the tree once per
        # reference never terminates on it.
        raise AliasExpansionError(
            problem="a YAML alias refers to a node that contains it; repeat the content instead",
            problem_mark=node.start_mark,
        )
    size = 1
    if isinstance(node, yaml.SequenceNode):
        open_nodes.add(key)
        for child in node.value:
            size += _expanded_size(child, sizes, open_nodes)
        open_nodes.discard(key)
    elif isinstance(node, yaml.MappingNode):
        open_nodes.add(key)
        for name, value in node.value:
            size += _expanded_size(name, sizes, open_nodes)
            size += _expanded_size(value, sizes, open_nodes)
        open_nodes.discard(key)
    sizes[key] = size
    return size


class _Loader(yaml.SafeLoader):
    _expansion = 0  # summed over a stream, so documents cannot each spend the whole bound

    def compose_document(self) -> yaml.Node:
        # Every load goes through here before anything constructs or validates the tree, and a
        # merge key (`<<`) copies its aliased entries during construction.
        node = cast("yaml.Node", super().compose_document())
        sizes: dict[int, int] = {}
        self._expansion += _expanded_size(node, sizes, set()) - len(sizes)
        if self._expansion > MAX_ALIAS_EXPANSION:
            raise AliasExpansionError(
                problem=(
                    f"YAML aliases expand to more than {MAX_ALIAS_EXPANSION} extra nodes; "
                    "repeat the content instead of nesting aliases"
                ),
                problem_mark=node.start_mark,
            )
        return node


def _restrict_bool_to_true_false() -> None:
    # `yaml_implicit_resolvers` is inherited from `yaml.resolver.Resolver` and shared with every
    # other loader, so mutating it in place would strip bool resolution from `yaml.safe_load`
    # process-wide. Copy it into `_Loader.__dict__` first and edit only our own mapping.
    _Loader.yaml_implicit_resolvers = {
        char: [(tag, regexp) for tag, regexp in resolvers if tag != _BOOL_TAG]
        for char, resolvers in _Loader.yaml_implicit_resolvers.items()
    }
    _Loader.add_implicit_resolver(  # type: ignore[no-untyped-call]
        _BOOL_TAG,
        re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
        list("tTfF"),
    )


_restrict_bool_to_true_false()


def safe_load(text: str) -> Any:
    return yaml.load(text, Loader=_Loader)


def compose_documents(text: str) -> list[tuple[yaml.Node, Any]]:
    """Every document of *text* as its node tree (for line numbers) beside its constructed value."""
    loader = _Loader(text)
    try:
        documents = []
        while loader.check_node():
            node = cast("yaml.Node", loader.get_node())  # `check_node` just said there is one
            documents.append((node, loader.construct_document(node)))  # type: ignore[no-untyped-call]
        return documents
    finally:
        loader.dispose()  # type: ignore[no-untyped-call]


def safe_dump(data: Any) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
