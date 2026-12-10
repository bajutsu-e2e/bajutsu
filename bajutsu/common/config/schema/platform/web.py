"""The web target's `subject`, `runsOn`, `driver`, and `run` extension (BE-0452)."""

from __future__ import annotations

import re
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from bajutsu.common.devices.browsers import BROWSER_KINDS, BrowserKind
from bajutsu.common.scenario.models.web_context import WebContext

from .._model import _Model
from ._shared import AppCommon, LaunchEnv, RangeField, RunsOnGroup, check_choices, check_list


def origin_of(url: str) -> tuple[str, str, int | None] | None:
    """A URL's protocol, server name, and port, or None when it is not an absolute http(s) URL.

    The default port is filled in, so `https://a.test` and `https://a.test:443` are one origin.
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return parts.scheme, parts.hostname.lower(), port or (443 if parts.scheme == "https" else 80)


class WebVersion(_Model):
    """`subject.version`: where the deployed build a web run exercised is read from (BE-0532).

    `from: url` reads a JSON document the site serves; `from: hook` reads a value a `beforeRun`
    entry of the same target wrote. Which keys each form takes is checked here; that the hook entry
    exists and is unmasked is checked on the target, which is where `hooks` is visible.
    """

    source: Literal["url", "hook"] = Field(
        alias="from",
        description="Where the deployed version is read from, written as `from`: `url` or `hook`.",
    )
    url: str | None = Field(
        default=None, description="URL of a JSON document the site serves; for `from: url`."
    )
    json_path: str | None = Field(
        default=None, alias="jsonPath", description="Path of the version value in that document."
    )
    commit_path: str | None = Field(
        default=None, alias="commitPath", description="Path of the commit value in that document."
    )
    hook: str | None = Field(
        default=None,
        description="Name of the `beforeRun` hook entry that wrote the value; for `from: hook`.",
    )
    key: str | None = Field(
        default=None, description="Output key of that entry holding the version."
    )
    commit_key: str | None = Field(
        default=None, alias="commitKey", description="Output key of that entry holding the commit."
    )

    @model_validator(mode="after")
    def _keys_match_the_form(self) -> Self:
        if self.source == "url":
            wanted = {"url": self.url, "jsonPath": self.json_path}
            stray = {"hook": self.hook, "key": self.key, "commitKey": self.commit_key}
        else:
            wanted = {"hook": self.hook, "key": self.key}
            stray = {"url": self.url, "jsonPath": self.json_path, "commitPath": self.commit_path}
        if missing := [k for k, v in wanted.items() if not v]:
            raise ValueError(f"subject.version from: {self.source} needs {', '.join(missing)}")
        if given := [k for k, v in stray.items() if v is not None]:
            raise ValueError(
                f"subject.version {', '.join(given)} belongs to the other form, not from: {self.source}"
            )
        return self


class WebApp(AppCommon):
    """`subject` on the web: the page under test."""

    url: str = Field(min_length=1, description="URL of the page under test.")
    version: WebVersion | None = Field(
        default=None, description="Where the deployed build's version is read from."
    )
    # The web run passes the launch environment nowhere; Playwright code generation reads it.
    launch: LaunchEnv = Field(
        default_factory=LaunchEnv,
        description="Launch environment, read by Playwright code generation only.",
    )
    # Cookies and a storage-state file the browser context starts from (BE-0529).
    context: WebContext | None = Field(
        default=None,
        description="Cookies, a storage-state file, and request headers the browser context starts from.",
    )

    @model_validator(mode="after")
    def _version_url_is_the_sites_origin(self) -> Self:
        # The runner's request then reaches nothing the browser does not already load; a version
        # hosted elsewhere is read through `from: hook` instead (BE-0532).
        if self.version is None or self.version.url is None:
            return self
        wanted, given = origin_of(self.url), origin_of(self.version.url)
        if given is None or "@" in urlsplit(self.version.url).netloc:
            raise ValueError(
                "subject.version.url must be an absolute http(s) URL without credentials"
            )
        if wanted != given:
            raise ValueError(
                "subject.version.url must share the protocol, server name, and port of "
                "subject.url; read a version hosted elsewhere with from: hook"
            )
        return self


class WebViewport(_Model):
    """`runsOn.browser.viewport`: the page's size in CSS pixels (BE-0528)."""

    # Strict, so a YAML `"768"` or `768.5` is refused rather than coerced into another size.
    width: int = Field(gt=0, strict=True, description="Page width in CSS pixels.")
    height: int = Field(gt=0, strict=True, description="Page height in CSS pixels.")


class WebBrowser(_Model):
    """`runsOn.browser`: which browser runs the page, its version range, and the device it emulates."""

    # A list runs once per listed browser, as the cross-browser matrix does (BE-0076, BE-0468).
    kind: BrowserKind | list[BrowserKind] = Field(
        default="chromium",
        description="Browser that runs the page; a list runs once per listed browser.",
    )
    version: RangeField = Field(
        default=None, description="Browser version or version range to match."
    )
    # A Playwright device preset name (BE-0228), resolved when the driver starts so loading never
    # imports Playwright; "desktop" is the plain desktop context.
    emulate: str = Field(
        default="desktop",
        description="Playwright device preset name; `desktop` is the plain desktop context.",
    )
    # An explicit size and scale with the desktop user agent and pointer input (BE-0528). Unset
    # leaves the context's own default, so a target with neither key runs unchanged.
    viewport: WebViewport | None = Field(
        default=None,
        description="Explicit page size with the desktop user agent; the context's default when unset.",
    )
    device_scale_factor: float | None = Field(
        default=None,
        gt=0,
        alias="deviceScaleFactor",
        description="Device pixel ratio of the context.",
    )

    @model_validator(mode="before")
    @classmethod
    def _engine_became_kind(cls, data: Any) -> Any:
        # The rename keeps every run, so the message says how to rewrite rather than only rejecting.
        if isinstance(data, dict) and "engine" in data:
            raise ValueError(
                "runsOn.browser.engine was replaced by runsOn.browser.kind (BE-0468): rename the "
                "field; a kind list runs once per listed browser, as an engine list did, and kind "
                f"also takes chrome and edge ({', '.join(BROWSER_KINDS)})"
            )
        return data

    @field_validator("kind", mode="before")
    @classmethod
    def _known_kind(cls, v: Any) -> Any:
        # Fail a misspelled browser at load, not when the driver starts (BE-0076).
        return check_choices("browser", v, BROWSER_KINDS)

    @field_validator("kind")
    @classmethod
    def _valid_kind(cls, v: BrowserKind | list[BrowserKind]) -> BrowserKind | list[BrowserKind]:
        check_list("runsOn.browser.kind", list(v) if isinstance(v, list) else v)
        return v

    @model_validator(mode="after")
    def _no_version_across_kinds(self) -> Self:
        # Browsers number their versions differently, so one range cannot mean the same for each.
        if isinstance(self.kind, list) and self.version is not None:
            raise ValueError(
                "runsOn.browser.version cannot be combined with a list of browser kinds: "
                "each browser numbers its versions differently"
            )
        return self

    @model_validator(mode="after")
    def _no_size_with_a_preset(self) -> Self:
        # A preset carries its own size and scale, so a second answer would put a mobile user agent
        # at a size the preset never describes (BE-0528).
        if self.emulate != "desktop":
            given = [
                key
                for key, value in (
                    ("viewport", self.viewport),
                    ("deviceScaleFactor", self.device_scale_factor),
                )
                if value is not None
            ]
            if given:
                raise ValueError(
                    f"runsOn.browser.{' and runsOn.browser.'.join(given)} cannot be combined with "
                    f"runsOn.browser.emulate {self.emulate!r}: a device preset sets its own size "
                    "and scale; drop emulate to keep the desktop user agent at this size"
                )
        return self


class WebRunsOn(RunsOnGroup):
    """`runsOn` on the web: the one destination a web target runs on, a browser (BE-0469)."""

    browser: WebBrowser = Field(
        default_factory=WebBrowser, description="The browser the target runs on."
    )


_ID_ATTRIBUTE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


class WebDriver(_Model):
    """`driver` on the web: how Bajutsu shows the browser it drives."""

    headless: bool = Field(
        default=True, description="Whether the browser runs without a visible window."
    )
    # The HTML attributes that name an element, in priority order (BE-0543): an element's identifier
    # is the value of the first one it carries. The default keeps every existing scenario unchanged.
    id_attributes: list[str] = Field(
        default_factory=lambda: ["data-testid"],
        alias="idAttributes",
        description="HTML attributes that name an element, in priority order; the element's identifier is the first one it carries.",
    )

    @field_validator("id_attributes")
    @classmethod
    def _valid_id_attributes(cls, v: list[str]) -> list[str]:
        # Each name is spliced into a CSS attribute selector inside the page, so a character such as
        # a bracket, quote, space, colon, or dot would fail every query of the run instead of the load.
        if not v:
            raise ValueError("driver.idAttributes needs at least one attribute name")
        for name in v:
            if not _ID_ATTRIBUTE_NAME.fullmatch(name):
                raise ValueError(
                    f"driver.idAttributes entry {name!r} is not an HTML attribute name "
                    "(letters, digits, '_' and '-', not starting with a digit or '-')"
                )
        folded = [name.lower() for name in v]
        for name in dict.fromkeys(folded):
            if folded.count(name) > 1:
                raise ValueError(
                    f"driver.idAttributes lists {name!r} more than once "
                    "(HTML attribute names ignore letter case)"
                )
        return v
