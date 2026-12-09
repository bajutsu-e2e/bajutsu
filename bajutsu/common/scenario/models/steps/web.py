"""The `web` step: enter a WebView's DOM and run inner steps against it."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.selector import Selector

from .step import Step


class Web(_Model):
    """Enter the web context: resolve a native WebView host, then run inner steps against its DOM.

    The ``within`` selector resolves natively to exactly one ``WKWebView`` element; inner ``steps``
    address the normalized DOM (``data-testid`` → ``Element.identifier``), not the native a11y tree.
    """

    within: Selector = Field(
        description="Selector that resolves natively to exactly one WebView host element."
    )
    steps: list[Step] = Field(description="Steps run against the WebView's normalized DOM.")
