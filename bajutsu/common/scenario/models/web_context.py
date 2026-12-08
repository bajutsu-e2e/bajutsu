"""The web browser context's starting state: cookies and a Playwright storage-state file (BE-0529).

One model serves both levels: a web target's `subject.context` and a scenario's
`preconditions.subject.context`, so a field has one spelling at both (BE-0452). The block is plain
data the runner applies before the first step; nothing in it waits, branches, or calls a model.
"""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from bajutsu.common.scenario.models._base import _Model

_HOOK_TOKEN = re.compile(r"\$\{\s*hooks\.[^}]+\}")


def holds_hook_token(path: str) -> bool:
    """Whether *path* is built from a `${hooks.*}` token, so it resolves only after the commands."""
    return _HOOK_TOKEN.search(path) is not None


class WebCookie(_Model):
    """One cookie for Playwright's `add_cookies`; `domain` defaults to the host of `subject.url`."""

    name: str = Field(min_length=1)
    value: str
    domain: str | None = None
    path: str = "/"
    secure: bool = False
    http_only: bool = Field(default=False, alias="httpOnly")
    same_site: Literal["Strict", "Lax", "None"] | None = Field(default=None, alias="sameSite")
    expires: float | None = None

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


class WebContext(_Model):
    """`subject.context`: cookies and a storage-state file the browser context starts from."""

    cookies: list[WebCookie] = Field(default_factory=list)
    # A Playwright storage-state JSON file. The cookies listed above overlay the file's own.
    storage_state: str | None = Field(default=None, alias="storageState")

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
        return not self.cookies and self.storage_state is None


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
    host. `storageState` replaces the target's whole, as `subject.launch.env`'s siblings do. *dropped*
    is a scenario's explicit `context: null`, which discards the target's block.
    """
    if dropped:
        return None
    if override is None:
        return base
    if base is None:
        return override
    merged = {c.key(default_domain): c for c in base.cookies}
    merged.update({c.key(default_domain): c for c in override.cookies})
    return WebContext(
        cookies=list(merged.values()),
        storageState=override.storage_state or base.storage_state,
    )
