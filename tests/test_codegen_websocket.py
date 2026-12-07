"""The `websocket` step's codegen placeholder (BE-0533 unit 6).

The step runs in the runner and has no generated-test equivalent, so each generator emits a labeled
comment that gives the frame count and never the address or a header.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from bajutsu.codegen.playwright import to_playwright
from bajutsu.codegen.uiautomator import to_uiautomator
from bajutsu.codegen.xcuitest import to_xcuitest
from bajutsu.common.scenario import Scenario

_SECRET_URL = "wss://api.example.test/ws?token=hunter2"


def _scenario() -> list[Scenario]:
    return [
        Scenario.model_validate(
            {
                "name": "ws",
                "steps": [
                    {
                        "websocket": {
                            "url": _SECRET_URL,
                            "headers": {"Authorization": "Bearer hunter2"},
                            "send": [{"text": "a"}, {"json": {"b": 1}}],
                            "until": {"text": {"contains": "ok"}},
                            "timeout": 5,
                        }
                    }
                ],
            }
        )
    ]


@pytest.mark.parametrize(
    "render",
    [
        lambda s: to_xcuitest(s, "T"),
        lambda s: to_playwright(s, "T", "https://x.test"),
        lambda s: to_uiautomator(s, "T", "com.example"),
    ],
    ids=["xcuitest", "playwright", "uiautomator"],
)
def test_each_generator_emits_a_labeled_placeholder(
    render: Callable[[list[Scenario]], str],
) -> None:
    code = render(_scenario())
    assert "// TODO: websocket(2 frames sent)" in code
    assert "unsupported step" not in code
    assert "hunter2" not in code and "api.example.test" not in code
