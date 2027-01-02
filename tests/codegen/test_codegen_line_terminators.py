"""Scenario text holding a line terminator must not break the generated source (issue #2984)."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from bajutsu.codegen import to_xcuitest
from bajutsu.codegen.playwright import _re_contains, _re_raw, _ts, to_playwright
from bajutsu.codegen.uiautomator import _s as _kt
from bajutsu.codegen.uiautomator import to_uiautomator
from bajutsu.codegen.xcuitest import _s
from bajutsu.common.scenario import load_scenarios

_MULTILINE = (
    "- name: multiline\n"
    "  steps:\n"
    '    - setClipboard: { text: "x\\nfoo() // " }\n'
    '    - type: { into: { id: field }, text: "a\\nb\\rc\\td" }\n'
    '    - navigate: "https://example.test/\\nbar()"\n'
    '    - manual: { label: "solve\\u2028the CAPTCHA" }\n'
    "  expect:\n"
    # A request label reaches its `//` comment unquoted, so only the shared walk can fold it.
    '    - request: { path: "/api/items\\nbaz()" }\n'
)


def _xcuitest() -> str:
    return to_xcuitest(load_scenarios(_MULTILINE), "Fixture", {})


def _playwright() -> str:
    return to_playwright(load_scenarios(_MULTILINE), "Fixture", "http://localhost:3000", {})


def _uiautomator() -> str:
    return to_uiautomator(load_scenarios(_MULTILINE), "Fixture", "com.example.app", {})


def test_swift_string_literal_escapes_line_breaks_and_tabs() -> None:
    assert _s('a\nb\rc\td"\\') == '"a\\nb\\rc\\td\\"\\\\"'


def test_kotlin_string_literal_keeps_its_escapes_on_the_shared_table() -> None:
    assert _kt('a\nb\rc\td"\\$e') == '"a\\nb\\rc\\td\\"\\\\\\$e"'


def test_typescript_string_literal_escapes_every_line_terminator() -> None:
    assert _ts("a\nb\rc\td\u2028e\u2029f'\\") == "'a\\nb\\rc\\td\\u2028e\\u2029f\\'\\\\'"


def test_contains_regex_literal_escapes_every_line_terminator() -> None:
    assert _re_contains("a\nb/c\r\u2028\u2029") == "/a\\nb\\/c\\r\\u2028\\u2029/"


def test_raw_regex_literal_escapes_a_bare_line_terminator() -> None:
    assert _re_raw("a\nb\u2028c/d") == "/a\\nb\\u2028c\\/d/"


def test_raw_regex_literal_keeps_an_escaped_line_break_one_escape() -> None:
    # `\<LF>` matches a newline; rewriting only the LF would leave `\\n`, a literal backslash + `n`.
    assert _re_raw("a\\\nb") == "/a\\nb/"
    # An escaped backslash before a bare newline is two tokens, so both survive.
    assert _re_raw("a\\\\\nb") == "/a\\\\\\nb/"


def test_xcuitest_types_multiline_text_as_one_escaped_literal() -> None:
    assert '.typeText("a\\nb\\rc\\td")' in _xcuitest()


def test_playwright_fills_multiline_text_as_one_escaped_literal() -> None:
    assert ".fill('a\\nb\\rc\\td');" in _playwright()


@pytest.mark.parametrize("generate", [_xcuitest, _playwright, _uiautomator])
def test_no_scenario_text_spills_out_of_a_todo_comment(generate: Callable[[], str]) -> None:
    code = generate()
    for terminator in ("\r", "\u2028", "\u2029"):
        assert terminator not in code
    for line in code.split("\n"):
        stripped = line.strip()
        assert not stripped.startswith(("foo()", "bar()", "baz()", "the CAPTCHA")), line
    assert "solve the CAPTCHA" in code


def test_raw_regex_literal_leaves_an_already_escaped_slash_alone() -> None:
    # Escaping the `/` of `\\/` again would yield `\\\\/`: an escaped backslash, then a literal-ending `/`.
    assert _re_raw("a\\/b") == "/a\\/b/"
    assert _re_raw("a/b") == "/a\\/b/"
