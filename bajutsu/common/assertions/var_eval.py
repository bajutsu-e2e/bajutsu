"""The `var` assertion: judge the text of a variable an earlier step wrote (BE-0541).

The evaluator substitutes `${vars.*}` / `${secrets.*}` tokens in the arguments itself. The generic
substitution leaves a `var` entry as authored, so no validation error can quote a substituted value.
A reason quotes the value the assertion saw, except where it could expose a secret: a variable the run
marked secret or unquotable shows no value, and a token naming a secret or such a variable shows as
written rather than as its value.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence

from bajutsu.common.assertions._common import AssertionResult
from bajutsu.common.assertions.dict_match import _shown, json_text
from bajutsu.common.assertions.evaluate.eval_context import VarScope
from bajutsu.common.scenario import VarJson, VarMatch
from bajutsu.common.scenario.interp import _TOKEN, find_tokens
from bajutsu.common.scenario.json_path import (
    MAX_CHARS,
    JsonPathError,
    PathMalformed,
    PathUnresolved,
    parse_path,
    resolve_path,
    substitute_path,
)

_Normalizer = Callable[[str], str]


class _Unusable(Exception):
    """An argument or the value cannot be judged; the message is the whole reason, quoting nothing."""


def _normalizer(spec: str | Sequence[str] | None) -> _Normalizer:
    """The rewrite applied to the value and every expected string alike; `nfkc` runs before `casefold`."""
    steps = {spec} if isinstance(spec, str) else set(spec or ())
    nfkc = "nfkc" in steps
    fold = "casefold" in steps

    def apply(text: str) -> str:
        if nfkc:
            text = unicodedata.normalize("NFKC", text)
        return text.casefold() if fold else text

    return apply


def _detail(m: VarMatch, show: Callable[[str], str]) -> str:
    parts: list[str] = []
    if m.contains is not None:
        parts.append("contains " + ", ".join(_quoted(show(s)) for s in m.contains))
    if m.excludes is not None:
        parts.append("excludes " + ", ".join(_quoted(show(s)) for s in m.excludes))
    if m.matches is not None:
        parts.append(f"matches {_quoted(show(m.matches))}")
    if m.json_ is not None:
        parts.append(f"json {m.json_.path}")
    return f"var {m.name}: " + "; ".join(parts)


def _quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


class _Args:
    """Token substitution for one assertion's arguments, against one scope."""

    def __init__(self, scope: VarScope, norm: _Normalizer) -> None:
        self._scope = scope
        self._norm = norm

    def _quiet(self, token: str) -> bool:
        if token.startswith("secrets."):
            return True
        return token.startswith("vars.") and self._scope.is_quiet(token.removeprefix("vars."))

    def names_quiet(self, raw: str) -> bool:
        """Whether *raw* holds a token for a secret, a secret variable, or a flagged variable."""
        return any(self._quiet(t) for t in find_tokens(raw))

    def check_bound(self, *texts: str) -> None:
        missing = sorted(find_tokens(list(texts)) - self._scope.bindings.keys())
        if missing:
            # A token name is the author's own text, not a value, so naming it leaks nothing.
            raise _Unusable(f"no value is bound for {', '.join('${' + m + '}' for m in missing)}")

    def text(self, raw: str) -> str:
        """*raw* with each token replaced by its value, normalized like the compared text."""
        return self._norm(_TOKEN.sub(lambda m: str(self._scope.bindings[m.group(1).strip()]), raw))

    def pattern(self, raw: str) -> str:
        """A `matches` pattern: each substituted value is escaped, so it matches as literal text."""
        return _TOKEN.sub(
            lambda m: re.escape(self._norm(str(self._scope.bindings[m.group(1).strip()]))), raw
        )

    def shown(self, raw: str) -> str:
        """*raw* as a reason may print it: a quiet token stays as written, any other is its value."""

        def repl(m: re.Match[str]) -> str:
            key = m.group(1).strip()
            if self._quiet(key) or key not in self._scope.bindings:
                return m.group(0)
            return str(self._scope.bindings[key])

        return _TOKEN.sub(repl, raw)

    def non_empty(self, raw: str, substituted: str, what: str) -> None:
        if not substituted:
            tokens = ", ".join("${" + t + "}" for t in sorted(find_tokens(raw)))
            raise _Unusable(f"{what} substituted to an empty string ({tokens})")


def _compile(pattern: str, what: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error:
        raise _Unusable(f"{what} is not a valid regular expression after substitution") from None


def _not_json(_constant: str) -> object:
    # `json` accepts `NaN` and `Infinity` by default; neither is JSON.
    raise ValueError


def _scalar_text(value: object) -> str | None:
    """The text a scalar compares as, or None for an object or an array."""
    if isinstance(value, (dict, list)):
        return None
    return value if isinstance(value, str) else json_text(value)


def _eval_json(
    j: VarJson, text: str, args: _Args, bindings: Mapping[str, str], norm: _Normalizer, quiet: bool
) -> str | None:
    """The failure of one `json` condition, or None when it holds."""
    where = f"json path {j.path!r}"
    args.check_bound(j.path, *(s for s in (j.matches, _str_equals(j)) if s is not None))
    try:
        segments = parse_path(substitute_path(j.path, where, bindings), where)
    except PathMalformed as e:
        # A typo, not an absent key: this fails for every operator, `notExists` included.
        raise _Unusable(str(e)) from None
    try:
        data = json.loads(text, parse_constant=_not_json)
    except (ValueError, RecursionError):
        raise _Unusable("json: the text is not valid JSON") from None
    try:
        found: object = resolve_path(data, segments, where)
    except PathUnresolved:
        return None if j.not_exists else f"json {j.path}: the path does not resolve"
    except JsonPathError as e:  # pragma: no cover - resolve_path raises PathUnresolved alone
        raise _Unusable(str(e)) from None
    if j.not_exists:
        return f"json {j.path}: expected no value, but the path resolves"
    if j.exists:
        return None
    actual = _scalar_text(found)
    if actual is None:
        return f"json {j.path}: the path holds an object or an array, which has no scalar text"
    if j.matches is not None:
        substituted = args.pattern(j.matches)
        args.non_empty(j.matches, substituted, "json matches")
        if _compile(substituted, "json matches").search(norm(actual)) is not None:
            return None
        return f"json {j.path}: matches {_quoted(args.shown(j.matches))} did not match" + (
            "" if quiet else f"; found {_shown(actual)}"
        )
    raw_expected = _str_equals(j)
    expected = _expected_equals(j, args, norm)
    if norm(actual) == expected:
        return None
    shown_expected = args.shown(raw_expected) if raw_expected is not None else json_text(j.equals)
    if quiet:
        return f"json {j.path}: the value is not the expected {_quoted(shown_expected)}"
    return f"json {j.path} expected {_quoted(shown_expected)}, found {_shown(actual)}"


def _expected_equals(j: VarJson, args: _Args, norm: _Normalizer) -> str:
    """The text `json.equals` compares against, failing when a token in it vanished.

    Raises:
        _Unusable: A token substituted to nothing. A literal `equals: ""` is a deliberate check.
    """
    raw = _str_equals(j)
    if raw is None:
        return norm(json_text(j.equals))
    expected = args.text(raw)
    if not expected and find_tokens(raw):
        args.non_empty(raw, expected, "json equals")
    return expected


def _str_equals(j: VarJson) -> str | None:
    """The `equals` text that may hold a token: only a string can."""
    return j.equals if isinstance(j.equals, str) else None


def _text_problems(m: VarMatch, compared: str, args: _Args) -> list[str]:
    """The unmet `contains` / `excludes` / `matches` conditions, each as one reason fragment."""
    problems: list[str] = []
    for raw in m.contains or []:
        args.check_bound(raw)
        expected = args.text(raw)
        args.non_empty(raw, expected, "contains")
        if expected not in compared:
            problems.append(f"contains {_quoted(args.shown(raw))} not found")
    for raw in m.excludes or []:
        args.check_bound(raw)
        expected = args.text(raw)
        args.non_empty(raw, expected, "excludes")
        if expected in compared:
            problems.append(f"excludes {_quoted(args.shown(raw))} but it is present")
    if m.matches is not None:
        args.check_bound(m.matches)
        pattern = args.pattern(m.matches)
        args.non_empty(m.matches, pattern, "matches")
        if _compile(pattern, "matches").search(compared) is None:
            problems.append(f"matches {_quoted(args.shown(m.matches))} did not match")
    return problems


def _problems(
    m: VarMatch, text: str, scope: VarScope, args: _Args, norm: _Normalizer, quiet: bool
) -> tuple[list[str], bool]:
    """Every unmet condition, and whether any of them is one that shows the value's start.

    Raises:
        _Unusable: The value or an argument cannot be judged at all.
    """
    if len(text) > MAX_CHARS:
        raise _Unusable(f"var {m.name} exceeds {MAX_CHARS} characters")
    problems = _text_problems(m, norm(text), args)
    # A text condition's failure shows the value's start; a `json` one already names what it found.
    # An argument naming a quiet token also withholds it: a failed `excludes` means the value holds
    # that token's value, and an excerpt cut through a secret would escape whole-value masking.
    text_args = [*(m.contains or []), *(m.excludes or []), *([m.matches] if m.matches else [])]
    excerpt = bool(problems) and not any(args.names_quiet(a) for a in text_args)
    if m.json_ is not None:
        failure = _eval_json(m.json_, text, args, scope.bindings, norm, quiet)
        if failure is not None:
            problems.append(failure)
    return problems, excerpt


def eval_var(m: VarMatch, scope: VarScope | None) -> AssertionResult:
    """Evaluate a `var` assertion. Total: a failed or unusable check returns a not-ok result."""
    norm = _normalizer(m.normalize)
    args = _Args(scope, norm) if scope is not None else None
    detail = _detail(m, args.shown if args is not None else (lambda s: s))
    if scope is None or args is None:
        return AssertionResult(False, "var", detail, "no variables are available to this check")
    key = f"vars.{m.name}"
    if key not in scope.bindings:
        return AssertionResult(False, "var", detail, f"var {m.name} is not set")
    text = str(scope.bindings[key])
    quiet = scope.is_quiet(m.name)
    try:
        problems, excerpt = _problems(m, text, scope, args, norm, quiet)
    except _Unusable as e:
        return AssertionResult(False, "var", detail, f"var {m.name}: {e}")
    if not problems:
        return AssertionResult(True, "var", detail)
    reason = f"var {m.name}: " + "; ".join(problems)
    if excerpt and not quiet:
        reason += f"; value: {_shown(text)}"
    return AssertionResult(False, "var", detail, reason)
