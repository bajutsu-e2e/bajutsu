"""Read a Maestro flow file into header plus commands, keeping every command's line (BE-0567)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from bajutsu.common import _yaml

# How an included file's bytes are read; injectable so translation stays a function of its inputs.
FileReader = Callable[[Path], str]


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class FlowError(ValueError):
    """A flow file that is not a Maestro flow at all (unreadable, bad YAML, wrong shape)."""


@dataclass(frozen=True)
class Command:
    """One entry of a command list. `args` is None for the bare-word form (`- back`)."""

    name: str
    args: Any
    line: int


@dataclass(frozen=True)
class Flow:
    path: Path
    header: dict[str, Any]
    commands: list[Command]
    header_lines: dict[str, int] = field(default_factory=dict)


def load_flow(path: Path, reader: FileReader = read_text) -> Flow:
    """Parse the flow at *path*.

    Raises:
        FlowError: the file cannot be read, is not YAML, or is not a header plus a command list.
    """
    try:
        text = reader(path)
    except (OSError, UnicodeDecodeError) as e:
        raise FlowError(f"cannot read {path}: {e}") from None
    try:
        docs = _yaml.compose_documents(text)
    except yaml.YAMLError as e:
        raise FlowError(f"{path} is not valid YAML: {e}") from None
    if len(docs) == 1:
        header_doc, body_doc = None, docs[0]
    elif len(docs) == 2:
        header_doc, body_doc = docs[0], docs[1]
    else:
        raise FlowError(f"{path}: expected a header and a command list, got {len(docs)} documents")
    header: dict[str, Any] = {}
    header_lines: dict[str, int] = {}
    if header_doc is not None:
        node, value = header_doc
        if not isinstance(value, dict):
            raise FlowError(f"{path}: the flow header must be a mapping")
        header = value
        header_lines = {str(k.value): k.start_mark.line + 1 for k, _ in node.value}
        for hook in ("onFlowStart", "onFlowComplete"):
            if hook in header:
                hook_node = next(v for k, v in node.value if k.value == hook)
                header[hook] = _commands(hook_node, header[hook], path)
    body_node, body = body_doc
    return Flow(path, header, _commands(body_node, body, path), header_lines)


def parse_commands(value: Any, line: int, path: Path) -> list[Command]:
    """The commands nested inside a command's arguments (`runFlow.commands`, `repeat.commands`).

    Nested entries share the enclosing command's line: a constructed value no longer carries marks.
    """
    if isinstance(value, list) and all(isinstance(v, Command) for v in value):
        return value
    if not isinstance(value, list):
        raise FlowError(f"{path}:{line}: expected a list of commands")
    return [_command(item, line, path) for item in value]


def _commands(node: yaml.Node, value: Any, path: Path) -> list[Command]:
    if isinstance(node, yaml.SequenceNode):
        return [
            _command(item, child.start_mark.line + 1, path)
            for child, item in zip(node.value, value, strict=True)
        ]
    return [_command(value, node.start_mark.line + 1, path)]


def _command(item: Any, line: int, path: Path) -> Command:
    if isinstance(item, str):
        return Command(item, None, line)
    if isinstance(item, dict) and len(item) == 1:
        name, args = next(iter(item.items()))
        return Command(str(name), args, line)
    raise FlowError(f"{path}:{line}: a command is a name or a one-key mapping, got {item!r}")
