"""Locating and reading a component file, the one ref whose reach is the config's directory (BE-0549).

A component ref (`use.component` in its path form, or `use.hook`) passes only while its real path
stays under the config file's directory and holds no hidden part there. Because that reach is wide,
a load error here never repeats what the file holds. A `dataFile` and the seeded photos keep the
narrower suite root (`contained_ref`).

Imports no scenario model, so the models and the expander can both use it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from bajutsu.common import _yaml

# The keys that mark a document as a component. One holding none of them is some other file, and is
# not described further.
_SHAPE_KEYS = frozenset(
    {"steps", "beforeRun", "afterRun", "beforeScenario", "afterScenario", "setup", "cleanup"}
)

# Pydantic error types whose message can repeat the input.
_QUOTING_TYPES = frozenset({"value_error", "assertion_error", "union_tag_invalid"})


@dataclass(frozen=True)
class MissingConfig:
    """No config file could be read, so no component file ref has a boundary to pass."""

    config: str = "bajutsu.config.yaml"


# The directory of the config file, which bounds every component file ref.
type ConfigDir = Path | MissingConfig

NO_CONFIG = MissingConfig()


def component_ref(config_dir: ConfigDir, base: Path, ref: str) -> Path:
    """Resolve the component file `base / ref`, bounded by the config file's directory.

    Args:
        config_dir: The config file's directory, or why there is none.
        base: The directory *ref* resolves against: the directory of the file that holds it.
        ref: The `use.component` path or `use.hook` reference.

    Returns:
        The resolved real path, ready to read.

    Raises:
        ValueError: No config was read, the real path leaves the config directory, or a part of it
            below that directory starts with a dot.
    """
    if isinstance(config_dir, MissingConfig):
        raise ValueError(  # noqa: TRY004 - a load error like the others, not a caller bug
            f"reference {ref!r} names a component file, which must stay inside the config file's "
            f"directory, but no config file could be read at {config_dir.config!r}; pass --config"
        )
    target = (base / ref).resolve()
    root = config_dir.resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"reference {ref!r} resolves outside the config directory")
    if any(part.startswith(".") for part in target.relative_to(root).parts):
        raise ValueError(f"reference {ref!r} resolves to a hidden path")
    return target


def redacted_errors(error: ValidationError) -> str:
    """Each field location with its message, every input value in it replaced by `…`."""
    parts = []
    for detail in error.errors(include_url=False):
        where = ".".join(str(part) for part in detail["loc"]) or "(root)"
        message = detail["msg"]
        if detail["type"] in _QUOTING_TYPES:
            message = _without_values(message, detail["input"])
        parts.append(f"{where}: {message}")
    return "; ".join(parts)


def _without_values(message: str, judged: object) -> str:
    """*message* with each whole-word occurrence of a value found in *judged* removed."""
    # `repr` escapes a quote or a newline, so both spellings of a value are looked for; the longest
    # goes first, so a value holding another is removed whole.
    forms = {form for leaf in _leaves(judged) for form in (leaf, repr(leaf)[1:-1]) if form}
    if not forms:
        return message
    pattern = "|".join(re.escape(form) for form in sorted(forms, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{pattern})(?!\w)", "…", message)


def _leaves(value: object) -> Iterator[str]:
    """The text of every value inside *value*. Mapping keys are field names, not values."""
    if isinstance(value, dict):
        for item in value.values():
            yield from _leaves(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _leaves(item)
    elif isinstance(value, BaseModel):
        yield from _leaves(value.model_dump(exclude_unset=True))
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def load_component_file[M: BaseModel](file: Path, model: type[M]) -> M:
    """Read *file* as a component of type *model*, without ever quoting what it holds.

    Raises:
        OSError: The file cannot be read.
        ValueError: It is not YAML text, is not shaped like a component, or fails validation.
    """
    data = file.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        before = data[: e.start]
        line, column = before.count(b"\n") + 1, len(before) - before.rfind(b"\n")
        raise ValueError(f"{file} is not UTF-8 text (line {line}, column {column})") from None
    try:
        document = _yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ValueError(f"invalid YAML in {file}{_position(e, text)}") from None
    # PyYAML's constructors raise these for a malformed tagged value, and their text quotes it.
    except (ValueError, LookupError, TypeError, AttributeError, ArithmeticError, RecursionError):
        raise ValueError(f"invalid YAML in {file}") from None
    if not isinstance(document, dict) or not _SHAPE_KEYS & document.keys():
        raise ValueError(f"{file} is not a component file")
    try:
        return model.model_validate(document)
    except ValidationError as e:
        raise ValueError(f"invalid component {file}: {redacted_errors(e)}") from None


def _position(error: yaml.YAMLError, text: str) -> str:
    """Where the parser stopped, as ` (line L, column C)`; empty when it does not say."""
    if isinstance(error, yaml.MarkedYAMLError) and (mark := error.problem_mark) is not None:
        return f" (line {mark.line + 1}, column {mark.column + 1})"
    if isinstance(error, yaml.reader.ReaderError):
        before = text[: error.position]
        return f" (line {before.count(chr(10)) + 1}, column {len(before) - before.rfind(chr(10))})"
    return ""
