"""Unit tests for the design-token parser behind GET /api/design-tokens."""

from __future__ import annotations

from bajutsu.serve.design_tokens import parse_design_tokens


def test_parse_design_tokens_color_extraction():
    """Extracting color tokens from CSS rules."""
    css = """:root {
      --bg: #fff;
      --card: #f0f0f0;
      --fg: #000;
      --mut: #888;
      --on-mut: #fff;
    }"""
    result = parse_design_tokens(css)
    assert "--bg" in result["colors"]
    assert "--card" in result["colors"]
    assert "--fg" in result["colors"]
    assert "--mut" in result["colors"]
    assert "--on-mut" in result["colors"]
    assert len(result["transitions"]) == 0


def test_parse_design_tokens_motion_extraction():
    """Extracting motion tokens from CSS rules."""
    css = """:root {
      --motion-view: 0.18s;
      --motion-modal: 0.16s;
      --motion-ease: cubic-bezier(.4,0,.2,1);
      --motion-view-enter: bj-view-in;
      --motion-view-leave: bj-view-out;
    }"""
    result = parse_design_tokens(css)
    assert "--motion-view" in result["transitions"]
    assert "--motion-modal" in result["transitions"]
    assert "--motion-ease" in result["transitions"]
    assert "--motion-view-enter" in result["transitions"]
    assert "--motion-view-leave" in result["transitions"]
    assert len(result["colors"]) == 0
    # Infer type.
    assert result["transitions"]["--motion-ease"]["type"] == "easing"
    assert result["transitions"]["--motion-view-enter"]["type"] == "keyframe"
    assert result["transitions"]["--motion-modal"]["type"] == "duration"


def test_parse_design_tokens_mixed():
    """Parsing mixed color and motion tokens."""
    css = """:root {
      --bg: #0f172a;
      --motion-view: 0.18s;
      --fg: #e2e8f0;
    }"""
    result = parse_design_tokens(css)
    assert "--bg" in result["colors"]
    assert "--fg" in result["colors"]
    assert "--motion-view" in result["transitions"]
    assert len(result["colors"]) == 2
    assert len(result["transitions"]) == 1


def test_parse_design_tokens_empty_css():
    """Parsing a CSS with no tokens returns empty dicts."""
    result = parse_design_tokens("/* just a comment */")
    assert result["colors"] == {}
    assert result["transitions"] == {}


def test_parse_design_tokens_scale_groups():
    """Type, spacing, and shape tokens get their own groups instead of landing in colors (BE-0553)."""
    css = """:root {
      --bg: #fff;
      --fs-sm: .8rem;
      --sp-2: .3rem;
      --radius-md: 6px;
      --motion-view: .18s;
    }"""
    result = parse_design_tokens(css)
    assert set(result["colors"]) == {"--bg"}
    assert set(result["typography"]) == {"--fs-sm"}
    assert set(result["spacing"]) == {"--sp-2"}
    assert set(result["shape"]) == {"--radius-md"}
    assert result["typography"]["--fs-sm"]["default"] == ".8rem"
    assert set(result["transitions"]) == {"--motion-view"}


def test_parse_design_tokens_focus_ring_is_shape():
    """`--focus-*` tokens group with shape, not colors."""
    result = parse_design_tokens(":root{--focus-ring:0 0 0 3px rgba(0,0,0,.3);}")
    assert set(result["shape"]) == {"--focus-ring"}
    assert result["colors"] == {}


def test_parse_design_tokens_defaults_come_from_the_dark_root_block():
    """The `:root,[data-theme="dark"]` block fills defaults; the light block only adds names."""
    css = """/* a header comment with --not-a-token: x; inside */
    :root,[data-theme="dark"]{ --bg:#0d1117; --fg:#e6edf3; }
    [data-theme="light"]{ --bg:#ffffff; --fg:#1f2328; --light-only:#123456; }"""
    result = parse_design_tokens(css)
    assert result["colors"]["--bg"]["default"] == "#0d1117"
    assert result["colors"]["--fg"]["default"] == "#e6edf3"
    assert result["colors"]["--light-only"]["default"] == ""
    assert "--not-a-token" not in result["colors"]


def test_parse_design_tokens_measure_is_layout():
    """`--measure-*` tokens form the layout group, not colors."""
    result = parse_design_tokens(":root{--measure-narrow:48rem;}")
    assert result["layout"]["--measure-narrow"]["default"] == "48rem"
    assert result["colors"] == {}
