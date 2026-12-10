"""The Maestro flow builders emit one allowlisted command, and the check refuses anything else."""

from __future__ import annotations

import json

import pytest
import yaml

from bajutsu.common.drivers import base
from bajutsu.common.drivers.maestro import flows

APP = "com.example.app"

_BUILT = {
    "tap": flows.tap(APP, 10.4, 20.6),
    "double_tap": flows.double_tap(APP, 1, 2),
    "long_press": flows.long_press(APP, 3, 4),
    "swipe": flows.swipe(APP, (1, 2), (3, 4), 500),
    "input_text": flows.input_text(APP, 'say "hi" — 日本語 😀\\'),
    "erase_text": flows.erase_text(APP, 3),
    "back": flows.back(APP),
}


def _commands(text: str) -> list[object]:
    _header, _, body = text.partition("\n---\n")
    loaded = yaml.safe_load(body)
    assert isinstance(loaded, list)
    return loaded


@pytest.mark.parametrize("name", sorted(_BUILT))
def test_every_builder_emits_one_allowlisted_command_under_the_app_header(name: str) -> None:
    text = _BUILT[name]
    header, sep, _ = text.partition("\n---\n")
    assert sep
    assert yaml.safe_load(header) == {"appId": APP}
    (command,) = _commands(text)
    command_name = command if isinstance(command, str) else next(iter(command))  # type: ignore[call-overload]
    assert command_name in flows.ALLOWED_COMMANDS
    assert command_name not in flows.FORBIDDEN_COMMANDS


@pytest.mark.parametrize("name", ["tap", "double_tap", "long_press"])
def test_every_tap_disables_maestros_retry(name: str) -> None:
    (command,) = _commands(_BUILT[name])
    assert isinstance(command, dict)
    (arg,) = command.values()
    assert arg["retryTapIfNoChange"] is False


def test_points_are_rounded_device_pixels() -> None:
    (command,) = _commands(_BUILT["tap"])
    assert command == {"tapOn": {"point": "10,21", "retryTapIfNoChange": False}}


def test_swipe_carries_its_duration() -> None:
    (command,) = _commands(_BUILT["swipe"])
    assert command == {"swipe": {"start": "1,2", "end": "3,4", "duration": 500}}


def test_typed_text_round_trips_through_yaml() -> None:
    (command,) = _commands(_BUILT["input_text"])
    assert command == {"inputText": 'say "hi" — 日本語 😀\\'}


def test_an_app_id_needing_quotes_stays_one_scalar() -> None:
    text = flows.back("a: b")
    assert yaml.safe_load(text.partition("\n---\n")[0]) == {"appId": "a: b"}


@pytest.mark.parametrize("forbidden", sorted(flows.FORBIDDEN_COMMANDS))
def test_the_check_refuses_every_forbidden_command(forbidden: str) -> None:
    with pytest.raises(flows.FlowRejected, match="not an allowlisted"):
        flows.check_flow(f"appId: {APP}\n---\n- {forbidden}\n")


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("- back\n", "header"),
        ("appId: ''\n---\n- back\n", "non-empty appId"),
        (f"appId: {APP}\n---\n- back\n- back\n", "exactly one"),
        (f"appId: {APP}\n---\n[]\n", "exactly one"),
        (f"appId: {APP}\n---\n- {{tapOn: {{point: '1,2'}}}}\n", "retryTapIfNoChange"),
        (f"appId: {APP}\n---\n- {{tapOn: '1,2'}}\n", "retryTapIfNoChange"),
        (f"appId: {APP}\n---\n- {{back: 1, tapOn: 2}}\n", "one-key mapping"),
        (f"appId: {APP}\n---\n- 3\n", "one-key mapping"),
    ],
)
def test_the_check_refuses_malformed_flows(text: str, match: str) -> None:
    with pytest.raises(flows.FlowRejected, match=match):
        flows.check_flow(text)


def test_the_header_quotes_with_json_which_yaml_reads_back() -> None:
    header = flows.tap(APP, 0, 0).partition("\n---\n")[0]
    assert header == f"appId: {json.dumps(APP)}"


@pytest.mark.parametrize("text", ["${total}", "price ${", "a${b}c"])
def test_input_text_refuses_a_javascript_placeholder(text: str) -> None:
    with pytest.raises(base.UnsupportedAction, match=r"\$\{"):
        flows.input_text(APP, text)


def test_input_text_types_a_dollar_sign_that_opens_no_placeholder() -> None:
    (command,) = _commands(flows.input_text(APP, "$5 {x}"))
    assert command == {"inputText": "$5 {x}"}
