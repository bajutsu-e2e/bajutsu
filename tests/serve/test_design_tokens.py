"""The serve UI's design tokens (serve.tokens.css) are complete, readable, and the only source of the look.

The Web UI has two appearance modes, dark and light. These checks keep that look closed:
``serve.css`` (now the serve.base/components/views.css layers) reads only defined tokens and
holds no raw color, corner, or font-size literal; every
fill meets a 4.5:1 contrast ratio with the text placed on it in both modes; and the standalone
report's palette equals the token values, so a report opened from disk matches the Web UI.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from bajutsu.serve._paths import TEMPLATES_DIR
from bajutsu.serve.design_tokens import parse_design_tokens

_TOKENS_CSS = (TEMPLATES_DIR / "serve.tokens.css").read_text(encoding="utf-8")
# BE-0560 unit 5 split serve.css into layers; the checks below keep their reach by reading the
# concatenated layer set in served order (tokens are read separately above, as before).
_SERVE_CSS = "".join(
    (TEMPLATES_DIR / name).read_text(encoding="utf-8")
    for name in ("serve.base.css", "serve.components.css", "serve.views.css")
)
_REPORT_CSS = (TEMPLATES_DIR / "report.css").read_text(encoding="utf-8")
# The tiler and graph set some geometry tokens live via inline `style="--x:…"` (BE-0072).
_JS = "\n".join(p.read_text(encoding="utf-8") for p in sorted(TEMPLATES_DIR.glob("serve.*.mjs")))

_DEFINE = re.compile(r"(--[a-z0-9-]+)\s*:")
_VAR_NO_FALLBACK = re.compile(r"var\(\s*(--[a-z0-9-]+)\s*\)")
_HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")
# The scales live once, in the :root block; the light block redefines only colors and the ring.
_SCALE_PREFIXES = ("--fs-", "--sp-", "--radius-", "--motion-", "--measure-")


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def _block(selector: str) -> dict[str, str]:
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", _strip_comments(_TOKENS_CSS))
    assert m, selector
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", m.group(1))}


_DARK = _block(':root,[data-theme="dark"]')
_LIGHT = _block('[data-theme="light"]')


def test_light_redefines_every_color_token_of_dark() -> None:
    colors = {t for t in _DARK if not t.startswith(_SCALE_PREFIXES)}
    assert set(_LIGHT) == colors
    assert {"--cta", "--on-cta", "--focus-ring"} <= colors


def test_scales_have_five_type_sizes_and_three_corners() -> None:
    sizes = [int(_DARK[f"--fs-{s}"].removesuffix("px")) for s in ("xs", "sm", "md", "lg", "xl")]
    assert sizes == sorted(sizes) and sizes[0] == 12 and sizes[-1] == 20
    assert _DARK["--fs-md"] == "14px"
    assert [_DARK[f"--radius-{s}"] for s in ("sm", "md", "lg")] == ["3px", "6px", "12px"]


def test_parser_groups_every_token() -> None:
    groups = parse_design_tokens(_TOKENS_CSS)
    assert set(groups["typography"]) == {t for t in _DARK if t.startswith("--fs-")}
    assert set(groups["spacing"]) == {t for t in _DARK if t.startswith("--sp-")}
    assert {t for t in _DARK if t.startswith("--radius-")} <= set(groups["shape"])
    assert set(groups["transitions"]) == {t for t in _DARK if t.startswith("--motion-")}
    assert "--cta" in groups["colors"]


# --- Contrast: every fill against the text placed on it, in both modes -----------------------


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    channels = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _ratio(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# (text, surface) pairs. The run-group legend chips (--rung-*) are decorative and out of scope.
_PAIRS = [
    ("--fg", "--bg"),
    ("--fg", "--bg2"),
    ("--fg", "--card"),
    ("--mut", "--bg"),
    ("--mut", "--bg2"),
    ("--mut", "--card"),
    ("--acc", "--bg"),
    ("--acc", "--card"),
    *[(f"--on-{t}", f"--{t}") for t in ("mut", "acc", "cta", "ok", "ng", "run", "warn", "info")],
]


@pytest.mark.parametrize(
    ("mode", "block"),
    [
        pytest.param("dark", _DARK, id="dark"),
        pytest.param("light", _LIGHT, id="light"),
    ],
)
@pytest.mark.parametrize(
    ("text", "surface"), [pytest.param(text, surface, id=str(text)) for text, surface in _PAIRS]
)
def test_every_fill_meets_4_5_to_1_in_both_modes(
    text: Any, surface: Any, mode: Any, block: Any
) -> None:
    ratio = _ratio(block[text], block[surface])
    assert ratio >= 4.5, f"{mode}: {text} on {surface} is {ratio:.2f}:1"


# --- serve.css reads tokens and holds no literal they cover ----------------------------------


def test_every_referenced_token_is_defined() -> None:
    defined = set(_DARK) | set(_DEFINE.findall(_SERVE_CSS)) | set(_DEFINE.findall(_JS))
    missing = sorted(set(_VAR_NO_FALLBACK.findall(_SERVE_CSS)) - defined)
    assert not missing, f"serve.css references undefined tokens: {missing}"


def test_no_raw_hex_color_in_serve_css() -> None:
    hexes = sorted(set(_HEX.findall(_SERVE_CSS)))
    assert not hexes, f"serve.css has raw hex literals that bypass the tokens: {hexes}"


def test_no_corner_or_font_size_literal_in_serve_css() -> None:
    css = _strip_comments(_SERVE_CSS)
    # A token, a zero, and a circle (50%) are allowed; any other length is a literal.
    bad = [
        f"{prop}:{value}"
        for prop, value in re.findall(r"((?:border(?:-[a-z]+)*-radius)|font-size):([^;}]+)", css)
        if any(
            not (part.startswith("var(--") or part in {"0", "50%", "inherit"})
            for part in value.split()
        )
    ]
    bad += [
        f"font:{value}"
        for value in re.findall(r"(?<![\w-])font:([^;}]+)", css)
        if re.search(r"\d(?:px|rem|em)\b", value)
    ]
    assert not bad, f"serve.css has corner or font-size literals: {sorted(set(bad))}"


def test_serve_css_draws_no_elevation_shadow() -> None:
    # Flat: a shadow is allowed only as a 0-offset, 0-blur ring (the focus ring and selection rings).
    for value in re.findall(r"box-shadow:([^;}]+)", _strip_comments(_SERVE_CSS)):
        v = value.strip()
        assert v == "none" or v.startswith(("var(--focus-ring)", "0 0 0 ")), v


def test_motion_tokens_and_reduced_motion() -> None:
    referenced = set(re.findall(r"var\(\s*(--motion-[a-z0-9-]+)", _SERVE_CSS + _JS))
    assert referenced and referenced <= set(_DARK)
    assert re.search(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)", _SERVE_CSS)


def test_drift_names_are_gone() -> None:
    drifted = [n for n in ("--accent", "--muted", "--bad", "--border") if n in _SERVE_CSS]
    assert not drifted


# --- report.css keeps its own palette, equal to the token values -----------------------------

_SHARED = ("--ok", "--ng", "--bg", "--bg2", "--card", "--line", "--mut", "--fg")


def _report_root(css: str) -> dict[str, str]:
    m = re.search(r":root[^{]*\{([^}]*)\}", css)
    assert m
    return dict(re.findall(r"(--[\w-]+)\s*:\s*([^;}]+)", m.group(1)))


def test_report_palette_equals_the_light_tokens() -> None:
    palette = _report_root(_strip_comments(_REPORT_CSS))
    assert {k: palette[k] for k in _SHARED} == {k: _LIGHT[k] for k in _SHARED}


def test_report_dark_palette_equals_the_dark_tokens() -> None:
    dark_media = _REPORT_CSS[_REPORT_CSS.index("@media (prefers-color-scheme: dark)") :]
    palette = _report_root(dark_media)
    assert {k: palette[k] for k in _SHARED} == {k: _DARK[k] for k in _SHARED}


def test_report_fallbacks_equal_the_light_tokens() -> None:
    # Every read carries a literal fallback (so a report opened from disk renders without the
    # :root rule), and each fallback is the light token value.
    assert not re.search(r"var\(\s*--(?:ok|ng|bg|bg2|card|line|mut|fg)\s*\)", _REPORT_CSS)
    for name, fallback in re.findall(r"var\((--[a-z0-9]+),\s*(#[0-9a-fA-F]+)\)", _REPORT_CSS):
        if name in _SHARED:
            assert fallback == _LIGHT[name], f"{name} falls back to {fallback}"


# --- _report_base.css is generated from the same tokens (BE-0560 unit 6) ----------------------
# The standalone pages (stats, coverage, flakiness, usage, crawl) share this base; its palette
# must equal the tokens exactly the way report.css's does, so the checks below mirror the
# report.css ones and are no weaker: light equality, dark equality, and literal fallbacks.

_REPORT_BASE_CSS = (TEMPLATES_DIR / "_report_base.css").read_text(encoding="utf-8")
_REPORT_PAGES = ("stats", "coverage", "flakiness", "usage", "crawl")
# The base also names the link and running colors; both are token values in both modes.
_BASE_EXTRA = ("--acc", "--run")


def test_report_base_palette_equals_the_light_tokens() -> None:
    palette = _report_root(_strip_comments(_REPORT_BASE_CSS))
    assert {k: palette[k] for k in _SHARED} == {k: _LIGHT[k] for k in _SHARED}
    assert {k: palette[k] for k in _BASE_EXTRA} == {k: _LIGHT[k] for k in _BASE_EXTRA}


def test_report_base_dark_palette_equals_the_dark_tokens() -> None:
    dark_media = _REPORT_BASE_CSS[_REPORT_BASE_CSS.index("@media (prefers-color-scheme: dark)") :]
    palette = _report_root(dark_media)
    assert {k: palette[k] for k in _SHARED} == {k: _DARK[k] for k in _SHARED}
    assert {k: palette[k] for k in _BASE_EXTRA} == {k: _DARK[k] for k in _BASE_EXTRA}


def test_report_base_and_page_fallbacks_equal_the_light_tokens() -> None:
    # Same rule as report.css: a shared-token read never appears without a fallback, and every
    # fallback in the base or in a page's own <style> is the light token value.
    named = "|".join(t.removeprefix("--") for t in (*_SHARED, *_BASE_EXTRA))
    sources = [_REPORT_BASE_CSS] + [
        (TEMPLATES_DIR / f"{page}.html.j2").read_text(encoding="utf-8") for page in _REPORT_PAGES
    ]
    for css in sources:
        assert not re.search(rf"var\(\s*--(?:{named})\s*\)", css)
        for name, fallback in re.findall(r"var\((--[a-z0-9]+),\s*(#[0-9a-fA-F]+)\)", css):
            if name in (*_SHARED, *_BASE_EXTRA):
                assert fallback == _LIGHT[name], f"{name} falls back to {fallback}"
