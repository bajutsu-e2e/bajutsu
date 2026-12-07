"""The protocol number Bajutsu and an on-device runner must share (BE-0563).

A downloaded runner can come from a different commit than this Bajutsu, so each side states a number
and the two must match exactly. Raise a platform's number when the two sides stop being compatible,
here and in that runner's own source: `RunnerProtocol.swift` for iOS, `ResidentServerTest.kt` for
Android.
"""

from __future__ import annotations

IOS_RUNNER_PROTOCOL = 1
ANDROID_RUNNER_PROTOCOL = 1


def mismatch_message(runner: str, *, expected: int, found: int | None) -> str:
    """The error for a *runner* whose number is not *expected*; `None` means it stated none."""
    said = "states no protocol number" if found is None else f"speaks protocol {found}"
    return (
        f"the {runner} {said}, but this Bajutsu expects protocol {expected}; "
        "rebuild the runner or download a matching one"
    )
