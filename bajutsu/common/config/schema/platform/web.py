"""The web target's `subject`, `runsOn`, `driver`, and `run` extension (BE-0452)."""

from __future__ import annotations

import re
from typing import Any, Self

from pydantic import Field, field_validator, model_validator

from bajutsu.common.devices.browsers import BROWSER_KINDS, BrowserKind
from bajutsu.common.scenario.models.web_context import WebContext

from .._model import _Model
from ._shared import AppCommon, LaunchEnv, RangeField, RunsOnGroup, check_choices, check_list


class WebApp(AppCommon):
    """`subject` on the web: the page under test."""

    url: str = Field(min_length=1)
    # The web run passes the launch environment nowhere; Playwright code generation reads it.
    launch: LaunchEnv = Field(default_factory=LaunchEnv)
    # Cookies and a storage-state file the browser context starts from (BE-0529).
    context: WebContext | None = None


class WebViewport(_Model):
    """`runsOn.browser.viewport`: the page's size in CSS pixels (BE-0528)."""

    # Strict, so a YAML `"768"` or `768.5` is refused rather than coerced into another size.
    width: int = Field(gt=0, strict=True)
    height: int = Field(gt=0, strict=True)


class WebBrowser(_Model):
    """`runsOn.browser`: which browser runs the page, its version range, and the device it emulates."""

    # A list runs once per listed browser, as the cross-browser matrix does (BE-0076, BE-0468).
    kind: BrowserKind | list[BrowserKind] = "chromium"
    version: RangeField = None
    # A Playwright device preset name (BE-0228), resolved when the driver starts so loading never
    # imports Playwright; "desktop" is the plain desktop context.
    emulate: str = "desktop"
    # An explicit size and scale with the desktop user agent and pointer input (BE-0528). Unset
    # leaves the context's own default, so a target with neither key runs unchanged.
    viewport: WebViewport | None = None
    device_scale_factor: float | None = Field(default=None, gt=0, alias="deviceScaleFactor")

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

    browser: WebBrowser = Field(default_factory=WebBrowser)


_ID_ATTRIBUTE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


class WebDriver(_Model):
    """`driver` on the web: how Bajutsu shows the browser it drives."""

    headless: bool = True
    # The HTML attributes that name an element, in priority order (BE-0543): an element's identifier
    # is the value of the first one it carries. The default keeps every existing scenario unchanged.
    id_attributes: list[str] = Field(default_factory=lambda: ["data-testid"], alias="idAttributes")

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
