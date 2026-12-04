"""Tests for the read-only design-token operation and its GET /api/design-tokens route."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from _shared import _get_json, _serve, project

from bajutsu import serve as srv
from bajutsu.serve.operations import design_tokens


def test_get_design_tokens_reads_the_bundled_stylesheet():
    """The operation reads the real serve.tokens.css, so a broken path resolution would 500."""
    payload, status = design_tokens.get_design_tokens(None)  # type: ignore[arg-type]
    assert status == 200
    assert "error" not in payload
    assert "--bg" in payload["colors"]
    assert "--acc" in payload["colors"]
    assert "--cta" in payload["colors"]
    assert "--motion-view" in payload["transitions"]
    assert "--focus-ring" in payload["shape"]


def test_get_design_tokens_fills_dark_defaults():
    """Defaults come from the `:root,[data-theme="dark"]` block."""
    payload, status = design_tokens.get_design_tokens(None)  # type: ignore[arg-type]
    assert status == 200
    assert payload["colors"]["--bg"]["default"].startswith("#")
    assert payload["transitions"]["--motion-view"]["default"]


def test_get_design_tokens_read_failure_returns_500(tmp_path: Path) -> None:
    """A missing stylesheet returns a 500 payload, not a 200 with an error body."""
    with patch.object(design_tokens, "_TOKENS_PATH", tmp_path / "missing.css"):
        payload, status = design_tokens.get_design_tokens(None)  # type: ignore[arg-type]
    assert status == 500
    assert "error" in payload


def test_api_design_tokens_route(tmp_path: Path) -> None:
    """GET /api/design-tokens serves the token JSON end to end."""
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    server, port = _serve(state)
    try:
        payload = _get_json(port, "/api/design-tokens")
        assert "--bg" in payload["colors"]
        assert "--motion-view" in payload["transitions"]
        assert payload["colors"]["--bg"]["default"].startswith("#")
    finally:
        server.shutdown()
        server.server_close()
