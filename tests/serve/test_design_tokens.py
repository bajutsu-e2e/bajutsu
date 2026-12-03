"""The shared design-token set (BE-0553): both built-in themes define it in full, and the report reads it."""

from __future__ import annotations

import re

from bajutsu.serve import themes
from bajutsu.serve._paths import TEMPLATES_DIR

_CSS = (TEMPLATES_DIR / "serve.themes.css").read_text(encoding="utf-8")
_NEW = {
    "--warn",
    "--on-warn",
    "--info",
    "--on-info",
    "--fs-xs",
    "--fs-sm",
    "--fs-md",
    "--fs-lg",
    "--fs-xl",
    "--sp-1",
    "--sp-2",
    "--sp-3",
    "--sp-4",
    "--sp-5",
    "--sp-6",
    "--radius-sm",
    "--radius-md",
    "--radius-lg",
}


def _block(selector: str) -> str:
    body = re.sub(r"/\*.*?\*/", "", _CSS, flags=re.DOTALL)
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", body)
    assert m, selector
    return m.group(1)


def _declared(block: str) -> set[str]:
    return set(re.findall(r"(--[\w-]+)\s*:", block))


def test_midnight_and_daylight_define_the_same_full_set():
    midnight = _declared(_block(':root,[data-theme="midnight"]'))
    daylight = _declared(_block('[data-theme="daylight"]'))
    assert midnight >= _NEW
    # Daylight redefines every color token Midnight has; the motion group is shared via :root.
    assert {t for t in midnight if not t.startswith("--motion-")} == daylight


def test_contract_exposes_new_groups():
    result = themes.parse_theme_tokens(_CSS)
    assert set(result["colors"])
    assert {t for t in _NEW if t.startswith("--fs-")} == set(result["typography"])
    assert {t for t in _NEW if t.startswith("--sp-")} == set(result["spacing"])
    assert {t for t in _NEW if t.startswith("--radius-")} == set(result["shape"])


def test_report_css_uses_shared_names_with_its_own_palette():
    css = (TEMPLATES_DIR / "report.css").read_text(encoding="utf-8")
    assert "--ink" not in css and "--muted" not in css
    # The report defines its own palette under the shared names, so the Evidence tab's shadow-root
    # embed (which retargets :root to :host) never inherits a host theme's ink onto literal surfaces.
    assert re.search(r":root\s*\{[^}]*--ok:[^}]*--fg:\s*#1c1c1e", css)
    # Every read still carries a literal fallback.
    assert not re.search(r"var\(\s*--(?:ok|ng|bg|card|line|mut|fg)\s*\)", css)
    assert re.search(r"var\(\s*--fg\s*,\s*#1c1c1e\s*\)", css)
    assert re.search(r"var\(\s*--bg\s*,\s*#f6f6f8\s*\)", css)
