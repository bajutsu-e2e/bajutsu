"""Redaction — mask secrets in captured evidence before it is written.

Driven by the resolved `Redact` config (header names, body/field names, and
accessibility labels). Free-text evidence (the device log, app trace) is scrubbed
by key→value patterns; the element tree is scrubbed structurally (an element's
value is masked when its label is configured, or when the value itself contains a
masked key). Images (screenshots/video) cannot be masked and are left as-is.
"""

from __future__ import annotations

import base64
import binascii
import copy
import html
import json
import logging
import re
import urllib.parse
from collections.abc import Callable, Sequence
from typing import Any

from bajutsu.common.drivers import base
from bajutsu.common.evidence.body_redaction import (
    is_form,
    mask_form,
    mask_url,
    mask_urls_in,
    mask_xml,
    parse_json,
)
from bajutsu.common.evidence.patterns import (
    PatternCounter,
    PatternMasker,
    PlaceholderTable,
    Scope,
    mask_tree,
)
from bajutsu.common.scenario import Redact
from bajutsu.common.scenario.models.evidence.redact import with_cookie_linkage

_logger = logging.getLogger(__name__)

PLACEHOLDER = "[REDACTED]"


_PART_NAME = re.compile(r'Content-Disposition: form-data; name="([^"]*)"')
_PART_FILENAME = re.compile(r'filename="[^"]*"')
_PART_TYPE = re.compile(r"Content-Type: [^\r\n]*")
_FILE_REF = re.compile(r"\[file:(\d+)\]")
_BOUNDARY = re.compile(r"boundary=([^;\s]+)")


def _content_type(headers: Any) -> str:
    """The `Content-Type` in a recorded header dict, or an empty string."""
    if isinstance(headers, dict):
        for name, value in headers.items():
            if str(name).lower() == "content-type" and isinstance(value, str):
                return value
    return ""


def _multipart_boundary(headers: Any) -> str | None:
    """The boundary of a recorded `multipart/form-data` request, or None for any other body."""
    value = _content_type(headers)
    if not value.lower().startswith("multipart/form-data"):
        return None
    m = _BOUNDARY.search(value)
    return m.group(1) if m else None


def _encoded_variants(value: str) -> set[str]:
    """Common encodings of a known secret value (BE-0153).

    A secret bound via `${secrets.X}` reaches evidence verbatim but often *encoded* — a
    URL query param is percent-encoded, so its literal bytes never appear. Masking these
    known encodings of a known value stays cheap and precise (we encode the value, then
    search for that), unlike decoding every string in evidence. The literal itself is not
    returned here; the caller already masks it.
    """
    percent = {
        urllib.parse.quote(value),  # default safe='/' — leaves path separators
        urllib.parse.quote(value, safe=""),  # encode everything, including '/'
        urllib.parse.quote_plus(value),  # form encoding — space becomes '+'
    }
    variants = {
        *percent,
        # RFC 3986 lets an encoder write the hex digits in either case.
        *(_PERCENT_TRIPLET.sub(lambda m: m.group(0).lower(), p) for p in percent),
        *_base64_forms(value),
        html.escape(value),  # HTML attribute / text: & < > " '
        json.dumps(value)[1:-1],  # JSON string body, minus the surrounding quotes
        json.dumps(value, ensure_ascii=False)[1:-1],  # the same from a writer that keeps non-ASCII
    }
    return {v for v in variants if v != value}


_PERCENT_TRIPLET = re.compile(r"%[0-9A-F]{2}")
# Below this length a value's base64 is a few characters that ordinary text holds by chance.
_BASE64_MIN_LENGTH = 6


def _base64_forms(value: str) -> set[str]:
    """The standard and URL-safe base64 of *value*, padded and not."""
    raw = value.encode("utf-8", "replace")
    if len(raw) < _BASE64_MIN_LENGTH:
        return set()
    forms = {base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode()}
    return forms | {f.rstrip("=") for f in forms}


# `Authorization: Basic <base64(user:pass)>` — the token is standard-base64 (no urlsafe).
_BASIC_AUTH = re.compile(r"(?i)(Basic\s+)([A-Za-z0-9+/]+={0,2})")

# BE-0130: credential-bearing headers masked by name even when a scenario omits `redact:`,
# so a shared/AI-bound network.json never hands over a live token by default. An author who
# genuinely needs a raw value opts out visibly via `redact.unmaskHeaders`.
DEFAULT_SENSITIVE_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "x-auth-token",
    }
)

# `cookie` (client→server) and `set-cookie` (server→client) carry the same secret in
# opposite directions, so naming — or unmasking — either covers both.

# BE-0331: an element whose identifier or label names a credential has its value masked with no
# configuration, the second of the two defaults whose secrecy is knowable at capture time. Kept
# small and documented rather than clever — a rule an author cannot predict is one they cannot rely
# on. Both `apikey` and `api_key` are listed because `_` is a word character, so one word-boundary
# match never covers the other.
DEFAULT_CREDENTIAL_NAME_WORDS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "apikey",
        "api_key",
        "credential",
        "otp",
        "pin",
    }
)

# Matched case-insensitively on word boundaries, so `settings.apikey` hits (the leak that motivated
# BE-0331) while an unrelated `pinned` does not.
_CREDENTIAL_NAME = re.compile(
    r"(?i)\b(?:" + "|".join(re.escape(w) for w in sorted(DEFAULT_CREDENTIAL_NAME_WORDS)) + r")\b"
)

# BE-0331's pattern backstop: high-confidence credential *shapes*, masked wherever they appear in
# text an artifact is about to carry. This is the rule that needs to know neither a configured name
# nor the value in advance, so it is the only one that can reach a value the tool itself generated
# (an AI guide inventing a realistic API key) or one an uploading worker's host holds no secrets for.
# Literal regular expressions only — no model is consulted, so prime directive 1 is untouched.
CREDENTIAL_SHAPES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("anthropicApiKey", re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}")),
    ("awsAccessKeyId", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("githubToken", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    # The `eyJ` prefix is base64 of a JSON object's opening, so requiring it keeps this from
    # matching any three dot-separated tokens.
    ("jsonWebToken", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    # Mask the whole block when its END line is present, so the key body goes with the header; an
    # unterminated header still masks on its own rather than being passed over.
    (
        "pemPrivateKey",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----)?",
            re.S,
        ),
    ),
)


def mask_credential_shapes(text: str) -> tuple[str, list[str]]:
    """Mask recognizable credential shapes in text, and name the shapes that matched.

    The caller warns on a non-empty second element: a value reaching the backstop means an earlier,
    more precise rule should have caught it, so the match is worth surfacing rather than masking
    silently.
    """
    matched: list[str] = []
    for name, pattern in CREDENTIAL_SHAPES:
        text, count = pattern.subn(PLACEHOLDER, text)
        if count:
            matched.append(name)
    return text, matched


_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_PEM_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")
# How many lines a private key block may run before an END that never came is given up on. An RSA
# 4096 key is about 50 lines of base64, so a longer block is not a key, and masking every later
# line of a log would hide far more than any key.
PEM_MAX_LINES = 200


class LineCredentialMasker:
    """`mask_credential_shapes` for text that arrives one line at a time (BE-0449).

    The pattern backstop masks a whole private key block when it sees the BEGIN and END lines in
    one text. A live log arrives line by line, so a per-line pass would mask the header and let the
    key body through. This masker remembers that a block is open: every line up to the END line is
    replaced whole, and a block with no END stops being masked after `PEM_MAX_LINES` lines.
    """

    def __init__(self) -> None:
        self._in_pem = 0  # lines masked in the open block; 0 when no block is open

    def mask(self, line: str) -> str:
        """*line* with every credential shape masked, given the lines seen before it."""
        if self._in_pem:
            self._in_pem += 1
            end = _PEM_END.search(line)
            if end is not None:
                self._in_pem = 0
                return PLACEHOLDER + mask_credential_shapes(line[end.end() :])[0]
            if self._in_pem <= PEM_MAX_LINES:
                return PLACEHOLDER + ("\n" if line.endswith("\n") else "")
            self._in_pem = 0  # no END within the bound: not a key, stop hiding the log
        begin = _PEM_BEGIN.search(line)
        if begin is not None and _PEM_END.search(line, begin.end()) is None:
            self._in_pem = 1
        return mask_credential_shapes(line)[0]


def _as_str(value: Any) -> str | None:
    """A JSON field as text, or None when it is absent or another type."""
    return value if isinstance(value, str) else None


def names_credential(*texts: str | None) -> bool:
    """Whether any of an element's names (its identifier, its label) names a credential."""
    return any(_CREDENTIAL_NAME.search(t) for t in texts if t)


def _masked(m: re.Match[str]) -> str:
    """The key, then the placeholder — quoted whenever the pattern consumed a JSON value.

    Only the JSON pattern captures the value (group 2), hence the arity check, and its replacement
    has to stay valid *in place*: a quoted string is legal JSON wherever a value of any type stood,
    while the bare `"token": [REDACTED]` a plain placeholder leaves behind is not — so a number or a
    literal is quoted too, not just a string.
    """
    if m.re.groups > 1:
        return f'{m.group(1)}"{PLACEHOLDER}"'
    return m.group(1) + PLACEHOLDER


def _patterns(keys: list[str]) -> list[re.Pattern[str]]:
    """For each key, patterns that capture the key (group 1) and consume its value."""
    pats: list[re.Pattern[str]] = []
    for key in keys:
        k = re.escape(key)
        # JSON: "key": "value"  or  "key": value — group 2 is the consumed value, so `_masked` can
        # tell a quoted value (whose quotes must survive) from a bare one.
        pats.append(re.compile(rf'("{k}"\s*:\s*)("(?:[^"\\]|\\.)*"|[^\s,}}\]]+)', re.I))
        # query / key=value
        pats.append(re.compile(rf"(?i)\b({k}\s*=\s*)[^\s&;,\"]+"))
        # header-ish: key: value-to-end-of-line
        pats.append(re.compile(rf"(?i)\b({k}\s*:\s*).+"))
    return pats


def _search_terms(raw_values: list[str]) -> list[str]:
    """Each value plus its common encodings (BE-0153), longest first.

    Longest first so a term that is a substring of another never leaves a partial leak.
    """
    raw = set(raw_values)
    terms = raw | {enc for v in raw for enc in _encoded_variants(v)}
    return sorted(terms, key=len, reverse=True)


class Redactor:
    """Applies a `Redact` config to evidence. A no-op when nothing is configured.

    `values` are literal secret values (resolved from the environment) masked wherever
    they appear — this catches a secret the app echoes into a log / element / response,
    which key-based patterns alone would miss. Longest values are masked first so a value
    that is a substring of another does not leave a partial leak.

    `redact.patterns` (BE-0539) has entry points of its own (`mask_patterns`, `mask_tree`,
    `mask_printed`), which the sink runs after the passes above: a rule that rewrote part of a token
    first would hide it from the credential backstop. `redact_text` and the other `redact_*` methods
    never apply a rule, so a writer that must keep the author's text intact stays untouched.

    `counter` records how often each rule matched. `placeholders`, set on the AI authoring paths,
    numbers the placeholders instead of writing each rule's `replace`.
    """

    def __init__(
        self,
        redact: Redact | None,
        values: list[str] | None = None,
        *,
        counter: PatternCounter | None = None,
        placeholders: PlaceholderTable | None = None,
    ) -> None:
        redact = redact or Redact()
        self._rules = PatternMasker(redact.patterns)
        self._counter = counter
        self._placeholders = placeholders
        if counter is not None:
            counter.register(self._rules.names)
        self._keys: list[str] = [*redact.headers, *redact.fields]
        # The same configured names, matched against a *structure's* keys rather than serialized
        # text, so `redact_structure` can mask a value the key patterns must never be shown.
        self._key_names: set[str] = {k.lower() for k in self._keys}
        masked = set(DEFAULT_SENSITIVE_HEADERS) | with_cookie_linkage(
            {h.lower() for h in redact.headers}
        )
        unmasked = with_cookie_linkage({h.lower() for h in redact.unmask_headers})
        self._header_names: set[str] = masked - unmasked
        self._labels: set[str] = set(redact.labels)
        # BE-0331's two element defaults run unless explicitly released, so they hold on a run that
        # configures no `redact:` at all — a `crawl`, which has no scenario to carry one.
        self._mask_secure_fields = not redact.unmask_secure_fields
        self._mask_credential_names = not redact.unmask_credential_names
        self._patterns = _patterns(self._keys)
        self._raw_values: list[str] = [v for v in (values or []) if v]
        self._values = _search_terms(self._raw_values)
        # Values an `eval` step derived from a secret mid-scenario (BE-0472), kept apart from the
        # configured ones: a derived value can be a single character, so it masks free text and a
        # structure's string leaves but never the pass over a serialized document, where replacing
        # "1" would turn `1.5` into `[REDACTED].5` and the artifact would stop parsing.
        self._derived: list[str] = []
        self._derived_terms: list[str] = []

    def without_accounting(self) -> Redactor:
        """A copy that masks the same but counts no match and numbers no placeholder.

        For a pass that only reads what a later write will produce, such as the step chain
        (BE-0581): its matches must not count twice nor shift the placeholders the write assigns.
        """
        clone = copy.copy(self)
        clone._counter = None  # noqa: SLF001  # this class's own copy
        clone._placeholders = None  # noqa: SLF001
        return clone

    def with_values(self, extra: Sequence[str]) -> Redactor:
        """A new redactor that also masks *extra*, values derived mid-scenario (BE-0472).

        The original is left as it was: a run shares its redactors across worker threads, and a value
        an `eval` step derives from a secret belongs to that scenario alone.
        """
        new = [v for v in dict.fromkeys(extra) if v and v not in self._derived]
        if not new:
            return self
        clone = copy.copy(self)
        clone._derived = [*self._derived, *new]  # noqa: SLF001  # this class's own copy
        clone._derived_terms = _search_terms(clone._derived)  # noqa: SLF001
        return clone

    @property
    def active(self) -> bool:
        return bool(
            self._keys or self._labels or self._values or self._derived_terms or self._rules
        )

    @property
    def has_patterns(self) -> bool:
        """Whether any `redact.patterns` rule is configured."""
        return bool(self._rules)

    @property
    def pattern_counts(self) -> dict[str, int] | None:
        """The run's match count per rule, or None when this redactor counts nothing."""
        counts = self._counter.snapshot() if self._counter is not None else None
        return counts or None

    def mask_patterns(self, text: str) -> str:
        """Apply the `redact.patterns` rules to free text, line by line, counting the matches."""
        return self._rules.mask(text, counter=self._counter, table=self._placeholders)

    def mask_printed(self, text: str) -> str:
        """`mask_patterns` for app text the run prints, which no manifest count includes."""
        return self._rules.mask(text, table=self._placeholders)

    def mask_leaf(self, text: str) -> str:
        """One string leaf: the secret values, then the credential shapes, then the rules."""
        masked, shapes = mask_credential_shapes(self.redact_derived(self.redact_values(text)))
        if shapes:
            _logger.warning(
                "masked a recognizable credential shape (%s) — an earlier redaction rule should "
                "have covered it",
                ", ".join(shapes),
            )
        return self.mask_patterns(masked)

    def mask_tree(self, data: Any, scope: Scope) -> Any:
        """Apply `mask_leaf` to every string leaf *scope* does not keep; a no-op without rules."""
        if not self._rules:
            return data
        return mask_tree(data, self.mask_leaf, scope)

    def numbered(self) -> Redactor:
        """A copy whose rules write numbered placeholders, for text sent to a model (BE-0539)."""
        clone = copy.copy(self)
        clone._placeholders = PlaceholderTable()  # noqa: SLF001  # this class's own copy
        return clone

    def for_evidence(self) -> Redactor:
        """A copy that writes each rule's `replace`, for the artifacts of a `numbered` redactor."""
        if self._placeholders is None:
            return self
        clone = copy.copy(self)
        clone._placeholders = None  # noqa: SLF001  # this class's own copy
        return clone

    def restore_placeholders(self, data: Any) -> Any:
        """What the model returned, with each numbered placeholder replaced by its real value."""
        return data if self._placeholders is None else self._placeholders.restore(data)

    @property
    def has_label_rules(self) -> bool:
        """Whether `redact.labels` configures any structural, by-label masking.

        `redact_elements` can honor a label rule (it has the parsed tree, so it knows which
        element's `value` to blank); `redact_text` cannot — free text carries no element/label
        structure to match against, only key patterns and literal secret values. A caller writing
        an artifact `redact_elements` would mask (but this redactor can only run `redact_text`
        over) needs to know that gap exists, rather than silently writing an unmasked superset.
        """
        return bool(self._labels)

    def redact_text(self, text: str) -> str:
        """Mask secrets in free text (logs/traces).

        Masks the value after any configured key, and any literal secret value.
        """
        for pattern in self._patterns:
            text = pattern.sub(_masked, text)
        return self.redact_derived(self.redact_values(text))

    def redact_quoted(self, text: str) -> str:
        """Mask the known values as `repr` spells them, the way an exception message quotes input."""
        spellings: set[str] = set()
        for value in (*self._raw_values, *self._derived):
            raw = value.encode("utf-8", "replace")
            # The appended pair of quotes forces the spelling that escapes `'`.
            spellings |= {repr(value)[1:-1], repr(value + "'\"")[1:-4]}
            spellings |= {repr(raw)[2:-1], repr(raw + b"'\"")[2:-4]}
        for spelling in sorted(spellings, key=len, reverse=True):
            text = text.replace(spelling, PLACEHOLDER)
        return text

    def redact_derived(self, text: str) -> str:
        """Mask the values derived mid-scenario (BE-0472) in free text or one string value.

        Never run over a serialized document; see `__init__` for why.
        """
        for value in self._derived_terms:
            text = text.replace(value, PLACEHOLDER)
        return text

    def redact_values(self, text: str) -> str:
        """Mask only the literal secret values (and a Basic-auth token carrying one) in text.

        The key-free half of `redact_text`, split out because it is the only half safe to run over a
        *serialized* document: a key pattern reaches to end of line, so inside a JSON string it eats
        the closing quote and the artifact stops parsing. The sink pairs this with
        `redact_structure`, which applies the key rules where the structure still exists.
        """
        # Decode Basic-auth tokens before the literal-value pass: a secret whose bytes happen
        # to fall inside a base64 token would otherwise splice PLACEHOLDER into it, breaking the
        # decode and leaking the token's tail. Masking the whole token first avoids that.
        if self._raw_values:
            text = self._redact_basic_auth(text)
        for value in self._values:
            text = text.replace(value, PLACEHOLDER)
        return text

    def redact_json(self, body: str, *, indent: int | None = 2) -> str:
        """`redact_values` for a serialized JSON document, keeping it parseable.

        Replacing text in the document would turn a number holding a numeric secret into a bare
        placeholder, so the values are masked on the parsed tree and a matching number becomes a
        string. A document that masking leaves unchanged is returned as it came.

        Args:
            body: The document `json.dumps` wrote.
            indent: The layout to write a masked document in; None writes it compact.
        """
        if not self._values:
            return body
        data = json.loads(body)
        masked = self._mask_names_and_numbers(data, self.redact_values)
        if masked == data:
            return body
        separators = (",", ":") if indent is None else None
        return json.dumps(masked, ensure_ascii=False, indent=indent, separators=separators)

    def redact_derived_tree(self, data: Any) -> Any:
        """`redact_derived` over a parsed document's key names, strings, and numbers.

        For a document a recorder wrote: `redact_structure` leaves its key names and numbers alone,
        and `redact_json` masks the configured values only.
        """
        if not self._derived_terms:
            return data
        return self._mask_names_and_numbers(data, self.redact_derived)

    def redact_structure(self, data: Any, *, keys: bool = True) -> Any:
        """Mask secrets in a JSON-shaped structure, before anything serializes it.

        Keys are matched against the structure's own names and text rules against its string leaves,
        so a document whose shape carries no dedicated rule (`wait-timeout.json`, a manifest) is
        covered without a key pattern ever meeting a delimiter it would consume. Masking a keyed
        value with the placeholder *string* keeps the document valid whatever type it replaced.

        `keys=False` keeps the string-leaf half and drops the key match, for a document whose names
        are Bajutsu's own control schema rather than an app's data. `redact.fields` is a vocabulary
        of app body field names, so a target that happens to call a body field `label`, `key` or
        `path` would otherwise rewrite that control data — and the caller reading the artifact back
        resolves nothing, or walks a masked string character by character (BE-0331).
        """
        if not self.active:
            return data
        if isinstance(data, dict):
            return {
                k: PLACEHOLDER
                if keys and isinstance(k, str) and k.lower() in self._key_names
                else self.redact_structure(v, keys=keys)
                for k, v in data.items()
            }
        # A tuple serializes as an array just like a list, so skipping it here would let a keyed
        # value inside one reach the artifact unmasked with nothing raised — and a document built
        # from `dataclasses.asdict` keeps its tuples. The masked copy is a list; the next stop is
        # `json.dumps`, which cannot tell the two apart.
        if isinstance(data, list | tuple):
            return [self.redact_structure(v, keys=keys) for v in data]
        if isinstance(data, str):
            return self.redact_text(data)
        return data

    def _redact_basic_auth(self, text: str) -> str:
        """Mask a `Basic <base64>` token whose decoded `user:pass` carries a known secret.

        Forward-encoding cannot reach this: the username is unknown, so the base64 form is
        not derivable from the password alone. Decoding is scoped to the bounded token that
        follows `Basic ` — not a decode-everything scan — so it stays cheap and precise.
        """

        def mask(m: re.Match[str]) -> str:
            try:
                decoded = base64.b64decode(m.group(2), validate=True).decode("utf-8", "replace")
            except (binascii.Error, ValueError):
                return m.group(0)  # not valid base64 — leave it
            if any(v in decoded for v in self._raw_values):
                return m.group(1) + PLACEHOLDER
            return m.group(0)

        return _BASIC_AUTH.sub(mask, text)

    def masks_by_default(
        self, *, identifier: str | None, label: str | None, traits: list[str] | None = None
    ) -> bool:
        """Whether a BE-0331 default masks this field's value with no configuration.

        Either the platform marked the field secret, or its identifier or label names a credential.
        Public because the same two rules govern a value an artifact records *about* a field — a
        crawl action's typed text — where no `Element` survives to apply them structurally.
        """
        if self._mask_secure_fields and base.Trait.SECURE_TEXT_FIELD in (traits or []):
            return True
        return self._mask_credential_names and names_credential(identifier, label)

    @staticmethod
    def _scrub_text(el: base.Element, scrub: Callable[[str], str]) -> None:
        """Apply `scrub` to the element fields that can carry a secret in their text.

        The one place that names those fields, so a pass cannot cover `value` and miss `label`.
        """
        if isinstance(value := el.get("value"), str):
            el["value"] = scrub(value)
        if isinstance(label := el.get("label"), str):
            el["label"] = scrub(label)

    def redact_elements(self, elements: list[base.Element]) -> list[base.Element]:
        """Mask secrets in an element tree.

        Mask an element's value fully when a default applies (BE-0331) or its label is configured;
        otherwise scrub the label/value text in case a secret is embedded there.
        """
        # The two defaults run regardless of `active`, the way `redact_exchange` already runs the
        # default header set: protection that arrives only when someone remembers to ask for it is
        # absent on the runs that need it most.
        if not (self.active or self._mask_secure_fields or self._mask_credential_names):
            return elements
        out: list[base.Element] = []
        for el in elements:
            new = el.copy()
            if new.get("label") in self._labels:
                new["value"] = PLACEHOLDER
            else:
                self._scrub_text(new, self.redact_text)
                # Blanking the value comes *after* the text scrub rather than instead of it: a
                # credential-named field often carries the secret in its label too, and skipping the
                # scrub would mask the value while leaving that label verbatim.
                if self.masks_by_default(
                    identifier=el.get("identifier"),
                    label=el.get("label"),
                    traits=el.get("traits"),
                ):
                    new["value"] = PLACEHOLDER
            if self._placeholders is not None:
                # A model's tree is rendered into prompt lines afterwards, where a rule anchored to
                # the whole value would no longer match, so the numbered pass runs on each value
                # here as well as at the model boundary (BE-0539).
                self._scrub_text(new, self.mask_patterns)
            out.append(new)
        return out

    def redact_screen_map(self, screen_map: dict[str, Any]) -> dict[str, Any]:
        """Mask the input values a crawl's screen map records (BE-0331).

        A screen-map action is not an `Element`, so `redact_elements` cannot see the pairing between
        what an action targets and the value it entered; it is not a network exchange either, and the
        two defaults are structural, so a free-text pass over the serialized map reaches neither.
        This keys the same defaults on each action's own target and on the masked-input flag the
        crawl recorded beside it, and masks that action's value.

        Only the three places `screenmap_dict` puts a serialized action are rewritten, and a key the
        map does not carry is not added, so the artifact's shape is unchanged.
        """
        out = dict(screen_map)
        if isinstance(crashes := out.get("crashes"), list):
            out["crashes"] = [self._redact_action_list(c, "actions") for c in crashes]
        if isinstance(paths := out.get("paths"), dict):
            out["paths"] = {fp: self._redact_actions(acts) for fp, acts in paths.items()}
        if isinstance(pruned := out.get("pruned"), list):
            out["pruned"] = [self._redact_action_list(p, "path") for p in pruned]
        return out

    def _redact_action_list(self, holder: Any, key: str) -> Any:
        if not isinstance(holder, dict):
            return holder
        return {**holder, key: self._redact_actions(holder.get(key))}

    def _redact_actions(self, actions: Any) -> Any:
        if not isinstance(actions, list):
            return actions
        return [self._redact_action(a) for a in actions]

    def _redact_action(self, action: Any) -> Any:
        if not isinstance(action, dict):
            return action
        out = dict(action)
        # `secure` is the crawl's record of the platform's own marking, so it stands in for the
        # trait the map no longer carries an element to read.
        masked = self.masks_by_default(
            identifier=_as_str(out.get("target")),
            label=_as_str(out.get("label")),
            traits=[base.Trait.SECURE_TEXT_FIELD] if out.get("secure") else [],
        )
        if isinstance(value := out.get("value"), str):
            out["value"] = PLACEHOLDER if masked else self.redact_text(value)
        if isinstance(fields := out.get("fields"), list):
            out["fields"] = [self._redact_field(f, masked) for f in fields]
        return out

    def _redact_field(self, field: Any, action_masked: bool) -> Any:
        """Mask one `[id, value]` pair of a fill action.

        A fill's `secure` flag is the OR across its fields, so one masked input masks the whole
        action's values. Over-masking a companion field is the safe direction: the map records the
        values as one list, and under-masking would leak.
        """
        if not (isinstance(field, list) and len(field) == 2 and isinstance(field[1], str)):
            return field
        fid = _as_str(field[0])
        masked = action_masked or self.masks_by_default(identifier=fid, label=None)
        return [field[0], PLACEHOLDER if masked else self.redact_text(field[1])]

    def redact_exchange(self, exchange: dict[str, Any]) -> dict[str, Any]:
        """Mask secrets in one network-exchange dict.

        A header value is masked whole when its name is a sensitive header — the built-in
        default set plus any the scenario named (BE-0130), so header masking runs even when
        the redactor is otherwise inactive. Any other header value, and the url, have their query
        masked by name, then are scrubbed as free text. A body is read by its format
        (`_redact_body`) so a named key's whole value goes, with the text patterns as the fallback.
        """
        # Default sensitive headers mask regardless of `active`, so this is only a no-op
        # when the built-in set has been fully unmasked and nothing else is configured.
        if not self.active and not self._header_names:
            return exchange
        out = dict(exchange)
        for key in ("requestHeaders", "responseHeaders"):
            headers = out.get(key)
            if isinstance(headers, dict):
                out[key] = {
                    k: PLACEHOLDER
                    if str(k).lower() in self._header_names
                    # A `Location` or `Referer` carries a query of its own.
                    else self.redact_text(mask_url(str(v), self._key_names, PLACEHOLDER))
                    for k, v in headers.items()
                }
        masked_files: set[int] = set()
        # From the unmasked headers: a masked `Content-Type` hides the boundary the body still holds.
        boundary = _multipart_boundary(exchange.get("requestHeaders"))
        if boundary is not None and isinstance(out.get("requestBody"), str):
            out["requestBody"], masked_files = self._mask_multipart_parts(
                out["requestBody"], boundary
            )
        if isinstance(url := out.get("url"), str):
            out["url"] = self.redact_text(mask_url(url, self._key_names, PLACEHOLDER))
        # `error` too: an `http` step's failure text can quote the url it sent (BE-0524).
        if isinstance(error := out.get("error"), str):
            # A transport error quotes a rejected value the way `repr` spells it.
            quoted = self.redact_quoted(error)
            out["error"] = self.redact_text(mask_urls_in(quoted, self._key_names, PLACEHOLDER))
        for key in ("request", "response"):
            body = out.get(f"{key}Body")
            if isinstance(body, str):
                content_type = _content_type(exchange.get(f"{key}Headers")).lower()
                out[f"{key}Body"] = self._redact_body(body, content_type)
        files = out.get("requestFiles")
        if isinstance(files, list):
            out["requestFiles"] = [
                self._redact_request_file(f, i in masked_files) for i, f in enumerate(files)
            ]
        return out

    def _redact_body(self, body: str, content_type: str) -> str:
        """Mask one body by its format, then as free text.

        A JSON body with a named key is rebuilt from its structure, so the key's whole value goes
        whatever its type, and the text patterns run on each string rather than across the document.
        """
        if not self._key_names or content_type.startswith("multipart/"):
            return self.redact_text(body)
        data, named = parse_json(body, self._key_names)
        if named:
            tree = self._mask_names_and_numbers(self.redact_structure(data), self.redact_derived)
            masked = json.dumps(tree, ensure_ascii=False, separators=(",", ":"))
            return self.redact_json(masked, indent=None)
        if data is None:
            if "xml" in content_type or body.lstrip().startswith("<"):
                body = mask_xml(body, self._key_names, PLACEHOLDER)
            elif is_form(body, content_type):
                body = mask_form(body, self._key_names, PLACEHOLDER)
        return self.redact_text(body)

    def _mask_names_and_numbers(self, data: Any, mask: Callable[[str], str]) -> Any:
        """*mask* over every key name, string, and number of a JSON-shaped tree.

        Applied per node so the document still parses, with a matching number becoming a string.
        """
        if isinstance(data, dict):
            masked: dict[str, Any] = {}
            for key, value in data.items():
                # Keys differing only in a masked value mask to one name; keep every entry.
                name = mask(key)
                while name in masked:
                    name += "_"
                masked[name] = self._mask_names_and_numbers(value, mask)
            return masked
        if isinstance(data, list):
            return [self._mask_names_and_numbers(v, mask) for v in data]
        if isinstance(data, str):
            return mask(data)
        if isinstance(data, int | float) and not isinstance(data, bool):
            text = json.dumps(data)
            return data if mask(text) == text else PLACEHOLDER
        return data

    def _mask_multipart_parts(self, body: str, boundary: str) -> tuple[str, set[int]]:
        """Blank each part of a recorded `multipart` body whose name is a `redact.fields` key (BE-0535).

        The key patterns for a JSON or form body do not match the multipart encoding, so the part's
        value, `filename` and `Content-Type` are masked here. Returns the body and the indexes of the
        file parts it masked, which name the `requestFiles` entries to mask the same way.
        """
        if not self._key_names:
            return body, set()
        masked: set[int] = set()
        pieces = body.split(f"--{boundary}")
        for i, piece in enumerate(pieces):
            m = _PART_NAME.search(piece)
            if m is None or m.group(1).lower() not in self._key_names:
                continue
            head, sep, rest = piece.partition("\r\n\r\n")
            if not sep:
                continue
            if (ref := _FILE_REF.fullmatch(rest.removesuffix("\r\n"))) is not None:
                masked.add(int(ref.group(1)))
            head = _PART_FILENAME.sub(f'filename="{PLACEHOLDER}"', head)
            head = _PART_TYPE.sub(f"Content-Type: {PLACEHOLDER}", head)
            pieces[i] = f"{head}{sep}{PLACEHOLDER}\r\n"
        return f"--{boundary}".join(pieces), masked

    def _redact_request_file(self, entry: Any, whole: bool) -> Any:
        """Mask one `requestFiles` entry's name and type as free text, or whole for a masked part."""
        if not isinstance(entry, dict):
            return entry
        out = dict(entry)
        for key in ("filename", "contentType"):
            value = out.get(key)
            if isinstance(value, str):
                out[key] = PLACEHOLDER if whole else self.redact_text(value)
        return out
