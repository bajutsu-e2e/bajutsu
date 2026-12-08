"""What the evidence writer removes before anything reaches disk."""

from __future__ import annotations

import re2
from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model


def default_replacement(name: str) -> str:
    """What a pattern writes over a match when its entry declares no `replace` (BE-0539)."""
    return f"[masked:{name}]"


def compile_redact_regex(regex: str) -> re2._Regexp[str]:
    """Compile a pattern with RE2, which matches in time linear in the input (BE-0539).

    RE2's own stderr logging is off: the caller reports the failure, naming the rule.
    """
    options = re2.Options()
    options.log_errors = False
    return re2.compile(regex, options)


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

    @model_validator(mode="after")
    def _unique_pattern_names(self) -> Redact:
        seen: set[str] = set()
        for pattern in self.patterns:
            if pattern.name in seen:
                raise ValueError(f"redact.patterns: two rules are named {pattern.name!r}")
            seen.add(pattern.name)
        return self
