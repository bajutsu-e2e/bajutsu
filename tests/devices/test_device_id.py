"""Tests for the shared device-id validator (`bajutsu.common.devices.id`).

`is_valid_device_id` is the single policy that adb (`checked_serial`) and serve (`valid_udid`)
both reference. These pin the unified charset / first-character / length
rules — in particular the security invariant that an id may never start with `-` (argv option
injection) — so the one definition can't drift.
"""

from __future__ import annotations

import pytest

from bajutsu.common.devices.id import is_valid_device_id


@pytest.mark.parametrize(
    "value",
    [
        "booted",  # the "current device" alias every backend accepts
        "U",  # a single alphanumeric is the shortest valid id
        "A1B2C3D4-1122-3344-5566-77889900AABB",  # iOS Simulator UUID (hyphens)
        "emulator-5554",  # Android emulator serial
        "192.168.1.5:5555",  # adb connect IP:port target (dots + colon)
        "[::1]:5555",  # adb connect bracketed IPv6 target (issue #3032)
        "[fe80::1ff:fe23:4567:890a]:5555",  # link-local address, mixed hex groups
        "[::ffff:192.168.1.5]:5555",  # IPv4-mapped tail (dots inside the brackets)
        "[" + "f" * 45 + "]:65535",  # at the address and port length caps
        "usb_serial.01",  # underscore + dot
        "x" * 128,  # at the length cap (1 first char + 127 more)
    ],
)
def test_accepts_real_device_ids(value: str) -> None:
    assert is_valid_device_id(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "",  # empty
        "-rf",  # leading hyphen — the option-injection case behind the whole policy
        "--udid",  # leading hyphen
        ".hidden",  # first char must be alphanumeric, not `.`
        "_leading",  # first char must be alphanumeric, not `_`
        ":colon",  # first char must be alphanumeric, not `:`
        "a b",  # embedded space
        "a;b",  # shell metacharacter
        "a$b",  # shell metacharacter
        "a`b",  # shell metacharacter
        "a/b",  # `/` is outside the charset
        "a\nb",  # newline
        "x" * 129,  # one over the length cap
        "[-rf]:5555",  # brackets admit only address characters, never a hyphen
        "[--config]:1",  # same, with a long-option shape
        "-[::1]:5555",  # a leading hyphen stays rejected before a bracketed form
        "[::1]",  # bracketed form needs its port
        "[::1]:",  # empty port
        "[::1]:555555",  # port over 5 digits
        "[::1]:5555x",  # trailing text after the port
        "[]:5555",  # empty address
        "[:]:5555",  # one character is below the shortest address (`::`)
        "[" + "f" * 46 + "]:5555",  # one over the address length cap
        "[fe80::1%wlan0]:5555",  # zone id is outside the narrow form
        "[::1]:5555 -e",  # embedded space after a valid prefix
        "[[::1]]:5555",  # nested brackets
        "a[::1]:5555",  # brackets only in the leading position
        "[::g]:5555",  # non-hex letter
    ],
)
def test_rejects_unsafe_ids(value: str) -> None:
    assert is_valid_device_id(value) is False
