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
_MERGE_TAG = "tag:yaml.org,2002:merge"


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


class DuplicateKeyError(yaml.MarkedYAMLError, ValueError):
    """A mapping that writes the same key twice.

    Also a `ValueError`, for the same reason as `AliasExpansionError`.
    """


def _reject_duplicate_keys(root: yaml.Node) -> None:
    """Raise on the repeated key nearest the top of the document under *root*.

    PyYAML keeps the last value of a repeated key and drops the earlier one before any schema sees
    the data, so a second `expect:` block would silently discard the first one's assertions.
    """
    seen: set[int] = set()  # an aliased node is checked once, and a recursive alias terminates
    pending = [root]
    # (mapping, first occurrence, repeat) of the repeat that sits earliest in the text. The walk
    # meets an enclosing mapping before anything nested under it, so it cannot raise on sight.
    nearest: tuple[yaml.Node, yaml.Node, yaml.Node] | None = None
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            pending.extend(node.value)
        elif isinstance(node, yaml.MappingNode):
            first: dict[tuple[str, str], yaml.Node] = {}
            for name, value in node.value:
                pending += (name, value)
                # Only a scalar can be a key of the constructed dict. Several `<<` entries are
                # merges, not a repeated key, and a key that a merge brings in is not in this
                # node yet, so overriding a merged key stays allowed.
                if not isinstance(name, yaml.ScalarNode) or name.tag == _MERGE_TAG:
                    continue
                # Keyed by tag as well, so the string "1" and the integer 1 stay distinct keys.
                earlier = first.setdefault((name.tag, name.value), name)
                if earlier is not name and (
                    nearest is None or name.start_mark.index < nearest[2].start_mark.index
                ):
                    nearest = (node, earlier, name)
    if nearest is not None:
        mapping, earlier, repeat = nearest
        raise DuplicateKeyError(
            context="while reading a mapping",
            context_mark=mapping.start_mark,
            problem=(
                f"the key {repeat.value!r} is repeated (first written on line "
                f"{earlier.start_mark.line + 1}); only the last value would load, "
                "so merge the entries under one key"
            ),
            problem_mark=repeat.start_mark,
        )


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
        _reject_duplicate_keys(node)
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
