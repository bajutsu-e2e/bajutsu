"""Key-named masking reads a network body by its format, so no shape of value slips past it."""

from __future__ import annotations

import base64
import json
import time
import urllib.parse
from typing import Any

import pytest

from bajutsu.common.evidence.redaction import PLACEHOLDER, Redactor
from bajutsu.common.scenario import Redact


def _mask(body: str, content_type: str | None, key: str = "response") -> str:
    exchange: dict[str, Any] = {f"{key}Body": body}
    if content_type is not None:
        exchange[f"{key}Headers"] = {"Content-Type": content_type}
    return str(Redactor(Redact(fields=["token"])).redact_exchange(exchange)[f"{key}Body"])


@pytest.mark.parametrize("content_type", ["application/json; charset=utf-8", "text/plain", None])
@pytest.mark.parametrize("key", ["request", "response"])
def test_json_values_are_masked_whole(content_type: str | None, key: str) -> None:
    body = json.dumps(
        {
            "token": ["hidden-1", "hidden-2"],
            "nested": [{"Token": {"a": "hidden-3", "b": ["hidden-4"]}}],
            "keep": "visible",
        }
    )
    out = _mask(body, content_type, key)
    assert "hidden" not in out
    assert json.loads(out) == {
        "token": PLACEHOLDER,
        "nested": [{"Token": PLACEHOLDER}],
        "keep": "visible",
    }


def test_json_with_an_overridden_duplicate_key_drops_the_hidden_value() -> None:
    out = _mask('{"a": {"token": ["hidden"]}, "a": 1}', "application/json")
    assert "hidden" not in out


def test_a_json_body_with_no_named_key_keeps_its_bytes() -> None:
    body = '{"keep":   "visible"}'
    assert _mask(body, "application/json") == body


def test_an_unparsable_body_still_gets_the_text_rules() -> None:
    assert "hidden" not in _mask('{"token": "hidden", ', "application/json")


@pytest.mark.parametrize(
    "body",
    [
        "a=1&token=hid,den&b=2",
        "to%6Ben=hid%20den&b=2",
        "user%5Btoken%5D=hidden",
        "token=first;hidden",
    ],
)
def test_form_bodies_and_urls_are_masked_per_pair(body: str) -> None:
    form = _mask(body, "application/x-www-form-urlencoded", "request")
    assert "den" not in form
    # No `Content-Type`: `is_form` falls back to the body's shape.
    assert "den" not in _mask(body, None, "request")
    url = Redactor(Redact(fields=["token"])).redact_exchange(
        {
            "url": f"https://h.example/p?{body}#{body}",
            "error": f"GET https://h.example/p?{body} failed",
            "responseHeaders": {"Location": f"/cb?{body}"},
        }
    )
    assert "den" not in json.dumps(url)


@pytest.mark.parametrize("content_type", ["application/xml", None])
def test_xml_elements_and_attributes_are_masked(content_type: str | None) -> None:
    body = (
        '<?xml version="1.0"?><r token="hidden-1"><ns:Token kind="hidden-2">'
        "<v>hidden-3</v><token>hidden-4</token><![CDATA[hidden-5]]></ns:Token>"
        "<keep>visible</keep><token/></r>"
    )
    out = _mask(body, content_type)
    assert "hidden" not in out
    assert "<keep>visible</keep>" in out and out.endswith("<token/></r>")


def test_a_truncated_xml_element_is_masked_to_the_end() -> None:
    assert "hidden" not in _mask("<r><token><v>hidden</v>", "text/xml")


@pytest.mark.parametrize("opening", ["<", "<!--", "<![CDATA[", '<a b="'])
def test_a_hostile_xml_body_is_masked_in_linear_time(opening: str) -> None:
    started = time.monotonic()
    _mask(opening * 20_000 + " " + "x" * 50_000, "text/xml")
    assert time.monotonic() - started < 5


def test_lowercase_percent_and_base64_forms_of_a_value_are_masked() -> None:
    secret = "pa/ss w:rd~é"
    lower = urllib.parse.quote(secret, safe="").replace("%2F", "%2f").replace("%3A", "%3a")
    lower = lower.replace("%C3%A9", "%c3%a9")
    encoded = base64.b64encode(secret.encode()).decode()
    urlsafe = base64.urlsafe_b64encode(secret.encode()).decode().rstrip("=")
    redactor = Redactor(Redact(), [secret])
    for form in (lower, encoded, encoded.rstrip("="), urlsafe):
        assert redactor.redact_text(f"v {form} end") == f"v {PLACEHOLDER} end"


def test_a_short_value_gets_no_base64_form() -> None:
    assert Redactor(Redact(), ["ab"]).redact_text("YWI=") == "YWI="


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("application/json", '{"token":"x","abc123":{"role":"admin"}}'),
        ("application/json", '{"token":"x","id":987654}'),
        ("application/x-www-form-urlencoded", "token=x&abc123=admin&987654=1"),
        ("application/xml", '<r><token>x</token><abc123 a987654="1"/></r>'),
    ],
)
def test_a_derived_value_outside_a_string_value_is_masked(content_type: str, body: str) -> None:
    redactor = Redactor(Redact(fields=["token"])).with_values(["abc123", "987654"])
    out = redactor.redact_exchange(
        {
            "url": "https://h.example/p?token=x&abc123=987654",
            "responseBody": body,
            "responseHeaders": {"Content-Type": content_type},
        }
    )
    assert "abc123" not in json.dumps(out)
    assert "987654" not in json.dumps(out)


@pytest.mark.parametrize("derived", ["987654", "1", ",", ":"])
def test_a_derived_value_never_breaks_a_rebuilt_json_body(derived: str) -> None:
    redactor = Redactor(Redact(fields=["token"])).with_values([derived])
    body = '{"token":"x","987654":[987654,1.5,19876540,true,null],"a,b:1":"c"}'
    out = redactor.redact_exchange({"responseBody": body})["responseBody"]
    parsed = json.loads(out)
    assert parsed["token"] == PLACEHOLDER
    values = [v for k, v in parsed.items() if k != "token"]
    keys = [k for k in parsed if k != "token"]
    leaves = [*keys, *values[0], values[1]]
    assert not any(derived in str(leaf).replace(PLACEHOLDER, "") for leaf in leaves)


def test_sibling_keys_that_mask_alike_keep_both_entries() -> None:
    redactor = Redactor(Redact(fields=["token"])).with_values(["sess-a1b2", "sess-c3d4"])
    body = '{"token":"x","sess-a1b2":1,"sess-c3d4":2}'
    out = redactor.redact_exchange({"responseBody": body})["responseBody"]
    parsed = json.loads(out)
    assert sorted(v for k, v in parsed.items() if k != "token") == [1, 2]
    assert "sess-" not in out
