"""The point and frame geometry the driver seam and its selector resolution are expressed in."""

from __future__ import annotations

from typing import Literal, get_args

from ._functions import permission_capability, press_key_capability
from .capability import Capability

# The iOS navigation bar's OS-provided back button (accessibility identifier "BackButton"). iOS has
# no hardware/system back, so the iOS backend (XCUITest) navigates back by tapping it — a
# platform convention, not app-specific — so the id lives in one shared place (BE-0210). iOS 18
# leaves the button unidentified. The local XCUITest runner reports this id for it
# (`BajutsuKit/Sources/BajutsuRunner/BackButton.swift`). The live WebDriver route and generated
# XCUITest code still query it natively.
OS_BACK_BUTTON = "BackButton"

# Coordinates in points: x, y.
Point = tuple[float, float]
# frame: x, y, w, h in points.
Frame = tuple[float, float, float, float]


# The permission vocabulary a scenario's `permissions` field may name (BE-0276); imported directly
# by `bajutsu.common.scenario.models.scenario.Scenario`'s `permissions` field validator rather than
# duplicated there, since the scenario models already depend on this module.
PERMISSION_SERVICES: tuple[str, ...] = (
    "location",
    "camera",
    "microphone",
    "contacts",
    "photos",
    "calendar",
    "notifications",
)


# The keys a `press` step may send (BE-0527), in Playwright's names. Here rather than in the scenario
# model for `PERMISSION_SERVICES`' reason: the `Press` model imports it, and the drivers declare
# tokens from it without reaching up into the scenario layer. A closed enumeration, so a typo or a
# key some backend names differently fails at load instead of late or silently.
PressKeyName = Literal[
    "Enter",
    "Escape",
    "Tab",
    "Space",
    "Backspace",
    "Delete",
    "ArrowUp",
    "ArrowDown",
    "ArrowLeft",
    "ArrowRight",
    "Home",
    "End",
    "PageUp",
    "PageDown",
]
PRESS_KEYS: tuple[str, ...] = get_args(PressKeyName)

# Every `pressKey.<Key>` token: what a backend that sends the whole vocabulary advertises.
PRESS_KEY_CAPABILITIES = frozenset(press_key_capability(k) for k in PRESS_KEYS)


# The whole `DeviceControl` family as a set of per-operation tokens (BE-0212). A backend that backs
# the entire family (xcuitest, via the iOS Simulator lifecycle) advertises this in one shot;
# one that backs a subset (Android) lists only its operations' tokens.
DEVICE_CONTROL_ALL = frozenset(
    {
        Capability.DC_SET_LOCATION,
        Capability.DC_CLIPBOARD,
        Capability.DC_PUSH,
        Capability.DC_CLEAR_KEYCHAIN,
        Capability.DC_BACKGROUND,
        Capability.DC_FOREGROUND,
        Capability.DC_STATUS_BAR,
    }
)

# The interval evidence kinds simctl records (video, `log stream`, the app's os_log trace) — the
# Simulator alone, so a real iOS device drops them like `DEVICE_CONTROL_ALL` (BE-0467).
SIMCTL_EVIDENCE_CAPABILITIES = frozenset(
    {Capability.VIDEO, Capability.DEVICE_LOG, Capability.APP_TRACE}
)

# The permission services iOS's `simctl privacy` backs — every vocabulary entry but `notifications`
# (iOS notification authorization is not part of TCC — Transparency, Consent, and Control — the
# database `simctl privacy` drives). Provided by xcuitest, which wires a real
# simctl-backed `DeviceControl` via the iOS Simulator lifecycle (mirrors `DEVICE_CONTROL_ALL`).
IOS_PERMISSION_CAPABILITIES = frozenset(
    permission_capability(s) for s in PERMISSION_SERVICES if s != "notifications"
)

# The permission services Android's `pm grant`/`pm revoke` backs — the full vocabulary, including
# `notifications` (`POST_NOTIFICATIONS` is a runtime permission since API 33).
ANDROID_PERMISSION_CAPABILITIES = frozenset(permission_capability(s) for s in PERMISSION_SERVICES)


# Above this many named descendants, a refused actuation fails rather than probing them: a container
# this crowded is a layout region, not a control with one actuatable child, and every probe a backend
# spends asking "is this one reachable" is a round trip.
MAX_REDIRECT_CANDIDATES = 4
