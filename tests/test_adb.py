"""Tests for the adb backend: uiautomator dump parsing, commands, coordinate tap, transient retry.

These cover the adb driver's selector mapping over captured `uiautomator dump` XML, frame-centre
taps, the transient-empty retry, and ambiguous-fails-fast — all over an injected `run`, no device
needed (BE-0007 Unit 7, fast gate).
"""

from __future__ import annotations

import logging
import math
import re
import subprocess
import threading
import time as real_time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import bajutsu.common.drivers.adb as adb_driver_mod

# `AdbDriver`'s clock reads live in its own module since BE-0411 split the package, so patching the
# package's re-export would rebind a name the driver never resolves.
import bajutsu.common.drivers.adb.adb_driver as adb_driver_impl
from bajutsu.common import stall_diagnostics
from bajutsu.common.backend_cli import adb
from bajutsu.common.drivers import base, coordinate_tree
from bajutsu.common.drivers.actuation import Actuation
from bajutsu.common.drivers.adb import (
    AdbActUncertain,
    AdbActUnsupported,
    AdbDriver,
    AdbGestureRejected,
    AdbKeysDeclined,
    AdbResidentError,
    AdbResidentUnreachable,
    HierarchyRead,
    parse_hierarchy,
)
from bajutsu.common.evidence import intervals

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

# uiautomator's mid-transition failure: no hierarchy, just the bridge error on stdout.
NULL_ROOT = "null root node returned by UiTestAutomationBridge.\n"

# The dump is the full view hierarchy, so a structural container (the root FrameLayout) is a node
# too — one more than the three leaf elements, unlike an accessibility-only set.
FIXTURE_ELEMENT_COUNT = 4

# The `dumpsys window displays` fields the rotation read needs, on an unturned display (BE-0585).
UNTURNED_DUMP = (
    "init=1080x2400 420dpi cur=1080x2400 app=1080x2400\n"
    "mCurrentRotation=ROTATION_0\nmUserRotation=ROTATION_0\n"
)

# A target button with a later sibling ("covering.header") whose frame overlaps the button's center
# without being a subset of it (wider: 400 vs. 200) — document order (the later sibling) reads as
# drawn on top, and the frame relationship rules out reading it as the button's own descendant.
OCCLUDED_FIXTURE = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" class="android.widget.FrameLayout" bounds="[0,0][1080,2400]">
    <node index="0" text="Tap me" resource-id="target.button"
      class="android.widget.Button" content-desc="" enabled="true" checked="false"
      selected="false" bounds="[0,100][200,200]" />
    <node index="1" text="" resource-id="covering.header"
      class="android.widget.FrameLayout" content-desc="" enabled="true" checked="false"
      selected="false" bounds="[0,90][400,170]" />
  </node>
</hierarchy>
UI hierarchy dumped to: /dev/tty"""


def _by_id(els: list[base.Element], ident: str) -> base.Element:
    return next(e for e in els if e["identifier"] == ident)


def _recorder(calls: list[list[str]]) -> adb.RunFn:
    """An `adb` RunFn that records each argv and returns empty output."""

    def run(argv: list[str]) -> str:
        calls.append(argv)
        return ""

    return run


def test_parse_hierarchy_selector_mapping() -> None:
    els = parse_hierarchy(FIXTURE)
    assert len(els) == FIXTURE_ELEMENT_COUNT

    # Native android:id: the `<package>:id/` prefix is stripped to the local name.
    refresh = _by_id(els, "stable_refresh")
    assert refresh["label"] == "設定"  # visible text is the label
    assert refresh["value"] is None  # no content-desc → no mirrored value
    assert refresh["traits"] == ["button"]
    assert refresh["frame"] == (0.0, 100.0, 200.0, 100.0)  # [0,100][200,200] → x,y,w,h

    # Compose testTag: dotted id verbatim; the state value is mirrored to content-desc (SPEC §2.1),
    # so `label` is the visible text and `value` reads the mirror, not the visible string.
    submit = _by_id(els, "stable.submit")
    assert submit["label"] == "送信"  # visible text is the label
    assert submit["value"] == "sent"  # content-desc mirror is the asserted value
    assert base.Trait.NOT_ENABLED in submit["traits"]  # enabled="false"

    # A checked switch: class → trait, checked → selected.
    toggle = _by_id(els, "net.toggle")
    assert toggle["traits"] == ["switch", base.Trait.SELECTED]


# The Compose tab bar (BE-0223, captured on device): a NavigationBarItem dumps as a *clickable*
# `android.view.View` with no own text — the visible label lives in a child `TextView`. So neither
# channel the shared cross-backend selector `{ label, traits: [button] }` needs is on the tappable
# node: its class ("view") is not the button trait, and its own text is empty. The driver bridges
# both — a clickable node is a button, and a clickable node without its own label derives one from
# its descendants' text — so the tab resolves the same way iOS reaches it (BE-0107).
COMPOSE_TAB = """<hierarchy rotation="0">
  <node index="0" class="android.view.View" text="" content-desc="" clickable="true"
    bounds="[440,2120][640,2340]">
    <node index="0" class="android.widget.TextView" text="Log" clickable="false"
      bounds="[510,2250][570,2300]" />
    <node index="1" class="android.view.View" text="" clickable="false"
      bounds="[500,2160][580,2230]" />
  </node>
</hierarchy>"""

# The Views tab bar renders each tab as a plain clickable `android.widget.Button` carrying its own
# text — so class ("button") already yields the trait and text already the label. The clickable
# fix must not regress this: the button trait stays present exactly once, not duplicated.
VIEWS_TAB = """<hierarchy rotation="0">
  <node index="0" class="android.widget.Button" text="Log" content-desc="" clickable="true"
    bounds="[440,2120][640,2340]" />
</hierarchy>"""


def test_compose_navigation_bar_item_derives_label_and_button_trait() -> None:
    # The tappable node is the clickable View: it gains the button trait and derives its label
    # ("Log") from the child TextView, so `{ label, traits: [button] }` resolves to it — while the
    # child TextView, having label "Log" but no button trait, does not, keeping the match unique.
    els = parse_hierarchy(COMPOSE_TAB)
    tab = next(e for e in els if base.Trait.BUTTON in e["traits"])
    assert tab["label"] == "Log"
    assert tab["traits"] == ["view", base.Trait.BUTTON]
    assert tab["frame"] == (
        440.0,
        2120.0,
        200.0,
        220.0,
    )  # the clickable node's frame, not the label's
    child = next(e for e in els if e["traits"] == ["textView"])
    assert child["label"] == "Log"
    assert base.Trait.BUTTON not in child["traits"]


def test_tap_resolves_compose_tab_by_label_and_button_trait() -> None:
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return COMPOSE_TAB
        calls.append(args)
        return ""

    driver = AdbDriver("U", run=run)
    driver.tap({"label": "Log", "traits": ["button"]})
    # centre of the clickable View (440,2120,200,220) → (540, 2230), not the label TextView's centre.
    assert calls == [["adb", "-s", "U", "shell", "input", "tap", "540", "2230"]]


def test_views_tab_button_resolves_without_duplicate_button_trait() -> None:
    # A clickable android.widget.Button already carries the button trait from its class; the
    # clickable rule must not add a second one, and the own text stays the label (no derivation).
    (tab,) = parse_hierarchy(VIEWS_TAB)
    assert tab["label"] == "Log"
    assert tab["traits"] == ["button"]


def test_non_clickable_container_does_not_derive_a_label() -> None:
    # Label derivation is scoped to clickable (interactive) nodes: a plain layout container with a
    # text child stays label-less, so the tree is not flooded with synthetic container labels.
    xml = (
        '<hierarchy><node class="android.view.View" text="" clickable="false" bounds="[0,0][100,100]">'
        '<node class="android.widget.TextView" text="Inside" clickable="false" bounds="[0,0][50,50]" />'
        "</node></hierarchy>"
    )
    container = next(e for e in parse_hierarchy(xml) if e["traits"] == ["view"])
    assert container["label"] is None


def test_derived_label_skips_nested_clickable_subtree() -> None:
    # A clickable descendant is its own control (its own button + derived label), so its text is
    # not folded into the outer control's label. Here the outer tab derives "Log" (not "Log 9")
    # and the nested badge derives "9" — two distinct buttons, so `{ label: "Log", traits: [button] }`
    # still resolves the outer one uniquely rather than colliding with the badge.
    xml = """<hierarchy rotation="0">
      <node class="android.view.View" text="" clickable="true" bounds="[0,2120][200,2340]">
        <node class="android.widget.TextView" text="Log" clickable="false" bounds="[10,2250][90,2300]" />
        <node class="android.view.View" text="" clickable="true" bounds="[100,2130][190,2180]">
          <node class="android.widget.TextView" text="9" clickable="false" bounds="[110,2130][180,2180]" />
        </node>
      </node>
    </hierarchy>"""
    els = parse_hierarchy(xml)
    outer = next(e for e in els if e["frame"] == (0.0, 2120.0, 200.0, 220.0))
    assert outer["label"] == "Log"
    assert base.Trait.BUTTON in outer["traits"]
    badge = next(e for e in els if e["frame"] == (100.0, 2130.0, 90.0, 50.0))
    assert badge["label"] == "9"
    assert base.Trait.BUTTON in badge["traits"]


def test_parse_hierarchy_null_root_is_empty() -> None:
    # The transient bridge failure has no <hierarchy>, so it parses to an empty tree (retried later).
    assert parse_hierarchy(NULL_ROOT) == []
    assert parse_hierarchy("") == []


def test_password_flag_derives_the_masked_input_trait() -> None:
    # BE-0331: UI Automator reports a masked input as `password="true"` whatever widget class backs
    # it — a Views EditText here, a Compose text field elsewhere — so the normalized trait comes off
    # the flag rather than off `class`. Without it the default masking would protect iOS and leave
    # Android silently unprotected, which one construct meaning the same thing on every backend
    # (prime directive 3) does not allow.
    xml = (
        '<hierarchy><node resource-id="auth.password" class="android.widget.EditText" '
        'password="true" bounds="[0,0][100,50]" />'
        '<node resource-id="auth.user" class="android.widget.EditText" password="false" '
        'bounds="[0,50][100,100]" /></hierarchy>'
    )
    els = parse_hierarchy(xml)
    assert base.Trait.SECURE_TEXT_FIELD in _by_id(els, "auth.password")["traits"]
    assert base.Trait.SECURE_TEXT_FIELD not in _by_id(els, "auth.user")["traits"]
    # A node with no `password` attribute at all is a plain field, not an unknown one.
    (plain,) = parse_hierarchy(
        '<hierarchy><node resource-id="p" class="android.widget.EditText" bounds="[0,0][1,1]" />'
        "</hierarchy>"
    )
    assert base.Trait.SECURE_TEXT_FIELD not in plain["traits"]


def test_a_number_picker_also_carries_the_shared_picker_wheel_trait() -> None:
    # BE-0480: the class-derived `numberPicker` stays so an existing selector keeps resolving, and the
    # shared `pickerWheel` token is what lets the iOS wheel selector address the same wheel here.
    xml = (
        '<hierarchy><node resource-id="form_school" class="android.widget.NumberPicker" '
        'bounds="[0,0][100,300]" />'
        '<node resource-id="form_name" class="android.widget.EditText" bounds="[0,300][100,350]" />'
        '<node resource-id="form_spin" class="android.widget.Spinner" bounds="[0,350][100,400]" />'
        "</hierarchy>"
    )
    els = parse_hierarchy(xml)
    wheel = _by_id(els, "form_school")["traits"]
    assert "numberPicker" in wheel and base.Trait.PICKER_WHEEL in wheel
    # No other class gains the token, a scrollable list-like widget included.
    assert base.Trait.PICKER_WHEEL not in _by_id(els, "form_name")["traits"]
    assert base.Trait.PICKER_WHEEL not in _by_id(els, "form_spin")["traits"]


# #2388: a Compose text field and a Views EditText both dump as `android.widget.EditText`. Their typed
# text must read as `value` — what a `value` assertion and `clear` read — while `label` stays the
# field's accessible name. An empty Views field reports its hint as `text`; the `hint` attribute
# (UI Automator 2.3+) is what tells the two apart.
EDITABLE_FIELDS = """<hierarchy rotation="0">
  <node resource-id="search.field" class="android.widget.EditText" text="Horse 3" content-desc=""
    hint="Search horses" bounds="[0,0][100,50]" />
  <node resource-id="com.app:id/search_field" class="android.widget.EditText" text="Search horses"
    content-desc="" hint="Search horses" bounds="[0,50][100,100]" />
  <node resource-id="auth.password" class="android.widget.EditText" text="hunter2" content-desc=""
    password="true" hint="Password" bounds="[0,100][100,150]" />
  <node resource-id="note" class="android.widget.EditText" text="trot" content-desc="Note"
    bounds="[0,150][100,200]" />
  <node resource-id="blank" class="android.widget.EditText" text="" bounds="[0,200][100,250]" />
  <node resource-id="caption" class="android.widget.TextView" text="Horse 3" content-desc="3"
    bounds="[0,250][100,300]" />
</hierarchy>"""


def test_editable_field_reads_typed_text_as_value_and_keeps_its_name_as_label() -> None:
    els = parse_hierarchy(EDITABLE_FIELDS)
    typed = _by_id(els, "search.field")
    assert typed["value"] == "Horse 3"  # the typed text, not content-desc
    assert typed["label"] == "Search horses"  # the hint names it, not the typed text
    # An empty field showing its hint has no value: the hint must not read as typed text.
    empty = _by_id(els, "search_field")
    assert empty["value"] is None
    assert empty["label"] == "Search horses"
    # A masked field never leaks its text into value, but keeps its name.
    secret = _by_id(els, "auth.password")
    assert secret["value"] is None
    assert secret["label"] == "Password"
    # content-desc is the accessible name when present, ahead of the hint.
    note = _by_id(els, "note")
    assert (note["label"], note["value"]) == ("Note", "trot")
    # A field with no text, name, or hint is wholly blank rather than empty-string.
    blank = _by_id(els, "blank")
    assert (blank["label"], blank["value"]) == (None, None)
    # A non-editable node keeps the SPEC §2.1 split: visible text → label, content-desc → value.
    caption = _by_id(els, "caption")
    assert (caption["label"], caption["value"]) == ("Horse 3", "3")


def test_editable_field_without_a_hint_attribute_reads_its_text_as_value() -> None:
    # The `uiautomator dump` fallback may omit `hint`, so an empty field's hint there reads as value,
    # and `text` stays the label so a label selector resolves on that read path too. A masked field's
    # text never leaks into either, and an AutoCompleteTextView (which reports its own class) maps
    # the same way as an EditText.
    xml = """<hierarchy rotation="0">
  <node resource-id="search.field" class="android.widget.EditText" text="Search horses"
    content-desc="" bounds="[0,0][100,50]" />
  <node resource-id="pw" class="android.widget.EditText" text="hunter2" password="true"
    bounds="[0,50][100,100]" />
  <node resource-id="pick" class="android.widget.AutoCompleteTextView" text="Bay" content-desc=""
    hint="Coat" bounds="[0,100][100,150]" />
</hierarchy>"""
    els = parse_hierarchy(xml)
    field = _by_id(els, "search.field")
    assert (field["label"], field["value"]) == ("Search horses", "Search horses")
    pw = _by_id(els, "pw")
    assert (pw["label"], pw["value"]) == (None, None)
    pick = _by_id(els, "pick")
    assert (pick["label"], pick["value"]) == ("Coat", "Bay")


def test_resource_id_with_no_local_name_is_none_not_empty() -> None:
    # A malformed resource-id ending in `/` must yield identifier None, not "" (which no selector
    # matches yet is falsy-but-present).
    xml = '<hierarchy><node resource-id="com.app:id/" class="android.widget.View" bounds="[0,0][1,1]" /></hierarchy>'
    (el,) = parse_hierarchy(xml)
    assert el["identifier"] is None


def test_tap_resolves_frame_center() -> None:
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        calls.append(args)
        return ""

    driver = AdbDriver("U", run=run)
    driver.tap({"id": "stable_refresh"})
    # centre of (0,100,200,100) → (100, 150)
    assert calls == [["adb", "-s", "U", "shell", "input", "tap", "100", "150"]]


def test_tap_on_ambiguous_selector_fails_fast() -> None:
    # Two buttons match `traits: [button]`; a single action must not tap "whatever matched first".
    driver = AdbDriver("U", run=lambda a: FIXTURE)
    with pytest.raises(base.AmbiguousSelector):
        driver.tap({"traits": ["button"]})


def test_tap_raises_element_not_tappable_when_covered() -> None:
    driver = AdbDriver("U", run=lambda a: OCCLUDED_FIXTURE)
    with pytest.raises(base.ElementNotTappable, match="covered by another element"):
        driver.tap({"id": "target.button"})


def test_tap_does_not_shell_out_when_covered() -> None:
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return OCCLUDED_FIXTURE
        calls.append(args)
        return ""

    driver = AdbDriver("U", run=run)
    with pytest.raises(base.ElementNotTappable):
        driver.tap({"id": "target.button"})
    assert calls == []  # never shelled out to `adb ... input tap`


def test_tap_raises_element_not_tappable_after_scrolling_into_a_covered_target() -> None:
    # `_scroll_into_view` (BE-0210's not-found scroll fallback) returns its own post-scroll tree
    # paired with the element it resolved there; `_resolve_frame_and_screen` must run the occlusion
    # check against *that* tree, not the pre-scroll one it seeded the scroll with. Pairing `el` with
    # the wrong tree would make `topmost_at_point`'s identity lookup silently scan nothing and miss
    # a real cover — this is a regression test for exactly that mismatch, not a duplicate of
    # `test_tap_raises_element_not_tappable_when_covered` (which never triggers a scroll at all).
    scrolled = {"done": False}

    def run(args: list[str]) -> str:
        if "dump" in args:
            return OCCLUDED_FIXTURE if scrolled["done"] else _OFFSCREEN
        if "swipe" in args:
            scrolled["done"] = True
        return ""

    driver = AdbDriver("U", run=run)
    driver._RESOLVE_TIMEOUT_S = 0  # the initial (no-scroll) resolve fails fast
    with pytest.raises(base.ElementNotTappable, match="covered by another element"):
        driver.tap({"id": "target.button"})


def test_is_tappable_false_when_covered() -> None:
    driver = AdbDriver("U", run=lambda a: OCCLUDED_FIXTURE)
    assert driver.is_tappable({"id": "target.button"}) is False


def test_is_tappable_true_when_not_covered() -> None:
    driver = AdbDriver("U", run=lambda a: FIXTURE)
    assert driver.is_tappable({"id": "stable_refresh"}) is True


def test_is_tappable_false_when_the_selector_does_not_resolve() -> None:
    driver = AdbDriver("U", run=lambda a: FIXTURE)
    assert driver.is_tappable({"id": "does-not-exist"}) is False


def test_is_tappable_propagates_ambiguous_selector() -> None:
    driver = AdbDriver("U", run=lambda a: FIXTURE)
    with pytest.raises(base.AmbiguousSelector):
        driver.is_tappable({"traits": ["button"]})


def test_is_tappable_never_shells_out() -> None:
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        calls.append(args)
        return ""

    driver = AdbDriver("U", run=run)
    driver.is_tappable({"id": "stable_refresh"})
    assert calls == []


def test_is_tappable_after_a_transient_empty_read_checks_the_tree_it_resolved_against() -> None:
    # `_resolve`'s own not-found retry (distinct from `_scroll_into_view`'s scroll-triggered one,
    # exercised elsewhere) can resolve against a later read than the one `_settle` first handed it —
    # `target` is absent from the first dump (accepted at once, since a driver's very first
    # `_settle()` has no prior key to compare against) and only appears on the retry's re-query.
    # `is_tappable` must pair the resolved element with that same later tree when checking
    # occlusion, not the earlier, target-less one — pairing it with the wrong snapshot would make
    # `topmost_at_point`'s target-identity lookup silently scan the wrong tree.
    dumps = iter([_OFFSCREEN, OCCLUDED_FIXTURE])

    def run(args: list[str]) -> str:
        if "dump" in args:
            return next(dumps, OCCLUDED_FIXTURE)
        return ""

    driver = AdbDriver("U", run=run)
    assert driver.is_tappable({"id": "target.button"}) is False


def test_capabilities_lean_end() -> None:
    caps = AdbDriver("U", run=lambda a: "").capabilities()
    assert base.Capability.SEMANTIC_TAP not in caps  # coordinate actuation
    assert base.Capability.NETWORK not in caps  # no native monitor
    assert base.Capability.SCREENSHOT in caps
    # multiTouch is advertised (BE-0232): the two-finger sendevent sweep, so preflight admits
    # `gestures_multitouch`. The root precondition is enforced at actuation time, not in the set.
    assert base.Capability.MULTI_TOUCH in caps
    assert base.Capability.TEXT_SELECTION in caps  # Ctrl+A / Ctrl+C actuate (BE-0280)


def test_driver_interval_routes_video_and_devicelog_to_adb_starters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # driver_interval is the seam the FileSink uses for a non-simctl backend; it must dispatch
    # `video` → screenrecord and `deviceLog` → logcat, forwarding the driver's serial (and its
    # runner, so the screenrecord pull/rm go through the same injected run).
    seen: dict[str, tuple[object, ...]] = {}

    def fake_screenrecord(serial: str, path: Path, run: object = None, **kw: Any) -> object:
        seen["video"] = (serial, path, run, kw.get("confirm_started"))
        return intervals.Interval(kind="video", path=path, provider="adb")

    def fake_logcat(serial: str, path: Path, **_: object) -> object:
        seen["deviceLog"] = (serial, path)
        return intervals.Interval(kind="deviceLog", path=path, provider="adb")

    monkeypatch.setattr(intervals, "start_screenrecord", fake_screenrecord)
    monkeypatch.setattr(intervals, "start_logcat", fake_logcat)

    def run(_a: list[str]) -> str:
        return ""

    drv = AdbDriver("U", run=run)
    video = drv.driver_interval("video", Path("/tmp/v.mp4"))
    assert video is not None and video.kind == "video" and video.provider == "adb"
    # confirm_started=True: a caller reaching this driver directly gets the same true_start
    # confirmation the prestarted path gets, not a silent regression to the pre-fix drift.
    assert seen["video"] == ("U", Path("/tmp/v.mp4"), run, True)

    log = drv.driver_interval("deviceLog", Path("/tmp/d.log"))
    assert log is not None and log.kind == "deviceLog"
    assert seen["deviceLog"] == ("U", Path("/tmp/d.log"))

    assert drv.driver_interval("appTrace", Path("/tmp/a.raw")) is None  # no adb analogue


def _scripted(responses: list[str]) -> tuple[object, list[int]]:
    """A run() that returns dump responses in order (one per dump call), holding the last once
    exhausted. Returns (run, calls) where calls[0] counts dump invocations."""
    seq = list(responses)
    calls = [0]

    def run(args: list[str]) -> str:
        if "dump" in args:
            calls[0] += 1
            return seq.pop(0) if len(seq) > 1 else seq[0]
        return ""

    return run, calls


def test_last_raw_source_is_none_before_the_first_read() -> None:
    driver = AdbDriver("U", run=lambda args: "")
    assert driver.last_raw_source() is None


def test_describe_records_the_raw_dump_text_on_the_subprocess_path() -> None:
    run, _ = _scripted([FIXTURE])
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    driver.query()
    raw = driver.last_raw_source()
    assert raw is not None
    assert raw.text == FIXTURE
    assert raw.parsed_input is None  # no narrowing on the dump-subprocess path


def test_describe_records_the_untouched_reply_on_the_resident_path() -> None:
    def fetch(_since: float | None) -> HierarchyRead:
        return HierarchyRead(
            "<hierarchy>pre-narrow body</hierarchy>",
            mark=1.0,
            root=adb_driver_mod.slice_hierarchy_root(FIXTURE),
            narrowed=True,
        )

    driver = AdbDriver("U", run=lambda args: "", fetch_hierarchy=fetch)
    driver.query()
    raw = driver.last_raw_source()
    assert raw is not None
    # `text` is the device's own reply before narrowing (the primary artifact); `parsed_input` is
    # what narrowing produced, i.e. the tree `_describe` actually consumed — serialized here, on the
    # capture's own accessor, rather than on the read (BE-0407 unit 23).
    assert raw.text == "<hierarchy>pre-narrow body</hierarchy>"
    assert raw.parsed_input is not None
    assert parse_hierarchy(raw.parsed_input) == parse_hierarchy(FIXTURE)


def test_a_resident_read_is_parsed_once_not_re_parsed_from_its_reply() -> None:
    # BE-0407 unit 23: narrowing already parsed the body to strip a decor window, so the driver
    # consumes that tree instead of parsing the reply a second time. Pinned by handing over a `text`
    # that would parse to a different screen: elements coming from `root` prove `text` was not
    # re-parsed, which no assertion about call counts could show without naming the parser.
    def fetch(_since: float | None) -> HierarchyRead:
        return HierarchyRead(
            COMPOSE_TAB, mark=1.0, root=adb_driver_mod.slice_hierarchy_root(FIXTURE), narrowed=True
        )

    driver = AdbDriver("U", run=lambda args: "", fetch_hierarchy=fetch)
    assert driver.query() == parse_hierarchy(FIXTURE)


def test_a_reply_the_channel_could_not_narrow_still_degrades_to_an_empty_tree() -> None:
    # `narrowed_root` answers no tree for a null-root/garbled body, and the driver's empty-tree
    # degrade (the transient-empty retry rides it) must apply exactly as it did when this path
    # carried the body as text.
    driver = AdbDriver(
        "U",
        run=lambda args: "",
        fetch_hierarchy=lambda _since: HierarchyRead(NULL_ROOT, mark=1.0),
    )
    assert driver.query() == []
    raw = driver.last_raw_source()
    assert raw is not None
    assert raw.text == NULL_ROOT  # the reply is still recorded, unparseable or not
    assert raw.parsed_input is None


def test_query_retries_through_transient_empty() -> None:
    run, calls = _scripted([FIXTURE, NULL_ROOT, FIXTURE])
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    driver._EMPTY_BACKOFF_S = 0  # no real sleeping in the test

    assert len(driver.query()) == FIXTURE_ELEMENT_COUNT  # baseline: _max_seen becomes 4
    els = driver.query()  # hits the null-root then recovers to the full tree
    assert len(els) == FIXTURE_ELEMENT_COUNT
    assert calls[0] == 3  # 1 baseline + (1 empty + 1 recovered)


def test_query_does_not_retry_genuinely_sparse_screen() -> None:
    # No richer tree has ever been seen, so an empty dump is taken at face value.
    run, calls = _scripted([NULL_ROOT])
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    driver._EMPTY_BACKOFF_S = 0

    assert driver.query() == []
    assert calls[0] == 1  # returned immediately, no retry


def test_query_returns_after_bounded_retries_when_empty_persists() -> None:
    run, calls = _scripted([FIXTURE, NULL_ROOT])
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    driver._EMPTY_BACKOFF_S = 0

    assert len(driver.query()) == FIXTURE_ELEMENT_COUNT  # baseline
    calls[0] = 0
    assert driver.query() == []  # gives up and returns the empty tree
    assert calls[0] == 1 + AdbDriver._EMPTY_RETRIES  # initial + bounded retries


def test_describe_uses_resident_fetch_when_configured() -> None:
    # A configured fetch_hierarchy supplies the dump XML directly; the driver parses it exactly as it
    # parses `uiautomator dump` output — same wire format, only the transport changes (BE-0245) — and
    # never shells out to the dump subprocess.
    def run(args: list[str]) -> str:
        raise AssertionError(f"resident path must not shell out: {args}")

    driver = AdbDriver("U", run=run, fetch_hierarchy=lambda _since: HierarchyRead(FIXTURE))
    assert len(driver.query()) == FIXTURE_ELEMENT_COUNT


def test_describe_falls_back_to_dump_on_resident_error() -> None:
    # A resident-channel failure is not a test outcome: the read degrades to today's `uiautomator
    # dump` path rather than failing, so a device where the resident server cannot answer is never
    # left worse off than before.
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        return FIXTURE if "dump" in args else ""

    def fetch(_since: float | None) -> HierarchyRead:
        raise AdbResidentError("channel down")

    driver = AdbDriver("U", run=run, fetch_hierarchy=fetch)
    assert len(driver.query()) == FIXTURE_ELEMENT_COUNT
    assert any("dump" in c for c in calls)  # fell back to the dump subprocess


def test_describe_uses_dump_when_no_fetch_configured() -> None:
    # Regression net: with no resident fetch the driver behaves exactly as before — the read is the
    # `uiautomator dump` subprocess, unchanged.
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        return FIXTURE if "dump" in args else ""

    driver = AdbDriver("U", run=run)
    assert len(driver.query()) == FIXTURE_ELEMENT_COUNT
    assert any("dump" in c for c in calls)


def test_query_transient_retry_rides_over_resident_fetch() -> None:
    # The transient-empty retry sits above _describe, so it is transport-agnostic: a mid-transition
    # null-root read over the resident channel is retried just as a dump one is.
    seq = [FIXTURE, NULL_ROOT, FIXTURE]

    def fetch(_since: float | None) -> HierarchyRead:
        return HierarchyRead(seq.pop(0) if len(seq) > 1 else seq[0])

    driver = AdbDriver("U", run=lambda a: "", fetch_hierarchy=fetch)
    driver._EMPTY_BACKOFF_S = 0  # no real sleeping in the test

    assert len(driver.query()) == FIXTURE_ELEMENT_COUNT  # baseline: _max_seen becomes 4
    els = driver.query()  # hits the null-root over the resident channel then recovers
    assert len(els) == FIXTURE_ELEMENT_COUNT


def test_resident_fallback_logs_warning(caplog: pytest.LogCaptureFixture) -> None:
    # The fallback is loud (determinism first): a resident-channel failure is logged so a silently
    # degraded, slower read is visible rather than hidden.
    def fetch(_since: float | None) -> HierarchyRead:
        raise AdbResidentError("channel down")

    driver = AdbDriver("U", run=lambda a: FIXTURE, fetch_hierarchy=fetch)
    with caplog.at_level(logging.WARNING):
        driver.query()
    assert any("resident" in r.message.lower() for r in caplog.records)


def _recording_stall_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[str, str]]:
    """Record every stall capture the driver fires, as (serial, reason).

    Both halves of the call are stubbed. `device_probes` hands back the serial it was built for, so
    what `capture` receives names the device those probes would have read — recording only the reason
    would let the driver address the wrong emulator with no test noticing.
    """
    captured: list[tuple[str, str]] = []
    monkeypatch.setattr(stall_diagnostics, "device_probes", lambda serial: serial)
    monkeypatch.setattr(
        stall_diagnostics, "capture", lambda reason, probes: captured.append((probes, reason))
    )
    return captured


def test_resident_read_fallback_captures_stall_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    # The hierarchy-read fallback means the read channel is gone rather than momentarily noisy, and
    # the state explaining it is about to be overwritten by the next frame (BE-0367). The hook sits
    # at this propagation site, so it fires exactly once — with the channel latched off, later reads
    # never reach it again.
    captured = _recording_stall_capture(monkeypatch)

    def fetch(_since: float | None) -> HierarchyRead:
        raise AdbResidentError("channel down")

    driver = AdbDriver("U", run=lambda a: FIXTURE, fetch_hierarchy=fetch)
    driver.query()
    driver.query()

    assert captured == [("U", "resident-read")]


def test_the_act_path_never_captures_stall_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    # `AdbActUnsupported` (an older server with no /act endpoint) and `AdbActUncertain` (a lost
    # response the driver deliberately treats as landed) both fire during perfectly healthy runs and
    # mean the opposite of a stall. Capturing there would spend the per-run cap before a genuine
    # stall could use it — the one case the probe exists for — so the act path is excluded outright.
    for reply in (
        AdbActUnsupported("no /act endpoint"),
        adb_driver_mod.AdbActUncertain("reply lost"),
        AdbResidentError("connection reset"),
    ):
        captured = _recording_stall_capture(monkeypatch)
        act, _seen = _recording_act([reply, True])
        run, _calls = _capturing_run([FIXTURE])
        AdbDriver("U", run=run, act=act).tap({"id": "stable.submit"})
        assert captured == [], reply


def test_resident_failure_latches_to_dump_for_the_rest_of_the_lease() -> None:
    # A mid-lease channel death must not re-pay the failed-connect cost (and re-log) on every read:
    # after the first AdbResidentError the driver disables the channel and reads via dump silently.
    fetch_calls = 0

    def fetch(_since: float | None) -> HierarchyRead:
        nonlocal fetch_calls
        fetch_calls += 1
        raise AdbResidentError("channel down")

    driver = AdbDriver("U", run=lambda a: FIXTURE, fetch_hierarchy=fetch)
    driver.query()  # first read: tries the channel, fails, latches off
    driver.query()  # second read: goes straight to dump, no further fetch attempt
    assert fetch_calls == 1


def test_a_dead_read_channel_also_latches_the_act_path_unavailable() -> None:
    # A resident connection that cannot serve a read cannot serve `/act` either — it is the same dead
    # socket. Left unlatched, every later tap would rediscover that on its own, re-fault, and re-warn
    # once per gesture for the rest of the lease instead of degrading once (BE-0339 Unit 4).
    def fetch(_since: float | None) -> HierarchyRead:
        raise AdbResidentError("channel down")

    act, seen = _recording_act([True])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, fetch_hierarchy=fetch, act=act)
    driver.query()  # kills the read channel and latches `_act_unavailable`
    driver.tap({"id": "stable.submit"})  # never even probes the now-dead act endpoint
    assert seen == []
    assert [c for c in calls if "input" in c]  # the coordinate fallback carried the gesture


def test_a_tap_that_discovers_the_dead_channel_itself_never_probes_act() -> None:
    # A narrower ordering than the test above: the channel is still alive when `tap` starts, so the
    # entry guard passes — the death happens inside this same call, via `_settle`'s own read. Without
    # a re-check after that read, the request would still go out to the connection just torn down.
    def fetch(_since: float | None) -> HierarchyRead:
        raise AdbResidentError("channel down")

    act, seen = _recording_act([True])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, fetch_hierarchy=fetch, act=act)
    driver.tap({"id": "stable.submit"})  # `_settle` -> `_read_source` kills the channel mid-call
    assert seen == []
    assert [c for c in calls if "input" in c]  # the coordinate fallback carried the gesture


def test_a_resident_read_fault_does_not_settle_the_last_actuation() -> None:
    # `_read_source` is the hierarchy READ path, not the gesture path: a fault here says nothing
    # about whether the last recorded actuation was accepted. Regression: this used to stamp the
    # record `accepted=False`, striking through a gesture that was never refused — only the read that
    # happened to follow it degraded to `uiautomator dump`.
    def fetch(_since: float | None) -> HierarchyRead:
        raise AdbResidentError("channel down")

    driver = AdbDriver("U", run=lambda a: FIXTURE, fetch_hierarchy=fetch)
    driver._actuations.record(
        Actuation(gesture="scroll", via="coordinate", unit="pixel", points=((1.0, 2.0),))
    )
    driver._read_source()  # the resident channel faults here and falls back to the dump subprocess
    (record,) = driver.drain_actuations().records
    assert record.accepted is None


def test_wait_for_is_single_shot() -> None:
    present = AdbDriver("U", run=lambda a: FIXTURE)
    assert present.wait_for({"id": "stable.submit"}) is True
    absent = AdbDriver("U", run=lambda a: NULL_ROOT)
    assert absent.wait_for({"id": "nope"}) is False


def test_wait_until_polls_until_the_element_appears() -> None:
    run, calls = _scripted([NULL_ROOT, NULL_ROOT, FIXTURE])
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    assert base.wait_until(driver, {"id": "stable_refresh"}, timeout=5, poll=0) is True
    assert calls[0] >= 3


def test_swipe_command_shape() -> None:
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        calls.append(args)
        return ""

    AdbDriver("U", run=run).swipe((10, 20), (30, 40))
    assert calls[0] == ["adb", "-s", "U", "shell", "input", "swipe", "10", "20", "30", "40", "300"]


def test_scroll_is_a_non_inertial_pan_with_a_longer_duration() -> None:
    # A directional scroll on Android is a non-inertial `input swipe` drag (BE-0326): the same command
    # as a swipe but over a longer duration (600ms vs the 300ms default), so the list moves with the
    # finger and settles when the gesture ends rather than flinging past the target with momentum.
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        calls.append(args)
        return ""

    AdbDriver("U", run=run).scroll((10, 20), (30, 40))
    assert calls[0] == ["adb", "-s", "U", "shell", "input", "swipe", "10", "20", "30", "40", "600"]


def test_viewport_reads_wm_size_not_the_tree_extent() -> None:
    # The `scroll` viewport is the real display via `wm size` (BE-0326), not `screen_size_from_elements`
    # (a lazy list buffers off-screen rows into the tree, overshooting the screen). Cached: one call.
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        return "Physical size: 1080x2400\n"

    driver = AdbDriver("U", run=run)
    assert driver.viewport() == (1080.0, 2400.0)
    assert driver.viewport() == (1080.0, 2400.0)  # cached
    assert [a for a in calls if a[-1] == "size"] == [["adb", "-s", "U", "shell", "wm", "size"]]


def test_declares_a_read_lag_so_scroll_does_not_misread_a_late_tree() -> None:
    # Android publishes the accessibility update after the gesture has moved the content, so a read
    # taken in between describes the pre-scroll screen (BE-0326). The driver admits that by
    # implementing ReadLagProvider, which is what stops the `scroll` loop reading one unchanged region
    # as the end of content; the budget has to be a real wait, not a nominal zero, to close the window.
    driver = AdbDriver("U", run=lambda args: "")
    assert isinstance(driver, base.ReadLagProvider)
    assert driver.read_lag() > 0.0


def test_viewport_prefers_override_size() -> None:
    # A resized display prints both a Physical and an Override size; the override is the effective one.
    def run(_args: list[str]) -> str:
        return "Physical size: 1080x2400\nOverride size: 720x1600\n"

    assert AdbDriver("U", run=run).viewport() == (720.0, 1600.0)


def test_type_text_passes_value_over_stdin_not_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    # BE-0155: a typed value (which may be a secret / OTP) goes to `adb shell` on
    # stdin, never in the adb argv where `ps` could read it.
    calls: list[tuple[list[str], str]] = []

    def fake_run_text(cmd: list[str], script: str) -> None:
        calls.append((cmd, script))

    monkeypatch.setattr(AdbDriver, "_run_text", staticmethod(fake_run_text))
    AdbDriver("U", run=lambda a: "").type_text("${secrets.password} val")

    ((cmd, script),) = calls
    assert cmd == ["adb", "-s", "U", "shell"]  # no command on the argv
    assert "${secrets.password}" not in " ".join(cmd)  # the secret is not on the command line
    # `input text` splits on spaces, so a space becomes its `%s` escape; the arg is device-quoted.
    assert script == "input text '${secrets.password}%sval'"


@pytest.mark.parametrize(
    ("text", "can"),
    [
        ("horse 1", True),
        ("", True),
        ("100%", True),
        ("馬", False),
        ("cafe\u0301", False),
        ("a%sb", True),
    ],
)
def test_input_text_can_type_only_what_it_enters_unaltered(text: str, can: bool) -> None:
    assert adb.input_text_can_type(text) is can


@pytest.mark.parametrize(
    ("text", "script"),
    [
        ("100%sure", "input text 100% && input text sure"),
        ("%s", "input text % && input text s"),
        ("a%s b", "input text a% && input text s%sb"),
        ("%s%s", "input text % && input text s% && input text s"),
        ("50% off", "input text 50%%soff"),
    ],
)
def test_text_script_keeps_a_literal_percent_s_from_reading_as_a_space(
    text: str, script: str
) -> None:
    # `input` turns `%s` into a space with no way to escape it, so no one call may hold the pair.
    assert adb.text_script(text) == script


def _no_shell(_cmd: list[str], _script: str) -> None:
    raise AssertionError("this text must not reach `input text`")


@pytest.mark.parametrize("text", ["馬術", "a%sb馬"])
def test_type_text_routes_what_input_text_cannot_carry_to_the_server(
    monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    monkeypatch.setattr(AdbDriver, "_run_text", staticmethod(_no_shell))
    typed: list[str] = []
    AdbDriver("U", run=lambda a: "", type_on_device=lambda t, _since: typed.append(t)).type_text(
        text
    )
    assert typed == [text]


def test_type_text_keeps_plain_ascii_on_input_text(monkeypatch: pytest.MonkeyPatch) -> None:
    # Real key events stay the route for what they can express, so existing scenarios do not change.
    scripts: list[str] = []
    monkeypatch.setattr(
        AdbDriver, "_run_text", staticmethod(lambda _cmd, script: scripts.append(script))
    )

    def _no_server(_text: str, _since: float | None) -> None:
        raise AssertionError("plain ASCII must stay on `input text`")

    AdbDriver("U", run=lambda a: "", type_on_device=_no_server).type_text("horse")
    assert scripts == ["input text horse"]


def test_type_text_fails_the_step_without_a_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(AdbDriver, "_run_text", staticmethod(_no_shell))
    with pytest.raises(base.UnsupportedAction, match="needs the resident UI Automator server"):
        AdbDriver("U", run=lambda a: "").type_text("馬")


@pytest.mark.parametrize(
    ("fault", "match"),
    [
        (AdbActUnsupported("no /type endpoint"), "rebuild it"),
        (AdbResidentError("the focused field is a password field"), "password field"),
    ],
)
def test_type_text_fails_the_step_on_a_refusal_naming_the_reason(
    fault: Exception, match: str
) -> None:
    def _refuse(_text: str, _since: float | None) -> None:
        raise fault

    with pytest.raises(base.UnsupportedAction, match=match):
        AdbDriver("U", run=lambda a: "", type_on_device=_refuse).type_text("馬")


def test_server_text_entry_postdates_the_previous_entry_on_either_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `/type` rewrites the whole field from its read, so a read older than the last entry would erase it.
    monkeypatch.setattr(AdbDriver, "_run_text", staticmethod(lambda _cmd, _script: None))
    clock = iter([10.0, 20.0, 30.0])
    sent: list[float | None] = []
    driver = AdbDriver(
        "U",
        run=lambda a: "",
        fetch_clock=lambda: next(clock),
        type_on_device=lambda _t, since: sent.append(since),
    )
    driver.type_text("abc")
    driver.type_text("馬")
    driver.type_text("術")
    assert sent == [10.0, 20.0]


def test_server_text_entry_sends_no_mark_with_nothing_to_postdate() -> None:
    sent: list[float | None] = []
    AdbDriver("U", run=lambda a: "", type_on_device=lambda _t, s: sent.append(s)).type_text("馬")
    assert sent == [None]


def test_type_text_does_not_resend_after_a_lost_reply(caplog: pytest.LogCaptureFixture) -> None:
    calls: list[str] = []

    def _lost(text: str, _since: float | None) -> None:
        calls.append(text)
        raise AdbActUncertain("reply lost")

    AdbDriver("U", run=lambda a: "", type_on_device=_lost).type_text("秘密")
    assert calls == ["秘密"]
    assert "may or may not have landed" in caplog.text
    assert "秘密" not in caplog.text


def _keys_driver(
    monkeypatch: pytest.MonkeyPatch,
    keys: Callable[[str, float | None], float | None],
    **kwargs: Any,
) -> tuple[AdbDriver, list[str]]:
    """A driver offered the `/keys` route, and the scripts its `input text` route ran."""
    scripts: list[str] = []
    monkeypatch.setattr(
        AdbDriver, "_run_text", staticmethod(lambda _cmd, script: scripts.append(script))
    )
    return AdbDriver("U", run=lambda a: "", keys_on_device=keys, **kwargs), scripts


@pytest.mark.parametrize("text", ["horse", " 100%sure"])
def test_type_text_types_7_bit_text_through_the_servers_key_events(
    monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    # `%s` included: only `input text` needs it split into two calls.
    typed: list[str] = []
    driver, scripts = _keys_driver(monkeypatch, lambda t, _since: typed.append(t))
    driver.type_text(text)
    assert typed == [text]
    assert scripts == []


def test_type_text_keeps_text_beyond_7_bits_on_type(monkeypatch: pytest.MonkeyPatch) -> None:
    typed: list[str] = []

    def _no_keys(_text: str, _since: float | None) -> float | None:
        raise AssertionError("no key map holds this text")

    driver, _ = _keys_driver(monkeypatch, _no_keys, type_on_device=lambda t, _s: typed.append(t))
    driver.type_text("馬")
    assert typed == ["馬"]


def test_a_server_without_keys_costs_one_request_per_lease(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def _old(text: str, _since: float | None) -> float | None:
        calls.append(text)
        raise AdbActUnsupported("resident server has no /keys endpoint (HTTP 404)")

    driver, scripts = _keys_driver(monkeypatch, _old)
    driver.type_text("one")
    driver.type_text("two")
    assert calls == ["one"]
    assert scripts == ["input text one", "input text two"]


def test_a_request_that_never_left_falls_back_without_latching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def _unreachable(text: str, _since: float | None) -> float | None:
        calls.append(text)
        raise AdbResidentUnreachable("connect refused")

    driver, scripts = _keys_driver(monkeypatch, _unreachable)
    driver.type_text("one")
    driver.type_text("two")
    assert calls == ["one", "two"]
    assert scripts == ["input text one", "input text two"]


def test_a_focused_node_that_is_not_editable_takes_input_text_without_latching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def _declined(text: str, _since: float | None) -> float | None:
        calls.append(text)
        raise AdbKeysDeclined("the focused node is not editable")

    driver, scripts = _keys_driver(monkeypatch, _declined)
    driver.type_text("1234")
    driver.type_text("5678")
    assert calls == ["1234", "5678"]
    assert scripts == ["input text 1234", "input text 5678"]


def test_an_answered_refusal_fails_the_step_and_never_retypes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _rejected(_text: str, _since: float | None) -> float | None:
        raise AdbResidentError("resident key entry returned HTTP 500: a key was rejected")

    driver, scripts = _keys_driver(monkeypatch, _rejected)
    with pytest.raises(base.UnsupportedAction, match="HTTP 500"):
        driver.type_text("abc")
    assert scripts == []


def test_a_lost_keys_reply_is_not_resent(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[str] = []

    def _lost(text: str, _since: float | None) -> float | None:
        calls.append(text)
        raise AdbActUncertain("reply lost")

    driver, scripts = _keys_driver(monkeypatch, _lost)
    driver.type_text("s3cret")
    assert calls == ["s3cret"]
    assert scripts == []
    assert "may or may not have landed" in caplog.text
    assert "s3cret" not in caplog.text


@pytest.mark.parametrize(
    ("published", "armed"),
    [(11.0, False), (None, True), (10.0, True)],
    ids=["confirmed", "unconfirmed", "mark-not-after-entry"],
)
def test_only_a_text_change_after_the_entry_spares_the_read_barrier(
    monkeypatch: pytest.MonkeyPatch, published: float | None, armed: bool
) -> None:
    driver, _ = _keys_driver(monkeypatch, lambda _t, _s: published, fetch_clock=lambda: 10.0)
    driver.type_text("abc")  # no read yet, so there is no projection to lend the barrier
    assert (driver._catchup is not None) is armed
    if driver._catchup is not None:
        assert driver._catchup.actuation_mark == 10.0


def test_a_keys_entry_postdates_the_previous_text_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = iter([10.0, 20.0])
    sent: list[float | None] = []

    def _record(_text: str, since: float | None) -> float | None:
        sent.append(since)
        return 100.0

    driver, _ = _keys_driver(monkeypatch, _record, fetch_clock=lambda: next(clock))
    driver.type_text("a")
    driver.type_text("b")
    assert sent == [None, 10.0]


def test_delete_text_sends_count_backspaces_in_one_keyevent() -> None:
    # `count` KEYCODE_DEL (67) in a single `input keyevent` call, not one round-trip per char (BE-0265).
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        return ""

    AdbDriver("U", run=run).delete_text(3)
    # The one dump before it is the read barrier's baseline (see the test below).
    assert calls[-1] == ["adb", "-s", "U", "shell", "input", "keyevent", "67", "67", "67"]
    assert len(calls) == 2


def test_delete_text_arms_the_read_barrier(monkeypatch: pytest.MonkeyPatch) -> None:
    # #2388: a deletion shows only in the field's `value`, so the read after it must postdate it, the
    # same barrier a pan arms. Without it a lagging tree answers with the pre-delete text — the adb
    # conformance lane's `test_delete_text_reduces_the_field_length` failure.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver, _ = _resident_driver(
        reads=[(FIXTURE, 1000.0), (FIXTURE, 1000.0), (FIXTURE, 1001.0)],
        clocks=[1000.0],
    )
    driver.query()
    driver.delete_text(2)  # takes the mark 1000 and arms the barrier
    driver.query()  # same mark — still stale
    assert driver._catchup is not None
    driver.query()  # mark 1001 postdates the deletion → caught up
    assert driver._catchup is None


def test_select_all_focuses_the_field_then_sends_ctrl_a() -> None:
    # The driver focuses the field (BE-0493), then a Ctrl(113)+A(29) chord selects its content
    # (BE-0265).
    calls: list[list[str]] = []
    AdbDriver("U", run=_root_touch_run(calls)).select_all({"id": "stable_refresh"})
    assert calls[-1] == ["adb", "-s", "U", "shell", "input", "keycombination", "113", "29"]


def _select_then_copy(monkeypatch: pytest.MonkeyPatch, *, mark: float | None) -> list[str]:
    """The reads and chords of a select-all + copy, in order, with `mark` as the device clock."""
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    events: list[str] = []
    base_run = _root_touch_run([])

    def run(args: list[str]) -> str:
        if "keycombination" in args:
            events.append(args[-1])
        return base_run(args)

    reads = iter([1000.0, 1000.0, 1000.0])

    def fetch(_since: float | None) -> HierarchyRead:
        events.append("read")
        return HierarchyRead(FIXTURE, next(reads, 3000.0))

    driver = AdbDriver("U", run=run, fetch_hierarchy=fetch, fetch_clock=lambda: mark)
    monkeypatch.setattr(driver, "tap", lambda _sel: None)  # its own barrier is not under test
    driver.query()
    driver.select_all({"id": "f"})
    driver.copy_selection({"id": "f"})
    return events


def test_copy_waits_for_the_selection_to_publish(monkeypatch: pytest.MonkeyPatch) -> None:
    # #2522: `input` returns before the app handles Ctrl+A, and a Compose field drops a Ctrl+C that
    # reaches it before the selection is recomposed. Copy is sent only after a read that postdates it.
    events = _select_then_copy(monkeypatch, mark=2000.0)
    select, copy = events.index("29"), events.index("31")
    # Stale reads (mark 1000) do not release it; the first that postdates 2000 does.
    assert events[select + 1 : copy] == ["read", "read", "read"]


def test_copy_still_waits_when_the_focusing_tap_left_a_marked_barrier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The coordinate tap arms its own marked barrier (2000). It must not disarm the chord's (4000).
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    events: list[str] = []
    newest = 1000.0
    base_run = _root_touch_run([])

    def run(args: list[str]) -> str:
        nonlocal newest
        if "keycombination" in args:
            events.append(args[-1])
        elif "tap" in args:
            events.append("tap")
            newest = 3000.0  # the tap publishes; the chord does not until its second read
        return base_run(args)

    def fetch(_since: float | None) -> HierarchyRead:
        after_chord = events.count("stale read")
        if "29" not in events:
            return HierarchyRead(FIXTURE, newest)
        events.append("fresh read" if after_chord else "stale read")
        return HierarchyRead(FIXTURE, 5000.0 if after_chord else 3000.0)

    marks = iter([2000.0, 4000.0])
    driver = AdbDriver("U", run=run, fetch_hierarchy=fetch, fetch_clock=lambda: next(marks))
    driver.select_all({"id": "stable_refresh"})
    driver.copy_selection({"id": "stable_refresh"})
    assert events == ["tap", "29", "stale read", "fresh read", "31"]


def test_copy_spends_no_barrier_without_a_device_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    # A selection moves no frame, so with no mark nothing but the budget could close the barrier.
    events = _select_then_copy(monkeypatch, mark=None)
    assert events[events.index("29") :] == ["29", "31"]


@pytest.mark.parametrize("fetch_clock", [None, lambda: None])
def test_select_and_copy_spend_no_read_lag_budget_without_a_mark(
    monkeypatch: pytest.MonkeyPatch, fetch_clock: Callable[[], float | None] | None
) -> None:
    # The focusing tap leaves a markless barrier that a focus change never closes. Neither chord may
    # wait it out.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver = AdbDriver("U", run=_root_touch_run([]), fetch_clock=fetch_clock)
    driver.select_all({"id": "stable_refresh"})
    driver.copy_selection({"id": "stable_refresh"})
    assert clock.t < driver._READ_LAG_S / 2


def test_copy_selection_is_ctrl_c_keycombination() -> None:
    # Ctrl(113)+C(31) chord — copies the active selection to the clipboard (BE-0265).
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        return ""

    AdbDriver("U", run=run).copy_selection({"id": "f"})
    assert calls == [["adb", "-s", "U", "shell", "input", "keycombination", "113", "31"]]


def test_paste_is_ctrl_v_keycombination() -> None:
    # The driver focuses the field, then a Ctrl(113)+V(50) chord pastes the clipboard at the caret.
    calls: list[list[str]] = []
    AdbDriver("U", run=_root_touch_run(calls)).paste({"id": "stable_refresh"})
    assert calls[-1] == ["adb", "-s", "U", "shell", "input", "keycombination", "113", "50"]


def test_pinch_contacts_spread_level_about_center() -> None:
    # Two fingers level on a line through the centre, `half` out to either side, moving to half*scale.
    start, end = adb.pinch_contacts((100.0, 150.0), 25.0, 2.0)
    assert start == ((75.0, 150.0), (125.0, 150.0))
    assert end == ((50.0, 150.0), (150.0, 150.0))
    # scale < 1 closes the two contacts inward toward the centre (zoom out).
    _, close_end = adb.pinch_contacts((100.0, 150.0), 25.0, 0.4)
    assert close_end == ((90.0, 150.0), (110.0, 150.0))


def test_rotate_contacts_sweep_a_diameter_about_center() -> None:
    # Both fingers start on a horizontal diameter and sweep through `radians` about the centre; a
    # quarter turn (pi/2) takes (±half, 0) offsets to (0, ∓half) — clockwise in screen coords.
    start, end = adb.rotate_contacts((100.0, 150.0), 20.0, math.pi / 2)
    assert start == ((80.0, 150.0), (120.0, 150.0))
    (e0x, e0y), (e1x, e1y) = end
    assert (round(e0x), round(e0y)) == (100, 130)
    assert (round(e1x), round(e1y)) == (100, 170)


def test_sendevent_gesture_cmd_is_two_slot_protocol_b_sweep() -> None:
    # Both contacts go down (slot 0 / slot 1, one BTN_TOUCH), sweep together across the move frames,
    # then lift — one `adb shell` round-trip. steps=1 gives a single move frame landing on `end`.
    cmd = adb.sendevent_gesture_cmd(
        "U", "/dev/input/event1", ((10, 20), (30, 40)), ((0, 20), (40, 40)), steps=1
    )
    assert cmd[:4] == ["adb", "-s", "U", "shell"]
    d = "/dev/input/event1"
    expected = " ; ".join(
        [
            # down: slot 0 then slot 1, each a tracked contact with pressure, then one press.
            f"sendevent {d} 3 47 0",
            f"sendevent {d} 3 57 200",
            f"sendevent {d} 3 53 10",
            f"sendevent {d} 3 54 20",
            f"sendevent {d} 3 58 50",
            f"sendevent {d} 3 47 1",
            f"sendevent {d} 3 57 201",
            f"sendevent {d} 3 53 30",
            f"sendevent {d} 3 54 40",
            f"sendevent {d} 3 58 50",
            f"sendevent {d} 1 330 1",
            f"sendevent {d} 0 0 0",
            # one move frame: both slots to their end points, one SYN.
            f"sendevent {d} 3 47 0",
            f"sendevent {d} 3 53 0",
            f"sendevent {d} 3 54 20",
            f"sendevent {d} 3 47 1",
            f"sendevent {d} 3 53 40",
            f"sendevent {d} 3 54 40",
            f"sendevent {d} 0 0 0",
            # up: lift both slots (tracking id -1 wraps to 2**32-1), release, SYN.
            f"sendevent {d} 3 47 0",
            f"sendevent {d} 3 57 4294967295",
            f"sendevent {d} 3 47 1",
            f"sendevent {d} 3 57 4294967295",
            f"sendevent {d} 1 330 0",
            f"sendevent {d} 0 0 0",
        ]
    )
    assert cmd[4] == expected


def test_sendevent_gesture_interpolates_each_move_frame_in_order() -> None:
    # The default sweep is multi-frame (steps=8) so the platform sees motion and classifies the
    # gesture; the single-frame builder test above cannot catch an interpolation off-by-one. Slot 0
    # sweeps x 0→80, slot 1 holds at 100, over 4 evenly interpolated frames landing exactly on `end`.
    cmd = adb.sendevent_gesture_cmd(
        "U", "/dev/input/event1", ((0, 0), (100, 0)), ((80, 0), (100, 0)), steps=4
    )
    script = cmd[4]
    # 1 down frame + 4 move frames + 1 up frame = 6 SYN_REPORTs.
    assert script.count("sendevent /dev/input/event1 0 0 0") == 6
    xs = [
        ln.split()[-1]
        for ln in script.split(" ; ")
        if ln.startswith("sendevent /dev/input/event1 3 53")
    ]
    # Down (slot0=0, slot1=100), then per frame slot0 at 20/40/60/80 interleaved with slot1 at 100.
    assert xs == ["0", "100", "20", "100", "40", "100", "60", "100", "80", "100"]


def _root_touch_run(calls: list[list[str]]) -> Callable[[list[str]], str]:
    """A runner for a rooted device with a discoverable touchscreen: dump/id/getevent answered,
    every actuation shell recorded."""

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        if args[-2:] == ["id", "-u"]:
            return "0\n"
        if args[-2:] == ["wm", "size"]:
            return "Physical size: 1080x2400\n"
        if "displays" in args:
            return UNTURNED_DUMP  # the rotation read before a raw gesture (BE-0585)
        if "getevent" in args:
            return GETEVENT_LP
        calls.append(args)
        return ""

    return run


def test_pinch_drives_two_slot_sendevent_sweep_when_root() -> None:
    # BE-0232: a pinch on stable_refresh (frame [0,100][200,200] → centre (100,150), half=25) spreads
    # two contacts to scale*half about the centre, scaled into the 32767 raw range and swept as one
    # two-slot `sendevent` round-trip. Both slots go down; the final frame lands on the spread ends.
    calls: list[list[str]] = []
    AdbDriver("U", run=_root_touch_run(calls)).pinch({"id": "stable_refresh"}, 2.0)
    assert len(calls) == 1
    script = calls[0][4]
    assert calls[0][:4] == ["adb", "-s", "U", "shell"]
    # Down: slot 0 at raw x for pixel 75, slot 1 at raw x for pixel 125 (y raw 2048 for pixel 150).
    assert "sendevent /dev/input/event1 3 47 0 ; sendevent /dev/input/event1 3 57 200" in script
    assert "sendevent /dev/input/event1 3 53 2275" in script  # slot 0 start, pixel x=75
    assert "sendevent /dev/input/event1 3 53 3792" in script  # slot 1 start, pixel x=125
    # End of the sweep: the two contacts spread to pixel x=50 and x=150 (scale 2.0 about centre 100).
    assert script.rstrip().endswith("sendevent /dev/input/event1 0 0 0")
    assert "sendevent /dev/input/event1 3 53 1517" in script  # slot 0 end, pixel x=50
    assert "sendevent /dev/input/event1 3 53 4551" in script  # slot 1 end, pixel x=150


def test_rotate_drives_two_slot_sendevent_sweep_when_root() -> None:
    # BE-0232: the rotate arm has its own geometry closure, so drive it end-to-end (not just pinch).
    # A quarter turn about centre (100,150) sweeps the two contacts from (75,150)/(125,150) to
    # (100,125)/(100,175) — both ends collapse to the centre pixel x (raw 3034), split in y.
    calls: list[list[str]] = []
    AdbDriver("U", run=_root_touch_run(calls)).rotate({"id": "stable_refresh"}, math.pi / 2)
    assert len(calls) == 1
    script = calls[0][4]
    assert "sendevent /dev/input/event1 3 53 2275" in script  # slot 0 start, pixel x=75
    assert "sendevent /dev/input/event1 3 53 3792" in script  # slot 1 start, pixel x=125
    # End of the sweep: both contacts on the centre's raw x, split above/below in raw y.
    assert "sendevent /dev/input/event1 3 54 1707" in script  # slot 0 end, pixel y=125
    assert "sendevent /dev/input/event1 3 54 2389" in script  # slot 1 end, pixel y=175
    assert script.rstrip().endswith("sendevent /dev/input/event1 0 0 0")


def test_two_finger_gesture_fails_on_degenerate_frame() -> None:
    # A zero-size target frame collapses both contacts onto the centre (half=0) — a zero-travel
    # sequence the platform reads as a tap, not a gesture. Fail loudly with the real cause rather
    # than emitting a no-op that later times out on the mirrored value (BE-0232).
    zero_frame = (
        '<hierarchy><node class="android.view.View" bounds="[0,0][1080,2400]">'
        '<node resource-id="gest.zero" class="android.view.View" bounds="[100,100][100,100]" />'
        "</node></hierarchy>"
    )

    def run(args: list[str]) -> str:
        if "dump" in args:
            return zero_frame
        if args[-2:] == ["id", "-u"]:
            return "0\n"
        if args[-2:] == ["wm", "size"]:
            return "Physical size: 1080x2400\n"
        if "displays" in args:
            return UNTURNED_DUMP  # the rotation read before a raw gesture (BE-0585)
        if "getevent" in args:
            return GETEVENT_LP
        raise AssertionError(f"no actuation should run on a degenerate frame: {args}")

    with pytest.raises(base.UnsupportedAction):
        AdbDriver("U", run=run).pinch({"id": "gest.zero"}, 2.0)


def test_pinch_and_rotate_require_root_no_fallback() -> None:
    # A two-finger gesture cannot be approximated single-touch, so a non-rooted device fails loudly
    # (unlike the double-tap's `input tap` fallback) rather than emitting a degraded gesture (BE-0232).
    def not_root(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        if args[-2:] == ["id", "-u"]:
            return "2000\n"  # a normal shell user, not root
        raise AssertionError(f"no actuation should run on a non-rooted device: {args}")

    driver = AdbDriver("U", run=not_root)
    with pytest.raises(base.UnsupportedAction, match="root"):
        driver.pinch({"id": "stable_refresh"}, 2.0)
    with pytest.raises(base.UnsupportedAction, match="root"):
        driver.rotate({"id": "stable_refresh"}, 1.0)


def _server_run(calls: list[list[str]], *, root: bool) -> Callable[[list[str]], str]:
    """A runner whose device is rooted or not, recording every actuation shell."""

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        if args[-2:] == ["id", "-u"]:
            return "0\n" if root else "2000\n"
        if args[-2:] == ["wm", "size"]:
            return "Physical size: 1080x2400\n"
        if "displays" in args:
            return UNTURNED_DUMP  # the rotation read before a raw gesture (BE-0585)
        if "getevent" in args:
            return GETEVENT_LP
        calls.append(args)
        return ""

    return run


def test_pinch_goes_through_the_resident_server_without_root() -> None:
    # The unrooted route: the server injects both paths, so no shell actuation and no root probe gate.
    calls: list[list[str]] = []
    sent: list[object] = []
    driver = AdbDriver(
        "U",
        run=_server_run(calls, root=False),
        gesture_on_device=lambda start, end: sent.append((start, end)),
    )
    driver.pinch({"id": "stable_refresh"}, 2.0)
    # Centre (100,150), half 25: contacts start at x=75/125 and spread to x=50/150 — tree pixels.
    assert sent == [(((75.0, 150.0), (125.0, 150.0)), ((50.0, 150.0), (150.0, 150.0)))]
    assert calls == []
    (record,) = driver.drain_actuations().records
    assert record.via == "resident" and record.accepted is True
    assert record.points == ((100.0, 150.0),) and record.scale == 2.0


def test_rotate_goes_through_the_resident_server_without_root() -> None:
    sent: list[tuple[tuple[base.Point, base.Point], tuple[base.Point, base.Point]]] = []
    driver = AdbDriver(
        "U",
        run=_server_run([], root=False),
        gesture_on_device=lambda start, end: sent.append((start, end)),
    )
    driver.rotate({"id": "stable_refresh"}, math.pi / 2)
    ((start, end),) = sent
    assert start == ((75.0, 150.0), (125.0, 150.0))
    assert [c for p in end for c in p] == pytest.approx([100.0, 125.0, 100.0, 175.0])


def test_an_older_server_falls_back_to_sendevent_on_a_rooted_device_once() -> None:
    # A 404 means nothing was injected, so the sweep may follow — and the endpoint is not asked again.
    calls: list[list[str]] = []
    asked: list[int] = []

    def old_server(start: object, end: object) -> None:
        asked.append(1)
        raise AdbActUnsupported("resident server has no /gesture endpoint (HTTP 404)")

    driver = AdbDriver("U", run=_server_run(calls, root=True), gesture_on_device=old_server)
    driver.pinch({"id": "stable_refresh"}, 2.0)
    driver.rotate({"id": "stable_refresh"}, 1.0)
    assert asked == [1]
    assert len(calls) == 2 and all("sendevent" in c[4] for c in calls)
    first, second, third = driver.drain_actuations().records
    assert (first.via, first.accepted) == ("resident", False)
    assert second.via == "coordinate" and third.via == "coordinate"


def test_an_older_server_on_an_unrooted_device_names_both_preconditions() -> None:
    def old_server(start: object, end: object) -> None:
        raise AdbActUnsupported("resident server has no /gesture endpoint (HTTP 404)")

    driver = AdbDriver("U", run=_server_run([], root=False), gesture_on_device=old_server)
    with pytest.raises(
        base.UnsupportedAction, match=r"resident UI Automator server.*rooted device"
    ):
        driver.pinch({"id": "stable_refresh"}, 2.0)


def test_a_rejected_server_gesture_fails_the_step_without_a_second_gesture() -> None:
    # A rejection may follow fingers that already landed, so the sweep must not go on top of it.
    calls: list[list[str]] = []

    def rejecting(start: object, end: object) -> None:
        raise AdbGestureRejected("resident gesture returned HTTP 500: gesture rejected")

    driver = AdbDriver("U", run=_server_run(calls, root=True), gesture_on_device=rejecting)
    with pytest.raises(base.UnsupportedAction, match="failed on the resident server"):
        driver.pinch({"id": "stable_refresh"}, 2.0)
    assert calls == []
    (record,) = driver.drain_actuations().records
    assert record.accepted is False
    # Part of the gesture may have landed, so the pre-gesture tree is no longer trusted.
    assert driver._settled_key is None


def test_an_unreachable_server_falls_back_to_sendevent_and_asks_again_next_time() -> None:
    # Nothing left the host, so the sweep is safe — and the channel is not latched off for the lease.
    calls: list[list[str]] = []
    asked: list[int] = []

    def unreachable(start: object, end: object) -> None:
        asked.append(1)
        raise AdbResidentError("resident gesture unreachable on port 1: refused")

    driver = AdbDriver("U", run=_server_run(calls, root=True), gesture_on_device=unreachable)
    driver.pinch({"id": "stable_refresh"}, 2.0)
    driver.pinch({"id": "stable_refresh"}, 2.0)
    assert asked == [1, 1]
    assert len(calls) == 2 and all("sendevent" in c[4] for c in calls)


def test_a_channel_lost_during_the_resolve_is_not_sent_the_gesture() -> None:
    # The read inside the resolve loses the resident channel and latches it off; the gesture must
    # see that latch rather than POST to a connection the driver just tore down.
    calls: list[list[str]] = []
    asked: list[int] = []

    def dead_fetch(since: float | None) -> HierarchyRead:
        raise AdbResidentError("channel down")

    driver = AdbDriver(
        "U",
        run=_server_run(calls, root=True),
        fetch_hierarchy=dead_fetch,
        gesture_on_device=lambda start, end: asked.append(1),
    )
    driver.pinch({"id": "stable_refresh"}, 2.0)
    assert asked == []
    assert len(calls) == 1 and "sendevent" in calls[0][4]


def test_a_lost_server_reply_is_taken_as_landed() -> None:
    calls: list[list[str]] = []

    def lost(start: object, end: object) -> None:
        raise AdbActUncertain("resident gesture was sent but its reply was lost")

    driver = AdbDriver("U", run=_server_run(calls, root=True), gesture_on_device=lost)
    driver.pinch({"id": "stable_refresh"}, 2.0)
    assert calls == []
    (record,) = driver.drain_actuations().records
    assert record.via == "resident" and record.accepted is None


def test_pinch_fails_when_no_touch_node_even_if_root() -> None:
    # Rooted but no touchscreen node in `getevent` → nothing to drive the two contacts on, so fail
    # loudly rather than silently no-op (there is no single-touch fallback for a gesture).
    def no_node(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        if args[-2:] == ["id", "-u"]:
            return "0\n"
        if args[-2:] == ["wm", "size"]:
            return "Physical size: 1080x2400\n"
        if "displays" in args:
            return UNTURNED_DUMP  # the rotation read before a raw gesture (BE-0585)
        if "getevent" in args:
            return 'add device 1: /dev/input/event0\n  name: "gpio-keys"\n    KEY (0001): 0072\n'
        raise AssertionError(f"no actuation should run without a touch node: {args}")

    with pytest.raises(base.UnsupportedAction):
        AdbDriver("U", run=no_node).pinch({"id": "stable_refresh"}, 2.0)


def test_select_option_unsupported() -> None:
    # <select> is a web control with no Android-native counterpart, so the backend refuses (BE-0191).
    driver = AdbDriver("U", run=lambda a: FIXTURE)
    with pytest.raises(base.UnsupportedAction):
        driver.select_option({"id": "nav.theme-picker"}, "midnight")


def test_screenshot_writes_capture_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_capture(cmd: list[str], path: str) -> None:
        captured.append(cmd)
        with Path(path).open("wb") as f:
            f.write(b"PNG")

    monkeypatch.setattr(adb.Env, "_run_capture", staticmethod(fake_capture))
    out = tmp_path / "shot.png"
    AdbDriver("U", run=lambda a: "").screenshot(str(out))
    assert out.read_bytes() == b"PNG"
    assert captured == [["adb", "-s", "U", "exec-out", "screencap", "-p"]]


def test_background_screenshot_goes_through_the_same_capture_seam(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The deferred shot (BE-0407 Unit 2) must be the *same* capture, only joined later: it routes
    # through `screenshot`, so the binary seam a test patches stays the one path pixels take.
    gate = threading.Event()
    captured: list[list[str]] = []

    def fake_capture(cmd: list[str], path: str) -> None:
        gate.wait(timeout=5)
        captured.append(cmd)
        Path(path).write_bytes(b"PNG")

    monkeypatch.setattr(adb.Env, "_run_capture", staticmethod(fake_capture))
    out = tmp_path / "shot.png"
    join = AdbDriver("U", run=lambda a: "").screenshot_in_background(str(out))
    assert not out.exists()  # the caller was handed a join, not a completed capture

    gate.set()
    join()
    assert out.read_bytes() == b"PNG"
    assert captured == [["adb", "-s", "U", "exec-out", "screencap", "-p"]]


def test_a_failed_background_screenshot_surfaces_at_the_join(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The failure crosses the thread boundary unchanged, so a caller's error handling is the same as
    # it would be for the synchronous shot — the thread must not swallow it into a silent evidence gap.
    def fake_capture(cmd: list[str], path: str) -> None:
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(adb.Env, "_run_capture", staticmethod(fake_capture))
    join = AdbDriver("U", run=lambda a: "").screenshot_in_background(str(tmp_path / "shot.png"))
    with pytest.raises(subprocess.CalledProcessError):
        join()


def test_parse_hierarchy_malformed_xml_is_empty() -> None:
    # A truncated/garbled <hierarchy> is treated as a transient bad dump, not a crash.
    assert parse_hierarchy("<hierarchy><node bounds=</hierarchy>") == []


def test_bounds_with_no_attribute_defaults_silently(caplog: pytest.LogCaptureFixture) -> None:
    # A node genuinely carrying no `bounds` attribute is not a fault — this is the expected shape of,
    # e.g., a root container — so it defaults to the origin frame with no warning.
    no_bounds = FIXTURE.replace(' bounds="[0,100][200,200]"', "")
    with caplog.at_level(logging.WARNING):
        els = parse_hierarchy(no_bounds)
    assert _by_id(els, "stable_refresh")["frame"] == (0.0, 0.0, 0.0, 0.0)
    assert caplog.records == []


def test_bounds_with_a_malformed_attribute_warns_rather_than_defaulting_silently(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # An attribute present but unparseable is a different case: not "this node has no bounds" but
    # "something in the dump did not look like UI Automator's own format" — that must be loud, not
    # indistinguishable from the expected-default case above.
    malformed = FIXTURE.replace('bounds="[0,100][200,200]"', 'bounds="not-a-bounds-string"')
    with caplog.at_level(logging.WARNING):
        els = parse_hierarchy(malformed)
    assert _by_id(els, "stable_refresh")["frame"] == (0.0, 0.0, 0.0, 0.0)
    assert any("did not match the expected format" in r.message for r in caplog.records)


def test_bounds_malformed_on_many_nodes_warns_once_per_parse_not_once_per_node(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A dump with many malformed-bounds nodes must not flood the log once per node: `_settle`'s poll
    # can issue up to ~80 reads in a single call, so a per-node warning would multiply into thousands
    # of lines. One summary line per parse, naming the count, replaces that.
    malformed = FIXTURE.replace('bounds="[0,100][200,200]"', 'bounds="bad"').replace(
        'bounds="[0,200][200,300]"', 'bounds="also-bad"'
    )
    with caplog.at_level(logging.WARNING):
        parse_hierarchy(malformed)
    warnings = [r for r in caplog.records if "did not match the expected format" in r.message]
    assert len(warnings) == 1
    assert "2 node(s)" in warnings[0].message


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


def test_parse_touch_device_picks_lowest_numbered_touch_node() -> None:
    # The emulator exposes many identical multi-touch nodes; only the lowest-numbered eventN reaches
    # the display, so that one is chosen (event1, not the first-listed event11) with its axis maxima.
    dev = adb.parse_touch_device(GETEVENT_LP)
    assert dev == adb.TouchDevice(path="/dev/input/event1", max_x=32767, max_y=32767)


def test_parse_touch_device_none_without_position_axes() -> None:
    # A node with no ABS_MT_POSITION axes is not a touchscreen — nothing to drive, so None (the
    # driver then falls back to `input tap`).
    only_keys = 'add device 1: /dev/input/event0\n  name: "gpio-keys"\n    KEY (0001): 0072\n'
    assert adb.parse_touch_device(only_keys) is None


def test_scale_to_touch_is_proportional_per_axis() -> None:
    # Screen pixels → the device's raw range, proportionally on each axis independently.
    dev = adb.TouchDevice(path="/dev/input/event1", max_x=32767, max_y=32767)
    assert adb.scale_to_touch((540.0, 1200.0), (1080.0, 2400.0), dev) == (16384, 16384)
    assert adb.scale_to_touch((0.0, 0.0), (1080.0, 2400.0), dev) == (0, 0)
    # A point resolved just outside the screen extent is clamped into the device's raw range.
    assert adb.scale_to_touch((1200.0, -10.0), (1080.0, 2400.0), dev) == (32767, 0)


def test_sendevent_double_tap_cmd_is_two_protocol_b_contacts() -> None:
    # Two down/up contacts at the same point, each a protocol-B slot-0 sequence, chained into one
    # `adb shell` round-trip so no JVM start sits between them (BE-0208).
    cmd = adb.sendevent_double_tap_cmd("U", "/dev/input/event1", 3034, 2048)
    assert cmd[:4] == ["adb", "-s", "U", "shell"]
    script = cmd[4]
    d = "/dev/input/event1"
    one_tap = (
        f"sendevent {d} 3 47 0 ; sendevent {d} 3 57 {{tid}} ; "
        f"sendevent {d} 3 53 3034 ; sendevent {d} 3 54 2048 ; "
        f"sendevent {d} 1 330 1 ; sendevent {d} 3 58 50 ; sendevent {d} 0 0 0 ; "
        f"sendevent {d} 3 57 4294967295 ; sendevent {d} 1 330 0 ; sendevent {d} 0 0 0"
    )
    assert script == one_tap.format(tid=100) + " ; " + one_tap.format(tid=101)


def test_double_tap_uses_sendevent_when_root() -> None:
    # BE-0208: on a rooted device with a discoverable touchscreen, a double-tap is a raw `sendevent`
    # sequence — `input tap` starts a JVM per tap, overrunning the double-tap window even chained.
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        if args[-2:] == ["id", "-u"]:
            return "0\n"
        if args[-2:] == ["wm", "size"]:
            return "Physical size: 1080x2400\n"
        if "displays" in args:
            return UNTURNED_DUMP  # the rotation read before a raw gesture (BE-0585)
        if "getevent" in args:
            return GETEVENT_LP
        calls.append(args)
        return ""

    AdbDriver("U", run=run).double_tap({"id": "stable_refresh"})
    # centre (100,150) on the 1080x2400 FIXTURE screen → raw (3034, 2048) in the 32767 range.
    assert len(calls) == 1
    assert calls[0][:4] == ["adb", "-s", "U", "shell"]
    assert "sendevent /dev/input/event1 3 53 3034" in calls[0][4]
    assert "sendevent /dev/input/event1 3 54 2048" in calls[0][4]


@pytest.mark.parametrize("tree_h", [1200, 4800], ids=["shorter-tree", "taller-tree"])
def test_sendevent_scales_against_the_display_not_the_tree_extent(tree_h: int) -> None:
    # A window that stops above the nav bar (shorter) or a lazy list buffering rows off screen
    # (taller) makes the a11y tree's extent differ from the 1080x2400 display; the raw range spans
    # the display, so centre y=150 must map to raw 2048 either way, for the double tap and the pinch.
    tree = FIXTURE.replace("[0,0][1080,2400]", f"[0,0][1080,{tree_h}]", 1)
    assert tree != FIXTURE
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return tree
        if args[-2:] == ["id", "-u"]:
            return "0\n"
        if args[-2:] == ["wm", "size"]:
            return "Physical size: 1080x2400\n"
        if "displays" in args:
            return UNTURNED_DUMP
        if "getevent" in args:
            return GETEVENT_LP
        calls.append(args)
        return ""

    driver = AdbDriver("U", run=run)
    driver.double_tap({"id": "stable_refresh"})
    assert "sendevent /dev/input/event1 3 54 2048" in calls[0][4]
    assert "sendevent /dev/input/event1 3 53 3034" in calls[0][4]
    calls.clear()
    driver.pinch({"id": "stable_refresh"}, 2.0)
    assert "sendevent /dev/input/event1 3 53 2275" in calls[0][4]  # slot 0 start, pixel x=75
    assert "sendevent /dev/input/event1 3 54 2048" in calls[0][4]  # y=150 on the 2400 display


def test_sendevent_ignores_a_viewport_cached_while_rotated() -> None:
    # An app that turns the display itself never drops the cached viewport, which has the rotation
    # swap baked in; the raw touch axes stay natural, so a double tap back at rotation 0 must still
    # scale against the unswapped 1080x2400, not the stale (2400, 1080).
    rotation = ["mCurrentRotation=ROTATION_90\n"]
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        if args[-2:] == ["id", "-u"]:
            return "0\n"
        if args[-2:] == ["wm", "size"]:
            return "Physical size: 1080x2400\n"
        if "displays" in args:
            return UNTURNED_DUMP.replace("mCurrentRotation=ROTATION_0\n", rotation[0])
        if "getevent" in args:
            return GETEVENT_LP
        calls.append(args)
        return ""

    driver = AdbDriver("U", run=run)
    assert driver.viewport() == (2400.0, 1080.0)  # cached while rotated
    rotation[0] = "mCurrentRotation=ROTATION_0\n"
    driver.double_tap({"id": "stable_refresh"})
    assert "sendevent /dev/input/event1 3 53 3034" in calls[0][4]
    assert "sendevent /dev/input/event1 3 54 2048" in calls[0][4]


def test_double_tap_falls_back_to_input_tap_when_not_root() -> None:
    # Without root, `/dev/input` is not writable, so a non-rooted device keeps the `input tap ; input
    # tap` behaviour (BE-0210) — the sendevent path never regresses it. Both taps in one round-trip.
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        if args[-2:] == ["id", "-u"]:
            return "2000\n"  # a normal shell user, not root
        calls.append(args)
        return ""

    AdbDriver("U", run=run).double_tap({"id": "stable_refresh"})
    # Not root → no getevent probe, straight to the `input tap` fallback.
    assert calls == [
        ["adb", "-s", "U", "shell", "input", "tap", "100", "150", ";", "input", "tap", "100", "150"]
    ]


def test_back_sends_keycode_back() -> None:
    # Android's true system back is a key event, not a tap on an on-screen "back" element — the
    # gap BE-0210 closes (a tap on the iOS OS BackButton has no Android peer). No dump: `back` is a
    # pure keyevent that never resolves a selector.
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        return ""

    AdbDriver("U", run=run).back()
    assert calls == [["adb", "-s", "U", "shell", "input", "keyevent", "4"]]  # KEYCODE_BACK


def test_long_press_is_a_zero_length_swipe_with_duration() -> None:
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return FIXTURE
        calls.append(args)
        return ""

    AdbDriver("U", run=run).long_press({"id": "stable_refresh"}, 1.5)
    # centre (100,150) held for 1500ms via a same-point swipe.
    assert calls == [
        ["adb", "-s", "U", "shell", "input", "swipe", "100", "150", "100", "150", "1500"]
    ]


# A 1080x2400 screen whose `target` sits off the current viewport; a scroll brings it into the tree.
_OFFSCREEN = (
    "<hierarchy><node class='android.widget.FrameLayout' bounds='[0,0][1080,2400]'>"
    "<node resource-id='top' class='android.widget.View' bounds='[0,0][1080,100]' />"
    "</node></hierarchy>"
)
_ONSCREEN = (
    "<hierarchy><node class='android.widget.FrameLayout' bounds='[0,0][1080,2400]'>"
    "<node resource-id='top' class='android.widget.View' bounds='[0,0][1080,100]' />"
    "<node resource-id='target' class='android.widget.Button' bounds='[0,200][200,300]' />"
    "</node></hierarchy>"
)


def test_scroll_into_view_scrolls_then_resolves() -> None:
    # BE-0210: a selector that resolves to nothing in the current viewport triggers a bounded
    # scroll-and-re-query, not an immediate failure — a condition wait (no fixed sleep). tap() must
    # swipe (default: up, revealing content below), re-query, then tap the now-resolved centre.
    scrolled = {"done": False}
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        if "dump" in args:
            return _ONSCREEN if scrolled["done"] else _OFFSCREEN
        if "swipe" in args:
            scrolled["done"] = True
        calls.append(args)
        return ""

    driver = AdbDriver("U", run=run)
    driver._RESOLVE_TIMEOUT_S = (
        0  # the initial (no-scroll) resolve fails fast; scrolling takes over
    )
    driver.tap({"id": "target"})

    kinds = [a[5] for a in calls]  # the `input` subcommand of each shell call (a[4] is "input")
    assert kinds == ["swipe", "tap"]  # scrolled once (up), then tapped
    assert calls[0][6:10] == ["540", "1680", "540", "720"]  # up-swipe: 0.7h→0.3h at screen centre x
    assert calls[1][6:8] == ["100", "250"]  # centre of target (0,200,200,100)


def test_scroll_into_view_fails_deterministically_after_bounded_scrolls() -> None:
    # A selector that never appears still fails — bounded by a retry count, not an unbounded scroll.
    swipes = {"n": 0}

    def run(args: list[str]) -> str:
        if "dump" in args:
            return _OFFSCREEN  # target never renders, however far we scroll
        if "swipe" in args:
            swipes["n"] += 1
        return ""

    driver = AdbDriver("U", run=run)
    driver._RESOLVE_TIMEOUT_S = 0
    with pytest.raises(base.ElementNotFound):
        driver.tap({"id": "target"})
    assert swipes["n"] == AdbDriver._SCROLL_RETRIES  # bounded, then deterministic failure


def test_scroll_into_view_still_fails_fast_on_ambiguity() -> None:
    # Determinism first: if a scroll reveals *two* matches, the tap fails immediately with
    # AmbiguousSelector (never taps the first) — only not-found triggers a scroll, so ambiguity
    # is not caught by the retry loop and no further scroll happens.
    ambiguous = (
        "<hierarchy><node class='android.widget.FrameLayout' bounds='[0,0][1080,2400]'>"
        "<node resource-id='target' class='android.widget.Button' bounds='[0,200][200,300]' />"
        "<node resource-id='target' class='android.widget.Button' bounds='[0,400][200,500]' />"
        "</node></hierarchy>"
    )
    swipes = {"n": 0}

    def run(args: list[str]) -> str:
        if "dump" in args:
            return ambiguous if swipes["n"] else _OFFSCREEN
        if "swipe" in args:
            swipes["n"] += 1
        return ""

    driver = AdbDriver("U", run=run)
    driver._RESOLVE_TIMEOUT_S = 0
    with pytest.raises(base.AmbiguousSelector):
        driver.tap({"id": "target"})
    assert swipes["n"] == 1  # scrolled once, hit ambiguity, stopped — did not keep scrolling


def test_scroll_on_empty_tree_fails_loudly_without_bogus_swipes() -> None:
    # A genuinely empty tree has no screen extent to swipe across; rather than issue zero-length
    # (no-op) swipes and then fail with a misleading "not found after scroll", it fails loudly with
    # the real cause and issues no swipe.
    swipes = {"n": 0}

    def run(args: list[str]) -> str:
        if "dump" in args:
            return NULL_ROOT  # empty tree, always
        if "swipe" in args:
            swipes["n"] += 1
        return ""

    driver = AdbDriver("U", run=run)
    driver._RESOLVE_TIMEOUT_S = 0
    with pytest.raises(base.ElementNotFound, match="empty"):
        driver.tap({"id": "target"})
    assert swipes["n"] == 0  # no bogus (0,0) swipe issued


# A tree with the same ids but shifted frames (mid-animation), then it settles.
ANIMATING = FIXTURE.replace("[0,100][200,200]", "[0,110][200,210]")


def _moved(y: int) -> str:
    """FIXTURE with stable_refresh shifted to y — a distinct frame for an animation step."""
    return FIXTURE.replace("[0,100][200,200]", f"[0,{y}][200,{y + 100}]")


class _Clock:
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


@pytest.fixture(autouse=True)
def _no_real_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every settle, catch-up, and not-found wait in this file on a fake clock.

    The driver bounds those waits by wall clock (`_SETTLE_DEADLINE_S`, `_READ_LAG_S`,
    `_RESOLVE_TIMEOUT_S`), so a test whose scripted tree never settles would otherwise sleep the
    whole budget for real. The loops still run to the same deadline; only the sleeping is
    skipped. A test that reads the clock installs its own `_Clock` over this one.
    """
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    monkeypatch.setattr(coordinate_tree, "time", clock)


def test_settle_polls_until_frames_stabilize() -> None:
    # cache FIXTURE → _settle sees ANIMATING (frames moved) → polls → stable.
    run, _ = _scripted([FIXTURE, ANIMATING, ANIMATING])
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    driver._SETTLE_POLL_S = 0
    driver.query()  # populate the stable-key cache with FIXTURE
    tree = driver._settle()
    assert len(tree) == FIXTURE_ELEMENT_COUNT


def test_settle_keeps_polling_past_the_old_count_until_frames_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # BE-0245: the settle window is bounded by wall-clock, not a fixed read count, so a fast read (the
    # resident channel, ~0.1s) still spans a real fling. A frame that moves for MORE reads than the
    # old 3-poll cap, then rests, must settle on the RESTING frame — the old count-bound would have
    # returned a still-moving frame (the 4th read) and tapped a stale coordinate.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    # cache baseline, then move for 5 reads (past the old cap of 3) before two equal resting reads.
    run, _ = _scripted([FIXTURE, _moved(110), _moved(130), _moved(150), _moved(165), _moved(170), _moved(170)])  # fmt: skip
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    driver._SETTLE_POLL_S = 0.1
    driver._SETTLE_DEADLINE_S = 2.0
    driver.query()  # cache FIXTURE (resting y=100 baseline)
    tree = driver._settle()
    # Settled on the resting frame (y=170), not any moving frame — proves it polled past the old cap.
    assert _by_id(tree, "stable_refresh")["frame"] == (0.0, 170.0, 200.0, 100.0)
    assert clock.t < driver._SETTLE_DEADLINE_S  # returned on stability, before the deadline


def test_settle_gives_up_at_the_wall_clock_deadline_when_never_stable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A screen that never stops moving must not spin forever: the poll is bounded by a wall-clock
    # deadline (independent of read cost), after which _settle returns the latest tree.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    reads = [0]

    def run(args: list[str]) -> str:
        if "dump" in args:
            reads[0] += 1
            return _moved(100 + reads[0] * 5)  # every read is a new frame — never settles
        return ""

    driver = AdbDriver("U", run=run)
    driver._SETTLE_POLL_S = 0.1
    driver._SETTLE_DEADLINE_S = 0.5
    driver.query()  # cache the first frame
    before = reads[0]
    driver._settle()
    # Bounded by the deadline: ~0.5s / 0.1s poll ⇒ a handful of extra reads, then it stops.
    assert clock.t >= driver._SETTLE_DEADLINE_S
    assert 3 < (reads[0] - before) <= 8  # more than the old 3-poll cap, but bounded by wall-clock


def test_settle_does_not_trust_a_coincidental_match_with_no_catchup_pending() -> None:
    # The `gestures` flake, reproduced directly: with no gesture pending, `_last_stable_key` is just
    # whatever the most recent `query()` happened to see — a `wait`'s own poll, a bare `assert` — never
    # itself proved to be a rest state. Here two such reads (mimicking a `wait` then an `assert`) land
    # on the same transient ANIMATING frame by pure coincidence (no catch-up barrier involved at all),
    # and `_settle`'s own fresh read lands on it a third time — under the old "trust a bare match
    # against `_last_stable_key`" logic this alone would be indistinguishable from a real two-consecutive
    # -reads proof and return immediately. It must not: the true rest frame is FIXTURE, one poll further.
    run, calls = _scripted([ANIMATING, ANIMATING, ANIMATING, FIXTURE, FIXTURE])
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    driver._SETTLE_POLL_S = 0
    driver.query()  # a `wait`-like read: lands on the transient ANIMATING frame
    driver.query()  # an `assert`-like read: coincidentally the same frame — no gesture pending
    assert driver._catchup is None  # nothing armed; the match above is pure coincidence
    tree = driver._settle()
    # Settled on the true rest frame (FIXTURE), not the coincidentally-repeated transient one —
    # proves `_settle` polled past it rather than trusting the bare match.
    assert _by_id(tree, "stable_refresh")["frame"] == (0.0, 100.0, 200.0, 100.0)
    assert calls[0] == 5  # the 2 external reads, _settle's own fresh read, then 2 more to converge


def test_settle_fast_path_trusts_a_key_it_proved_itself() -> None:
    # The counterpart to the regression above: once `_settle` has itself proved a key stable via two
    # consecutive equal reads, a later call whose fresh read matches that same key is trusted at once —
    # the fast path is not disabled outright, only gated on real proof.
    run, calls = _scripted([FIXTURE, FIXTURE, FIXTURE])
    driver = AdbDriver("U", run=run)  # type: ignore[arg-type]
    driver._SETTLE_POLL_S = 0
    driver.query()  # cache FIXTURE
    driver._settle()  # first call: no catchup, no prior _settled_key ⇒ polls once, proves FIXTURE
    assert driver._settled_key is not None
    before = calls[0]
    driver._settle()  # second call: fresh read matches the now-proven key ⇒ trusted, no poll
    assert calls[0] == before + 1  # exactly one fresh read, no extra polling reads


def test_settled_key_resets_when_the_poll_never_converges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A tree that never stops moving must not leave behind a "proven" key either — the poll gave up
    # without ever seeing two consecutive reads agree, so a later bare match against wherever it landed
    # is exactly the coincidence the fix above guards against.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    reads = [0]

    def run(args: list[str]) -> str:
        if "dump" in args:
            reads[0] += 1
            return _moved(100 + reads[0] * 5)  # every read is a new frame — never settles
        return ""

    driver = AdbDriver("U", run=run)
    driver._SETTLE_POLL_S = 0.1
    driver._SETTLE_DEADLINE_S = 0.5
    driver.query()
    driver._settle()
    assert driver._settled_key is None


def test_catchup_dwell_close_sets_the_settled_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `_advance_catchup`'s projection-dwell closing a barrier is itself a two-observations-apart proof
    # of rest, so it earns `_settle`'s fast path exactly like `_settle`'s own poll would (this is what
    # keeps `test_reads_the_runner_already_takes_close_the_barrier_for_free` free of extra polling)
    # (BE-0351).
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, _ = _capturing_run([FIXTURE, _scrolled(_SCROLLED_BY)])
    driver = AdbDriver("U", run=run)
    driver.query()
    driver.swipe((10, 300), (10, 100))
    driver.query()  # starts the dwell
    clock.sleep(AdbDriver._CATCHUP_DWELL_S + 0.1)
    driver.query()  # dwell satisfied: closes the barrier
    assert driver._catchup is None
    assert driver._settled_key is not None  # dwell-close proved rest


def test_catchup_mark_postdate_close_does_not_set_the_settled_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A mark-postdate close (the resident channel) proves only order — this read is not stale relative
    # to the gesture — never rest: a still-moving fling can keep publishing well past the first read
    # that postdates the actuation mark. Crediting it as "proven" here would resurrect the `gestures`
    # flake on the resident channel specifically, which is the path the real regression ran on.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver, _ = _resident_driver(
        reads=[(FIXTURE, 1000.0), (FIXTURE, 1000.0), (FIXTURE, 1001.0)],
        clocks=[1000.0],
    )
    driver.query()  # the pre-gesture resolve read (event mark 1000)
    driver.swipe((10, 300), (10, 100))  # takes the mark 1000 and arms the barrier
    driver.query()  # a post-gesture read carrying the same mark 1000 — still stale
    assert driver._catchup is not None
    driver.query()  # mark 1001 postdates the actuation → caught up, on the mark alone
    assert driver._catchup is None
    assert driver._settled_key is None  # order proved, rest was not


def test_settle_defaults_bound_by_wall_clock_not_read_count() -> None:
    # BE-0245: the class pins a wall-clock deadline and a small non-zero poll interval. The interval
    # is no longer 0 (BE-0234's "the slow read paces the loop") because the resident channel's fast
    # read no longer does — the deadline is what bounds the settle window now.
    assert AdbDriver._SETTLE_DEADLINE_S > 0
    assert AdbDriver._SETTLE_POLL_S > 0


# --- the read-lag catch-up barrier: a pan the tree has not published yet ---
#
# Reproduces `smoke (adb)`'s intermittent `gestures` failure, from the numbers its own run artifacts
# recorded: the second `swipe` scrolled the Log form 73px, and every read for the next 1.2s still
# described the pre-swipe screen — so `long_press` was aimed 10px below the target's real bottom edge,
# pressed the gap, and the mirrored value stayed `idle`. The screenshots for those steps are pixel-
# identical, which is what rules out "the value landed late" and pins it on the coordinate.
_SCROLLED_BY = -73  # the residual pan the tree withheld, in device pixels


def _scrolled(dy: int) -> str:
    """FIXTURE with every leaf shifted by `dy` — the whole content scrolled, tree fully caught up."""

    def shift(m: re.Match[str]) -> str:
        x1, y1, x2, y2 = (int(g) for g in m.groups())
        if (x1, y1, x2, y2) == (0, 0, 1080, 2400):
            return m.group(0)  # the root frame is the screen, not scrolled content
        return f'bounds="[{x1},{y1 + dy}][{x2},{y2 + dy}]"'

    return re.sub(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', shift, FIXTURE)


# The tree mid-catch-up: Android republishes node bounds one node at a time, so the first read that
# differs from the pre-pan projection can still carry most of the old frames. `_moved` shifts only
# `stable_refresh`, which is exactly that shape (the failing run's own post-press read looked like it).
_TORN = _moved(100 + _SCROLLED_BY)


_LONG_PRESS_MS = "700"  # `long_press(..., 0.7)` → `round(duration * 1000)`


def _long_press_target(run_calls: list[list[str]]) -> tuple[float, float]:
    """The (x, y) the long press was actually aimed at, from the captured `input swipe`.

    Matched on the long press's own duration rather than by excluding the pan's, so the helper cannot
    silently start reporting a pan's endpoint if `swipe_cmd`'s default duration ever changes.
    """
    swipe = next(c for c in run_calls if "swipe" in c and c[-1] == _LONG_PRESS_MS)
    return float(swipe[-5]), float(swipe[-4])


def _capturing_run(dumps: list[str]) -> tuple[Callable[[list[str]], str], list[list[str]]]:
    """A `run` serving `dumps` in order (holding the last) and recording every command issued."""
    seq = list(dumps)
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        if "dump" in args:
            return seq.pop(0) if len(seq) > 1 else seq[0]
        return ""

    return run, calls


def test_long_press_waits_for_the_tree_to_catch_up_with_the_pan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The regression itself, end to end through the actuator: a pan moved the content, the next two
    # reads still describe the pre-pan screen, and only the third publishes the new frames. The press
    # must be aimed at the published centre. The stale reads agree with each other, so the
    # two-consecutive-equal-reads settle alone accepts them — this is what the catch-up wait adds.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, calls = _capturing_run([FIXTURE, FIXTURE, FIXTURE, _scrolled(_SCROLLED_BY)])
    driver = AdbDriver("U", run=run)
    driver.query()  # the tree the pan was aimed at
    driver.swipe((10, 300), (10, 100))
    driver.long_press({"id": "stable.submit"}, 0.7)
    # stable.submit is [0,200][200,300] before the pan, so [0,127][200,227] after: centre y 177, not
    # the stale 250 — which in the CI failure is the 10px that fell past the target's bottom edge.
    assert _long_press_target(calls) == (100.0, 177.0)


def test_settle_rides_out_the_torn_read_the_catch_up_passes_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Stopping at the first read that merely *differs* is not enough: that read can be the torn one,
    # still carrying the old frame for the element being resolved. The tear is held here for several
    # consecutive reads, so a two-equal-reads check inside the tear would agree with itself and return
    # `stable.submit` at its pre-pan y — only the dwell rides this out.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    torn_reads = [_TORN] * 4
    run, _ = _capturing_run([FIXTURE, FIXTURE, *torn_reads, _scrolled(_SCROLLED_BY)])
    driver = AdbDriver("U", run=run)
    driver.query()
    driver.swipe((10, 300), (10, 100))
    tree = driver._settle()
    assert _by_id(tree, "stable.submit")["frame"] == (0.0, 127.0, 200.0, 100.0)


def test_settled_query_is_the_settle_a_directional_swipe_anchors_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A directional `swipe` / `drag` is the one selector-addressed actuation whose target is resolved
    # above the driver: `_directional_endpoints` computes two coordinates and hands the driver those,
    # not the selector, so the driver's own `_settle` never sees the anchor. Reading through a bare
    # `query()` there anchored the second of two consecutive swipes on the first one's pre-pan frames
    # — the same lag the long-press regression above pins, reached by the one door the catch-up
    # barrier did not cover. `settled_query` is the seam that closes it, so it must wait the barrier
    # out exactly as `_settle` does rather than return the stale tree.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, _ = _capturing_run([FIXTURE, FIXTURE, FIXTURE, _scrolled(_SCROLLED_BY)])
    driver = AdbDriver("U", run=run)
    assert isinstance(driver, base.SettledReadProvider)
    driver.query()
    driver.swipe((10, 300), (10, 100))
    assert _by_id(driver.settled_query(), "stable.submit")["frame"] == (0.0, 127.0, 200.0, 100.0)


def test_reads_the_runner_already_takes_close_the_barrier_for_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The healthy path — and the passing re-run of the same CI job, where the tree published the pan
    # immediately. The runner's own reads between a pan and the next actuator (a `wait`, an `assert`, a
    # post-step capture) are spread over real time, so they satisfy the dwell themselves and the next
    # `_settle` has nothing pending: no extra reads, no wall-clock burned inside the actuator.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, _ = _capturing_run([FIXTURE, _scrolled(_SCROLLED_BY)])
    driver = AdbDriver("U", run=run)
    driver.query()
    driver.swipe((10, 300), (10, 100))
    driver.query()  # a post-step read that already sees the pan: starts the dwell
    clock.sleep(AdbDriver._CATCHUP_DWELL_S + 0.1)  # the gap to the next step
    driver.query()  # a `wait` / `assert` read: same projection, dwell satisfied
    assert driver._catchup is None
    spent = clock.t
    driver._settle()
    assert clock.t == spent  # the actuator itself never slept


def test_an_external_torn_read_does_not_close_the_barrier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A `wait` / `assert` / post-step read can land inside the ~0.37s tear the run artifacts recorded.
    # Closing the barrier there would hand the next actuator a partly-stale tree with no dwell left to
    # ride the tear out, and `_settle`'s two-equal-reads poll would accept it — the same failure this
    # fix exists to stop, reached by another door. So a torn read must leave the barrier open.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, calls = _capturing_run([FIXTURE, _TORN, _TORN, _scrolled(_SCROLLED_BY)])
    driver = AdbDriver("U", run=run)
    driver.query()
    driver.swipe((10, 300), (10, 100))
    driver.query()  # an intervening read that lands mid-tear
    assert driver._catchup is not None  # still open: differing is not the same as caught up
    driver.long_press({"id": "stable.submit"}, 0.7)
    assert _long_press_target(calls) == (100.0, 177.0)  # the whole tree, not the torn one


def test_a_degenerate_read_does_not_close_the_barrier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A mid-transition near-empty tree projects to `()`, which differs from every real projection. It
    # must not count as the pan being published, or the barrier is spent on a tree the read path is
    # itself still retrying and the actuator resolves against pre-pan frames. Two such reads spaced
    # past the dwell are what the dwell alone cannot reject — hence the explicit degenerate skip.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    empties = [NULL_ROOT] * 14  # enough to outlive the transient-empty retries on both reads
    run, calls = _capturing_run([FIXTURE, *empties, *([FIXTURE] * 12), _scrolled(_SCROLLED_BY)])
    driver = AdbDriver("U", run=run)
    driver._EMPTY_BACKOFF_S = 0
    driver.query()
    driver.swipe((10, 300), (10, 100))
    driver.query()  # a `wait` poll during the transition: degenerate
    clock.sleep(AdbDriver._CATCHUP_DWELL_S + 0.1)
    driver.query()  # the next poll, still degenerate — dwell satisfied, but on nothing real
    assert driver._catchup is not None
    driver.long_press({"id": "stable.submit"}, 0.7)
    assert _long_press_target(calls) == (100.0, 177.0)


def _resident_driver(
    reads: list[tuple[str, float | None]], clocks: list[float | None]
) -> tuple[AdbDriver, list[str]]:
    """A driver reading through the resident channel with read marks (BE-0332 Unit 3).

    `reads` are (xml, event-mark) pairs served one per read (the last held once exhausted); `clocks`
    are the device-clock values the pre-gesture mark capture (`GET /clock`) returns in order. The
    returned `events` list records each clock probe and each actuation in order, so a test can assert
    the mark is taken *before* the gesture fires.
    """
    read_seq = list(reads)
    clock_seq = list(clocks)
    events: list[str] = []

    def fetch(_since: float | None) -> HierarchyRead:
        xml, mark = read_seq.pop(0) if len(read_seq) > 1 else read_seq[0]
        return HierarchyRead(xml, mark)

    def clock() -> float | None:
        events.append("clock")
        return clock_seq.pop(0) if len(clock_seq) > 1 else clock_seq[0]

    def run(args: list[str]) -> str:
        if "input" in args:
            events.append("act")
        return ""

    return AdbDriver("U", run=run, fetch_hierarchy=fetch, fetch_clock=clock), events


def test_a_marked_read_closes_the_catch_up_the_instant_it_postdates_the_actuation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The heart of Unit 3. Every post-gesture read here is byte-identical to the pre-gesture one — a tap
    # that changed only a mirrored value moves no frame, so the projection never differs and the dump
    # path's dwell would wait out the whole budget. Only the device event mark advancing proves the
    # update was published: mark 1000 → 1000 is still stale, and 1001 postdates the actuation and is
    # caught up at once, with no dwell.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver, _ = _resident_driver(
        reads=[(FIXTURE, 1000.0), (FIXTURE, 1000.0), (FIXTURE, 1001.0)],
        clocks=[1000.0],
    )
    driver.query()  # the pre-gesture resolve read (event mark 1000)
    driver.swipe((10, 300), (10, 100))  # takes the mark 1000 and arms the barrier
    driver.query()  # a post-gesture read carrying the same mark 1000 — still stale
    assert driver._catchup is not None
    started = clock.t
    driver.query()  # mark 1001 postdates the actuation → caught up
    assert driver._catchup is None
    assert clock.t == started  # closed on the mark alone, no dwell spent


def test_a_marked_read_that_never_postdates_falls_through_at_the_budget(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The mark is a genuine condition wait, so the wall-clock budget becomes a ceiling it rarely reaches
    # (Unit 3). But if the device never publishes — every read keeps the stale mark — the ceiling still
    # bounds the wait and gives up loudly, exactly as the dump path does when a pan moved no frame.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver, _ = _resident_driver(reads=[(FIXTURE, 1000.0)], clocks=[1000.0])
    driver._READ_LAG_S = 0.5
    driver.query()
    driver.swipe((10, 300), (10, 100))
    with caplog.at_level(logging.WARNING, logger="bajutsu.adb.resident"):
        driver._settle()
    assert clock.t >= driver._READ_LAG_S  # the ceiling bounded the wait
    assert driver._catchup is None  # spent, so the next resolve does not pay it again
    assert "read lag" in caplog.text


def test_the_actuation_mark_is_taken_before_the_gesture_fires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The mark must anchor a "before the gesture" instant: taken after the actuation, a read the gesture
    # itself triggered could postdate it and release the barrier on a still-pre-gesture tree.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver, events = _resident_driver(reads=[(FIXTURE, 1000.0)], clocks=[1000.0])
    driver.query()
    driver.swipe((10, 300), (10, 100))
    assert events == ["clock", "act"]


def test_read_postdates_actuation_confirms_only_a_genuine_postdate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The predicate the `extract` settle poll consults (Unit 3): false until a read positively postdates
    # the gesture's device mark, then true, and reset false by the next actuation. It is a confirmation,
    # not "is the barrier quiet" — so a fresh driver reads false before any actuation at all.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver, _ = _resident_driver(
        reads=[(FIXTURE, 1000.0), (FIXTURE, 1000.0), (FIXTURE, 1001.0)],
        clocks=[1000.0],
    )
    driver.query()
    assert driver.read_postdates_actuation() is False  # nothing confirmed yet
    driver.swipe((10, 300), (10, 100))
    driver.query()  # stale mark
    assert driver.read_postdates_actuation() is False  # a gesture is waiting to publish
    driver.query()  # postdating mark
    assert driver.read_postdates_actuation() is True  # the device confirmed the order
    driver.back()  # a fresh actuation: the prior confirmation is now stale
    assert driver.read_postdates_actuation() is False


def test_read_postdates_actuation_stays_false_when_the_actuation_armed_no_mark_barrier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The regression the predicate must not have: `back` / `tap_point` resolve no target, so they arm no
    # catch-up and there is no device mark to postdate. The barrier being trivially "closed" must NOT
    # read as a confirmed order — otherwise a mutating `extract` step on one of these actuators would
    # bypass the Unit 1 wall-clock barrier it depends on. A later read must not flip it true either.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver, _ = _resident_driver(reads=[(FIXTURE, 1000.0), (FIXTURE, 2000.0)], clocks=[1000.0])
    driver.query()
    driver.back()
    assert driver._catchup is None  # nothing armed
    driver.query()  # even a read whose mark advances must not confirm an order never anchored
    assert driver.read_postdates_actuation() is False


def test_read_source_requests_the_pending_actuation_mark_as_since(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # BE-0332 Unit 4: the device blocks until a read postdates the requested mark, so the host must tell
    # it which mark to wait past — the pending catch-up's actuation mark. A read with no gesture pending
    # requests none, so the device returns at once.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    seen: list[float | None] = []

    def fetch(since: float | None) -> HierarchyRead:
        seen.append(since)
        return HierarchyRead(FIXTURE, 1001.0)

    driver = AdbDriver("U", run=lambda a: "", fetch_hierarchy=fetch, fetch_clock=lambda: 1000.0)
    driver.query()
    assert seen == [None]  # nothing pending → no mark to postdate
    driver.swipe((10, 300), (10, 100))  # takes the mark 1000 and arms the barrier
    driver.query()  # the post-gesture read carries that mark as `since`
    assert seen[-1] == 1000.0


def test_a_pan_with_no_fresh_read_takes_its_baseline_from_the_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The coordinate form `swipe: { from, to }` reaches the driver with no `query()` in its step, so the
    # cached projection can predate an earlier actuation. Inheriting it is worse than having none: the
    # first post-pan read differs from it, the barrier credits the pan as published, and the pan's own
    # lag goes unwaited. The baseline is therefore re-read when something has actuated since.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    before, after = _moved(150), _scrolled(_SCROLLED_BY)
    # FIXTURE: the read taken before the earlier tap. `before`: that tap's published effect, still
    # pre-pan. `after`: the pan finally published. `before` is held for more reads than a wrongly
    # inherited baseline needs to settle on it, so only a re-read baseline reaches `after`.
    run, calls = _capturing_run([FIXTURE, *([before] * 12), after])
    driver = AdbDriver("U", run=run)
    driver.query()  # cached projection: A
    driver.tap_point((10, 10))  # actuates; the cached projection is now stale
    driver.swipe((10, 300), (10, 100))  # coordinate form: no query in this step
    driver.long_press({"id": "stable.submit"}, 0.7)
    # 250.0 is B's centre — the pre-pan tree. A stale baseline lands there.
    assert _long_press_target(calls) == (100.0, 177.0)


def test_a_second_pan_waits_for_the_first_to_publish_before_taking_its_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two pans back-to-back with no coordinate resolve between them — which is the shape of the very
    # scenario this fix targets, whose two `swipe` steps resolve their endpoints through `query()` and
    # `resolve_unique`, never `_settle`. Under the lag this fix fights, the second pan's baseline read
    # still shows the pre-first-pan screen, so seeding from it makes the first pan's publish look like
    # the second pan landing, and the actuator resolves a tree missing the second pan's delta.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    first, both = _scrolled(-100), _scrolled(-173)  # the first pan's delta, then both pans'
    run, calls = _capturing_run([FIXTURE, *([FIXTURE] * 3), *([first] * 16), both])
    driver = AdbDriver("U", run=run)
    driver.query()
    driver.swipe((10, 300), (10, 100))  # pan 1; its publish is still outstanding
    driver.swipe((10, 300), (10, 100))  # pan 2, with no resolve in between
    driver.long_press({"id": "stable.submit"}, 0.7)
    # stable.submit is [0,200][200,300], so centre y 150 with only the first pan published and 77 with
    # both. Landing on 150 means the second pan's delta was never waited for.
    assert _long_press_target(calls) == (100.0, 77.0)


def test_pinch_arms_the_catch_up_wait_like_a_pan() -> None:
    # A zoom moves every frame on screen just as a pan does, so it carries the same publish lag. Left
    # unarmed, a tap after a `pinch` resolves against pre-zoom frames.
    calls: list[list[str]] = []
    driver = AdbDriver("U", run=_root_touch_run(calls))
    driver.pinch({"id": "stable_refresh"}, 2.0)
    assert driver._catchup is not None


def test_tap_arms_the_catch_up_wait_like_a_pan() -> None:
    # A tap can change the layout — open a menu, expand a row, advance a stepper — just as a pan moves
    # it, so a read taken right after can still describe the pre-tap screen. Left unarmed, the next
    # actuator's `_settle` accepts that stale tree and resolves against pre-tap frames — the `gestures`
    # long-press flake this closes (BE-0332 Unit 2). The tree here never changes, so the barrier stays
    # open; the point is only that a tap arms one at all, as the pan actuators already do.
    driver = AdbDriver("U", run=_root_touch_run([]))
    driver.tap({"id": "stable_refresh"})
    assert driver._catchup is not None


def test_long_press_arms_the_catch_up_wait_like_a_pan() -> None:
    # A long press is a center-resolving actuator too, so a following `_settle` must postdate it.
    driver = AdbDriver("U", run=_root_touch_run([]))
    driver.long_press({"id": "stable_refresh"}, 0.5)
    assert driver._catchup is not None


def test_double_tap_arms_the_catch_up_wait_like_a_pan() -> None:
    driver = AdbDriver("U", run=_root_touch_run([]))
    driver.double_tap({"id": "stable_refresh"})
    assert driver._catchup is not None


def test_tap_then_long_press_resolves_against_the_published_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # End to end: a tap moves the content, the next reads still describe the pre-tap screen, and only a
    # later read publishes the new frames. The long press that follows must aim at the published
    # centre, not the pre-tap one — the same guarantee a pan already has, now for a tap (BE-0332 Unit
    # 2). stable.submit is [0,200][200,300] before, so centre y 250; after the -73 pan, centre y 177.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, calls = _capturing_run([FIXTURE, FIXTURE, FIXTURE, FIXTURE, _scrolled(_SCROLLED_BY)])
    driver = AdbDriver("U", run=run)
    driver.query()  # the tree the tap was aimed at
    driver.tap({"id": "stable_refresh"})
    driver.long_press({"id": "stable.submit"}, 0.7)
    assert _long_press_target(calls) == (100.0, 177.0)


def test_every_actuator_invalidates_the_cached_tree() -> None:
    # The guard for `_act`: an actuator that keeps using `_run` would leave the cached projection
    # marked current, and the next pan would inherit a baseline predating this actuation.
    calls: list[list[str]] = []
    actuations: list[Callable[[AdbDriver], object]] = [
        lambda d: d.tap({"id": "stable_refresh"}),
        lambda d: d.tap_point((10, 10)),
        lambda d: d.double_tap({"id": "stable_refresh"}),
        lambda d: d.long_press({"id": "stable_refresh"}, 0.1),
        lambda d: d.swipe((10, 300), (10, 100)),
        lambda d: d.scroll((10, 300), (10, 100)),
        lambda d: d.back(),
        lambda d: d.pinch({"id": "stable_refresh"}, 2.0),
        lambda d: d.rotate({"id": "stable_refresh"}, 1.0),
        lambda d: d.delete_text(2),
        lambda d: d.select_all({"id": "stable_refresh"}),
        lambda d: d.copy_selection({"id": "stable_refresh"}),
        lambda d: d.paste({"id": "stable_refresh"}),
    ]
    for actuate in actuations:
        driver = AdbDriver("U", run=_root_touch_run(calls))
        driver.query()
        driver._settled_key = ()  # seed a stale "proven" key `_settle` must not trust after this actuation
        assert driver._tree_current, "a read must mark the cached projection current"
        actuate(driver)
        assert not driver._tree_current, f"{actuate} left the cached projection marked current"
        assert driver._settled_key is None, f"{actuate} left a stale _settled_key trustable"


def test_type_text_invalidates_the_cached_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    # `type_text` goes through the static `_run_text`, bypassing `_act`, so it carries its own
    # invalidation — typing changes the screen as much as any tap.
    monkeypatch.setattr(AdbDriver, "_run_text", staticmethod(lambda cmd, script: None))
    run, _ = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run)
    driver.query()
    driver._settled_key = ()  # seed a stale "proven" key `_settle` must not trust after this input
    driver.type_text("horse")
    assert not driver._tree_current
    assert driver._settled_key is None


def test_catch_up_gives_up_loudly_at_the_lag_budget_when_the_pan_changed_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A pan at the end of the content legitimately moves nothing, so the projection never differs. The
    # wait is bounded by wall-clock and spent once, rather than blocking the run forever — and it says
    # so, because the alternative is the bare `expect` mismatch that cost a full artifact investigation.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, _ = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run)
    driver._READ_LAG_S = 0.5
    driver.query()
    driver.swipe((10, 300), (10, 100))
    with caplog.at_level(logging.WARNING, logger="bajutsu.adb.resident"):
        tree = driver._settle()
    assert clock.t >= driver._READ_LAG_S
    assert _by_id(tree, "stable.submit")["frame"] == (0.0, 200.0, 200.0, 100.0)  # unmoved
    assert driver._catchup is None  # spent, so the next resolve does not pay it again
    # Both causes named, because the driver cannot tell them apart and this very case is the benign
    # one: asserting the lag alone would point an investigator at a bug that never happened. A pan at
    # the end of the content hits this on every `_scroll_into_view` retry, so it is routine, not exotic.
    assert "read lag" in caplog.text
    # The message names the actuator neutrally ("the last gesture" / "moved no frame") because
    # BE-0332 arms this barrier for taps too, not only pans — so it must not misattribute a tap to a pan.
    assert "never published" in caplog.text and "moved no frame" in caplog.text
    # And it says which test it was applying, so the two named causes can be told apart afterwards.
    # This is the dump path, so the answer is about the projection, not a device mark.
    assert "the projection, which never moved" in caplog.text


def test_the_read_lag_warning_reports_the_marks_it_waited_on(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The warning appeared three times in a failing lane run and settled nothing, because it named two
    # causes and no evidence. On the mark path the numbers are decisive: a newest read mark that never
    # passed the actuation mark means the device published no accessibility event at all.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, _ = _capturing_run([FIXTURE])
    driver = AdbDriver(
        "U",
        run=run,
        fetch_hierarchy=lambda _since: HierarchyRead(FIXTURE, 1000.0),
        fetch_clock=lambda: 4200.0,
    )
    driver._READ_LAG_S = 0.5
    driver.query()
    driver.swipe((10, 300), (10, 100))
    with caplog.at_level(logging.WARNING):
        driver._settle()
    assert "device mark 4200" in caplog.text
    assert "the newest read was 1000 (-3200ms)" in caplog.text


def test_a_tree_that_never_settles_says_so(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Falling through the settle deadline hands the next actuator a screen that was still moving. That
    # was silent, so a coordinate resolved off a mid-animation frame looked exactly like a good one.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    moving = [FIXTURE.replace("0,100][200,200", f"0,{100 + n}][200,{200 + n}") for n in range(200)]
    run, _ = _capturing_run(moving)
    driver = AdbDriver("U", run=run)
    driver.query()
    with caplog.at_level(logging.WARNING):
        driver._settle()
    assert "the tree was still changing after" in caplog.text


def test_a_non_resolving_actuator_does_not_arm_the_catch_up_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The barrier postdates a *resolved* target's layout (BE-0332 Unit 2), so it is scoped to the
    # actuators that resolve a coordinate from the tree. `tap_point` takes raw coordinates and `back`
    # has no target at all, so neither arms — that waits for the resident reader's read mark, which
    # postdates *every* actuation (BE-0332 Unit 3). Arming here would only steal a following pan's
    # fresh baseline. The center-resolving taps that *do* arm are covered by the `_arms_` tests above.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    run, _ = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run)
    driver.query()
    driver.tap_point((10, 10))
    assert driver._catchup is None
    driver.back()
    assert driver._catchup is None


def test_read_lag_default_spans_the_measured_ci_lag() -> None:
    # Sized above the >1.2s lag the failing CI run recorded, with margin, because it is only ever spent
    # on a read that still matches the pre-pan screen.
    assert AdbDriver._READ_LAG_S >= 2.0


def test_checked_serial_accepts_real_serials() -> None:
    # Concrete serials, the `booted` alias, and IP:port `adb connect` targets pass unchanged —
    # every command builder embeds the serial via `_adb`.
    for good in ["emulator-5554", "booted", "192.168.1.5:5555", "[::1]:5555", "usb_serial.01"]:
        assert adb._adb(good, "devices") == ["adb", "-s", good, "devices"]


def test_checked_serial_rejects_injection() -> None:
    # A serial that could inject an adb option (leading `-`) or reach argv with a shell
    # metacharacter / space is rejected. adb keeps its own error type (`adb.DeviceError`, an
    # exit-2 device fault) even though the underlying policy is shared with serve.
    for bad in ["-s", "--help", "a b", "a;b", "", "x" * 129]:
        with pytest.raises(adb.DeviceError, match="invalid device serial"):
            adb._adb(bad, "devices")


# --- resident UI Automator server command builders (BE-0245) ---


def test_forward_cmd_asks_adb_for_a_free_host_port() -> None:
    # `tcp:0` lets adb pick an unused host port (printed on stdout), so parallel lanes on distinct
    # serials never contend for one fixed port; the device port is the server's fixed loopback port.
    assert adb.forward_cmd("U") == ["adb", "-s", "U", "forward", "tcp:0", "tcp:6790"]
    assert adb.forward_cmd("U", device_port=7000)[-1] == "tcp:7000"


def test_forward_remove_cmd_tears_down_the_host_port() -> None:
    assert adb.forward_remove_cmd("U", 41000) == [
        "adb",
        "-s",
        "U",
        "forward",
        "--remove",
        "tcp:41000",
    ]


def test_reverse_cmd_tunnels_the_same_device_and_host_port() -> None:
    # `adb reverse tcp:<port> tcp:<port>` — device and host port match so the injected
    # BAJUTSU_COLLECTOR URL (http://127.0.0.1:<port>) resolves on-device unchanged (BE-0283).
    assert adb.reverse_cmd("U", 41000) == ["adb", "-s", "U", "reverse", "tcp:41000", "tcp:41000"]


def test_reverse_remove_cmd_tears_down_the_tunnel() -> None:
    assert adb.reverse_remove_cmd("U", 41000) == [
        "adb",
        "-s",
        "U",
        "reverse",
        "--remove",
        "tcp:41000",
    ]


def test_instrument_cmd_starts_the_blocking_serve_test() -> None:
    # `-w` keeps the instrumentation attached (serve() never returns — it holds the warm session);
    # `-e class …#serve` scopes the run to the one method so no other test executes.
    # `-e bajutsuChannelToken …` hands the launch's secret to the server's process alone.
    assert adb.instrument_cmd("U", "s3cret") == [
        "adb",
        "-s",
        "U",
        "shell",
        "am",
        "instrument",
        "-w",
        "-e",
        "class",
        "dev.bajutsu.android.server.ResidentServerTest#serve",
        "-e",
        "bajutsuChannelToken",
        "s3cret",
        "dev.bajutsu.android.server.test/androidx.test.runner.AndroidJUnitRunner",
    ]


# --- device-side actuation: the host resolves, the device reads the bounds and injects ---


def _recording_act(
    replies: list[object],
) -> tuple[
    adb_driver_mod.ActFn,
    list[adb_driver_mod.ActRequest],
]:
    """An `ActFn` serving `replies` in order (holding the last) and recording every request.

    A reply of True/False is the device's answer, unconfirmed — the shape a server that does not
    report a publish mark returns; an `ActOutcome` states the confirmation explicitly; an
    `AdbResidentError` instance is raised instead. So one helper covers the acted, the stale, the
    publish-confirmed, and the channel-fault paths.
    """
    seq = list(replies)
    seen: list[adb_driver_mod.ActRequest] = []

    def act(request: adb_driver_mod.ActRequest) -> adb_driver_mod.ActOutcome:
        seen.append(request)
        reply = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(reply, AdbResidentError):
            raise reply
        if isinstance(reply, adb_driver_mod.ActOutcome):
            return reply
        return adb_driver_mod.ActOutcome(acted=bool(reply), published_mark=None)

    return act, seen


def test_parse_hierarchy_identities_align_with_the_elements() -> None:
    # The device matches on the dump's raw attributes, so the identity must be verbatim — not the
    # `identifier` `_to_element` strips the package prefix off. Both lists walk the same nodes, so
    # element i is named by identity i; a drift here would address the wrong node on the device.
    els, identities = adb_driver_mod.elements_with_identities(
        adb_driver_mod.slice_hierarchy_root(FIXTURE)
    )
    assert len(els) == len(identities) == FIXTURE_ELEMENT_COUNT
    submit = next(i for i, e in enumerate(els) if e["identifier"] == "stable.submit")
    assert identities[submit] == ("stable.submit", "sent", "送信", "android.widget.Button")
    refresh = next(i for i, e in enumerate(els) if e["identifier"] == "stable_refresh")
    # The element's identifier is stripped; the identity keeps the package-qualified resource-id.
    assert identities[refresh][0] == "com.bajutsu.showcase.android.views:id/stable_refresh"


def test_tap_goes_to_the_device_and_injects_no_coordinate() -> None:
    # The point of the device path: the host resolves the element and sends its identity, and no
    # `input tap` is ever issued — so no coordinate computed here can go stale before the touch lands.
    act, seen = _recording_act([True])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})
    assert [r.kind for r in seen] == ["tap"]
    assert seen[0].identity == ("stable.submit", "sent", "送信", "android.widget.Button")
    assert (seen[0].index, seen[0].count) == (0, 1)
    assert not [c for c in calls if "input" in c]


def test_a_device_gesture_never_asks_the_device_to_postdate_the_request_itself() -> None:
    # BE-0407 unit 16. Two marks the driver conflated into one: `since` is what the device's own
    # pre-injection bounds read must postdate — the *previous* gesture's mark, exactly what
    # `_read_source` sends — while the barrier armed for *this* gesture anchors on the clock as of
    # now. Sending the fresh mark for both asked the device to wait for an accessibility event newer
    # than the instant the request was built, which a settled screen can never produce, so every
    # gesture spent the server's whole `POSTDATE_BUDGET_MS`. Measured on an API 34 emulator: 2217ms
    # and 2042ms per `POST /act` with the fresh mark against 64ms and 62ms with the pending one, the
    # wait falling before the staleness check so a `stale` reply paid it too.
    act, seen = _recording_act([True])
    driver = AdbDriver(
        "U",
        run=lambda _a: "",
        fetch_hierarchy=lambda _since: HierarchyRead(FIXTURE, 1001.0),
        fetch_clock=lambda: 2000.0,
        act=act,
    )
    driver.tap({"id": "stable.submit"})
    # `_device_act` settles before it sends, so nothing is outstanding by then and there is no mark
    # to postdate — the device answers as soon as its own bounds read has settled.
    assert seen[0].since is None
    assert driver._catchup is not None
    assert driver._catchup.actuation_mark == 2000.0  # the barrier still anchors on "now"


def test_device_act_success_invalidates_settled_key() -> None:
    # `_device_act` is the primary path for tap/doubleTap/longPress whenever the resident channel
    # answers normally — a proven-stable key from before this gesture must not survive it, the same
    # invalidation `_act`'s coordinate path already gets.
    act, _ = _recording_act([True])
    run, _ = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver._settled_key = ()  # seed a stale "proven" key `_settle` must not trust after this gesture
    driver.tap({"id": "stable.submit"})
    assert driver._settled_key is None


def test_device_act_uncertain_invalidates_settled_key() -> None:
    # The "reply lost" path treats the gesture as having landed (see the reply-lost test below), so it
    # must invalidate exactly as the confirmed-success path does.
    act, _ = _recording_act([adb_driver_mod.AdbActUncertain("reply lost")])
    run, _ = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver._settled_key = ()
    driver.tap({"id": "stable.submit"})
    assert driver._settled_key is None


def test_device_act_rejected_fails_the_step_without_a_coordinate_injection() -> None:
    # A 500 from /act can leave part of a gesture landed (a double tap's first tap), so the driver
    # must neither inject the whole gesture again by coordinate nor pass a touch the platform refused.
    act, seen = _recording_act([AdbGestureRejected("resident actuation returned HTTP 500")])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver._settled_key = ()
    with pytest.raises(base.UnsupportedAction, match="doubleTap failed on the resident server"):
        driver.double_tap({"id": "stable.submit"})
    assert len(seen) == 1
    assert driver._settled_key is None
    assert not any("input" in c for c in calls)


def test_device_tap_raises_element_not_tappable_when_covered() -> None:
    # The resident device-actuation fast path enforces the same occlusion check as the coordinate
    # fallback below — a resident channel being available (the common case) must not silently
    # exempt an occluded target from it.
    act, seen = _recording_act([True])
    run, _ = _capturing_run([OCCLUDED_FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    with pytest.raises(base.ElementNotTappable, match="covered by another element"):
        driver.tap({"id": "target.button"})
    assert seen == []  # never even built a request for the device


def test_the_actuation_record_names_the_channel_that_carried_the_gesture() -> None:
    # The whole point of recording `via` on this backend: Android is the one with two channels, and only
    # the coordinate one can drift, so a report has to say which one a gesture took. The device path
    # states no point (the device chose it from its own dump); the fallback states the injected one.
    act, seen = _recording_act([True])
    run, _ = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})
    (device,) = driver.drain_actuations().records
    assert (device.gesture, device.via, device.unit) == ("tap", "identity", "pixel")
    assert device.points == ()
    assert device.frame == (0.0, 200.0, 200.0, 100.0)
    assert [r.kind for r in seen] == ["tap"]  # it really went device-side

    coordinate_only = AdbDriver("U", run=lambda a: FIXTURE)  # no `/act` channel at all
    coordinate_only.tap({"id": "stable_refresh"})
    (host,) = coordinate_only.drain_actuations().records
    assert (host.gesture, host.via) == ("tap", "coordinate")
    assert host.points == (
        (100.0, 150.0),
    )  # centre of (0,100,200,100), the point actually injected


def test_a_declined_device_gesture_records_both_the_attempt_and_the_fallback() -> None:
    # The endpoint answers "the target moved" on every attempt, so the gesture degrades to a coordinate.
    # Both really happened, in that order, and a reader chasing a missed tap needs to see the degrade.
    act, _ = _recording_act([False])
    run, _ = _capturing_run([FIXTURE] * 8)
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})
    assert [(a.via, bool(a.points), a.accepted) for a in driver.drain_actuations().records] == [
        ("identity", False, False),
        ("identity", False, False),
        ("identity", False, False),  # the bounded stale retry, each attempt marked as declined
        ("coordinate", True, None),  # the injection answers nothing, so it claims nothing
    ]


def test_the_record_never_carries_the_device_identity_tuple() -> None:
    # `NodeIdentity` is verbatim dump text: its `content-desc` and `text` components are exactly what
    # the evidence redactor scrubs, and for a field a `type` step filled, `text` *is* the entered
    # string. The manifest is written without a redactor, so the record keeps the normalized identifier
    # and nothing else — this fixture's identity differs from it in every component, so a regression to
    # the tuple cannot pass unnoticed.
    act, seen = _recording_act([True])
    run, _ = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})
    (record,) = driver.drain_actuations().records
    assert record.target == "stable.submit"
    assert seen[0].identity == ("stable.submit", "sent", "送信", "android.widget.Button")
    assert "送信" not in repr(record) and "sent" not in repr(record)


def test_long_press_carries_its_duration_to_the_device() -> None:
    # The device has no press-and-hold either, so it needs the hold length: the resident server
    # presses, holds for it, then lifts. Sent in milliseconds, the unit that server reads it in.
    act, seen = _recording_act([True])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.long_press({"id": "stable.submit"}, 0.7)
    assert [(r.kind, r.duration_ms) for r in seen] == [("longPress", 700)]
    assert not [c for c in calls if "input" in c]


def test_double_tap_goes_to_the_device_for_its_timing() -> None:
    # This one is routed for the interval, not the coordinate: every host recipe leaves the gap
    # between the taps to a JVM startup, a process spawn, or `UiDevice.click`'s internal settle, and
    # bets it lands inside the platform's double-tap window. The device stamps its own MotionEvents.
    # Neither host recipe fires when the device serves it — not `sendevent`, not `input tap`.
    act, seen = _recording_act([True])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.double_tap({"id": "stable.submit"})
    assert [r.kind for r in seen] == ["doubleTap"]
    assert not [c for c in calls if "sendevent" in c or "input" in c]


def test_double_tap_still_falls_back_when_the_device_cannot_serve_it() -> None:
    # A device with no resident channel keeps the rooted `sendevent` sequence (BE-0208), so the
    # timing fix never costs a backend that cannot receive it.
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run)
    driver.double_tap({"id": "stable.submit"})
    assert [c for c in calls if "sendevent" in c or "input" in c]


def test_a_stale_reply_re_resolves_then_falls_back_to_the_coordinate_path() -> None:
    # `stale` means the screen moved between the host's resolve and the device's, so re-resolving is
    # the fix. A target that never settles must not hang or fail: after a bounded number of attempts
    # the gesture takes the coordinate path, leaving the run no worse off than before this existed.
    act, seen = _recording_act([False])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})
    assert len(seen) == AdbDriver._STALE_MAX_ATTEMPTS  # bounded, not a spin
    assert [c for c in calls if "input" in c]  # then the coordinate tap really did fire


def test_a_channel_fault_degrades_to_the_coordinate_tap_and_warns_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # An older server answers 404 for /act while still serving reads, which reaches the driver as an
    # AdbResidentError. The gesture must still happen, and the degrade must be visible — but once, not
    # on every tap, so a long run's log stays readable.
    act, seen = _recording_act([AdbActUnsupported("no /act endpoint")])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    with caplog.at_level(logging.WARNING):
        driver.tap({"id": "stable.submit"})
        driver.tap({"id": "stable.submit"})
    assert len(seen) == 1  # probed once for the lease, not once per gesture
    assert len([c for c in calls if "input" in c]) == 2  # both taps still happened
    assert caplog.text.count("resident actuation unavailable") == 1


def test_without_the_channel_the_coordinate_tap_is_unchanged() -> None:
    # The dump path (no `act`) keeps today's behavior byte-for-byte: one `input tap` at the frame
    # centre, with nothing new attempted first.
    run, calls = _capturing_run([FIXTURE])
    AdbDriver("U", run=run).tap({"id": "stable.submit"})
    tap = next(c for c in calls if "tap" in c)
    assert tap == ["adb", "-s", "U", "shell", "input", "tap", "100", "250"]


def test_a_device_tap_the_device_could_not_confirm_arms_the_barrier() -> None:
    # The gesture happened, so the same bookkeeping must follow it: the cached tree is stale and the
    # next coordinate resolve has to postdate this tap. Unconfirmed means the device injected and then
    # saw no accessibility event postdate it — so left unarmed, a coordinate-resolving follower
    # (`pinch`, `rotate`, a directional `swipe`/`drag` anchor) could still resolve against the
    # pre-gesture screen, exactly the guarantee the coordinate path spent BE-0332 establishing. This
    # is the pin on the regression a first pass at BE-0339 Unit 5 shipped and a review caught: the
    # barrier may be skipped only on the device's own confirmation, never on the driver's assumption
    # that the resident session must have synchronized.
    act, _ = _recording_act([True])
    run, _calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})
    assert driver._catchup is not None


def test_a_device_tap_whose_publish_the_device_confirmed_arms_no_barrier() -> None:
    # The other half of the same rule (BE-0339 Unit 5). A publish mark is the device answering that an
    # accessibility event already postdates this injection, which is the whole thing the barrier exists
    # to wait for — so waiting again buys nothing and costs `_settle` a poll sleep plus a full extra
    # `query()`, the dominant per-step cost on this backend.
    act, _ = _recording_act([adb_driver_mod.ActOutcome(acted=True, published_mark=98765.0)])
    run, _calls = _capturing_run([FIXTURE])
    # With a clock, the gesture carries a mark of its own, so this exercises the comparison rather
    # than the no-clock degrade `test_a_publish_mark_is_trusted_alone_when_the_server_has_no_clock`
    # covers: the reported publish postdates the mark taken before the gesture.
    driver = AdbDriver("U", run=run, fetch_clock=lambda: 4200.0, act=act)
    driver.tap({"id": "stable.submit"})
    assert driver._catchup is None
    # Skipping the barrier must not also skip the staleness bookkeeping: the screen moved, so no key
    # proved stable before this tap may survive it.
    assert driver._settled_key is None and driver._tree_current is False


def test_a_publish_mark_that_does_not_postdate_the_gesture_still_arms_the_barrier() -> None:
    # The header's presence is not the test — its mark is. Both marks come from the device's own
    # `SystemClock.uptimeMillis`, so a reported publish that predates the gesture cannot be that
    # gesture's, and taking it as one would disable the barrier for a coordinate-resolving follower on
    # the strength of a header merely existing (BE-0339 Unit 5).
    act, _ = _recording_act([adb_driver_mod.ActOutcome(acted=True, published_mark=100.0)])
    run, _calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, fetch_clock=lambda: 4200.0, act=act)
    driver.tap({"id": "stable.submit"})
    assert driver._catchup is not None


def test_a_publish_mark_is_trusted_alone_when_the_server_has_no_clock() -> None:
    # An older server serves `/act` but no `/clock`, so the driver holds no mark to compare against.
    # There is nothing to check the publish against there, and the presence of one is all the evidence
    # available — the same degrade the barrier itself makes when it falls back to its wall-clock budget.
    act, _ = _recording_act([adb_driver_mod.ActOutcome(acted=True, published_mark=100.0)])
    run, _calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)  # no `fetch_clock`: every gesture's mark is None
    driver.tap({"id": "stable.submit"})
    assert driver._catchup is None


def test_a_confirmed_device_tap_leaves_the_next_read_unblocked() -> None:
    # What skipping the barrier is *for*, stated where it is observable: with nothing armed, the next
    # read carries no `?since=` and so does not block the device on a mark it has already passed. The
    # unconfirmed case below is the contrast — that read must still wait.
    def read(driver: AdbDriver) -> float | None:
        driver.tap({"id": "stable.submit"})
        driver.query()
        return sinces[-1]

    sinces: list[float | None] = []

    def fetch(since: float | None) -> adb_driver_mod.HierarchyRead:
        sinces.append(since)
        return adb_driver_mod.HierarchyRead(FIXTURE, None)

    def driver(act: adb_driver_mod.ActFn) -> AdbDriver:
        run, _ = _capturing_run([FIXTURE])
        # A live clock, so an armed barrier really does carry a mark: without one it arms on None and
        # the two cases would agree on `since` for a reason that has nothing to do with this rule.
        return AdbDriver("U", run=run, fetch_hierarchy=fetch, fetch_clock=lambda: 4200.0, act=act)

    confirmed, _ = _recording_act([adb_driver_mod.ActOutcome(acted=True, published_mark=98765.0)])
    unconfirmed, _ = _recording_act([True])
    assert read(driver(confirmed)) is None
    assert read(driver(unconfirmed)) == 4200.0


def test_a_confirmed_device_tap_still_leaves_a_pan_its_own_barrier() -> None:
    # Narrowing the barrier is scoped to the gesture the device confirmed, never to the ones that
    # follow it. A pan resolves its catch-up baseline from coordinates and has no `stale` re-resolve to
    # self-heal with, so `swipe` must keep arming for itself whatever the tap before it reported.
    act, _ = _recording_act([adb_driver_mod.ActOutcome(acted=True, published_mark=98765.0)])
    run, _calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})
    driver.swipe((100, 900), (100, 300))
    assert driver._catchup is not None


def _confirmed_with_tree(tree: str, mark: float) -> adb_driver_mod.ActOutcome:
    """A `/act` reply that confirmed its publish and carried the caught-up tree (BE-0407 unit 19)."""
    return adb_driver_mod.ActOutcome(
        acted=True,
        published_mark=mark,
        read=HierarchyRead(tree, mark, root=adb_driver_mod.slice_hierarchy_root(tree)),
    )


def test_a_confirmed_gestures_own_tree_answers_the_read_that_follows_it() -> None:
    # BE-0407 unit 19: the device dumps the caught-up tree into the reply of a gesture whose publish it
    # confirmed, so the read the host opens `_settle` with has already happened — a whole round trip,
    # 400-600ms on this backend. Pinned by making the seeded tree differ from what a fresh read would
    # return: the elements coming back prove no read was taken.
    act, _ = _recording_act([_confirmed_with_tree(COMPOSE_TAB, 98765.0)])
    reads: list[int] = []

    def fetch(_since: float | None) -> HierarchyRead:
        reads.append(1)
        return HierarchyRead(FIXTURE, 1.0)

    driver = AdbDriver("U", run=lambda _a: "", fetch_hierarchy=fetch, act=act)
    driver.tap({"id": "stable.submit"})
    before = len(reads)
    assert driver.query() == parse_hierarchy(COMPOSE_TAB)
    assert len(reads) == before  # answered from the reply, not from the device
    # And never as proof of rest. The device's settle is bounded by a read count and returns its
    # last, still-tearing dump on expiry with nothing on the wire to say so, so a `_settled_key` set
    # from it would let `_settle` skip its own poll on a screen that may still be animating.
    assert driver._settled_key is None
    # Consumed once: the read after it is a genuine one again.
    assert driver.query() == parse_hierarchy(FIXTURE)
    assert len(reads) == before + 1


def test_an_unconfirmed_gesture_seeds_nothing_and_keeps_its_barrier() -> None:
    # The confirmation is the whole safety argument: without an event postdating the injection, a tree
    # the device dumped could still be the pre-gesture screen. So a reply that confirms nothing carries
    # no tree, seeds nothing, and leaves the barrier armed exactly as it was before this unit.
    act, _ = _recording_act([True])
    driver = AdbDriver(
        "U",
        run=lambda _a: "",
        fetch_hierarchy=lambda _since: HierarchyRead(FIXTURE, 1.0),
        fetch_clock=lambda: 4200.0,
        act=act,
    )
    driver.tap({"id": "stable.submit"})
    assert driver._seeded_tree is None
    assert driver._catchup is not None


def test_a_tree_that_does_not_postdate_the_gesture_is_refused() -> None:
    # Defence in depth against a server that mislabels its own headers. The publish header already had
    # to be there for the tree to be read at all; requiring the tree's own mark to postdate the gesture
    # too means one wrong header cannot seed a pre-gesture screen as if it were the caught-up one.
    stale = adb_driver_mod.ActOutcome(
        acted=True,
        published_mark=98765.0,
        read=HierarchyRead(
            COMPOSE_TAB, 4199.0, root=adb_driver_mod.slice_hierarchy_root(COMPOSE_TAB)
        ),
    )
    act, _ = _recording_act([stale])
    driver = AdbDriver(
        "U",
        run=lambda _a: "",
        fetch_hierarchy=lambda _since: HierarchyRead(FIXTURE, 1.0),
        fetch_clock=lambda: 4200.0,  # the gesture's mark; the tree's 4199 predates it
        act=act,
    )
    driver.tap({"id": "stable.submit"})
    assert driver._seeded_tree is None
    assert driver.query() == parse_hierarchy(FIXTURE)


def test_a_degenerate_tree_in_the_reply_is_read_again_rather_than_seeded() -> None:
    # A seeded tree reaches `query()` without passing through `_read_settled_tree`'s transient-empty
    # retry, so the mid-transition dump this device is known to produce would be handed straight to a
    # selector the retry would have saved. Refusing it costs the round trip this unit saves, nothing
    # more: the driver reads, with the retry, exactly as it did before.
    sparse = "<hierarchy><node index='0' class='android.widget.FrameLayout' bounds='[0,0][1,1]' /></hierarchy>"
    act, _ = _recording_act([_confirmed_with_tree(sparse, 98765.0)])
    driver = AdbDriver(
        "U",
        run=lambda _a: "",
        fetch_hierarchy=lambda _since: HierarchyRead(FIXTURE, 1.0),
        act=act,
    )
    driver.query()  # a rich tree first, so a later sparse one reads as transient rather than real
    driver.tap({"id": "stable.submit"})
    assert driver._seeded_tree is None
    assert driver.query() == parse_hierarchy(FIXTURE)


def test_a_later_actuation_retires_a_seeded_tree() -> None:
    # A tree describing the screen as of one gesture must not answer a read taken after another has
    # moved it. `invalidate_settled_cache` is the one place every actuator already reaches for, so the
    # seed retires through the same door `_settled_key` does.
    act, _ = _recording_act([_confirmed_with_tree(COMPOSE_TAB, 98765.0)])
    driver = AdbDriver(
        "U",
        run=lambda _a: "",
        fetch_hierarchy=lambda _since: HierarchyRead(FIXTURE, 1.0),
        act=act,
    )
    driver.tap({"id": "stable.submit"})
    assert driver._seeded_tree is not None
    driver.back()  # an actuator that never touches the resident channel at all
    assert driver._seeded_tree is None
    assert driver.query() == parse_hierarchy(FIXTURE)


def test_an_element_from_a_later_read_than_its_peers_falls_back_instead_of_crashing() -> None:
    # `_resolve` re-queries on a transient not-found and `_scroll_into_view` re-settles, so the element
    # handed back can belong to a later read than the tree the caller settled — and the identity map is
    # rebuilt by every read. Counting peers against the stale tree found none, and taking the element's
    # ordinal in that empty list raised ValueError straight out of the actuator. The gesture must
    # degrade to coordinates instead.
    act, seen = _recording_act([True])
    # A degenerate first read forces the transient-empty retry, so the element resolves from read two.
    run, calls = _capturing_run([NULL_ROOT, FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.query()  # seed the richest-seen count so the null root counts as transient
    driver.tap({"id": "stable.submit"})
    assert [c for c in calls if "input" in c] or seen  # acted or degraded — never raised


def test_a_missing_act_endpoint_is_probed_once_per_lease_not_once_per_tap() -> None:
    # An older server 404s /act while serving reads. Retrying on every gesture would spend a failed
    # round trip *and* a second settle-and-resolve per tap, on the lane BE-0234 exists to keep fast.
    # One probe settles it for the lease.
    act, seen = _recording_act([AdbActUnsupported("no /act endpoint")])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    for _ in range(4):
        driver.tap({"id": "stable.submit"})
    assert len(seen) == 1  # probed once, then never again
    assert len([c for c in calls if "input" in c]) == 4  # every tap still happened


def test_a_transient_actuation_fault_keeps_the_channel_for_the_next_gesture() -> None:
    # A socket blip is not a missing endpoint. Latching on it would hand every later gesture of the
    # lease back to the coordinate path — under exactly the unsettled conditions that produced the
    # blip, and the read channel makes the opposite choice for the same reason. Degrade this gesture,
    # keep the channel: the next tap must reach the device again.
    act, seen = _recording_act([AdbResidentError("connection reset"), True])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})  # blips, falls back to the coordinate tap
    driver.tap({"id": "stable.submit"})  # and the channel is still tried
    assert len(seen) == 2
    assert len([c for c in calls if "input" in c]) == 1  # only the blipped gesture used coordinates
    # The faulted attempt is settled `accepted=False` — refused, not left reading as landed — and the
    # coordinate fallback that actually carried the gesture answers nothing, so it stays unsettled.
    # The second tap's device attempt succeeds cleanly, so it needs no fallback record at all.
    assert [(a.via, a.accepted) for a in driver.drain_actuations().records] == [
        ("identity", False),
        ("coordinate", None),
        ("identity", True),
    ]


def test_a_reply_lost_after_the_request_went_out_does_not_actuate_twice() -> None:
    # The device injects before it answers, so a socket lost after the POST cannot be read as
    # "nothing happened". Re-injecting a coordinate on top would fire the gesture a second time — a
    # tap twice, a double tap as four contacts. The driver does less instead: it treats the gesture
    # as landed and lets the step's own condition wait fail loudly if it did not.
    act, seen = _recording_act([adb_driver_mod.AdbActUncertain("reply lost")])
    run, calls = _capturing_run([FIXTURE])
    driver = AdbDriver("U", run=run, act=act)
    driver.tap({"id": "stable.submit"})
    assert len(seen) == 1  # no re-resolve loop either: the gesture is not repeated on the device
    assert not [c for c in calls if "input" in c]  # and never on the coordinate path


def test_uninstall_precedes_a_showcase_install() -> None:
    # `install -r` refuses an APK whose signing key differs from the one already there, and where it
    # succeeds it keeps components the new build renamed — leaving the device running a mix of two
    # builds. Removing first makes the install describe the APK alone.
    calls: list[list[str]] = []
    adb.Env("U", run=_recorder(calls)).uninstall("com.example.app")
    assert calls[-1] == adb.uninstall_cmd("U", "com.example.app")


def test_uninstalling_something_absent_is_not_a_failure() -> None:
    # The ordinary case on a fresh emulator, where `adb uninstall` exits non-zero. Treating that as a
    # failure would break every first install on a clean device.
    import subprocess

    def run(_args: list[str]) -> str:
        raise subprocess.CalledProcessError(1, "adb", stderr="Failure [DELETE_FAILED]")

    adb.Env("U", run=run).uninstall("com.example.absent")  # does not raise


def test_install_waits_for_its_own_broadcasts() -> None:
    # A late one relaunches the app the caller is about to launch (issue #2520).
    calls: list[list[str]] = []
    adb.Env("U", run=_recorder(calls)).install("a.apk")
    assert calls == [adb.install_cmd("U", "a.apk"), adb.await_broadcasts_cmd("U")]


@pytest.mark.parametrize(
    ("barrier", "idle", "code", "ran"),
    [
        (0, 1, 0, ["barrier"]),
        (124, 0, 124, ["barrier"]),  # out of time: the bound is not spent twice
        (255, 0, 0, ["barrier", "idle"]),  # no such command before API 34
        (255, 124, 124, ["barrier", "idle"]),
    ],
)
def test_the_broadcast_wait_falls_back_only_where_the_barrier_is_missing(
    barrier: int, idle: int, code: int, ran: list[str]
) -> None:
    # The script itself under a real shell, with the device's `timeout` standing in for both waits.
    stub = (
        'timeout() { [ "$1" = 60 ] || return 99; case "$4" in '
        f"*-barrier) echo barrier >&2; return {barrier};; *-idle) echo idle >&2; return {idle};; "
        "esac; }; "
    )
    done = subprocess.run(
        ["sh", "-c", stub + adb.await_broadcasts_cmd("U")[-1]],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stderr.split()) == (code, ran)


def test_a_broadcast_wait_that_runs_out_is_logged_not_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def run(argv: list[str]) -> str:
        if argv == adb.await_broadcasts_cmd("U"):
            raise subprocess.CalledProcessError(124, argv, stderr="Terminated\n")
        return ""

    with caplog.at_level(logging.WARNING):
        adb.Env("U", run=run).install("a.apk")
    assert "U: the install's broadcasts were not confirmed" in caplog.text
    assert "(exit 124: Terminated)" in caplog.text


def test_a_failed_install_never_waits() -> None:
    calls: list[list[str]] = []

    def run(argv: list[str]) -> str:
        calls.append(argv)
        raise subprocess.CalledProcessError(1, argv)

    with pytest.raises(subprocess.CalledProcessError):
        adb.Env("U", run=run).install("a.apk")
    assert calls == [adb.install_cmd("U", "a.apk")]


@pytest.mark.parametrize(
    ("key", "code"),
    [("Enter", "66"), ("Escape", "111"), ("Backspace", "67"), ("Delete", "112"), ("Home", "122")],
)
def test_press_key_sends_count_key_codes_in_one_keyevent(key: str, code: str) -> None:
    # One `input keyevent` call with the code repeated `count` times, like `delete_text` (BE-0527).
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        return ""

    driver = AdbDriver("U", run=run)
    driver.press_key(key, 2)
    # The dump path has no device clock, so no barrier baseline is read: only the key event goes out.
    assert calls == [["adb", "-s", "U", "shell", "input", "keyevent", code, code]]
    (record,) = driver.drain_actuations().records
    assert (record.gesture, record.via, record.key, record.count) == ("pressKey", "key", key, 2)


def test_press_key_arms_the_read_barrier_with_a_device_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # With a device clock the read after a key press must postdate it, as after `select_all`.
    clock = _Clock()
    monkeypatch.setattr(adb_driver_impl, "time", clock)
    driver, _ = _resident_driver(
        reads=[(FIXTURE, 1000.0), (FIXTURE, 1000.0), (FIXTURE, 1001.0)],
        clocks=[1000.0],
    )
    driver.query()
    driver.press_key("Escape", 1)
    driver.query()  # same mark — still stale
    assert driver._catchup is not None
    driver.query()  # mark 1001 postdates the key press → caught up
    assert driver._catchup is None


def test_press_key_rejects_a_name_outside_the_vocabulary() -> None:
    with pytest.raises(base.UnsupportedAction):
        AdbDriver("U", run=lambda a: "").press_key("F1", 1)
