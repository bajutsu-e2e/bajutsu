"""Expose the serve Web UI's design tokens as read-only JSON (``GET /api/design-tokens``)."""

from __future__ import annotations

import logging
from typing import Any

from bajutsu.serve._paths import TEMPLATES_DIR
from bajutsu.serve.design_tokens import parse_design_tokens
from bajutsu.serve.state import ServeState

_log = logging.getLogger(__name__)

_TOKENS_PATH = TEMPLATES_DIR / "serve.tokens.css"


def get_design_tokens(_state: ServeState) -> tuple[dict[str, Any], int]:
    """The design tokens declared in ``serve.tokens.css``, grouped by kind.

    Args:
        _state: Unused. Every ``ops.*`` handler takes the serve state, but the tokens come from a
            bundled static file.

    Returns:
        The ``parse_design_tokens`` groups with status 200, or an error body with status 500 when
        the stylesheet cannot be read.
    """
    try:
        css = _TOKENS_PATH.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        _log.error("failed to read design tokens: %s", e)
        return {"error": "design tokens not available"}, 500
    return parse_design_tokens(css), 200
