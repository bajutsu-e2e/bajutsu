"""`bajutsu repl` (BE-0423): the command set, the tree rendering, and the prompt loop.

Everything here runs against `FakeDriver`, with no device and no browser — the shell is a thin loop
over the shared `Driver`, so the part worth pinning is its own behavior: which driver call each
typed verb makes, what the table and the JSON say, that a zero- or many-match selector fails the
way `run` would, and that the loop leaves on exactly the three ways out (`exit`, `quit`, end of
input) while a command failure keeps it alive.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

import bajutsu.repl.cli as repl_cli
from bajutsu.cli import app
from bajutsu.common.config import ResolvedPreconditions, load_config, resolve
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.xcuitest import XcuitestChannelError, XcuitestRunnerCrashError
from bajutsu.common.drivers.xcuitest_live import WebDriverError
from bajutsu.common.platform_lifecycle import (
    Environment,
    FakeEnvironment,
    WebEnvironment,
    XcuitestEnvironment,
)
from bajutsu.common.platform_lifecycle.environments.xcuitest_live import XcuitestLiveEnvironment
from bajutsu.common.runner import launch as launch_module
from bajutsu.repl.loop import PROMPT, repl_loop
from bajutsu.repl.render import _display_width, render_json, render_table
from bajutsu.repl.session import COMMAND_ERRORS, FATAL_ERRORS, ReplExit, ReplSession, _yaml_key

runner = CliRunner()


@pytest.fixture(autouse=True)
def _macos_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the host to macOS so the BE-0450 worker filter keeps xcuitest on a Linux CI runner.

    These tests stub actuator selection as if a Simulator were present; the host check runs first.
    """
    monkeypatch.setattr("bajutsu.cli._shared.current_host_os", lambda: "darwin")


_EFF = resolve(
    load_config("targets:\n  demo:\n    platform: ios\n    subject: {id: com.example.demo}\n"),
    "demo",
)


def _el(
    identifier: str | None = None,
    *,
    label: str | None = None,
    traits: list[str] | None = None,
    value: str | None = None,
    frame: base.Frame = (0.0, 0.0, 100.0, 40.0),
) -> base.Element:
    return {
        "identifier": identifier,
        "label": label,
        "traits": traits or [],
        "value": value,
        "frame": frame,
        "nativeZ": None,
    }


def _session(*elements: base.Element) -> tuple[ReplSession, FakeDriver]:
    driver = FakeDriver(screen=list(elements))
    return ReplSession(driver), driver


def _kinds(driver: FakeDriver) -> list[str]:
    return [kind for kind, _arg in driver.actions]


# --- rendering ---------------------------------------------------------------------------------


def test_table_shows_the_five_selector_fields_aligned() -> None:
    table = render_table(
        [
            _el("stable.save", label="Save", traits=["button"], frame=(1.0, 2.0, 80.0, 44.0)),
            _el("stable.cancel-with-a-long-id", label="Cancel", traits=["button", "other"]),
        ]
    )
    header, separator, save, cancel = table.splitlines()
    assert header.split() == ["id", "label", "traits", "value", "frame"]
    assert set(separator) == {"-", " "}
    assert save.split() == ["stable.save", "Save", "button", "-", "1,2,80,44"]
    assert cancel.split() == [
        "stable.cancel-with-a-long-id",
        "Cancel",
        "button,other",
        "-",
        "0,0,100,40",
    ]
    # Every column but the last is padded to the widest cell, so ids of different lengths line up.
    assert save.index("Save") == cancel.index("Cancel")


def test_table_never_truncates_a_long_label() -> None:
    label = "とても長いラベル " * 20
    assert label.strip() in render_table([_el("x", label=label)])


def test_table_renders_an_absent_field_as_a_dash() -> None:
    row = render_table([_el(None, label=None)]).splitlines()[-1]
    assert row.split() == ["-", "-", "-", "-", "0,0,100,40"]


def test_table_of_an_empty_list_is_just_the_header() -> None:
    header, separator = render_table([]).splitlines()
    assert header.split() == ["id", "label", "traits", "value", "frame"]
    assert set(separator) == {"-", " "}


def test_display_width_counts_a_fullwidth_character_as_two() -> None:
    assert _display_width("ab") == 2
    assert _display_width("保存") == 4
    assert _display_width("a保") == 3


def test_table_aligns_a_fullwidth_label_by_its_display_width_not_its_length() -> None:
    # "保存" is 2 Python characters but 4 terminal columns; a naive len()-based pad would misalign
    # every column after it against a same-visual-width ASCII row like "Cancel".
    table = render_table(
        [
            _el("stable.a", label="保存", traits=["button"]),
            _el("stable.b", label="Cancel", traits=["button"]),
        ]
    )
    row_a, row_b = table.splitlines()[2:]
    assert _display_width(row_a[: row_a.index("button")]) == _display_width(
        row_b[: row_b.index("button")]
    )


def test_table_escapes_a_newline_and_a_tab_in_a_field() -> None:
    # An accessible name carrying a raw newline or tab would otherwise split or misalign the table
    # once `_table` calls `.splitlines()` on the rendered result.
    row = render_table([_el("x", label="line1\nline2", value="a\tb")]).splitlines()[-1]
    assert row.split() == ["x", "line1\\nline2", "-", "a\\tb", "0,0,100,40"]


def test_json_is_the_tree_verbatim_with_unescaped_non_ascii() -> None:
    out = render_json([_el("x", label="保存")])
    assert '"identifier": "x"' in out
    assert "保存" in out  # ensure_ascii=False: a Japanese label stays readable


# --- tree / find -------------------------------------------------------------------------------


def test_tree_renders_the_live_screen() -> None:
    session, _driver = _session(_el("stable.save", label="Save", traits=["button"]))
    out = session.dispatch("tree")
    assert out[0].split() == ["id", "label", "traits", "value", "frame"]
    assert any("stable.save" in line for line in out)


def test_tree_json_emits_parsable_lines() -> None:
    session, _driver = _session(_el("stable.save"))
    assert session.dispatch("tree --json") == render_json([_el("stable.save")]).splitlines()


def test_tree_says_so_when_the_screen_is_empty() -> None:
    session, _driver = _session()
    assert session.dispatch("tree") == ["the screen reports no elements"]


def test_tree_rejects_an_unknown_flag_without_reading_the_screen() -> None:
    session, _driver = _session(_el("stable.save"))
    assert session.dispatch("tree --xml") == ["usage: tree [--json]"]


def test_find_filters_on_id_and_on_label() -> None:
    session, _driver = _session(
        _el("stable.save", label="Save"),
        _el("stable.cancel", label="Cancel"),
        _el("other.thing", label="Save draft"),
    )
    rows = session.dispatch("find save")[2:]  # past the header and the separator
    assert [r.split()[0] for r in rows] == ["stable.save"]
    assert [r.split()[0] for r in session.dispatch("find Save")[2:]] == [
        "stable.save",
        "other.thing",
    ]


def test_find_is_case_sensitive_like_every_selector_match() -> None:
    session, _driver = _session(_el("stable.saveButton"))
    assert session.dispatch("find savebutton") == ["no id or label contains 'savebutton'"]


def test_find_needs_a_substring() -> None:
    session, _driver = _session(_el("stable.save"))
    assert session.dispatch("find") == ["usage: find <substring>"]


class _SettledFake(FakeDriver):
    """A backend whose reads must settle first (adb's shape), to pin which read `tree` asks for."""

    def __init__(self, screen: list[base.Element]) -> None:
        super().__init__(screen=screen)
        self.settled_reads = 0

    def settled_query(self) -> list[base.Element]:
        self.settled_reads += 1
        return self.query()


def test_tree_takes_the_actuation_grade_read_where_the_backend_offers_one() -> None:
    # The read-lag barrier (BE-0332) is what keeps a `tree` typed right after a `tap` from
    # describing the pre-tap screen on adb, so the shell must ask through `settled_query`.
    driver = _SettledFake([_el("stable.save")])
    assert isinstance(driver, base.SettledReadProvider)
    ReplSession(driver).dispatch("tree")
    assert driver.settled_reads == 1


def test_tree_takes_a_plain_query_on_a_backend_without_a_settled_read() -> None:
    session, driver = _session(_el("stable.save"))
    assert not isinstance(driver, base.SettledReadProvider)
    session.dispatch("tree")  # no settled read to assert on; the point is that it does not raise


# --- tap / type --------------------------------------------------------------------------------


def test_tap_addresses_the_element_by_id() -> None:
    session, driver = _session(_el("stable.save"))
    assert session.dispatch("tap stable.save") == ["tapped stable.save"]
    assert driver.actions == [("tap", {"id": "stable.save"})]


def test_tap_accepts_an_id_carrying_a_space() -> None:
    session, driver = _session(_el("save button"))
    assert session.dispatch("tap save button") == ["tapped save button"]
    assert driver.actions == [("tap", {"id": "save button"})]


def test_tap_needs_a_target() -> None:
    session, _driver = _session(_el("stable.save"))
    assert session.dispatch("tap") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]


def test_tap_by_id_and_index_disambiguates() -> None:
    session, driver = _session(
        _el("row", label="A"),
        _el("row", label="B"),
    )
    assert session.dispatch("tap row#1") == ["tapped row#1"]
    assert driver.actions == [("tap", {"id": "row", "index": 1})]


def test_tap_by_negative_index_counts_from_the_end() -> None:
    session, driver = _session(_el("row", label="A"), _el("row", label="B"))
    assert session.dispatch("tap row#-1") == ["tapped row#-1"]
    assert driver.actions == [("tap", {"id": "row", "index": -1})]


def test_tap_by_label_addresses_an_element_with_no_id() -> None:
    session, driver = _session(_el(None, label="Sign in"))
    assert session.dispatch("tap label:Sign in") == ["tapped label:Sign in"]
    assert driver.actions == [("tap", {"label": "Sign in"})]


def test_tap_by_label_and_index_disambiguates() -> None:
    session, driver = _session(_el(None, label="dup"), _el(None, label="dup"))
    assert session.dispatch("tap label:dup#0") == ["tapped label:dup#0"]
    assert driver.actions == [("tap", {"label": "dup", "index": 0})]


def test_tap_by_label_rejects_an_empty_label() -> None:
    session, driver = _session()
    assert session.dispatch("tap label:") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]
    assert driver.actions == []


def test_tap_by_id_rejects_an_empty_id_left_by_a_bare_index_suffix() -> None:
    session, driver = _session()
    assert session.dispatch("tap #0") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]
    assert driver.actions == []


def test_tap_by_coordinate_bypasses_the_element_tree() -> None:
    session, driver = _session()
    assert session.dispatch("tap @120,340") == ["tapped @120,340"]
    assert driver.actions == [("tap_point", (120.0, 340.0))]


def test_tap_by_coordinate_rejects_a_malformed_point() -> None:
    session, driver = _session()
    assert session.dispatch("tap @120") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]
    assert driver.actions == []


def test_tap_by_coordinate_rejects_non_numeric_components() -> None:
    session, driver = _session()
    assert session.dispatch("tap @abc,340") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]
    assert driver.actions == []


@pytest.mark.parametrize("point", ["nan,340", "340,inf", "-infinity,340", "1e400,340"])
def test_tap_by_coordinate_rejects_a_non_finite_component(point: str) -> None:
    # `float()` also reads nan/inf/infinity, and an overflowing literal like 1e400 reads as inf —
    # none of these is a screen position, so they must fail the same way a typo does rather than
    # reach the driver and fail opaquely inside a backend.
    session, driver = _session()
    assert session.dispatch(f"tap @{point}") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]
    assert driver.actions == []


def test_tap_raises_element_not_found_for_an_id_the_screen_has_not_got() -> None:
    session, _driver = _session(_el("stable.save"))
    with pytest.raises(base.ElementNotFound):
        session.dispatch("tap stable.typo")


def test_tap_raises_ambiguous_selector_rather_than_picking_the_first_match() -> None:
    # Determinism first (prime directive 2): two content-distinct matches fail immediately.
    session, _driver = _session(
        _el("stable.save", label="Save"),
        _el("stable.save", label="Save draft"),
    )
    with pytest.raises(base.AmbiguousSelector):
        session.dispatch("tap stable.save")


def test_tap_raises_element_not_tappable_rather_than_scrolling_the_cover_away() -> None:
    # The deliberate v1 gap: `run` would clear the obstruction with a bounded scroll first, while
    # the shell surfaces the driver's own answer, which names the covering element.
    session, _driver = _session(
        _el("stable.save", frame=(0.0, 0.0, 100.0, 40.0)),
        _el("overlay", frame=(0.0, 0.0, 200.0, 200.0)),
    )
    with pytest.raises(base.ElementNotTappable, match="overlay"):
        session.dispatch("tap stable.save")


def test_tap_by_sel_uses_the_full_selector_vocabulary() -> None:
    # idMatches + index together: no shortcut form reaches this combination, only --sel.
    session, driver = _session(
        _el("row.1", label="A"),
        _el("row.2", label="B"),
    )
    assert session.dispatch("tap --sel {idMatches: row.*, index: 1}") == [
        "tapped --sel {idMatches: row.*, index: 1}"
    ]
    assert driver.actions == [("tap", {"idMatches": "row.*", "index": 1})]


def test_tap_by_sel_reaches_within() -> None:
    # `within` has no shortcut spelling at all — only the full Selector vocabulary via --sel.
    session, driver = _session(
        _el("form.login", frame=(0.0, 0.0, 100.0, 50.0)),
        _el("row.submit", frame=(10.0, 10.0, 30.0, 20.0)),  # inside form.login
    )
    session.dispatch("tap --sel {id: row.submit, within: {id: form.login}}")
    assert driver.actions == [
        ("tap", {"id": "row.submit", "within": {"id": "form.login"}}),
    ]


def test_tap_by_sel_needs_an_argument() -> None:
    session, driver = _session()
    assert session.dispatch("tap --sel") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]
    assert driver.actions == []


def test_tap_by_sel_rejects_unbalanced_braces() -> None:
    session, driver = _session()
    assert session.dispatch("tap --sel {id: stable.save") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]
    assert driver.actions == []


def test_tap_by_sel_rejects_trailing_text_after_the_mapping() -> None:
    session, driver = _session()
    assert session.dispatch("tap --sel {id: stable.save} extra") == [
        "usage: tap <id>[#<index>] | tap label:<text>[#<index>] | tap @<x>,<y> | tap --sel <yaml>"
    ]
    assert driver.actions == []


def test_tap_by_sel_rejects_an_empty_selector() -> None:
    session, driver = _session()
    result = session.dispatch("tap --sel {}")
    assert "invalid --sel selector" in result[0]
    assert driver.actions == []


def test_tap_by_sel_rejects_malformed_yaml() -> None:
    # Balanced braces (so `_split_yaml_selector` accepts it as a mapping candidate) but invalid
    # YAML inside them (an unterminated quoted scalar) — a distinct failure from an unknown field.
    session, driver = _session()
    result = session.dispatch('tap --sel {id: "unterminated}')
    assert "invalid --sel YAML" in result[0]
    assert driver.actions == []


def test_tap_by_sel_rejects_an_unknown_field() -> None:
    session, driver = _session()
    result = session.dispatch("tap --sel {bogus: 1}")
    assert "invalid --sel selector" in result[0]
    assert driver.actions == []


def test_type_focuses_the_element_before_typing() -> None:
    session, driver = _session(_el("stable.query"))
    assert session.dispatch("type stable.query hello world") == ["typed into stable.query"]
    assert driver.actions == [("tap", {"id": "stable.query"}), ("type", "hello world")]


def test_type_needs_both_a_target_and_text() -> None:
    session, driver = _session(_el("stable.query"))
    usage = [
        "usage: type <target> <text> — target is <id>[#<index>], label:<text>[#<index>], "
        'or "<quoted target>" when it carries a space; or type --sel <yaml> <text>'
    ]
    assert session.dispatch("type stable.query") == usage
    assert session.dispatch("type") == usage
    assert driver.actions == []


def test_type_by_index_disambiguates() -> None:
    session, driver = _session(_el("field", label="A"), _el("field", label="B"))
    assert session.dispatch("type field#1 hi") == ["typed into field#1"]
    assert driver.actions == [("tap", {"id": "field", "index": 1}), ("type", "hi")]


def test_type_by_label_addresses_an_element_with_no_id() -> None:
    session, driver = _session(_el(None, label="Search"))
    assert session.dispatch("type label:Search hello") == ["typed into label:Search"]
    assert driver.actions == [("tap", {"label": "Search"}), ("type", "hello")]


def test_type_accepts_a_quoted_target_carrying_a_space() -> None:
    session, driver = _session(_el(None, label="Search box"))
    assert session.dispatch('type "label:Search box" hello world') == [
        "typed into label:Search box"
    ]
    assert driver.actions == [("tap", {"label": "Search box"}), ("type", "hello world")]


def test_type_rejects_an_unclosed_quoted_target() -> None:
    session, driver = _session(_el("stable.query"))
    assert session.dispatch('type "label:Search box hello') == [
        "usage: type <target> <text> — target is <id>[#<index>], label:<text>[#<index>], "
        'or "<quoted target>" when it carries a space; or type --sel <yaml> <text>'
    ]
    assert driver.actions == []


def test_type_rejects_a_coordinate_target() -> None:
    session, driver = _session()
    assert session.dispatch("type @120,340 hello") == [
        "type does not support an @<x>,<y> coordinate target — tap it instead"
    ]
    assert driver.actions == []


def test_type_rejects_an_empty_label_target() -> None:
    session, driver = _session()
    usage = [
        "usage: type <target> <text> — target is <id>[#<index>], label:<text>[#<index>], "
        'or "<quoted target>" when it carries a space; or type --sel <yaml> <text>'
    ]
    assert session.dispatch("type label: hello") == usage
    assert driver.actions == []


def test_type_by_sel_uses_the_full_selector_vocabulary() -> None:
    session, driver = _session(_el(None, label="Search box"))
    assert session.dispatch("type --sel {label: Search box} hello world") == [
        "typed into {label: Search box}"
    ]
    assert driver.actions == [
        ("tap", {"label": "Search box"}),
        ("type", "hello world"),
    ]


def test_type_by_sel_needs_text_after_the_mapping() -> None:
    session, driver = _session()
    usage = [
        "usage: type <target> <text> — target is <id>[#<index>], label:<text>[#<index>], "
        'or "<quoted target>" when it carries a space; or type --sel <yaml> <text>'
    ]
    assert session.dispatch("type --sel {id: stable.query}") == usage
    assert driver.actions == []


def test_type_by_sel_rejects_an_invalid_yaml_mapping() -> None:
    session, driver = _session()
    result = session.dispatch("type --sel {id: stable.query, bogus: 1} hello")
    assert "invalid --sel selector" in result[0]
    assert driver.actions == []


# --- scroll --------------------------------------------------------------------------------------


def test_scroll_calls_driver_scroll_with_raw_points() -> None:
    session, driver = _session()
    assert session.dispatch("scroll @10,20 @10,80") == ["scrolled @10,20 @10,80"]
    assert driver.actions == [("scroll", ((10.0, 20.0), (10.0, 80.0)))]


def test_scroll_needs_two_coordinate_arguments() -> None:
    session, driver = _session()
    usage = ["usage: scroll @<x1>,<y1> @<x2>,<y2>"]
    assert session.dispatch("scroll") == usage
    assert session.dispatch("scroll @10,20") == usage
    assert session.dispatch("scroll @10,20 @10,80 @10,140") == usage
    assert driver.actions == []


def test_scroll_rejects_a_non_coordinate_argument() -> None:
    session, driver = _session()
    result = session.dispatch("scroll stable.list @10,80")
    assert result == ["usage: scroll @<x1>,<y1> @<x2>,<y2>"]
    assert driver.actions == []


# --- step ------------------------------------------------------------------------------------


def test_step_runs_a_one_shot_action_via_the_orchestrators_own_dispatcher() -> None:
    session, driver = _session(_el("stable.save"))
    assert session.dispatch("step {tap: {id: stable.save}}") == ["ran step: tap"]
    assert driver.actions == [("tap", {"id": "stable.save"})]


def test_step_runs_a_gesture_kind_the_shell_has_no_shortcut_for() -> None:
    # The whole point of `step`: `pinch` (and swipe/rotate/setPickerValue/...) have no dedicated
    # verb, only this YAML escape hatch, same as `--sel` is the escape hatch for a target.
    session, driver = _session(_el("card"))
    assert session.dispatch("step {pinch: {sel: {id: card}, scale: 0.5}}") == ["ran step: pinch"]
    assert driver.actions == [("pinch", ({"id": "card"}, 0.5))]


def test_step_needs_an_argument() -> None:
    session, driver = _session()
    assert session.dispatch("step") == [
        "usage: step <yaml> — one scenario step, e.g. step {tap: {id: row.1}}"
    ]
    assert driver.actions == []


def test_step_rejects_malformed_yaml() -> None:
    session, driver = _session()
    result = session.dispatch("step {tap: [")
    assert "invalid step YAML" in result[0]
    assert driver.actions == []


def test_step_rejects_a_step_with_no_action() -> None:
    session, driver = _session()
    result = session.dispatch("step {name: nothing}")
    assert "invalid step" in result[0]
    assert driver.actions == []


def test_step_rejects_a_step_with_two_actions() -> None:
    session, driver = _session()
    result = session.dispatch("step {tap: {id: a}, back: {}}")
    assert "invalid step" in result[0]
    assert driver.actions == []


def test_step_reports_a_kind_that_needs_a_whole_scenario_to_run() -> None:
    session, driver = _session()
    result = session.dispatch("step {wait: {for: {id: log.note}, timeout: 5}}")
    assert result == ["step kind 'wait' needs `run`/a scenario — the shell has no run loop"]
    assert driver.actions == []


def test_step_still_reports_a_selector_error_the_normal_way() -> None:
    session, driver = _session()  # no elements on screen
    with pytest.raises(base.ElementNotFound):
        session.dispatch("step {tap: {id: missing}}")
    assert driver.actions == []


def test_step_reports_use_instead_of_crashing() -> None:
    # `use` is a compile-time macro `_action_of` has no runtime kind for at all — a bare
    # `AssertionError` from *that* call (not `_do_action`'s) would otherwise crash the shell.
    session, driver = _session()
    result = session.dispatch("step {use: {component: foo}}")
    assert result == ["step kind 'use' needs `run`/a scenario — it expands away before dispatch"]
    assert driver.actions == []


def test_step_reraises_an_internal_assertion_thats_not_unhandled_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Only the exact "unhandled action" message means "no handler for this kind" — any other
    # AssertionError is a real bug in a handler and must not be reworded into misleading advice.
    session, _driver = _session(_el("stable.save"))

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("some other internal bug")

    monkeypatch.setattr("bajutsu.repl.session._do_action", _boom)
    with pytest.raises(AssertionError, match="some other internal bug"):
        session.dispatch("step {tap: {id: stable.save}}")


def test_step_select_then_copy_share_one_persistent_selection() -> None:
    # Each `_do_action` call defaults to a fresh, always-inactive `SelectionState` unless one is
    # threaded through — two separate `step` commands must still see the same selection established
    # by the first, the way the run loop / record / enrich do.
    session, driver = _session(_el("stable.text"))
    assert session.dispatch("step {select: {into: {id: stable.text}}}") == ["ran step: select"]
    assert session.dispatch("step {copy: {}}") == ["ran step: copy"]
    assert ("select_all", None) in driver.actions
    assert ("copy_selection", {"id": "stable.text"}) in driver.actions


def test_yaml_key_returns_the_alias_where_the_python_field_name_differs() -> None:
    assert _yaml_key("copy_") == "copy"
    assert _yaml_key("if_") == "if"
    assert _yaml_key("for_each") == "forEach"


def test_yaml_key_returns_the_field_name_itself_when_there_is_no_alias() -> None:
    assert _yaml_key("tap") == "tap"
    assert _yaml_key("wait") == "wait"


def test_step_generate_shows_the_written_value() -> None:
    # `bindings=None` makes `_do_generate` a silent no-op (it has no scope to write into); a
    # persistent dict gives it one, and the reported value is what makes that write observable
    # rather than merely not-silent.
    session, driver = _session()
    (line,) = session.dispatch("step {generate: {random: {uuid: {}}, into: {var: token}}}")
    assert line.startswith("ran step: generate (vars.token = ")
    assert driver.actions == []


def test_step_eval_shows_every_written_value() -> None:
    session, driver = _session()
    (line,) = session.dispatch(
        "step {eval: {from: 'Taro Yamada', ops: [{split: ' '}], into: {vars: [given, family]}}}"
    )
    assert line == "ran step: eval (vars.given = 'Taro', vars.family = 'Yamada')"
    assert driver.actions == []


def test_step_parse_json_shows_every_written_value() -> None:
    session, _ = _session()
    line = session.dispatch(
        """step {parseJson: {from: '{"a": "x", "b": 2}', extract: [{var: a, path: a}, {var: b, path: b}]}}"""
    )
    assert line == ["ran step: parseJson (vars.a = 'x', vars.b = '2')"]


def test_step_eval_on_a_secret_fails_before_printing_anything() -> None:
    # The shell binds no `${secrets.*}`, so a secret input is an unbound token: the step fails as a
    # command error the shell reports and moves on from, without writing or printing a value
    # (BE-0472).
    session, _ = _session()
    with pytest.raises(COMMAND_ERRORS, match=r"no value is bound for \$\{secrets.T\}"):
        session.dispatch("step {eval: {from: '${secrets.T}', ops: [trim], into: {var: v}}}")


# --- back / screenshot -------------------------------------------------------------------------


def test_back_navigates_back() -> None:
    session, driver = _session()
    assert session.dispatch("back") == ["went back"]
    assert _kinds(driver) == ["back"]


def test_back_takes_no_argument() -> None:
    session, driver = _session()
    assert session.dispatch("back home") == ["usage: back"]
    assert driver.actions == []


def test_screenshot_writes_the_given_path() -> None:
    session, driver = _session()
    assert session.dispatch("screenshot shot.png") == ["wrote shot.png"]
    assert driver.actions == [("screenshot", "shot.png")]


def test_screenshot_auto_names_from_the_shared_run_id_timestamp() -> None:
    session, driver = _session()
    (line,) = session.dispatch("screenshot")
    path = line.removeprefix("wrote ")
    assert driver.actions == [("screenshot", path)]
    stem = path.removeprefix("repl-").removesuffix(".png")
    date, _, time = stem.partition("-")
    assert (len(date), len(time)) == (8, 6)
    assert stem.replace("-", "").isdigit()


# --- dispatch, help, and the prompt loop ---------------------------------------------------------


def test_a_blank_line_says_nothing() -> None:
    session, driver = _session()
    assert session.dispatch("   ") == []
    assert driver.actions == []


def test_help_lists_every_verb_dispatch_accepts() -> None:
    session, _driver = _session()
    lines = session.dispatch("help")
    verb_lines = lines[: lines.index("")]  # the target-syntax block follows a blank separator
    listed = {line.split()[0] for line in verb_lines}
    assert listed == {
        "tree",
        "find",
        "tap",
        "type",
        "scroll",
        "back",
        "screenshot",
        "step",
        "help",
        "exit",
    }


def test_help_documents_every_target_form() -> None:
    session, _driver = _session()
    text = "\n".join(session.dispatch("help"))
    for form in ("<id>", "<id>#<index>", "label:<text>", "label:<text>#<index>", "@<x>,<y>"):
        assert form in text


def test_an_unknown_verb_points_at_help() -> None:
    session, _driver = _session()
    assert session.dispatch("swipe up") == [
        "unknown command: swipe (type `help` for the command set)"
    ]


@pytest.mark.parametrize("word", ["exit", "quit"])
def test_exit_and_quit_both_leave(word: str) -> None:
    session, _driver = _session()
    with pytest.raises(ReplExit):
        session.dispatch(word)


def _scripted(lines: list[str | type[BaseException]]) -> Callable[[str], str]:
    """A `read_line` that replays *lines*, raising an entry that is an exception class."""
    remaining = list(lines)

    def read_line(prompt: str) -> str:
        assert prompt == PROMPT
        nxt = remaining.pop(0)
        if isinstance(nxt, type):
            raise nxt
        return nxt

    return read_line


def _run_loop(driver: FakeDriver, lines: list[str | type[BaseException]]) -> list[str]:
    said: list[str] = []
    repl_loop(ReplSession(driver), _scripted(lines), said.append)
    return said


def test_the_loop_runs_each_line_then_leaves_on_exit() -> None:
    driver = FakeDriver(screen=[_el("stable.save")])
    said = _run_loop(driver, ["tap stable.save", "back", "exit"])
    assert said == ["tapped stable.save", "went back"]
    assert _kinds(driver) == ["tap", "back"]


def test_the_loop_leaves_on_end_of_input() -> None:
    # Ctrl-D: close the prompt's own line rather than leaving the shell mid-line.
    assert _run_loop(FakeDriver(), [EOFError]) == [""]


def test_an_interrupt_abandons_the_line_and_keeps_the_shell_alive() -> None:
    driver = FakeDriver(screen=[_el("stable.save")])
    said = _run_loop(driver, [KeyboardInterrupt, "tap stable.save", "exit"])
    assert said == ["", "tapped stable.save"]


def test_a_failing_command_is_reported_and_the_shell_reads_the_next_line() -> None:
    driver = FakeDriver(screen=[_el("stable.save")])
    said = _run_loop(driver, ["tap stable.typo", "tap stable.save", "exit"])
    assert said[0].startswith("ElementNotFound: ")
    assert said[1] == "tapped stable.save"


def test_an_ambiguous_selector_is_reported_by_name_the_way_run_reports_it() -> None:
    driver = FakeDriver(screen=[_el("dup", label="one"), _el("dup", label="two")])
    (reported,) = _run_loop(driver, ["tap dup", "exit"])
    assert reported.startswith("AmbiguousSelector: ")


def test_a_bug_in_a_command_is_not_swallowed_by_the_loop() -> None:
    # The loop reports what a typed command can legitimately end in; anything else must propagate,
    # so a real defect surfaces instead of reading as a bad id.
    class _Broken(FakeDriver):
        def back(self) -> None:
            raise ZeroDivisionError("not an answer to the operator's question")

    with pytest.raises(ZeroDivisionError):
        _run_loop(_Broken(), ["back"])


def test_an_unsupported_action_is_reported_rather_than_crashing_the_shell() -> None:
    # A backend that cannot perform a verb at all (a multi-touch gesture on a single-touch actuator
    # is the usual shape) is as legitimate an answer as a bad id — COMMAND_ERRORS names it too.
    class _NoBack(FakeDriver):
        def back(self) -> None:
            raise base.UnsupportedAction("no back on this backend")

    driver = _NoBack(screen=[_el("stable.save")])
    said = _run_loop(driver, ["back", "tap stable.save", "exit"])
    assert said[0].startswith("UnsupportedAction: ")
    assert said[1] == "tapped stable.save"


def test_an_os_error_is_reported_rather_than_crashing_the_shell() -> None:
    # A screenshot path the filesystem rejects (a missing directory, no permission) is a filesystem
    # fact the operator can act on, not a shell crash.
    class _BadPath(FakeDriver):
        def screenshot(self, path: str) -> None:
            raise OSError("no such directory")

    said = _run_loop(_BadPath(), ["screenshot bad/path.png", "back", "exit"])
    assert said[0].startswith("OSError: ")
    assert said[1] == "went back"


def test_a_called_process_error_is_reported_rather_than_crashing_the_shell() -> None:
    # adb's action methods bottom out in a bare `subprocess.run(..., check=True)` with no wrapping
    # into DeviceError, so a USB flake surfaces this directly rather than through the shell's other
    # error types.
    assert subprocess.CalledProcessError in COMMAND_ERRORS

    class _Flaky(FakeDriver):
        def back(self) -> None:
            raise subprocess.CalledProcessError(1, ["adb", "shell", "input", "keyevent", "4"])

    said = _run_loop(_Flaky(), ["back", "exit"])
    assert said[0].startswith("CalledProcessError: ")


def test_a_web_driver_error_is_reported_rather_than_crashing_the_shell() -> None:
    # The `--udid https://…` live route raises its own RuntimeError subclass on a lost connection or
    # a grid hiccup, not DeviceError.
    assert WebDriverError in COMMAND_ERRORS

    class _Wedged(FakeDriver):
        def back(self) -> None:
            raise WebDriverError("session terminated")

    said = _run_loop(_Wedged(), ["back", "exit"])
    assert said[0].startswith("WebDriverError: ")


def test_an_xcuitest_channel_error_is_reported_rather_than_crashing_the_shell() -> None:
    # The local XCUITest runner channel raises its own RuntimeError subclass on a lost/bad response
    # (a failed tap, type, or screenshot request), not DeviceError.
    assert XcuitestChannelError in COMMAND_ERRORS

    class _RunnerGone(FakeDriver):
        def back(self) -> None:
            raise XcuitestChannelError("runner stopped answering")

    said = _run_loop(_RunnerGone(), ["back", "exit"])
    assert said[0].startswith("XcuitestChannelError: ")


def test_a_runner_crash_ends_the_shell_instead_of_looping_on_a_dead_driver() -> None:
    # XcuitestRunnerCrashError subclasses XcuitestChannelError but names a runner that is gone for
    # good (the driver's own transient-retry budget is already spent); repl has no respawn, so
    # treating it like an ordinary channel hiccup would print one line and prompt again against a
    # driver that can no longer answer anything.
    assert XcuitestRunnerCrashError not in COMMAND_ERRORS
    assert XcuitestRunnerCrashError in FATAL_ERRORS

    class _Dead(FakeDriver):
        def back(self) -> None:
            raise XcuitestRunnerCrashError("xcodebuild exited")

    # A single scripted line: if the loop read a second one instead of leaving, `_scripted` would
    # raise `IndexError` on the exhausted list, failing the test loudly.
    said = _run_loop(_Dead(), ["back"])
    assert said[0].startswith("XcuitestRunnerCrashError: ")
    assert said[1] == "the XCUITest runner is gone; this shell cannot recover it — leaving"


# --- the command's own wiring --------------------------------------------------------------------


def test_repl_is_registered_and_documents_its_web_only_flags() -> None:
    # Introspect the command's declared options rather than the rendered `--help` text — Rich
    # formats help in an environment-dependent way (terminal width, TTY detection), so its output is
    # not a stable substring to assert on (the idiom `test_record_exposes_token_budget_flags` uses).
    import typer.main

    result = runner.invoke(app, ["repl", "--help"])
    assert result.exit_code == 0
    repl_cmd = typer.main.get_command(app).commands["repl"]  # type: ignore[attr-defined]
    flags = {opt for p in repl_cmd.params for opt in (*p.opts, *p.secondary_opts)}
    for flag in ("--target", "--udid", "--backend", "--erase", "--headed", "--browser", "--config"):
        assert flag in flags


def test_repl_needs_a_target() -> None:
    assert runner.invoke(app, ["repl"]).exit_code != 0


def _fake_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  demo: { platform: fake, subject: { id: com.example.demo } }\n",
        encoding="utf-8",
    )
    return cfg


def _ios_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  demo: { platform: ios, subject: { id: com.example.demo } }\n", encoding="utf-8"
    )
    return cfg


def _grid_worker(tmp_path: Path) -> Path:
    """A worker.yaml whose `appium` environment hands the iOS targets its grid (BE-0452)."""
    worker = tmp_path / "worker.yaml"
    worker.write_text(
        "version: 1\n"
        "environment: appium\n"
        "appium: { endpoint: 'https://grid.example/wd/hub', platform: ios }\n"
        "drivers: [xcuitest, adb, playwright, fake]\n",
        encoding="utf-8",
    )
    return worker


def _stub_launch(
    monkeypatch: pytest.MonkeyPatch, driver: FakeDriver | None, *, error: str = ""
) -> None:
    """Stand in for the device boundary, so the command body around it runs for real.

    The driver launch, the udid probe, and the target's hook commands are the external edges;
    stubbing just those leaves config resolution, actuator selection, the shell loop, and the exit
    path covered. The hook teardown is registered inside `_start_hooks_or_exit` itself (BE-0491),
    which this replaces, so the stub has none of its own to run.
    """
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(repl_cli, "_start_hooks_or_exit", lambda eff, **kw: None)

    def launch(*_args: object, **_kwargs: object) -> tuple[FakeDriver, None]:
        if error:
            raise device_errors.DeviceError(error)
        assert driver is not None
        return driver, None

    monkeypatch.setattr(repl_cli, "launch_driver", launch)


def test_repl_never_resolves_a_udid_for_the_web_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Resolving "booted" would shell out to simctl and crash off-macOS; a web target has no udid to
    # resolve at all, so the guard must skip the call rather than merely tolerate its result.
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: web\n"
            "    subject:\n"
            "      url: http://localhost:9999\n"
            "      idNamespaces: [home]\n"
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("bajutsu.cli._shared.ensure_web_runtime", lambda *a, **k: None)
    monkeypatch.setattr("bajutsu.cli._shared.select_actuator", lambda *a, **k: "playwright")
    monkeypatch.setattr(repl_cli, "_start_hooks_or_exit", lambda eff, **kw: None)

    def unexpected(*_a: object, **_k: object) -> str:
        raise AssertionError("resolve_udid must not be called for the web backend")

    monkeypatch.setattr("bajutsu.common.backend_cli.simctl.resolve_udid", unexpected)
    monkeypatch.setattr(repl_cli, "launch_driver", lambda *a, **k: (FakeDriver(), None))

    result = runner.invoke(app, ["repl", "--target", "demo", "--config", str(cfg)], input="exit\n")
    assert result.exit_code == 0


def test_repl_resolves_a_udid_through_the_selected_environment_for_adb(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # For --backend adb, resolving "booted" through simctl would shell out to `xcrun simctl` on an
    # Android-only host (or hand an iOS-shaped id to adb) and crash before the shell ever opens —
    # resolution must go through the selected environment's own resolver (adb's `resolve_serial`).
    monkeypatch.setattr("bajutsu.cli._shared.select_actuator", lambda *a, **k: "adb")

    def unexpected(*_a: object, **_k: object) -> str:
        raise AssertionError("simctl.resolve_udid must not be called for the adb backend")

    monkeypatch.setattr("bajutsu.common.backend_cli.simctl.resolve_udid", unexpected)
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.adb.resolve_serial", lambda u, run=None: "ADB-SERIAL"
    )
    monkeypatch.setattr(repl_cli, "_start_hooks_or_exit", lambda eff, **kw: None)
    captured: dict[str, object] = {}

    def launch(udid: str, *_a: object, **_k: object) -> tuple[FakeDriver, None]:
        captured["udid"] = udid
        return FakeDriver(), None

    monkeypatch.setattr(repl_cli, "launch_driver", launch)

    result = runner.invoke(
        app, ["repl", "--target", "demo", "--config", str(_fake_config(tmp_path))], input="exit\n"
    )
    assert result.exit_code == 0
    assert captured["udid"] == "ADB-SERIAL"


def test_repl_defaults_to_no_erase_on_the_live_webdriver_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The live route's device behind an `appium` grid is already booted with its build installed
    # (BE-0238); its environment explicitly rejects `ResolvedPreconditions(reinstall="erase")`, so an unset
    # `--erase` must default to off there rather than the local route's on.
    monkeypatch.setattr("bajutsu.cli._shared.select_actuator", lambda *a, **k: "xcuitest")
    monkeypatch.setattr(repl_cli, "_start_hooks_or_exit", lambda eff, **kw: None)
    captured: dict[str, object] = {}

    def launch(
        _udid: str, _eff: object, _actuator: str, pre: ResolvedPreconditions, **_k: object
    ) -> tuple[FakeDriver, None]:
        captured["erase"] = pre.erase
        return FakeDriver(), None

    monkeypatch.setattr(repl_cli, "launch_driver", launch)

    result = runner.invoke(
        app,
        [
            "repl",
            "--target",
            "demo",
            "--worker-config",
            str(_grid_worker(tmp_path)),
            "--config",
            str(_ios_config(tmp_path)),
        ],
        input="exit\n",
    )
    assert result.exit_code == 0
    assert captured["erase"] is False


def test_repl_rejects_explicit_erase_on_the_live_webdriver_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An operator who explicitly asks for --erase on the live route gets a clean CLI error instead
    # of an UnsupportedAction traceback out of the environment's own `start`.
    monkeypatch.setattr("bajutsu.cli._shared.select_actuator", lambda *a, **k: "xcuitest")
    monkeypatch.setattr(repl_cli, "_start_hooks_or_exit", lambda eff, **kw: None)

    def unexpected(*_a: object, **_k: object) -> tuple[FakeDriver, None]:
        raise AssertionError("launch_driver must not be reached for a rejected --erase")

    monkeypatch.setattr(repl_cli, "launch_driver", unexpected)

    result = runner.invoke(
        app,
        [
            "repl",
            "--target",
            "demo",
            "--worker-config",
            str(_grid_worker(tmp_path)),
            "--erase",
            "--config",
            str(_ios_config(tmp_path)),
        ],
    )
    assert result.exit_code == 2
    assert "not supported on the live" in result.output


def test_repl_honors_an_explicit_no_erase_on_the_local_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An explicit --no-erase on the ordinary (non-live) route is neither the unset default nor the
    # live-route rejection — it passes straight through to the launch.
    _stub_launch(monkeypatch, FakeDriver())
    captured: dict[str, object] = {}

    def launch(
        _udid: str, _eff: object, _actuator: str, pre: ResolvedPreconditions, **_k: object
    ) -> tuple[FakeDriver, None]:
        captured["erase"] = pre.erase
        return FakeDriver(), None

    monkeypatch.setattr(repl_cli, "launch_driver", launch)

    result = runner.invoke(
        app,
        ["repl", "--target", "demo", "--no-erase", "--config", str(_fake_config(tmp_path))],
        input="exit\n",
    )
    assert result.exit_code == 0
    assert captured["erase"] is False


def test_repl_launches_the_app_and_drives_the_typed_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = FakeDriver(screen=[_el("stable.save", label="Save")])
    _stub_launch(monkeypatch, driver)
    result = runner.invoke(
        app,
        ["repl", "--target", "demo", "--config", str(_fake_config(tmp_path))],
        input="tree\ntap stable.save\nexit\n",
    )
    assert result.exit_code == 0
    assert "demo is up on fake" in result.output
    assert "stable.save" in result.output
    assert driver.actions == [("tap", {"id": "stable.save"})]


@pytest.mark.parametrize(("windows", "front_end"), [(False, "tui"), (True, "line")])
def test_repl_uses_the_tui_front_end_on_a_real_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, windows: bool, front_end: str
) -> None:
    """The routing decision only — `run_tui` itself is unit-tested in `test_repl_tui.py`.

    `CliRunner` never gives a real tty (its captured stdin/stdout don't implement `isatty`), which
    is exactly what every other test here relies on to keep exercising `repl_loop`; this test forces
    both ends to report a tty, from inside the launch stub (the earliest point in the command body
    that runs after `CliRunner` has swapped `sys.stdin`/`sys.stdout` for its captured streams), to
    confirm `cli.py` picks the TUI when a real terminal is actually driving it. Native Windows has
    no `curses`, so there the same terminal gets the line-at-a-time loop.
    """
    calls: list[str] = []
    monkeypatch.setattr(repl_cli, "run_tui", lambda session: calls.append("tui"))
    monkeypatch.setattr(repl_cli, "repl_loop", lambda *_a: calls.append("line"))
    monkeypatch.setattr(repl_cli, "is_native_windows", lambda: windows)
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(repl_cli, "_start_hooks_or_exit", lambda eff, **kw: None)

    def launch(*_args: object, **_kwargs: object) -> tuple[FakeDriver, None]:
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
        return FakeDriver(screen=[]), None

    monkeypatch.setattr(repl_cli, "launch_driver", launch)
    result = runner.invoke(
        app, ["repl", "--target", "demo", "--config", str(_fake_config(tmp_path))]
    )
    assert result.exit_code == 0
    assert calls == [front_end]


def test_the_tui_is_loaded_when_it_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    # `cli.py` never imports `curses` itself, because every command loads it, on Windows too.
    opened: list[object] = []
    monkeypatch.setattr("bajutsu.repl.tui.run", opened.append)
    session = ReplSession(FakeDriver(screen=[]))
    repl_cli.run_tui(session)
    assert opened == [session]


def test_repl_exits_2_when_the_device_cannot_be_brought_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A device that will not come up is a fixable, reportable condition, not a traceback.
    _stub_launch(monkeypatch, None, error="no booted device")
    result = runner.invoke(
        app, ["repl", "--target", "demo", "--config", str(_fake_config(tmp_path))]
    )
    assert result.exit_code == 2
    assert "no booted device" in result.output


class _ClosingEnvironment:
    """Records whether `_close_owned_session` reached this environment's `teardown`."""

    def __init__(self) -> None:
        self.closed = 0

    def teardown(self, driver: base.Driver, eff: object) -> None:  # Environment shape
        self.closed += 1


def _patched_env(monkeypatch: pytest.MonkeyPatch, env: Environment) -> _ClosingEnvironment:
    recorder = _ClosingEnvironment()
    monkeypatch.setattr(env, "teardown", recorder.teardown)
    return recorder


@pytest.mark.parametrize(
    "env",
    [
        WebEnvironment("playwright"),
        XcuitestLiveEnvironment("xcuitest", "https://grid.example/wd/hub"),
    ],
    ids=["web-browser", "live-webdriver-session"],
)
def test_leaving_the_shell_closes_a_session_this_process_owns(
    env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A browser and a grid-reserved WebDriver session would both outlive the command otherwise —
    # the second stays reserved until the grid expires it.
    recorder = _patched_env(monkeypatch, env)
    repl_cli._close_owned_session(env, FakeDriver(), _EFF)
    assert recorder.closed == 1


def test_leaving_the_shell_leaves_a_device_backed_app_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The shell must not run a device-backed environment's teardown (which terminates the app): the
    # operator expects the Simulator still showing the screen they were inspecting.
    env = FakeEnvironment("fake", "FAKE-UDID")
    recorder = _patched_env(monkeypatch, env)
    repl_cli._close_owned_session(env, FakeDriver(), _EFF)
    assert recorder.closed == 0


def test_a_teardown_failure_on_a_clean_exit_is_reported_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A `finally` block that lets its own failure escape would replace whatever exception the shell
    # exited with — here, none at all (a clean `exit`) — so the teardown failure must surface as an
    # ordinary message, not a crash.
    driver = FakeDriver()
    _stub_launch(monkeypatch, driver)
    env = WebEnvironment("playwright")
    monkeypatch.setattr(repl_cli, "environment_for", lambda *a, **k: env)

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("browser already closed")

    monkeypatch.setattr(env, "teardown", boom)
    result = runner.invoke(
        app, ["repl", "--target", "demo", "--config", str(_fake_config(tmp_path))], input="exit\n"
    )
    assert result.exit_code == 0
    assert "warning: closing the session failed: browser already closed" in result.output


def test_a_teardown_failure_never_masks_a_real_bug_from_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The loop's own contract is that a genuine defect propagates rather than being read as a bad
    # id (test_a_bug_in_a_command_is_not_swallowed_by_the_loop); a teardown hiccup on the way out
    # must not erase that exception in favor of its own.
    class _Broken(FakeDriver):
        def back(self) -> None:
            raise ZeroDivisionError("not an answer to the operator's question")

    _stub_launch(monkeypatch, _Broken())
    env = WebEnvironment("playwright")
    monkeypatch.setattr(repl_cli, "environment_for", lambda *a, **k: env)
    monkeypatch.setattr(
        env, "teardown", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("teardown boom"))
    )
    result = runner.invoke(
        app, ["repl", "--target", "demo", "--config", str(_fake_config(tmp_path))], input="back\n"
    )
    assert isinstance(result.exception, ZeroDivisionError)


# --- `--attach`: connect to the app already running on a booted Simulator (BE-0455) -----------


def _attach_config(tmp_path: Path, runs_on: str = "") -> Path:
    cfg = tmp_path / "bajutsu.config.yaml"
    extra = f", runsOn: {{ {runs_on} }}" if runs_on else ""
    cfg.write_text(
        "targets:\n"
        f"  demo: {{ platform: ios, subject: {{ id: com.example.demo, idNamespaces: [home] }}{extra} }}\n",
        encoding="utf-8",
    )
    return cfg


class _AttachEnv(XcuitestEnvironment):
    """The real attach bookkeeping, minus the runner: records what the shell asked of it."""

    def __init__(self, outcome: str = "attached") -> None:
        super().__init__("xcuitest", "FAKE-UDID")
        self.outcome = outcome
        self.released = 0

    def release_runner(self) -> None:
        self.released += 1


def _stub_attach(
    monkeypatch: pytest.MonkeyPatch, env: _AttachEnv, *, error: Exception | None = None
) -> dict[str, object]:
    """Route `repl --attach` onto `env`, stubbing the launch; return what the launch was handed."""
    monkeypatch.setattr("bajutsu.cli._shared.select_actuator", lambda *a, **k: "xcuitest")
    monkeypatch.setattr(
        "bajutsu.common.backend_cli.simctl.resolve_udid", lambda u, run=None: "FAKE-UDID"
    )
    monkeypatch.setattr(repl_cli, "_start_hooks_or_exit", lambda eff, **kw: None)
    monkeypatch.setattr(repl_cli, "environment_for", lambda *a, **k: env)
    captured: dict[str, object] = {}

    def launch(
        _udid: str, _eff: object, _actuator: str, pre: ResolvedPreconditions, **kw: object
    ) -> tuple[FakeDriver, None]:
        captured.update(kw, erase=pre.erase, attach_requested=env._attach)
        if error is not None:
            raise error
        env._attach_outcome = env.outcome  # type: ignore[assignment]
        return FakeDriver(), None

    monkeypatch.setattr(repl_cli, "launch_driver", launch)
    return captured


def test_attach_skips_erase_and_readiness_and_releases_only_the_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _AttachEnv()
    captured = _stub_attach(monkeypatch, env)
    result = runner.invoke(
        app,
        ["repl", "--target", "demo", "--attach", "--config", str(_attach_config(tmp_path))],
        input="exit\n",
    )
    assert result.exit_code == 0, result.output
    assert captured["attach_requested"] is True
    assert captured["erase"] is False  # forced off, unlike the local default of on
    assert captured["skip_readiness"] is True
    assert "was not running" not in result.output
    assert env.released == 1  # the runner is stopped on the way out; the app is not touched


def test_attach_announces_the_launch_of_an_app_that_was_not_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_attach(monkeypatch, _AttachEnv("launched"))
    result = runner.invoke(
        app,
        ["repl", "--target", "demo", "--attach", "--config", str(_attach_config(tmp_path))],
        input="exit\n",
    )
    assert result.exit_code == 0, result.output
    assert "com.example.demo was not running; launching it" in result.output


def test_a_session_without_attach_never_releases_the_runner_or_skips_readiness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _AttachEnv()
    captured = _stub_attach(monkeypatch, env)
    monkeypatch.setattr(
        repl_cli,
        "launch_driver",
        lambda *_a, **kw: (captured.update(kw), (FakeDriver(), None))[1],
    )
    result = runner.invoke(
        app, ["repl", "--target", "demo", "--config", str(_attach_config(tmp_path))], input="exit\n"
    )
    assert result.exit_code == 0, result.output
    assert captured["skip_readiness"] is False
    assert env.released == 0


@pytest.mark.parametrize(
    "error",
    [
        device_errors.DeviceError("no booted Simulator; boot one first"),
        XcuitestChannelError("xcuitest runner did not come up: attempt 1/1"),
    ],
)
def test_a_failed_attach_exits_2_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    _stub_attach(monkeypatch, _AttachEnv(), error=error)
    result = runner.invoke(
        app, ["repl", "--target", "demo", "--attach", "--config", str(_attach_config(tmp_path))]
    )
    assert result.exit_code == 2
    assert str(error) in result.output


def _refuse_device_access(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if any device tooling or launch is reached."""

    def unexpected(*_a: object, **_k: object) -> object:
        raise AssertionError("an unsupported --attach must exit before touching any device")

    for name in (
        "bajutsu.common.backend_cli.simctl.resolve_udid",
        "bajutsu.common.backend_cli.adb.resolve_serial",
    ):
        monkeypatch.setattr(name, unexpected)
    monkeypatch.setattr(repl_cli, "launch_driver", unexpected)
    monkeypatch.setattr(repl_cli, "_start_hooks_or_exit", unexpected)


@pytest.mark.parametrize(
    ("actuator", "args", "runs_on"),
    [
        ("adb", [], ""),
        ("playwright", [], ""),
        ("xcuitest", ["--worker-config", "GRID"], ""),
        ("xcuitest", [], "ios: { kind: device }"),
    ],
)
def test_attach_outside_the_local_simulator_exits_2_before_any_device_is_touched(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    actuator: str,
    args: list[str],
    runs_on: str,
) -> None:
    monkeypatch.setattr("bajutsu.cli._shared.select_actuator", lambda *a, **k: actuator)
    _refuse_device_access(monkeypatch)
    args = [str(_grid_worker(tmp_path)) if a == "GRID" else a for a in args]
    cfg = _attach_config(tmp_path, runs_on)
    result = runner.invoke(
        app, ["repl", "--target", "demo", "--attach", *args, "--config", str(cfg)]
    )
    assert result.exit_code == 2, result.output
    assert "only supported on the local iOS Simulator (xcuitest)" in result.output


def test_attach_with_erase_exits_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("bajutsu.cli._shared.select_actuator", lambda *a, **k: "xcuitest")
    _refuse_device_access(monkeypatch)
    result = runner.invoke(
        app,
        [
            "repl",
            "--target",
            "demo",
            "--attach",
            "--erase",
            "--config",
            str(_attach_config(tmp_path)),
        ],
    )
    assert result.exit_code == 2
    assert "--attach and --erase contradict each other" in result.output


def test_launch_driver_skips_the_readiness_wait_on_request(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*_a: object, **_k: object) -> object:
        raise AssertionError("skip_readiness must not wait for readyWhen")

    monkeypatch.setattr(launch_module, "await_ready", unexpected)
    env = FakeEnvironment("fake", "FAKE-UDID")
    _driver, readiness = launch_module.launch_driver(
        "FAKE-UDID", _EFF, "fake", environment=env, skip_readiness=True
    )
    assert readiness.signal == "skipped"
    assert readiness.ready
