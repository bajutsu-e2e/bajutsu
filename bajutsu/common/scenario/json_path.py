"""The JSON path grammar shared by the `parseJson` step and the `var` assertion (BE-0516, BE-0541).

One fixed dot/index grammar (BE-0440), never a general expression language: object keys and
zero-based `[n]` indexes, as in `a.b[0].c`. No error here quotes a resolved value or a substituted
token's value, since either may derive from a secret. The two failures a caller must tell apart have
their own types: `PathMalformed` (a typo in the path, or a substituted segment that breaks the
rule) and `PathUnresolved` (a well-formed path the data does not hold).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from bajutsu.common.scenario.interp import _TOKEN

# The input cap `eval`, `parseJson`, and `var` all share, in characters.
MAX_CHARS = 1_048_576

# One path atom: an unbracketed run of characters other than the three the grammar reserves for
# structure (`.` opens a key, `[`/`]` bracket an index).
_KEY_CHARS = re.compile(r"[^.\[\]]+")
_INDEX_DIGITS = re.compile(r"[0-9]+")


class JsonPathError(ValueError):
    """A path cannot be used; the message quotes no value."""


class PathMalformed(JsonPathError):
    """The path is empty or malformed, or a substituted value breaks the one-segment rule."""


class PathUnresolved(JsonPathError):
    """The path is well formed but the data has no value there."""


@dataclass(frozen=True)
class KeySeg:
    """An object key."""

    name: str


@dataclass(frozen=True)
class IndexSeg:
    """A zero-based array index."""

    n: int


PathSeg = KeySeg | IndexSeg


def substitute_path(path: str, where: str, bindings: Mapping[str, str]) -> str:
    """Substitute `${...}` tokens in a `path`, one path segment at a time (BE-0440).

    Unlike an ordinary field's whole-string splice, each substituted value is checked before it
    lands: one carrying `.`, `[`, or `]` would otherwise let a field name arriving from a response
    redirect the walk to a different field.

    Raises:
        PathMalformed: A substituted value is empty or carries `.`, `[`, or `]`.
    """

    def repl(m: re.Match[str]) -> str:
        value = str(bindings[m.group(1).strip()])
        if not value or any(c in value for c in ".[]"):
            raise PathMalformed(
                f"{where}: the value of {m.group(0)} must supply exactly one non-empty path "
                "segment (no '.', '[', or ']')"
            )
        return value

    return _TOKEN.sub(repl, path)


def parse_path(path: str, where: str) -> list[PathSeg]:
    """Parse a substituted `path` into `KeySeg` / `IndexSeg` segments.

    Raises:
        PathMalformed: The path is empty, opens or continues with an unbracketed empty segment
            (including a trailing dot), or a bracketed index is not a non-negative decimal integer.
    """

    def malformed(reason: str) -> PathMalformed:
        return PathMalformed(f"{where} is malformed: {reason}")

    if not path:
        raise malformed("empty path")
    segments: list[PathSeg] = []
    i, n = 0, len(path)
    while i < n:
        ch = path[i]
        if ch == "[":
            end = path.find("]", i)
            if end == -1:
                raise malformed("unterminated '['")
            digits = path[i + 1 : end]
            if not _INDEX_DIGITS.fullmatch(digits):
                raise malformed("an index is not a non-negative integer")
            # Compared as a length first: `int()` refuses a digit string past the interpreter's cap.
            if len(digits) > len(str(MAX_CHARS)):
                raise malformed("an index is out of range")
            segments.append(IndexSeg(int(digits)))
            i = end + 1
            continue
        # The opening key carries no dot (`data.token`, never `.data.token`); every later key does.
        if i == 0:
            key_start = 0
        elif ch == ".":
            key_start = i + 1
        else:
            raise malformed(f"unexpected character at position {i} of the resolved path")
        m = _KEY_CHARS.match(path, key_start)
        if m is None:
            raise malformed("empty key segment")
        segments.append(KeySeg(m.group(0)))
        i = m.end()
    return segments


def resolve_path(value: object, segments: list[PathSeg], where: str) -> object:
    """Walk parsed `segments` over a JSON value, failing on the first segment that can't resolve.

    Raises:
        PathUnresolved: A key is missing or applied to a non-object, or an index is out of range or
            applied to a non-array.
    """
    current = value
    for position, segment in enumerate(segments, start=1):
        at = f"{where}, segment {position}"
        if isinstance(segment, KeySeg):
            if not isinstance(current, dict):
                raise PathUnresolved(f"{at}: a key is applied to a non-object value")
            if segment.name not in current:
                raise PathUnresolved(f"{at}: the key is missing")
            current = current[segment.name]
        else:
            if not isinstance(current, list):
                raise PathUnresolved(f"{at}: an index is applied to a non-array value")
            if segment.n >= len(current):
                raise PathUnresolved(f"{at}: the index is out of range")
            current = current[segment.n]
    return current
