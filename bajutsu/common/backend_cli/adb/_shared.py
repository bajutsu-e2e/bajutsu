"""The adb key codes, input-event codes, and command shapes the front end is built from."""

from __future__ import annotations

from collections.abc import Callable

# argv -> stdout. adb needs no parent-process env (unlike simctl's SIMCTL_CHILD_*).
RunFn = Callable[[list[str]], str]


KEYCODE_HOME = 3  # the Home button: backgrounds the app without terminating it (BE-0478).
KEYCODE_BACK = 4  # `input keyevent` code for the system back button (Android's true system back).
KEYCODE_DEL = 67  # backspace — deletes the character before the cursor (BE-0265 delete / clear).
KEYCODE_CTRL_LEFT = 113  # left Control, the modifier for the select-all / copy key combinations.
KEYCODE_A = 29  # the `A` key — with Ctrl held, "select all" in a focused text field (BE-0265).
KEYCODE_C = 31  # the `C` key — with Ctrl held, "copy" the active selection (BE-0265).
KEYCODE_V = 50  # the `V` key — with Ctrl held, "paste" the clipboard at the caret.
# The `input keyevent` code for each `press` key (BE-0527). `Backspace` is KEYCODE_DEL and `Delete`
# KEYCODE_FORWARD_DEL; Home/End are the caret moves (KEYCODE_MOVE_*), not the system Home button.
PRESS_KEYCODES: dict[str, int] = {
    "Enter": 66,  # KEYCODE_ENTER
    "Escape": 111,  # KEYCODE_ESCAPE
    "Tab": 61,  # KEYCODE_TAB
    "Space": 62,  # KEYCODE_SPACE
    "Backspace": KEYCODE_DEL,
    "Delete": 112,  # KEYCODE_FORWARD_DEL
    "ArrowUp": 19,  # KEYCODE_DPAD_UP
    "ArrowDown": 20,  # KEYCODE_DPAD_DOWN
    "ArrowLeft": 21,  # KEYCODE_DPAD_LEFT
    "ArrowRight": 22,  # KEYCODE_DPAD_RIGHT
    "Home": 122,  # KEYCODE_MOVE_HOME
    "End": 123,  # KEYCODE_MOVE_END
    "PageUp": 92,  # KEYCODE_PAGE_UP
    "PageDown": 93,  # KEYCODE_PAGE_DOWN
}
# The server's own package (its applicationId); force-stopped at lease end to kill any device-side
# instrumentation the local adb client's exit did not.
RESIDENT_SERVER_PACKAGE = "dev.bajutsu.android.server"
# The instrumentation APK's own package: the server package plus Android's conventional `.test`
# suffix. Named here so the resident channel can clear both before it installs either.
RESIDENT_TEST_PACKAGE = f"{RESIDENT_SERVER_PACKAGE}.test"
