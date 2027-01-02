"""The resident server's waits must fit inside the host's timeouts.

The server is Kotlin and never runs in this gate, so its constants are read from its source. A read that
outlasts the host's timeout looks like a dead channel, and a 10 Hz screen once made one take 120.9 s
against a 5 s timeout: this is the check that the two ends cannot drift apart again.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.backend_cli.adb_resident import budgets
from bajutsu.common.backend_cli.adb_resident._functions import (
    _PICKER_REFUSALS,
    _SETTLED_HEADER,
)
from bajutsu.common.drivers.adb._functions import _HEADS_UP_STATUS_BAR, _NOTIFICATION_ROW

_SERVER = Path(__file__).resolve().parents[1] / "BajutsuAndroidUIAutomatorServer/server/src"
_PACKAGE = "java/dev/bajutsu/android/server"
# Both source sets whole, so a check on what calls what covers every file the server is split into.
_SOURCE = "\n".join(
    path.read_text(encoding="utf-8")
    for source_set in ("androidTest", "main")
    for path in sorted((_SERVER / source_set / _PACKAGE).glob("*.kt"))
)
# Comments may name `waitForIdle`; only code can call it.
_CODE = re.sub(r"/\*.*?\*/|//[^\n]*", "", _SOURCE, flags=re.DOTALL)
_SETTLE_LOOP = re.sub(
    r"/\*.*?\*/|//[^\n]*",
    "",
    (_SERVER / "main" / _PACKAGE / "SettleLoop.kt").read_text(encoding="utf-8"),
    flags=re.DOTALL,
)


def _seconds(name: str) -> float:
    """One of the server's `..._MS` constants, read from its source and converted to seconds."""
    match = re.search(rf"const val {name} = ([\d_]+)L\b", _CODE)
    assert match is not None, f"{name} not found in the server source"
    return int(match.group(1).replace("_", "")) / 1000


def test_the_server_default_budget_is_the_one_the_host_sends() -> None:
    assert _seconds("DEFAULT_WAIT_BUDGET_MS") == budgets.WAIT_BUDGET_MS / 1000


def test_a_read_leaves_room_inside_the_host_timeout_for_its_last_dump() -> None:
    # A dump cannot be interrupted, so its own time has to fit in what the waits leave. A real one took
    # tens of milliseconds on an API 34 emulator; a full second of room is a slow device's margin.
    room = budgets.READ_TIMEOUT_S - budgets.WAIT_BUDGET_MS / 1000
    assert room >= 1.0


def test_one_wait_cannot_spend_the_budget_the_read_mark_needs() -> None:
    # The first idle wait runs ahead of the mark wait, so both have to fit for the mark to get its due.
    assert (
        _seconds("IDLE_WAIT_MS") + _seconds("POSTDATE_BUDGET_MS") <= budgets.WAIT_BUDGET_MS / 1000
    )


def test_act_fits_inside_its_timeout_with_every_stage_at_its_ceiling() -> None:
    # `act()` adds a press-and-hold's own duration to the timeout, so the hold stays out of this sum.
    waits = (
        budgets.WAIT_BUDGET_MS / 1000
        + _seconds("ACT_PUBLISH_BUDGET_MS")
        + _seconds("ACT_TREE_BUDGET_MS")
    )
    assert waits <= budgets.ACTION_TIMEOUT_S - 1.0


def test_a_long_press_holds_for_its_duration_not_for_a_swipe_step_count() -> None:
    # `UiDevice.swipe` sleeps its own interval per step, so a step count held a press for about half
    # of what was asked. The JVM tests pin the hold itself; this pins that the gesture uses it.
    branch = _CODE[_CODE.index('"longPress" ->') : _CODE.index('"doubleTap" ->')]
    assert re.search(r"injectLongPress\(x, y, \w+\.toLong\(\)\)", branch), branch
    assert "swipe(" not in branch


def test_type_fits_inside_its_timeout_with_every_stage_at_its_ceiling() -> None:
    waits = budgets.WAIT_BUDGET_MS / 1000 + _seconds("FOCUS_BUDGET_MS")
    assert waits <= budgets.ACTION_TIMEOUT_S - 1.0


def test_no_idle_wait_escapes_the_budget() -> None:
    # A bare call waits for whatever `Configurator` last said, so it runs only inside `WaitBudget`,
    # right after that class has set the bound.
    assert len(re.findall(r"device\.waitForIdle\(\)", _CODE)) == 1
    budget_class = _CODE[_CODE.index("internal class WaitBudget") :]
    await_idle = budget_class[budget_class.index("fun awaitIdle()") :]
    assert "device.waitForIdle()" in await_idle[: await_idle.index("fun ", 1)]


def test_every_dump_runs_under_a_bound_of_its_own() -> None:
    # `dumpWindowHierarchy` waits for idle inside itself, where no argument reaches it. Only the
    # reads `settled` makes call it, and that loop sets the bound before each one.
    # Every call, not only the ones that forward `traverse`: a third call site would otherwise slip
    # past, and a dump outside `settled` waits under whatever bound `Configurator` last held.
    calls = re.findall(r"dumpHierarchy\(device[,)]", _CODE)
    assert len(calls) == 2, calls  # `settledDump` and `settledActBounds`
    assert _SETTLE_LOOP.count("read()") == 2
    assert _SETTLE_LOOP.count("budget.capDumpWaits()") == _SETTLE_LOOP.count("read()")


def _int_const(name: str) -> int:
    """One of the server's plain `Int` constants, read from its source."""
    match = re.search(rf"const val {name} = ([\d_]+)\b(?!L)", _CODE)
    assert match is not None, f"{name} not found in the server source"
    return int(match.group(1).replace("_", ""))


def test_the_picker_walk_bounds_are_the_ones_the_host_sizes_its_timeout_by() -> None:
    # BE-0480: the host's `/setPickerValue` timeout is built from these, so retuning one end alone
    # would let a walk the server is still running look like a dead channel.
    assert _int_const("MAX_PICKER_ROWS") == budgets.MAX_PICKER_ROWS
    assert _seconds("PICKER_ROW_BUDGET_MS") == budgets.PICKER_ROW_BUDGET_MS / 1000


def test_set_picker_value_fits_inside_its_timeout_with_every_stage_at_its_ceiling() -> None:
    # The deadline is checked before each step, so the last step can still spend its two row waits
    # past it, then hold the landed row before the reply goes out.
    walk_deadline = _int_const("MAX_PICKER_ROWS") * _seconds("PICKER_ROW_BUDGET_MS")
    last_step = 2 * _seconds("PICKER_ROW_BUDGET_MS") + _seconds("PICKER_LANDING_HOLD_MS")
    waits = (
        budgets.WAIT_BUDGET_MS / 1000
        + walk_deadline
        + last_step
        + _seconds("ACT_PUBLISH_BUDGET_MS")
        + _seconds("ACT_TREE_BUDGET_MS")
    )
    assert waits <= budgets.PICKER_TIMEOUT_S - 1.0


def test_the_picker_refusal_tokens_are_the_ones_the_server_sends() -> None:
    # BE-0480: a token renamed on the device side would otherwise degrade every refusal to the
    # driver's generic message, with nothing in the gate to notice.
    tokens = set(re.findall(r'const val (?:NOT_A_)?PICKER_\w+ = "([\w-]+)"', _CODE))
    assert tokens == set(_PICKER_REFUSALS)


# The on-device BE-0490 module never runs in this gate, so its copies of the server's constants are
# read from its source here, the same way this module reads the server's.
_CACHE_DROP_CHECK = (
    Path(__file__).resolve().parent / "test_cache_drop_ondevice_android.py"
).read_text(encoding="utf-8")


_TREE_TRAVERSE_CHECK = (
    Path(__file__).resolve().parent / "test_tree_traverse_ondevice_android.py"
).read_text(encoding="utf-8")


def _constant(source: str, name: str, value: str) -> str:
    match = re.search(rf"{name} = {value}", source)
    assert match is not None, f"{name} not found"
    return match.group(1).replace("_", "")


def test_the_cache_drop_check_bounds_its_log_guard_by_the_server_s_log_size() -> None:
    # A server log cut below this copy would make the check's truncation guard pass on every read.
    server = _constant(_CODE, "const val EVENT_LOG_MAX", r"([\d_]+)")
    assert int(server) == int(_constant(_CACHE_DROP_CHECK, "_EVENT_LOG_MAX", r"(\d+)"))


def test_the_cache_drop_check_waits_out_the_server_s_idle_connection() -> None:
    assert _seconds_int("SO_TIMEOUT_MS") == float(
        _constant(_CACHE_DROP_CHECK, "_SERVER_IDLE_OUT_S", r"([\d.]+)")
    )


def test_the_tree_traverse_check_waits_out_the_server_s_idle_connection() -> None:
    assert _seconds_int("SO_TIMEOUT_MS") == float(
        _constant(_TREE_TRAVERSE_CHECK, "_SERVER_IDLE_OUT_S", r"([\d.]+)")
    )


@pytest.mark.parametrize(
    "header",
    [
        pytest.param("EVICT_MARK_HEADER", id="EVICT_MARK_HEADER"),
        pytest.param("EVENT_LOG_HEADER", id="EVENT_LOG_HEADER"),
    ],
)
def test_the_cache_drop_check_reads_the_headers_the_server_stamps(header: Any) -> None:
    # A renamed header would leave every precondition reading nothing.
    assert _constant(_CODE, f"const val {header}", r'"([^"]+)"') == _constant(
        _CACHE_DROP_CHECK, f"_{header}", r'"([^"]+)"'
    )


def test_the_host_reads_the_settle_header_the_server_stamps() -> None:
    # BE-0505: a header renamed on one end would read as an older server, silently dropping the check.
    assert _constant(_CODE, "const val SETTLED_HEADER", r'"([^"]+)"') == _SETTLED_HEADER


def test_the_settle_keeps_the_banner_nodes_the_host_reads() -> None:
    # BE-0505: the settle drops SystemUI from its comparison except the heads-up banner's two nodes.
    # An id renamed on one end would let a banner still sliding in pass as a settled tree.
    block = _CODE[_CODE.index("val HEADS_UP_IDS") :]
    assert set(re.findall(r'"([^"]+)"', block[: block.index(")")])) == {
        _HEADS_UP_STATUS_BAR,
        _NOTIFICATION_ROW,
    }


def _seconds_int(name: str) -> float:
    """An `Int` `..._MS` constant (no `L` suffix), in seconds."""
    return int(_constant(_CODE, f"const val {name}", r"([\d_]+)\b")) / 1000


def test_keys_fits_inside_its_timeout_before_its_per_character_allowance() -> None:
    # The injections themselves are covered by the per-character allowance added to the timeout.
    waits = (
        budgets.WAIT_BUDGET_MS / 1000
        + _seconds("FOCUS_BUDGET_MS")
        + _seconds("IME_WINDOW_BUDGET_MS")
        + _seconds("ACT_PUBLISH_BUDGET_MS")
        + _seconds("KEYS_IDLE_BUDGET_MS")
    )
    assert waits < budgets.ACTION_TIMEOUT_S


def test_a_timed_out_keys_idle_wait_spends_its_whole_budget() -> None:
    # `/keys` withholds its confirmation on a spent budget, which says "never idle" only while one
    # idle wait may take all of it.
    assert _seconds("KEYS_IDLE_BUDGET_MS") <= _seconds("IDLE_WAIT_MS")
