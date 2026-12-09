"""The web browser context's starting state: cookies, a storage-state file, and request headers.

Cookies and storage state are BE-0529; the scoped request headers are BE-0565.

One model serves both levels: a web target's `subject.context` and a scenario's
`preconditions.subject.context`, so a field has one spelling at both (BE-0452). The block is plain
data the runner applies before the first step; nothing in it waits, branches, or calls a model.
"""

from __future__ import annotations

import re
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, PrivateAttr, field_validator

from bajutsu.common.scenario.models._base import _Model

_HOOK_TOKEN = re.compile(r"\$\{\s*hooks\.[^}]+\}")


def holds_hook_token(path: str) -> bool:
    """Whether *path* is built from a `${hooks.*}` token, so it resolves only after the commands."""
    return _HOOK_TOKEN.search(path) is not None


class WebCookie(_Model):
    """One cookie for Playwright's `add_cookies`; `domain` defaults to the host of `subject.url`."""

    name: str = Field(min_length=1, description="Cookie name.")
    value: str = Field(description="Cookie value.")
    domain: str | None = Field(
        default=None, description="Cookie domain; the host of `subject.url` when omitted."
    )
    path: str = Field(default="/", description="Cookie path.")
    secure: bool = Field(default=False, description="Whether the cookie is sent over HTTPS only.")
    http_only: bool = Field(
        default=False,
        alias="httpOnly",
        description="Whether the cookie is hidden from page scripts.",
    )
    same_site: Literal["Strict", "Lax", "None"] | None = Field(
        default=None, alias="sameSite", description="SameSite policy: `Strict`, `Lax`, or `None`."
    )
    expires: float | None = Field(
        default=None, description="Expiry as a Unix timestamp in seconds."
    )

    @field_validator("domain")
    @classmethod
    def _domain_is_a_host(cls, v: str | None) -> str | None:
        if v is None:
            return v
        # `urlsplit` reads a bare host as a path, so prefix a scheme; anything it strips off as a
        # port or userinfo, and a space it keeps, means the value was never a bare hostname.
        host = urlsplit(f"//{v}").hostname
        if not v.strip(".") or host is None or host != v.lower() or " " in v:
            raise ValueError(f"cookie domain {v!r} is not a hostname")
        return v

    def key(self, default_domain: str) -> tuple[str, str, str]:
        """The identity two levels merge on: `name`, `domain`, `path`, each after its default."""
        return (self.name, (self.domain or default_domain).lower(), self.path)


# A header name is an RFC 9110 token.
_TOKEN = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
# The Fetch standard's forbidden request-header names: a page cannot set them, so a browser that
# let Bajutsu set them would no longer behave like one under test. `Cookie` goes in `cookies`.
_FORBIDDEN_HEADERS = frozenset(
    {
        "accept-charset",
        "accept-encoding",
        "access-control-request-headers",
        "access-control-request-method",
        "connection",
        "content-length",
        "cookie",
        "cookie2",
        "date",
        "dnt",
        "expect",
        "host",
        "keep-alive",
        "origin",
        "referer",
        "set-cookie",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
        "via",
    }
)
_FORBIDDEN_PREFIXES = ("proxy-", "sec-")
_DEFAULT_PORTS = {"http": 80, "https": 443}

# The browsers that carry the headers: CDP `Fetch` on Chromium (BE-0565), WebDriver BiDi on Firefox
# (BE-0568). WebKit has neither, and a local proxy needs certificate errors ignored.
HEADER_BROWSERS = frozenset({"chromium", "chrome", "edge", "firefox"})


def origin_of(url: str) -> str | None:
    """`scheme://host:port` of *url* with a default port spelled out, or None when it has none."""
    parts = urlsplit(url)
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname:
        return None
    try:
        port = parts.port or _DEFAULT_PORTS[parts.scheme]
    except ValueError:
        return None
    host = parts.hostname
    return f"{parts.scheme}://{f'[{host}]' if ':' in host else host}:{port}"


class WebHeaders(_Model):
    """`subject.context.headers`: request headers added to the requests of the scoped origins."""

    values: dict[str, str] = Field(
        default_factory=dict, description="Header names and values added to requests."
    )
    # `sameOrigin` is the origin of `subject.url`; a list adds each listed origin to it.
    scope: Literal["sameOrigin", "all"] | list[str] = Field(
        default="sameOrigin",
        description="Which origins get the headers: `sameOrigin` (the origin of `subject.url`), `all`, or a list of origins added to it.",
    )

    @field_validator("values")
    @classmethod
    def _names_are_settable(cls, v: dict[str, str]) -> dict[str, str]:
        seen: set[str] = set()
        for name, value in v.items():
            low = name.lower()
            if not _TOKEN.match(name):
                raise ValueError(f"header name {name!r} is not a valid header name")
            if low in _FORBIDDEN_HEADERS or low.startswith(_FORBIDDEN_PREFIXES):
                hint = "; set a Cookie under `cookies`" if low == "cookie" else ""
                raise ValueError(f"header {name!r} is forbidden for a browser to set{hint}")
            if low in seen:
                raise ValueError(f"header {name!r} is listed twice")
            seen.add(low)
            if "\r" in value or "\n" in value:
                raise ValueError(f"header {name!r} has a line break in its value")
        return v

    @field_validator("scope", mode="before")
    @classmethod
    def _scope_is_origins(cls, v: Any) -> Any:
        if not isinstance(v, list):
            return v
        origins: list[str] = []
        for entry in v:
            parts = urlsplit(entry) if isinstance(entry, str) else None
            origin = origin_of(entry) if parts is not None else None
            if (
                parts is None
                or origin is None
                or parts.path not in ("", "/")
                or parts.query
                or parts.fragment
                or "@" in parts.netloc
                or entry.endswith(("?", "#"))
            ):
                raise ValueError(
                    f"scope entry {entry!r} must be an origin URL such as https://api.example.test"
                )
            origins.append(origin)
        return origins

    def without(self, names: set[str]) -> WebHeaders | None:
        """These headers minus the case-insensitive *names*, or None when none remain."""
        kept = {k: v for k, v in self.values.items() if k.lower() not in names}
        return WebHeaders(values=kept, scope=self.scope) if kept else None

    def reaches(self, request_origin: str, base_origin: str | None) -> bool:
        """Whether a request to *request_origin* gets these headers."""
        if self.scope == "all":
            return True
        if request_origin == base_origin:
            return True
        return isinstance(self.scope, list) and request_origin in self.scope


class WebContext(_Model):
    """`subject.context`: cookies, a storage-state file, and request headers for the browser context."""

    cookies: list[WebCookie] = Field(
        default_factory=list,
        description="Cookies added to the browser context, overlaying those of the storage-state file.",
    )
    # A Playwright storage-state JSON file. The cookies listed above overlay the file's own.
    storage_state: str | None = Field(
        default=None,
        alias="storageState",
        description="Path of a Playwright storage-state JSON file.",
    )
    headers: WebHeaders | None = Field(
        default=None, description="Request headers added to the scoped origins."
    )
    # The target's headers that survived a merge under a scenario's own. They keep the target's scope
    # (a scenario cannot widen where a header it never wrote travels), so they stay a group apart
    # from `headers`. A private attribute: only a merge sets it, and no file can spell it.
    _inherited_headers: WebHeaders | None = PrivateAttr(default=None)

    @field_validator("storage_state")
    @classmethod
    def _non_empty(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("storageState must name a file")
        # A literal path is confined to the suite before any substitution, so only a `${hooks.*}`
        # token is admitted: the path it builds is confined to the scratch directories after the
        # command ran. Any other token could move a confined path outside the suite unchecked.
        if v is not None and "${" in _HOOK_TOKEN.sub("", v):
            raise ValueError("storageState cannot hold a ${...} token other than ${hooks.*}")
        return v

    def is_empty(self) -> bool:
        return not self.cookies and self.storage_state is None and not self.header_groups()

    def inherit_headers(self, headers: WebHeaders | None) -> None:
        """Keep *headers*, a lower level's, as a group apart that holds its own scope."""
        self._inherited_headers = headers

    def header_groups(self) -> list[WebHeaders]:
        """Each header group with its own scope: the inherited one first, the block's own last."""
        groups = (self._inherited_headers, self.headers)
        return [g for g in groups if g is not None and g.values]


def merge_web_context(
    base: WebContext | None,
    override: WebContext | None,
    *,
    default_domain: str,
    dropped: bool = False,
) -> WebContext | None:
    """The scenario's context laid over the target's (BE-0529).

    Cookies merge by `(name, domain, path)` and the scenario's entry wins, each part taking its
    default first so a scenario that omits `domain` still replaces a target entry that spells out the
    host. `storageState` replaces the target's whole, as `subject.launch.env`'s siblings do. Headers
    merge by name, ignoring case, the scenario's entry winning; a header keeps the scope of the level
    that wrote it (BE-0565). *dropped* is a scenario's explicit `context: null`, which discards the
    target's block.
    """
    if dropped:
        return None
    if override is None:
        return base
    if base is None:
        return override
    merged = {c.key(default_domain): c for c in base.cookies}
    merged.update({c.key(default_domain): c for c in override.cookies})
    merged_context = WebContext(
        cookies=list(merged.values()),
        storageState=override.storage_state or base.storage_state,
        headers=override.headers or base.headers,
    )
    if override.headers is not None and base.headers is not None:
        merged_context.inherit_headers(
            base.headers.without({k.lower() for k in override.headers.values})
        )
    return merged_context
