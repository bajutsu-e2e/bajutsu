"""Translate a Maestro flow into a Bajutsu scenario, all or nothing (BE-0567).

A pure function of the flow, the files it includes, and the options: no clock, environment
variable, network, or model. A command with no faithful form is recorded and the whole translation
yields no scenario, because skipping it would change what the flow asserts.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import ValidationError

from bajutsu.common.drivers.base import PERMISSION_SERVICES
from bajutsu.common.scenario.models import ScenarioFile
from bajutsu.common.scenario.models import Step as ScenarioStep
from bajutsu.common.scenario.models.actions.open_url import open_url_problem
from bajutsu.common.scenario.models.actions.press import PRESS_MAX_COUNT
from bajutsu.common.scenario.serialize import dump_scenario_file
from bajutsu.maestro.flow import (
    Command,
    FileReader,
    Flow,
    FlowError,
    load_flow,
    parse_commands,
    read_text,
)
from bajutsu.maestro.report import Disposition, Finding, Unsupported, flag
from bajutsu.maestro.selectors import SELECTOR_KEYS, Matcher, matcher

Platform = Literal["ios", "android", "web"]
Step = dict[str, Any]

# The auto-wait the official reference documents for `assertVisible` / `assertNotVisible`.
DEFAULT_TIMEOUT_S = 7.0
# The documented default of `waitForAnimationToEnd`.
_ANIMATION_TIMEOUT_S = 15.0
# The reference documents no hold time for `longPressOn`.
_LONG_PRESS_S = 1.0
# The documented default and ceiling of `eraseText`.
_ERASE_DEFAULT = 50
_ERASE_MAX = 100
# The documented default length of the random-input commands.
_RANDOM_LENGTH = 8
# Unrolling is linear in the count; past this it is an authoring slip, not a flow.
_REPEAT_MAX = 500

# `\d`, `\w`, `\s`, and `\b` take in non-ASCII characters in Python and not by default in Java.
_UNICODE_CLASS = re.compile(r"\\[dDwWsSbB]")
_VARIABLE = re.compile(r"\$\{([^{}]*)\}")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PERCENT_POINT = re.compile(r"\s*(\d+(?:\.\d+)?)%\s*,\s*(\d+(?:\.\d+)?)%\s*")
_PIXEL_POINT = re.compile(r"\s*(\d+)\s*,\s*(\d+)\s*")

# Maestro's names for the four device orientations; both sides use `XCUIDevice`'s meaning.
_ORIENTATIONS = {
    "PORTRAIT": "portrait",
    "UPSIDE_DOWN": "portraitUpsideDown",
    "LANDSCAPE_LEFT": "landscapeLeft",
    "LANDSCAPE_RIGHT": "landscapeRight",
}

_SCRIPT = "a script cannot be made into a checkable assertion"
_MODEL = "a model may not judge a run"
_TOLERANCE = "it is implicit tolerance, which would hide a failure"
_NO_SCREEN_SWIPE = (
    "Bajutsu has no screen-wide swipe; use scrollUntilVisible or swipe from an element"
)
_REFUSED = {
    "assertTrue": _SCRIPT,
    "evalScript": _SCRIPT,
    "runScript": _SCRIPT,
    "assertWithAI": _MODEL,
    "assertNoDefectsWithAI": _MODEL,
    "extractTextWithAI": _MODEL,
    "retry": _TOLERANCE,
    "scroll": _NO_SCREEN_SWIPE,
}
_PRESS_KEYS = {"enter": "Enter", "backspace": "Backspace", "tab": "Tab"}


@dataclass(frozen=True)
class Options:
    """What the translation reads besides the flow: the resolved target and the two flags."""

    platform: Platform
    app_id: str = ""
    base_url: str | None = None
    timeout: float = DEFAULT_TIMEOUT_S
    while_max: int | None = None


@dataclass(frozen=True)
class Translation:
    """The translated scenario file, or None when any command was unsupported, plus the report."""

    scenario_file: ScenarioFile | None
    findings: list[Finding]

    @property
    def unsupported(self) -> list[Finding]:
        return [f for f in self.findings if f.disposition is Disposition.UNSUPPORTED]

    def dump(self) -> str:
        """The canonical YAML of the translated scenario.

        Raises:
            ValueError: the flow did not translate.
        """
        if self.scenario_file is None:
            raise ValueError("an unsupported flow has no translation to dump")
        return dump_scenario_file(
            self.scenario_file.scenarios, components=self.scenario_file.components
        )


@dataclass(frozen=True)
class _Scope:
    path: Path
    env: dict[str, str]
    stack: tuple[Path, ...]


def _brief(error: Exception) -> str:
    """One line, since a report entry is one line and a pydantic error is many."""
    if not isinstance(error, ValidationError):
        return str(error)
    first = error.errors()[0]
    return f"{'.'.join(str(part) for part in first['loc'])}: {first['msg']}"


def _seconds(milliseconds: Any) -> float:
    """A Maestro millisecond timeout; `nan` or `inf` would make a wait that never ends.

    Raises:
        Unsupported: the value is not a positive finite number.
    """
    seconds = float(milliseconds) / 1000
    if isinstance(milliseconds, bool) or not (math.isfinite(seconds) and seconds > 0):
        raise Unsupported(f"`timeout` must be a positive number, got {milliseconds!r}")
    return seconds


def translate_flow(path: Path, options: Options, reader: FileReader = read_text) -> Translation:
    """Translate the flow at *path* for the target *options* describes.

    Raises:
        FlowError: the flow file itself cannot be read as a Maestro flow.
    """
    return _Translator(options, reader).run(load_flow(path, reader))


class _Translator:
    def __init__(self, options: Options, reader: FileReader) -> None:
        self.options = options
        self.reader = reader
        self.findings: list[Finding] = []
        self.components: dict[str, dict[str, Any]] = {}
        self.acted = False  # a step has been emitted, so the app is past its launch
        self.launched = False
        self.cleared = False
        self.permissions: dict[str, str] = {}
        self.default_grant: tuple[Path, int, str] | None = None  # a launch that named none
        self.entry_url = ""  # where a web flow's `launchApp` returns to
        self.conditional = 0
        self.random_count = 0
        self.restarting = False  # the launch being translated follows a stop
        self.root = Path()
        self._current: tuple[Path, int, str] = (Path(), 0, "")
        self._flow_control: dict[str, Callable[[Any, _Scope], list[Step]]] = {
            "runFlow": self._run_flow,
            "repeat": self._repeat,
        }
        self._handlers: dict[str, Callable[[Any], list[Step]]] = {
            "launchApp": self._launch_app,
            "setPermissions": self._set_permissions,
            "stopApp": self._stop_app,
            "killApp": self._stop_app,
            "clearState": self._clear_state,
            "clearKeychain": self._clear_keychain,
            "tapOn": self._tap_on,
            "doubleTapOn": self._double_tap_on,
            "longPressOn": self._long_press_on,
            "inputText": self._input_text,
            "inputRandomText": partial(self._input_random, charset="alnum"),
            "inputRandomNumber": partial(self._input_random, charset="numeric"),
            "inputRandomEmail": partial(self._input_random, charset="alpha", suffix="@example.com"),
            "eraseText": self._erase_text,
            "setClipboard": self._set_clipboard,
            "pressKey": self._press_key,
            "back": partial(self._bare, steps=[{"back": {}}]),
            "hideKeyboard": self._hide_keyboard,
            "swipe": self._swipe,
            "scrollUntilVisible": self._scroll_until_visible,
            "assertVisible": self._assert_visible,
            "assertNotVisible": self._assert_not_visible,
            "extendedWaitUntil": self._extended_wait_until,
            "waitForAnimationToEnd": self._wait_for_animation,
            "openLink": self._open_link,
            "setLocation": self._set_location,
            "setOrientation": self._set_orientation,
            "takeScreenshot": self._take_screenshot,
        }

    def run(self, flow: Flow) -> Translation:
        header = flow.header
        self.root = flow.path.parent
        scope = _Scope(flow.path, {}, (flow.path.resolve(),))
        self._current = (flow.path, 1, "header")
        try:
            scope = replace(scope, env=self._env(header.get("env"), {}))
        except Unsupported as e:
            self._add(Disposition.UNSUPPORTED, str(e))
        entry = self._check_header(flow, scope)
        steps = entry + self._commands(header.get("onFlowStart", []), scope)
        steps += self._commands(flow.commands, scope)
        cleanup = self._commands(header.get("onFlowComplete", []), scope)
        # Decided after the walk: a `setPermissions` may follow the launch it applies to.
        if self.default_grant and not self.permissions:
            self._current = self.default_grant
            self._narrowed("permissions stay as the target configures them, not all granted")
        if self.findings and any(f.disposition is Disposition.UNSUPPORTED for f in self.findings):
            return Translation(None, list(dict.fromkeys(self.findings)))
        scenario: dict[str, Any] = {"name": str(header.get("name") or flow.path.stem)}
        if tags := header.get("tags"):
            scenario["tags"] = [str(t) for t in (tags if isinstance(tags, list) else [tags])]
        if self.options.platform != "web":
            reinstall = "clean" if self.cleared else "overwrite"
            scenario["preconditions"] = {"subject": {"reinstall": reinstall}}
        if self.permissions:
            scenario["permissions"] = self.permissions
        scenario["steps"] = steps
        if cleanup:
            scenario["cleanup"] = [{"on": "always", "steps": cleanup}]
        try:
            scenario_file = ScenarioFile.model_validate(
                {"components": self.components, "scenarios": [scenario]}
            )
        except ValidationError as e:
            self._current = (flow.path, 1, "flow")
            self._add(Disposition.UNSUPPORTED, f"the translation is not a valid scenario: {e}")
            return Translation(None, list(dict.fromkeys(self.findings)))
        return Translation(scenario_file, list(dict.fromkeys(self.findings)))

    # --- Shared helpers ---

    def _add(self, disposition: Disposition, reason: str) -> None:
        path, line, command = self._current
        # Relative to the top flow, so two included files of one name stay distinct.
        name = os.path.relpath(path, self.root)
        self.findings.append(Finding(disposition, name, line, command, reason))

    def _narrowed(self, reason: str) -> None:
        self._add(Disposition.NARROWED, reason)

    def _check_header(self, flow: Flow, scope: _Scope) -> list[Step]:
        known = {"appId", "url", "name", "tags", "env", "onFlowStart", "onFlowComplete"}
        for key in sorted(set(flow.header) - known):
            self._current = (flow.path, flow.header_lines.get(key, 1), key)
            self._add(Disposition.UNSUPPORTED, "unknown flow header key")
        self._current = (flow.path, flow.header_lines.get("appId", 1), "appId")
        try:
            if self.options.platform == "web":
                return self._web_entry(flow, scope)
            self._check_app_id(self._sub(flow.header.get("appId"), scope.env))
        except Unsupported as e:
            self._add(Disposition.UNSUPPORTED, str(e))
        return []

    def _web_entry(self, flow: Flow, scope: _Scope) -> list[Step]:
        url = flow.header.get("url")
        if url is None:
            raise Unsupported("a web flow header needs a url")
        url = str(self._sub(url, scope.env))
        base = self.options.base_url
        if not base:
            raise Unsupported(
                "the target declares no subject url to resolve the flow's url against"
            )
        if urlsplit(url)[:2] != urlsplit(base)[:2]:
            raise Unsupported(f"the flow's url {url!r} is not on the target's origin {base!r}")
        self.entry_url = url
        return [] if url.rstrip("/") == base.rstrip("/") else [{"navigate": url}]

    def _check_app_id(self, app_id: Any) -> None:
        if app_id is None:
            raise Unsupported("the flow header names no appId")
        if app_id != self.options.app_id:
            raise Unsupported(
                f"appId {app_id!r} is not the target's app id {self.options.app_id!r}"
            )

    def _sub(self, value: Any, env: dict[str, str]) -> Any:
        """Substitute `${NAME}` from the flow's own constants; anything else is JavaScript."""
        if isinstance(value, str):

            def resolve(m: re.Match[str]) -> str:
                expr = m.group(1).strip()
                if not _NAME.fullmatch(expr):
                    raise Unsupported(f"JavaScript in {m.group(0)!r}: {_SCRIPT}")
                if expr not in env:
                    raise Unsupported(f"variable {expr!r} is not defined in the flow's env")
                return env[expr]

            if "${" in _VARIABLE.sub("", value):
                raise Unsupported(f"JavaScript in {value!r}: {_SCRIPT}")
            return _VARIABLE.sub(resolve, value)
        if isinstance(value, dict):
            # YAML reads the `true:` of a condition as a boolean key.
            return {
                "true" if k is True else k: v if k in ("commands", "env") else self._sub(v, env)
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self._sub(v, env) for v in value]
        return value

    def _env(self, declared: Any, outer: dict[str, str]) -> dict[str, str]:
        if declared is None:
            return outer
        if not isinstance(declared, dict):
            raise Unsupported("env must be a mapping")
        env = dict(outer)
        for key, value in declared.items():
            text = str(value).lower() if isinstance(value, bool) else str(value)
            env[str(key)] = str(self._sub(text, outer))
        return env

    def _commands(self, commands: list[Command], scope: _Scope) -> list[Step]:
        steps: list[Step] = []
        index = 0
        while index < len(commands):
            command = commands[index]
            self._current = (scope.path, command.line, command.name)
            following = commands[index + 1] if index + 1 < len(commands) else None
            restart = (
                command.name in ("stopApp", "killApp")
                and following is not None
                and following.name == "launchApp"
            )
            if restart:
                self._absorb_stop(command, scope)
            else:
                steps += self._one(command, scope)
                self.restarting = False
            index += 1
        return steps

    def _absorb_stop(self, command: Command, scope: _Scope) -> None:
        """Fold a stop into the launch that follows it: together they are one restart."""
        try:
            args = self._sub(command.args, scope.env)
            app_id = args.get("appId") if isinstance(args, dict) else args
            if app_id is not None and self.options.platform != "web":
                self._check_app_id(app_id)
        except Unsupported as e:
            self._add(Disposition.UNSUPPORTED, str(e))
        if command.name == "killApp":
            self._narrowed("a system-initiated process death becomes an ordinary restart")
        self.restarting = True

    def _one(self, command: Command, scope: _Scope) -> list[Step]:
        """Translate one command, turning its refusal into a finding so the walk goes on."""
        try:
            steps = self._translate(command, scope)
            # Checked per command, so a value the scenario model rejects is reported at its own line.
            for step in steps:
                ScenarioStep.model_validate(step)
        except (Unsupported, TypeError, ValueError, OverflowError) as e:
            self._current = (scope.path, command.line, command.name)
            reason = str(e) if isinstance(e, Unsupported) else f"malformed arguments: {_brief(e)}"
            self._add(Disposition.UNSUPPORTED, reason)
            return []
        if steps:
            self.acted = True
        return steps

    def _translate(self, command: Command, scope: _Scope) -> list[Step]:
        name = command.name
        if name in _REFUSED:
            raise Unsupported(_REFUSED[name])
        if name not in self._handlers and name not in self._flow_control:
            raise Unsupported("no Bajutsu equivalent")
        args = self._sub(command.args, scope.env)
        label = None
        if isinstance(args, dict):
            args = dict(args)
            label = args.pop("label", None)
            if flag(args.pop("optional", False), "optional"):
                raise Unsupported(f"`optional`: {_TOLERANCE}")
        if name in self._flow_control:
            steps = self._flow_control[name](args, scope)
        else:
            steps = self._handlers[name](args)
        if steps and label is not None:
            steps = [{**steps[0], "name": str(label)}, *steps[1:]]
        return steps

    @staticmethod
    def _bare(args: Any, steps: list[Step]) -> list[Step]:
        if args not in (None, {}):
            raise Unsupported("takes no arguments")
        return steps

    @staticmethod
    def _params(args: Any, allowed: set[str]) -> dict[str, Any]:
        if args is None:
            return {}
        if not isinstance(args, dict):
            raise Unsupported(f"expected a mapping, got {args!r}")
        unknown = sorted(set(args) - allowed)
        if unknown:
            raise Unsupported(f"parameter {unknown[0]!r} has no Bajutsu equivalent")
        return args

    def _split(self, args: Any, params: set[str]) -> tuple[Any, dict[str, Any]]:
        """Separate a command's selector keys from its own parameters."""
        if not isinstance(args, dict):
            return args, {}
        selector = {k: v for k, v in args.items() if k in SELECTOR_KEYS}
        own = {k: v for k, v in args.items() if k not in SELECTOR_KEYS}
        self._params(own, params)
        return selector or None, own

    def _matcher(self, value: Any, *, negated: bool = False) -> Matcher:
        found = matcher(value, platform=self.options.platform)
        selector = found.selector
        if _UNICODE_CLASS.search(selector.get("labelMatches", "")):
            self._narrowed("character classes such as `\\d` also match non-ASCII characters")
        if negated and ("label" in selector or "labelMatches" in selector):
            self._narrowed("absence is judged on the label only, case-sensitively")
        elif not negated and "index" not in selector:
            self._add(
                Disposition.STRICTER,
                "an ambiguous selector fails instead of taking the first match",
            )
        return found

    def _wait_for(self, found: Matcher, timeout: float | None = None) -> list[Step]:
        wait = {"for": found.selector, "timeout": timeout or self.options.timeout}
        steps: list[Step] = [{"wait": wait}]
        if found.require_enabled:
            steps.append({"assert": [{"enabled": found.selector}]})
        return steps

    def _wait_gone(self, found: Matcher, timeout: float | None = None) -> Step:
        if found.require_enabled:
            raise Unsupported("`enabled: true` cannot describe an element that must be absent")
        until = {"gone": found.selector}
        return {"wait": {"until": until, "timeout": timeout or self.options.timeout}}

    def _ignored(self, own: dict[str, Any], *keys: str) -> None:
        for key in keys:
            if key in own:
                self._narrowed(f"`{key}` is ignored")

    # --- App lifecycle ---

    def _launch_app(self, args: Any) -> list[Step]:
        if isinstance(args, str):
            args = {"appId": args}
        own = self._params(args, {"appId", "clearState", "clearKeychain", "stopApp", "permissions"})
        if "appId" in own and self.options.platform != "web":
            self._check_app_id(own["appId"])
        clear = flag(own.get("clearState", False), "clearState")
        # A preceding stop already settled that this launch starts a new process.
        keep_running = not flag(own.get("stopApp", True), "stopApp") and not self.restarting
        keychain: list[Step] = []
        if flag(own.get("clearKeychain", False), "clearKeychain"):
            keychain = [{"clearKeychain": {}}]
        if keychain and self.options.platform != "ios":
            raise Unsupported("clearKeychain exists on iOS only")
        if not self.acted and not self.launched and not self.conditional:
            if keep_running:
                self._narrowed("the scenario starts from a fresh process despite `stopApp: false`")
            self._first_launch(own, clear=clear)
            if keychain:
                self._narrowed("the keychain is cleared after the launch, not before it")
            return keychain
        if clear:
            raise Unsupported("`clearState` after the first action has no Bajutsu step")
        if "permissions" in own:
            raise Unsupported("permissions are set only before the first action")
        if self.options.platform == "web":
            return [{"navigate": self.entry_url}]
        return keychain + ([{"foreground": {}}] if keep_running else [{"relaunch": {}}])

    def _first_launch(self, own: dict[str, Any], *, clear: bool) -> None:
        """The flow's opening launch is the scenario's own: it becomes preconditions, not a step."""
        self.launched = True
        self.cleared = self.cleared or clear
        if "permissions" in own:
            self._grant(own["permissions"])
        elif self.options.platform != "web":
            self.default_grant = self._current

    def _set_permissions(self, args: Any) -> list[Step]:
        own = self._params(args, {"appId", "permissions"})
        if "appId" in own and self.options.platform != "web":
            self._check_app_id(own["appId"])
        if self.acted or self.conditional:
            raise Unsupported("permissions are set only before the first action")
        self._grant(own.get("permissions"))
        return []

    def _grant(self, declared: Any) -> None:
        """Record Maestro's `allow` / `deny` map as the scenario's `permissions`."""
        if self.options.platform == "web" or not isinstance(declared, dict) or not declared:
            raise Unsupported("`permissions` needs a mapping, on a mobile target")
        actions = {"allow": "grant", "deny": "revoke"}
        for service, action in declared.items():
            if service not in PERMISSION_SERVICES or action not in actions:
                raise Unsupported(f"permission {service}: {action} has no Bajutsu equivalent")
            self.permissions[str(service)] = actions[action]

    def _stop_app(self, _args: Any) -> list[Step]:
        raise Unsupported(
            "Bajutsu stops an app only as part of a restart; follow it with launchApp"
        )

    def _clear_state(self, args: Any) -> list[Step]:
        if isinstance(args, str):
            args = {"appId": args}
        own = self._params(args, {"appId"})
        if "appId" in own and self.options.platform != "web":
            self._check_app_id(own["appId"])
        if self.acted or self.conditional:
            raise Unsupported("`clearState` after the first action has no Bajutsu step")
        self.cleared = True
        return []

    def _clear_keychain(self, args: Any) -> list[Step]:
        if self.options.platform != "ios":
            raise Unsupported("clearKeychain exists on iOS only")
        return self._bare(args, [{"clearKeychain": {}}])

    # --- Gestures and input ---

    def _tap_on(self, args: Any) -> list[Step]:
        selector, own = self._split(
            args, {"point", "repeat", "delay", "retryTapIfNoChange", "waitToSettleTimeoutMs"}
        )
        if flag(own.get("retryTapIfNoChange", False), "retryTapIfNoChange"):
            raise Unsupported(f"`retryTapIfNoChange`: {_TOLERANCE}")
        self._ignored(own, "waitToSettleTimeoutMs", "delay")
        count = int(own.get("repeat", 1))
        if not 1 <= count <= _REPEAT_MAX:
            raise Unsupported(f"`repeat` must be between 1 and {_REPEAT_MAX}")
        if "point" in own:
            if selector is not None:
                raise Unsupported("a point inside a selected element has no Bajutsu equivalent")
            m = _PERCENT_POINT.fullmatch(str(own["point"]))
            if not m or float(m[1]) > 100 or float(m[2]) > 100:
                raise Unsupported("only a percentage point translates")
            self._narrowed("a point tap has no element to wait for")
            return [{"tapPoint": {"x": float(m[1]) / 100, "y": float(m[2]) / 100}}] * count
        found = self._matcher(selector)
        return self._wait_for(found) + [{"tap": found.selector}] * count

    def _double_tap_on(self, args: Any) -> list[Step]:
        selector, own = self._split(args, {"delay", "waitToSettleTimeoutMs"})
        self._ignored(own, "delay", "waitToSettleTimeoutMs")
        found = self._matcher(selector)
        return [*self._wait_for(found), {"doubleTap": found.selector}]

    def _long_press_on(self, args: Any) -> list[Step]:
        selector, own = self._split(args, {"waitToSettleTimeoutMs"})
        self._ignored(own, "waitToSettleTimeoutMs")
        found = self._matcher(selector)
        self._narrowed(f"the press is held for {_LONG_PRESS_S:g} s")
        press = {"longPress": {"sel": found.selector, "duration": _LONG_PRESS_S}}
        return [*self._wait_for(found), press]

    def _input_text(self, args: Any) -> list[Step]:
        if isinstance(args, dict):
            args = self._params(args, {"text"}).get("text")
        if args is None:
            raise Unsupported("inputText needs a text")
        return [{"type": {"text": str(args)}}]

    def _input_random(self, args: Any, charset: str, suffix: str = "") -> list[Step]:
        length = int(self._params(args, {"length"}).get("length", _RANDOM_LENGTH))
        if length < 1:
            raise Unsupported("`length` must be at least 1")
        self.random_count += 1
        var = f"maestroRandom{self.random_count}"
        generate = {"random": {"string": {"length": length, "charset": charset}}}
        return [
            {"generate": {**generate, "into": {"var": var}}},
            {"type": {"text": f"${{vars.{var}}}{suffix}"}},
        ]

    def _erase_text(self, args: Any) -> list[Step]:
        if isinstance(args, dict):
            args = self._params(args, {"charactersToErase"}).get("charactersToErase")
        count = _ERASE_DEFAULT if args is None else int(args)
        if not 1 <= count <= _ERASE_MAX:
            raise Unsupported(f"eraseText takes 1 to {_ERASE_MAX} characters")
        chunks = [PRESS_MAX_COUNT] * (count // PRESS_MAX_COUNT)
        if count % PRESS_MAX_COUNT:
            chunks.append(count % PRESS_MAX_COUNT)
        return [{"press": {"key": "Backspace", "count": n}} for n in chunks]

    def _set_clipboard(self, args: Any) -> list[Step]:
        if isinstance(args, dict):
            args = self._params(args, {"text"}).get("text")
        if args is None:
            raise Unsupported("setClipboard needs a text")
        return [{"setClipboard": {"text": str(args)}}]

    def _press_key(self, args: Any) -> list[Step]:
        if isinstance(args, dict):
            args = self._params(args, {"key"}).get("key")
        key = str(args).strip().lower()
        if key in _PRESS_KEYS:
            return [{"press": _PRESS_KEYS[key]}]
        if key == "back":
            return [{"back": {}}]
        if key == "home" and self.options.platform != "web":
            self._narrowed("pressing Home becomes backgrounding the app")
            return [{"background": {}}]
        raise Unsupported(f"key {args!r} has no Bajutsu equivalent")

    def _hide_keyboard(self, args: Any) -> list[Step]:
        if self.options.platform != "web":
            raise Unsupported("Bajutsu has no step that dismisses the keyboard")
        self._narrowed("hideKeyboard does nothing on web")
        return self._bare(args, [])

    def _swipe(self, args: Any) -> list[Step]:
        own = self._params(
            args, {"direction", "start", "end", "from", "duration", "waitToSettleTimeoutMs"}
        )
        self._ignored(own, "duration", "waitToSettleTimeoutMs")
        if "from" in own:
            direction = str(own.get("direction", "")).lower()
            if direction not in ("up", "down", "left", "right") or set(own) & {"start", "end"}:
                raise Unsupported("a swipe from an element needs a direction and nothing else")
            found = self._matcher(own["from"])
            swipe = {"swipe": {"on": found.selector, "direction": direction}}
            return [*self._wait_for(found), swipe]
        if "direction" in own:
            raise Unsupported(_NO_SCREEN_SWIPE)
        start = _PIXEL_POINT.fullmatch(str(own.get("start", "")))
        end = _PIXEL_POINT.fullmatch(str(own.get("end", "")))
        if not start or not end:
            raise Unsupported("only pixel start and end points translate")
        self._narrowed("pixel coordinates are read in the backend's own coordinate space")
        points = {"from": [int(start[1]), int(start[2])], "to": [int(end[1]), int(end[2])]}
        return [{"swipe": points}]

    def _scroll_until_visible(self, args: Any) -> list[Step]:
        own = self._params(
            args,
            {"element", "direction", "timeout", "speed", "visibilityPercentage", "centerElement"},
        )
        if flag(own.get("centerElement", False), "centerElement"):
            raise Unsupported("`centerElement` has no Bajutsu equivalent")
        found = self._matcher(own.get("element"))
        if found.require_enabled:
            raise Unsupported("`enabled: true` cannot scope a scroll target")
        self._ignored(own, "speed")
        if "timeout" in own:
            self._narrowed("the scroll is bounded by maxScrolls, not by `timeout`")
        self._narrowed("the element counts as visible once its center is on screen")
        direction = str(own.get("direction", "DOWN")).lower()
        return [{"scroll": {"to": found.selector, "direction": direction}}]

    # --- Assertions and waits ---

    def _assert_visible(self, args: Any) -> list[Step]:
        found = self._matcher(args)
        return [*self._wait_for(found), {"assert": [{"exists": found.selector}]}]

    def _assert_not_visible(self, args: Any) -> list[Step]:
        found = self._matcher(args, negated=True)
        absent = {"assert": [{"exists": {**found.selector, "negate": True}}]}
        return [self._wait_gone(found), absent]

    def _extended_wait_until(self, args: Any) -> list[Step]:
        own = self._params(args, {"visible", "notVisible", "timeout"})
        timeout = _seconds(own["timeout"]) if "timeout" in own else None
        steps: list[Step] = []
        if "visible" in own:
            steps += self._wait_for(self._matcher(own["visible"]), timeout)
        if "notVisible" in own:
            steps.append(self._wait_gone(self._matcher(own["notVisible"], negated=True), timeout))
        if not steps:
            raise Unsupported("needs `visible` or `notVisible`")
        return steps

    def _wait_for_animation(self, args: Any) -> list[Step]:
        own = self._params(args, {"timeout"})
        timeout = _seconds(own["timeout"]) if "timeout" in own else _ANIMATION_TIMEOUT_S
        self._narrowed("waits until the UI tree stops changing, which pixels can outlast")
        return [{"wait": {"until": "settled", "timeout": timeout}}]

    # --- Device and evidence ---

    def _open_link(self, args: Any) -> list[Step]:
        if isinstance(args, dict):
            own = self._params(args, {"link", "autoVerify", "browser"})
            if any(flag(own.get(k, False), k) for k in ("autoVerify", "browser")):
                raise Unsupported("`autoVerify` and `browser` have no Bajutsu equivalent")
            args = own.get("link")
        url = str(args or "")
        if self.options.platform == "web":
            return [{"navigate": url}]
        if problem := open_url_problem(url):
            raise Unsupported(problem)
        return [{"openUrl": url}]

    def _set_location(self, args: Any) -> list[Step]:
        own = self._params(args, {"latitude", "longitude"})
        if set(own) != {"latitude", "longitude"}:
            raise Unsupported("setLocation needs latitude and longitude")
        return [{"setLocation": {"lat": float(own["latitude"]), "lon": float(own["longitude"])}}]

    def _set_orientation(self, args: Any) -> list[Step]:
        value = str(args or "").upper()
        if value not in _ORIENTATIONS:
            raise Unsupported(f"setOrientation takes one of {', '.join(_ORIENTATIONS)}")
        return [{"setOrientation": _ORIENTATIONS[value]}]

    def _take_screenshot(self, args: Any) -> list[Step]:
        if isinstance(args, dict):
            self._params(args, {"path"})
        self._narrowed("the screenshot is filed under the step, not under the given name")
        wait = {"until": "settled", "timeout": self.options.timeout}
        return [{"wait": wait, "capture": ["screenshot"]}]

    # --- Flow control ---

    @contextmanager
    def _branch(self) -> Generator[None]:
        self.conditional += 1
        try:
            yield
        finally:
            self.conditional -= 1

    def _run_flow(self, args: Any, scope: _Scope) -> list[Step]:
        if isinstance(args, str):
            args = {"file": args}
        own = self._params(args, {"file", "commands", "env", "when"})
        if ("file" in own) == ("commands" in own):
            raise Unsupported("runFlow takes exactly one of `file` or `commands`")
        here = self._current
        env = self._env(own.get("env"), scope.env)
        when = own.get("when")
        if when is None:
            return self._included(own, scope, env)
        conditions = self._params(when, {"visible", "notVisible", "platform", "true"})
        if "true" in conditions:
            raise Unsupported(f"`when: true`: {_SCRIPT}")
        platform = str(conditions.get("platform", self.options.platform)).lower()
        if platform not in ("ios", "android", "web"):
            raise Unsupported(f"unknown platform {conditions['platform']!r}")
        if platform != self.options.platform:
            self._narrowed("skipped: the target is not the condition's platform")
            return []
        checks = []
        for key in ("visible", "notVisible"):
            if key in conditions:
                found = matcher(conditions[key], platform=self.options.platform)
                if found.require_enabled:
                    raise Unsupported("`enabled: true` cannot appear in a condition")
                checks.append({"exists": {**found.selector, "negate": key == "notVisible"}})
        if not checks:
            return self._included(own, scope, env)
        self._narrowed("the condition is checked once the screen settles, with no longer wait")
        with self._branch():
            body = self._included(own, scope, env)
        self._current = here
        for condition in reversed(checks):
            body = [{"if": {"condition": condition, "then": body}}]
        return [{"wait": {"until": "settled", "timeout": self.options.timeout}}, *body]

    def _included(self, own: dict[str, Any], scope: _Scope, env: dict[str, str]) -> list[Step]:
        if "commands" in own:
            commands = self._nested(own["commands"], scope)
            return self._commands(commands, replace(scope, env=env))
        path = scope.path.parent / str(own["file"])
        resolved = path.resolve()
        if resolved in scope.stack:
            raise Unsupported(f"{own['file']} includes itself")
        try:
            child = load_flow(path, self.reader)
        except FlowError as e:
            raise Unsupported(str(e)) from e
        if "onFlowStart" in child.header or "onFlowComplete" in child.header:
            raise Unsupported(f"{path.name} declares hooks, which only the top flow may")
        if "appId" in child.header and self.options.platform != "web":
            self._check_app_id(self._sub(child.header["appId"], env))
        # The caller's `env` wins over the included file's own constants of the same name.
        inner = {**self._env(child.header.get("env"), env), **self._env(own.get("env"), env)}
        steps = self._commands(child.commands, _Scope(path, inner, (*scope.stack, resolved)))
        if not steps:
            return []
        return [{"use": {"component": self._component(path.stem, steps)}}]

    def _component(self, stem: str, steps: list[Step]) -> str:
        """Register *steps* under the included file's name, reusing an identical earlier body."""
        base = re.sub(r"[^A-Za-z0-9_-]+", "-", stem) or "flow"
        name, suffix = base, 1
        while name in self.components and self.components[name]["steps"] != steps:
            suffix += 1
            name = f"{base}-{suffix}"
        self.components[name] = {"steps": steps}
        return name

    def _nested(self, value: Any, scope: _Scope) -> list[Command]:
        try:
            return parse_commands(value, self._current[1], scope.path)
        except FlowError as e:
            raise Unsupported(str(e)) from e

    def _repeat(self, args: Any, scope: _Scope) -> list[Step]:
        own = self._params(args, {"times", "while", "commands"})
        if "while" in own:
            if isinstance(own["while"], dict) and "true" in own["while"]:
                raise Unsupported(f"`while: true`: {_SCRIPT}")
            raise Unsupported(
                "a `while` loop needs the bounded `while` step (BE-0566), which Bajutsu lacks"
            )
        times = int(own.get("times", 0))
        if not 1 <= times <= _REPEAT_MAX:
            raise Unsupported(f"`times` must be between 1 and {_REPEAT_MAX}")
        # A loop body is not the flow's start: hoisting its launch into the preconditions would
        # apply it once instead of on every pass.
        with self._branch():
            body = self._commands(self._nested(own.get("commands"), scope), scope)
        return body * times
