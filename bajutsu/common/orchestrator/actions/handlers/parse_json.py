"""The `parseJson` step: copy values out of JSON text into vars.*, by path (BE-0516).

No error message here quotes the text, a resolved value, or a substituted token: any of them may
derive from a secret. An entry is named by its position and its path as the author wrote it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from bajutsu.common.assertions.dict_match import json_text
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions._registry import _handler
from bajutsu.common.orchestrator.types import DerivedSecrets
from bajutsu.common.scenario import ParseJson, ParseJsonField, Step
from bajutsu.common.scenario.interp import find_tokens, interpolate
from bajutsu.common.scenario.json_path import (
    MAX_CHARS,
    JsonPathError,
    PathSeg,
    parse_path,
    resolve_path,
    substitute_path,
)
from bajutsu.common.scenario.models.actions.parse_json import first_duplicate_var


class ParseJsonError(ValueError):
    """A `parseJson` step cannot be carried out; the message quotes no value."""


def _path_for(path: str, where: str, bindings: Mapping[str, str]) -> list[PathSeg]:
    """The parsed segments of a `path` after token substitution, with this step's error type."""
    try:
        return parse_path(substitute_path(path, where, bindings), where)
    except JsonPathError as e:
        raise ParseJsonError(str(e)) from None


def target_names(spec: ParseJson, bindings: Mapping[str, str]) -> list[str]:
    """The `vars.*` names (without the prefix) the step writes, in entry order."""
    return [str(interpolate(field.var, bindings)) for field in spec.extract]


def _not_json(_constant: str) -> object:
    # `json` accepts `NaN` and `Infinity` by default; neither is JSON.
    raise ValueError


def _where(position: int, field: ParseJsonField) -> str:
    return f"extract entry {position} (path {field.path!r})"


def _stored_text(value: object, where: str) -> str:
    if isinstance(value, str):
        return value
    try:
        return json_text(value)
    except RecursionError:
        raise ParseJsonError(f"{where}: the value is nested too deeply") from None


def evaluate(spec: ParseJson, bindings: Mapping[str, str]) -> dict[str, str]:
    """The `vars.*` entries a `parseJson` step writes, keyed by binding name.

    Every entry resolves before anything is returned, so a caller writes all of them or none.

    Raises:
        ParseJsonError: A token is unbound, a substituted name or path segment fails its check,
            the text is over the input cap or not JSON, or a path is malformed or unresolved.
    """
    missing = sorted(find_tokens(spec.model_dump(by_alias=True)) - bindings.keys())
    if missing:
        # A token name is the author's own text, not a value, so naming it leaks nothing.
        raise ParseJsonError(f"no value is bound for {', '.join('${' + m + '}' for m in missing)}")
    names = target_names(spec, bindings)
    if not all(names):
        raise ParseJsonError("a var substituted to an empty name")
    if first_duplicate_var(names) is not None:
        raise ParseJsonError("two extract entries substitute to the same var")
    text = str(interpolate(spec.from_, bindings))
    if len(text) > MAX_CHARS:
        raise ParseJsonError(f"from: the string exceeds {MAX_CHARS} characters")
    paths: list[list[PathSeg]] = []
    for position, field in enumerate(spec.extract, start=1):
        where = _where(position, field)
        paths.append(_path_for(field.path, where, bindings))
    try:
        data = json.loads(text, parse_constant=_not_json)
    except (ValueError, RecursionError):
        # Chained from None: the decoder's own error object holds the whole text.
        raise ParseJsonError("from: the text is not valid JSON") from None
    result: dict[str, str] = {}
    for position, (field, name, segments) in enumerate(
        zip(spec.extract, names, paths, strict=True), start=1
    ):
        where = _where(position, field)
        try:
            found = resolve_path(data, segments, where)
        except JsonPathError as e:
            raise ParseJsonError(str(e)) from None
        result[f"vars.{name}"] = _stored_text(found, where)
    return result


def record_parse_json(
    spec: ParseJson,
    names: list[str],
    bindings: Mapping[str, str],
    derived: DerivedSecrets,
    *,
    completed: bool,
) -> None:
    """After a `parseJson` step: update which variables are secret.

    *names* is `target_names` read before the step ran, since the step may overwrite a variable one
    of its own `var` tokens names. Fail-closed like `record_eval`: a value derived from a secret is
    masked whenever the variables hold one, even when a later check failed the step; only a
    *completed* step clears an earlier mark.
    """
    if any(f"vars.{n}" not in bindings for n in names):
        return
    tokens = find_tokens(spec.model_dump(by_alias=True))
    secret = any(
        t.startswith("secrets.")
        or (t.startswith("vars.") and t.removeprefix("vars.") in derived.secret_vars)
        for t in tokens
    )
    if secret:
        derived.register([bindings[f"vars.{n}"] for n in names])
        derived.secret_vars.update(names)
    elif completed:
        derived.secret_vars.difference_update(names)
    # Flagged beside the mask, never instead of it: a flagged input masks nothing (BE-0541).
    if any(derived.is_flagged_input(t) for t in tokens):
        derived.unquotable.update(names)
    elif completed:
        derived.unquotable.difference_update(names)


@_handler("parse_json")
def _do_parse_json(
    _d: object, step: Step, _r: object, _c: object, bindings: dict[str, str] | None
) -> None:
    assert step.parse_json is not None
    if bindings is None:
        return  # no var scope to write into (e.g. a bare condition eval) — nothing to do
    try:
        produced = evaluate(step.parse_json, bindings)
    except ParseJsonError as e:
        raise base.SelectorError(f"parseJson: {e}") from None
    bindings.update(produced)
