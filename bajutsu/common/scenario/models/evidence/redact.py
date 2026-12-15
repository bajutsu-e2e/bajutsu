"""What the evidence writer removes before anything reaches disk."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

import re2
from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model

# `cookie` and `set-cookie` carry one credential, so releasing or masking either moves both.
COOKIE_HEADERS = frozenset({"cookie", "set-cookie"})


def with_cookie_linkage(names: set[str]) -> set[str]:
    """`names` with both cookie headers whenever it holds either."""
    return names | COOKIE_HEADERS if names & COOKIE_HEADERS else names


def default_replacement(name: str) -> str:
    """What a pattern writes over a match when its entry declares no `replace` (BE-0539)."""
    return f"[masked:{name}]"


class RedactRegex(Protocol):
    """The slice of a compiled RE2 pattern the redaction code reads (`re2` ships no stubs)."""

    def search(self, text: str) -> object | None:
        """The first match in `text`, or None."""

    def sub(self, repl: Callable[[Any], str], text: str) -> str:
        """`text` with every match replaced by `repl(match)`."""


def compile_redact_regex(regex: str) -> RedactRegex:
    """Compile a pattern with RE2, which matches in time linear in the input (BE-0539).

    RE2's own stderr logging is off: the caller reports the failure, naming the rule.
    """
    options = re2.Options()
    options.log_errors = False
    compiled: RedactRegex = re2.compile(regex, options)
    return compiled


class RedactPattern(_Model):
    """One user-defined masking rule: text matching `regex` is overwritten with `replace` (BE-0539).

    `regex` has RE2 semantics and matches one line at a time. `replace` is a literal, never a
    template, so a rule cannot write the matched text back out. It cannot be empty: a screen
    fingerprint reads whether a field holds a value, and a masked field must still read as filled.
    """

    name: str = Field(
        min_length=1,
        description="Unique name of the rule, shown in diagnostics and used to merge rules across configs.",
    )
    regex: str = Field(
        min_length=1,
        description="RE2 expression matched against one line at a time; it must not match an empty string.",
    )
    replace: str = Field(
        default="",
        description="Literal text written over each match; defaults to `[masked:<name>]` and cannot be empty when given.",
    )

    @model_validator(mode="after")
    def _check_rule(self) -> RedactPattern:
        try:
            compiled = compile_redact_regex(self.regex)
        except re2.error as e:
            reason = e.args[0].decode() if isinstance(e.args[0], bytes) else str(e)
            raise ValueError(
                f"redact.patterns rule {self.name!r}: invalid regex ({reason}); expressions use "
                "RE2 syntax, which has no backreference or lookaround"
            ) from None
        if compiled.search("") is not None:
            raise ValueError(
                f"redact.patterns rule {self.name!r}: the regex matches an empty string"
            )
        if "replace" not in self.model_fields_set:
            self.replace = default_replacement(self.name)
        elif not self.replace:
            raise ValueError(f"redact.patterns rule {self.name!r}: `replace` cannot be empty")
        return self


class Redact(_Model):
    """Redaction config — element `labels`, network `headers`, and JSON `fields` to scrub from evidence.

    Each list names items that are zeroed out before evidence is written to the report.
    A standard set of credential-bearing headers (`authorization`, `cookie`, `set-cookie`, …)
    is masked by default (BE-0130); `unmask_headers` is the explicit, visible opt-out that
    releases a specific default — turning off protection is never the mere absence of `redact:`.

    Two element-level defaults join that header set (BE-0331) and take the same shape of opt-out:
    a field the platform itself marks secret, and a field whose identifier or label names a
    credential. Both cover cases a caller should never have to configure, so each releases only
    through its own explicit flag.

    `patterns` (BE-0539) masks by shape rather than by name, for data like an email address whose
    value no run knows in advance. It is a config-only key: a scenario that declares it is refused.
    """

    labels: list[str] = Field(
        default_factory=list,
        description="Element labels whose value is masked in element evidence.",
    )
    headers: list[str] = Field(
        default_factory=list,
        description="Header names masked in network evidence, in addition to the built-in credential headers.",
    )
    fields: list[str] = Field(
        default_factory=list,
        description="JSON field names whose values are masked in written evidence.",
    )
    patterns: list[RedactPattern] = Field(
        default_factory=list,
        description="Shape-based masking rules for values no run knows in advance; accepted in config only.",
    )
    unmask_headers: list[str] = Field(
        default_factory=list,
        alias="unmaskHeaders",
        description="Built-in masked header names to leave unmasked.",
    )
    unmask_secure_fields: bool = Field(
        default=False,
        alias="unmaskSecureFields",
        description="Stop masking fields the platform marks as secure text entry.",
    )
    unmask_credential_names: bool = Field(
        default=False,
        alias="unmaskCredentialNames",
        description="Stop masking fields whose identifier or label names a credential.",
    )

    def extended_by(self, extra: Redact | None) -> Redact:
        """This config with a scenario's `labels` / `headers` / `fields` added, never removed.

        A scenario can only widen what the config masks. Its `unmask*` flags and `patterns` are
        not read here (the scenario loader refuses them), and a header the config released
        through `unmask_headers` returns to the masked set when the scenario names it.
        """
        if extra is None:
            return self
        # `Redactor` masks `headers - unmask_headers` with cookie / set-cookie tied together, so a
        # surviving opt-out would let a scenario's widening of that header silently mask nothing.
        named = with_cookie_linkage({h.lower() for h in extra.headers})
        return self.model_copy(
            update={
                "labels": list(dict.fromkeys([*self.labels, *extra.labels])),
                "headers": list(dict.fromkeys([*self.headers, *extra.headers])),
                "fields": list(dict.fromkeys([*self.fields, *extra.fields])),
                "unmask_headers": [h for h in self.unmask_headers if h.lower() not in named],
            }
        )

    @model_validator(mode="after")
    def _unique_pattern_names(self) -> Redact:
        seen: set[str] = set()
        for pattern in self.patterns:
            if pattern.name in seen:
                raise ValueError(f"redact.patterns: two rules are named {pattern.name!r}")
            seen.add(pattern.name)
        return self
