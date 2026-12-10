"""Build the one-command Maestro flows the driver runs, from an allowlist and nothing else.

Every action is a flow holding exactly one command. A command outside the allowlist could change the
app under test as a side effect of a gesture (`launchApp`, `clearState`), or run more than one
gesture per request (`runFlow`, `repeat`), so `check_flow` refuses it before any flow leaves. Every
tap-family command carries `retryTapIfNoChange: false`: Maestro otherwise repeats a tap that changed
nothing on screen, which breaks the driver's at-most-once rule.

The `appId` header comes from the target's config, through the driver; this module never names an
app. JSON string literals are valid YAML double-quoted scalars, so `json.dumps` quotes that header
without a hand-rolled escaper. Command bodies, typed text included, go through `yaml.safe_dump` with
`allow_unicode=True`, which keeps an emoji one code point rather than an escape a reader must join.
Quoting covers the YAML parse and nothing after it: Maestro evaluates `${...}` in a command's string
arguments as JavaScript, so `input_text` refuses text that holds `${` instead of typing something else.
"""

from __future__ import annotations

import json
from typing import Any

import yaml

from bajutsu.common.drivers import base

# The commands a flow may hold, each mapped to whether it is a tap and so must carry the no-retry
# flag. Anything else is refused.
ALLOWED_COMMANDS: dict[str, bool] = {
    "tapOn": True,
    "doubleTapOn": True,
    "longPressOn": True,
    "swipe": False,
    "inputText": False,
    "eraseText": False,
    "back": False,
}

# Named here so the allowlist test can say why each is out, not because `check_flow` consults it:
# anything outside `ALLOWED_COMMANDS` is refused already.
FORBIDDEN_COMMANDS = frozenset({"launchApp", "clearState", "runFlow", "repeat"})

_NO_RETRY = "retryTapIfNoChange"


class FlowRejected(ValueError):
    """A built flow broke the allowlist. Always a bug in this module, never a scenario's fault."""


def _point(x: float, y: float) -> str:
    # Maestro reads a bare "x,y" as device pixels, the frame space the hierarchy reports.
    return f"{round(x)},{round(y)}"


def _flow(app_id: str, command: str, arg: object) -> str:
    header = f"appId: {json.dumps(app_id, ensure_ascii=False)}\n---\n"
    body = yaml.safe_dump([{command: arg} if arg is not None else command], allow_unicode=True)
    text = header + body
    check_flow(text)
    return text


def _tap(app_id: str, command: str, x: float, y: float) -> str:
    return _flow(app_id, command, {"point": _point(x, y), _NO_RETRY: False})


def tap(app_id: str, x: float, y: float) -> str:
    """One tap at the device pixel (`x`, `y`)."""
    return _tap(app_id, "tapOn", x, y)


def double_tap(app_id: str, x: float, y: float) -> str:
    """One double tap at the device pixel (`x`, `y`)."""
    return _tap(app_id, "doubleTapOn", x, y)


def long_press(app_id: str, x: float, y: float) -> str:
    """One long press at the device pixel (`x`, `y`), held for Maestro's own fixed time."""
    return _tap(app_id, "longPressOn", x, y)


def swipe(app_id: str, frm: tuple[float, float], to: tuple[float, float], duration_ms: int) -> str:
    """One drag from `frm` to `to` over `duration_ms`, long enough to leave no fling behind."""
    return _flow(
        app_id,
        "swipe",
        {"start": _point(*frm), "end": _point(*to), "duration": int(duration_ms)},
    )


def input_text(app_id: str, text: str) -> str:
    """Type `text` into whatever holds focus, through Maestro's own input method.

    Raises:
        UnsupportedAction: `text` holds `${`, which Maestro evaluates as JavaScript in a flow
            instead of typing, so the field would never receive the literal characters.
    """
    if "${" in text:
        raise base.UnsupportedAction(
            "the maestro actuator cannot type '${': Maestro evaluates ${...} in a flow as JavaScript"
        )
    return _flow(app_id, "inputText", text)


def erase_text(app_id: str, count: int) -> str:
    """Delete `count` characters before the caret of the focused field."""
    return _flow(app_id, "eraseText", int(count))


def back(app_id: str) -> str:
    """The system back key."""
    return _flow(app_id, "back", None)


def check_flow(text: str) -> None:
    """Refuse a flow that is not one allowlisted command under an `appId` header.

    Raises:
        FlowRejected: The flow lacks the header, holds other than one command, names a command
            outside the allowlist, or holds a tap without `retryTapIfNoChange: false`.
    """
    header, sep, body = text.partition("\n---\n")
    if not sep:
        raise FlowRejected("a flow needs its appId header and a '---' separator")
    meta: Any = yaml.safe_load(header)
    if not isinstance(meta, dict) or not isinstance(meta.get("appId"), str) or not meta["appId"]:
        raise FlowRejected("a flow header must name a non-empty appId")
    commands: Any = yaml.safe_load(body)
    if not isinstance(commands, list) or len(commands) != 1:
        raise FlowRejected("a flow must hold exactly one command")
    command = commands[0]
    name, arg = (command, None) if isinstance(command, str) else _only_key(command)
    if name not in ALLOWED_COMMANDS:
        raise FlowRejected(f"{name!r} is not an allowlisted Maestro command")
    if ALLOWED_COMMANDS[name] and not (isinstance(arg, dict) and arg.get(_NO_RETRY) is False):
        raise FlowRejected(f"{name} must carry {_NO_RETRY}: false")


def _only_key(command: object) -> tuple[str, object]:
    if not isinstance(command, dict) or len(command) != 1:
        raise FlowRejected("a flow command must be a bare name or a one-key mapping")
    ((name, arg),) = command.items()
    return str(name), arg
