"""Runtime rewrites of a step before it executes: ${...} token substitution, and locale resolution.

Only the executed copy sees the real value; the caller keeps the original for the
manifest/report, so the recorded scenario shows the token, never the secret."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ValidationError

from bajutsu.common.scenario import Assertion, Step, interp
from bajutsu.common.scenario.fixture_refs import copy_fixture_state
from bajutsu.common.scenario.models._base import expansion_done
from bajutsu.common.scenario.models.assertions._non_empty import SUBSTITUTED


class SubstitutedValueError(ValueError):
    """A value is invalid once its `${...}` token is replaced; the message never quotes it."""


def validate_substituted[M: BaseModel](model: type[M], data: Any) -> M:
    """Re-validate *data*, a model's dump with its `${...}` tokens replaced.

    Raises:
        SubstitutedValueError: A value is invalid. The message names the fields only, because a
            substituted value may be a secret and pydantic's own error quotes its input.
    """
    try:
        with expansion_done():
            return model.model_validate(data, context=SUBSTITUTED)
    except ValidationError as e:
        # An after-validator on the root model reports no location, so the error itself names the
        # field where it can.
        fields = sorted(
            {
                ".".join(str(part) for part in err["loc"])
                or getattr(err.get("ctx", {}).get("error"), "field", model.__name__)
                for err in e.errors()
            }
        )
        raise SubstitutedValueError(
            f"invalid value after ${{...}} substitution at: {', '.join(fields)}"
        ) from None


def _interp_step(step: Step, bindings: Mapping[str, str]) -> Step:
    """A copy of the step with ${...} tokens (e.g. secrets.*) substituted, for execution.

    Only the executed action sees the real value — the caller keeps the original step for
    the manifest/report, so the recorded scenario shows the token, never the secret."""
    if not bindings:
        return step
    # Fast path: model_dump_json() is Rust-backed in Pydantic v2 and much cheaper than
    # model_dump() (which builds Python dicts). Most steps contain no tokens at all, so
    # a quick substring check on the JSON avoids the heavier serialisation + walk.
    if "${" not in step.model_dump_json(by_alias=True, exclude_unset=True):
        return step
    dumped = step.model_dump(by_alias=True, exclude_unset=True)
    if not interp.find_tokens(dumped) & bindings.keys():
        return step
    interpolated = interp.interpolate(dumped, bindings)
    # `eval` substitutes its own tokens (BE-0472): a substituted argument is re-checked by the
    # handler, which fails the step with a message that quotes no value, where re-validating it here
    # would raise a ValidationError carrying the substituted (possibly secret) text. The step runner
    # also reads the written form to decide whether the result derives from a secret.
    if "eval" in dumped:
        interpolated["eval"] = dumped["eval"]
    # `push` follows the same rule (BE-0498): the model validates the authored payload, and the
    # substituted one is attached afterward, so a ValidationError never quotes a substituted value.
    # The `push` handler re-measures the substituted payload against the size limit. `parseJson`
    # (BE-0516) is restored the same way and substitutes its own tokens in its handler, one path
    # segment at a time. Either one nested in a control-flow body (`forEach`, `if`, `group`, …) is
    # restored too and left authored: each nested step comes back through here when it runs, and is
    # substituted then.
    pushed = interpolated.get("push")
    _restore_authored(interpolated, dumped)
    result = validate_substituted(Step, interpolated)
    if pushed is not None:
        assert result.push is not None  # the authored `push` was put back above
        result = result.model_copy(
            update={"push": result.push.model_copy(update={"payload": pushed["payload"]})}
        )
    # The rebuild drops the fixture paths the loader resolved, at every depth, so an upload whose URL
    # or parent `if` holds a token would otherwise read no file (BE-0535).
    copy_fixture_state(step, result)
    return result


# The actions `_restore_authored` puts back, each with the keys that identify its object.
_AUTHORED_ACTIONS = {"push": {"payload"}, "parseJson": {"from", "extract"}}


# The `http` fields kept as authored (BE-0534).
_HTTP_CONDITIONS = ("until", "failOn")

# The keys a `var` assertion (BE-0541) may carry. Its set varies with the conditions written, so the
# fixed-key rule above cannot name it; the `name` key plus these identify it, which keeps the string
# a `parseJson` entry or a `generate` target stores under `var` substituted.
_VAR_ASSERTION_KEYS = {"name", "contains", "excludes", "matches", "json", "normalize"}


def _is_var_assertion(value: object) -> bool:
    return isinstance(value, dict) and "name" in value and value.keys() <= _VAR_ASSERTION_KEYS


def _restore_authored(interpolated: object, authored: object) -> None:
    """Put the authored `push` / `parseJson` / `var` back wherever one sits in *interpolated*.

    `interp.interpolate` rewrites values only, so *interpolated* has *authored*'s exact shape and the
    two walk in step. Each action is an object with exactly the keys listed (the models forbid
    extras), which keeps a same-named key in other data, such as a mock's JSON body, substituted.
    """
    if isinstance(interpolated, dict) and isinstance(authored, dict):
        for key, value in interpolated.items():
            original = authored.get(key)
            if key == "http" and isinstance(original, dict) and isinstance(value, dict):
                # BE-0534: the wait's conditions substitute their own tokens in the handler, so a
                # failure never quotes a substituted value.
                for field in _HTTP_CONDITIONS:
                    if field in original:
                        value[field] = original[field]
            if (
                key == "websocket"
                and isinstance(original, dict)
                and isinstance(value, dict)
                and "until" in original
            ):
                # BE-0533: `until` substitutes its own tokens in the handler, so a failure never
                # quotes a substituted value.
                value["until"] = original["until"]
            keys = _AUTHORED_ACTIONS.get(key)
            if (keys is not None and isinstance(original, dict) and original.keys() == keys) or (
                key == "var" and _is_var_assertion(original)
            ):
                interpolated[key] = original
            else:
                _restore_authored(value, original)
    elif isinstance(interpolated, list) and isinstance(authored, list):
        for item, original in zip(interpolated, authored, strict=False):
            _restore_authored(item, original)


class UnresolvedToken(ValueError):
    """A runtime token has no value; the message names the token and quotes no value."""


def _prune_self_substituting(value: object) -> object:
    """*value* without the fields `_restore_authored` keeps as authored, except `push`.

    Their own handlers refuse an unbound token when they run. `push` is substituted here.
    """
    if isinstance(value, list):
        return [_prune_self_substituting(v) for v in value]
    if not isinstance(value, dict):
        return value
    pruned: dict[object, object] = {}
    for key, child in value.items():
        if key == "parseJson" and isinstance(child, dict) and child.keys() == {"from", "extract"}:
            continue
        if key == "var" and _is_var_assertion(child):
            continue
        kept = child
        if key == "http" and isinstance(child, dict):
            kept = {k: v for k, v in child.items() if k not in _HTTP_CONDITIONS}
        elif key == "websocket" and isinstance(child, dict):
            kept = {k: v for k, v in child.items() if k != "until"}
        pruned[key] = _prune_self_substituting(kept)
    return pruned


def _unbound_names(authored: object, bindings: Mapping[str, str]) -> list[str]:
    """The runtime tokens in *authored* with no value, sorted. Names only, never values."""
    return sorted(
        t
        for t in interp.find_tokens(authored) - bindings.keys()
        if t.startswith(interp.RUNTIME_NAMESPACES)
    )


def _unbound_problem(authored: object, bindings: Mapping[str, str]) -> str | None:
    """Why *authored* cannot run for want of a value, or None.

    Reads the written form, never the substituted one, so token-like text inside a bound value is
    not taken for a token.
    """
    missing = _unbound_names(authored, bindings)
    if not missing:
        return None
    return f"no value is bound for {', '.join('${' + m + '}' for m in missing)}"


def _require_bound_step(step: Step, bindings: Mapping[str, str]) -> None:
    """Refuse an action step that would run with a literal runtime token.

    Raises:
        UnresolvedToken: A token the step substitutes before acting has no value.
    """
    if "${" not in step.model_dump_json(by_alias=True, exclude_unset=True):
        return
    dumped = step.model_dump(by_alias=True, exclude_unset=True)
    # `name` and `from` label the step and never reach the device; `eval` checks its own tokens.
    for key in ("eval", "name", "from"):
        dumped.pop(key, None)
    problem = _unbound_problem(_prune_self_substituting(dumped), bindings)
    if problem is not None:
        raise UnresolvedToken(problem)


def _unbound_asserts(asserts: list[Assertion], bindings: Mapping[str, str]) -> str | None:
    """Why one of *asserts* cannot be judged for want of a value, or None."""
    return _unbound_problem(_substituted_fields(asserts), bindings)


def _substituted_fields(asserts: list[Assertion]) -> object:
    """The written form of *asserts*, less the fields their own evaluation substitutes."""
    return _prune_self_substituting(
        [a.model_dump(by_alias=True, exclude_unset=True) for a in asserts]
    )


def _unbound_assert_names(asserts: list[Assertion], bindings: Mapping[str, str]) -> list[str]:
    """The runtime tokens in *asserts* with no value, for a diagnostic that names them."""
    return _unbound_names(_substituted_fields(asserts), bindings)


def _resolve_system_alert(step: Step, locale: str | None) -> Step:
    """A copy of the step with `handleSystemAlert`'s `prompt`/`choice` turned into a `sel` (BE-0320).

    The label a SpringBoard prompt shows depends on the language the run pinned the Simulator to, so
    the intent form can only be resolved once the run's locale is known. Every other step — and a
    `handleSystemAlert` that already names its button through `sel` — returns unchanged.

    A caller with no locale (`record`'s replay) leaves the step unresolved, rather than this guessing
    at a language; the handler then answers by the prompt's position rule (BE-0445), or fails the
    step loudly for a prompt that has none.

    Raises:
        UncoveredSystemAlertLocale: no labels are known for that locale's language, and the prompt
            has no position rule to fall back to.
    """
    hsa = step.handle_system_alert
    if hsa is None or hsa.prompt is None or locale is None:
        return step
    return step.model_copy(update={"handle_system_alert": hsa.resolved(locale)})


def _interp_asserts(asserts: list[Assertion], bindings: Mapping[str, str]) -> list[Assertion]:
    """Substitute ${...} tokens in a list of assertions (for scenario-level `expect`)."""
    if not bindings:
        return asserts
    # Fast path: if no assertion contains a token marker, skip the whole list.
    if not any("${" in a.model_dump_json(by_alias=True, exclude_unset=True) for a in asserts):
        return asserts
    # A `var` assertion substitutes its own tokens when it runs (BE-0541), so a failure never quotes a
    # substituted value: it is kept as authored, where re-validating the substituted copy would raise
    # an error carrying the (possibly secret) text.
    return [
        a
        if a.var is not None
        else validate_substituted(
            Assertion,
            interp.interpolate(a.model_dump(by_alias=True, exclude_unset=True), bindings),
        )
        for a in asserts
    ]
