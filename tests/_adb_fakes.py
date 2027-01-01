"""Canned adb output and a stepped clock shared by the adb driver and lifecycle tests."""

from __future__ import annotations

import time as real_time
from typing import Any

from bajutsu.common.drivers import base

# A realistic dump: a Views native id (package-prefixed) with visible text only, a Compose testTag
# (verbatim, dotted) that mirrors its state value into content-desc à la the showcase (SPEC §2.1)
# and is also disabled, and a checked switch — exercising the whole selector mapping.
FIXTURE = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" class="android.widget.FrameLayout" bounds="[0,0][1080,2400]">
    <node index="0" text="設定" resource-id="com.bajutsu.showcase.android.views:id/stable_refresh"
      class="android.widget.Button" content-desc="" enabled="true" checked="false"
      selected="false" bounds="[0,100][200,200]" />
    <node index="1" text="送信" resource-id="stable.submit" class="android.widget.Button"
      content-desc="sent" enabled="false" bounds="[0,200][200,300]" />
    <node index="2" text="オン" resource-id="net.toggle" class="android.widget.Switch"
      content-desc="" checked="true" bounds="[0,300][100,360]" />
  </node>
</hierarchy>
UI hierarchy dumped to: /dev/tty"""


def element_by_id(els: list[base.Element], ident: str) -> base.Element:
    return next(e for e in els if e["identifier"] == ident)


# `getevent -lp` on the Android emulator: several identical `virtio_input_multi_touch_*` nodes, of
# which only the lowest-numbered `/dev/input/eventN` is wired to the display (BE-0208), plus a
# non-touch key node that must be ignored. Trimmed to the axes the parser reads.
GETEVENT_LP = """add device 1: /dev/input/event11
  name:     "virtio_input_multi_touch_11"
    events:
        ABS_MT_POSITION_X     : value 0, min 0, max 32767, fuzz 0, flat 0, resolution 0
        ABS_MT_POSITION_Y     : value 0, min 0, max 32767, fuzz 0, flat 0, resolution 0
add device 11: /dev/input/event1
  name:     "virtio_input_multi_touch_1"
    events:
        ABS_MT_POSITION_X     : value 0, min 0, max 32767, fuzz 0, flat 0, resolution 0
        ABS_MT_POSITION_Y     : value 0, min 0, max 32767, fuzz 0, flat 0, resolution 0
add device 12: /dev/input/event0
  name:     "gpio-keys"
    events:
        KEY (0001): 0072  0073  0074
"""


def moved_fixture(y: int) -> str:
    """FIXTURE with stable_refresh shifted to y — a distinct frame for an animation step."""
    return FIXTURE.replace("[0,100][200,200]", f"[0,{y}][200,{y + 100}]")


class SteppedClock:
    """A fake monotonic clock: `sleep` advances it, so wall-clock-bounded loops run instantly."""

    def __init__(self) -> None:
        self.t = 0.0

    def monotonic(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds

    def __getattr__(self, name: str) -> Any:
        # Everything but the two members above (`time()` / `perf_counter()` for trace records)
        # stays the real clock.
        return getattr(real_time, name)
