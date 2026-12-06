"""The resolved web (Playwright) target knobs, present only on a web target (BE-0126)."""

from __future__ import annotations

from dataclasses import dataclass

from bajutsu.common.scenario.models.web_context import WebContext


@dataclass(frozen=True)
class WebVersionSource:
    """Where a web target's deployed version is read from (BE-0532): a URL or a `beforeRun` output."""

    source: str
    # `from: url`: the document's URL and the dotted paths into its JSON body.
    url: str | None = None
    json_path: str | None = None
    commit_path: str | None = None
    # `from: hook`: the entry's name and the output keys it writes.
    hook: str | None = None
    key: str | None = None
    commit_key: str | None = None


@dataclass(frozen=True)
class WebConfig:
    """Web (Playwright) target knobs (BE-0126). On `Effective` only when `platform == "web"`."""

    # Web (Playwright) target URL. None when unset (the config gate then fails cleanly).
    base_url: str | None = None
    # Run headless (default) or headed (visible browser). The `--headed` flag overrides per run.
    headless: bool = True
    # The rendering engine to drive — chromium (default) / firefox / webkit. The `--browser` flag
    # overrides per run (BE-0076).
    browser: str = "chromium"
    # The device mode a browser context is created with (BE-0228): "desktop" (default, unchanged) or
    # a Playwright device preset name (e.g. "iPhone 13") emulating a mobile viewport / touch / user
    # agent. Resolved against `playwright.devices` in the driver, lazily.
    device_mode: str = "desktop"
    # An explicit viewport (width, height) and device scale factor (BE-0528), with the desktop user
    # agent and pointer input. None leaves Playwright's own default; config load refuses either
    # beside a preset `device_mode`.
    viewport: tuple[int, int] | None = None
    device_scale_factor: float | None = None
    # The HTML attributes an element id is read from, in priority order (BE-0543).
    id_attributes: tuple[str, ...] = ("data-testid",)
    # The cookies and storage-state file a context starts from (BE-0529); None starts blank.
    context: WebContext | None = None
    # Where the deployed version is read from for the provenance stamp; None reads nothing.
    version_source: WebVersionSource | None = None
