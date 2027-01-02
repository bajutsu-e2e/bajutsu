"""The `var` assertion's evaluator, substitution, run-loop sites, and unquotable flag (BE-0541)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from _fakes.elements import el
from _orch import FakeClock, _scenario

from bajutsu.common.assertions import EvalContext, evaluate_one
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import run_scenario
from bajutsu.common.orchestrator.actions.handlers.eval_ import record_eval
from bajutsu.common.orchestrator.actions.handlers.http import flag_saved_body
from bajutsu.common.orchestrator.actions.handlers.parse_json import record_parse_json
from bajutsu.common.orchestrator.loop._step_runner import _StepRunner
from bajutsu.common.orchestrator.substitution import _interp_asserts, _interp_step
from bajutsu.common.orchestrator.types import DerivedSecrets
from bajutsu.common.scenario import Assertion, Eval, HttpRequest, ParseJson, Step

BODY = json.dumps(
    {"state": "pending", "owner": {"id": 17}, "tags": ["a", "b"], "n": 1.50}, separators=(",", ":")
)


def _check(
    body: dict[str, Any],
    value: str | None = BODY,
    *,
    quiet: bool = False,
    flagged: bool = False,
    extra: dict[str, str] | None = None,
    name: str = "item",
) -> tuple[bool, str, str]:
    derived = DerivedSecrets()
    bindings = dict(extra or {})
    if value is not None:
        bindings[f"vars.{name}"] = value
    if quiet:
        derived.secret_vars.add(name)
    if flagged:
        derived.unquotable.add(name)
    a = Assertion.model_validate({"var": {"name": name, **body}})
    r = evaluate_one([], a, ctx=EvalContext(vars=derived.scope(bindings)))
    assert r.kind == "var"
    return r.ok, r.reason, r.detail


def test_text_conditions_pass() -> None:
    ok, reason, _ = _check(
        {"contains": ['"state":"pending"'], "excludes": ['"error"'], "matches": r'^\{"state"'}
    )
    assert ok, reason


def test_failed_conditions_name_the_cause_and_the_value() -> None:
    ok, reason, detail = _check({"contains": ['"state":"ready"'], "excludes": ['"owner"']})
    assert not ok
    assert 'contains "\\"state\\":\\"ready\\"" not found' in reason
    assert "excludes" in reason and "present" in reason
    assert reason.count("value:") == 1 and '{\\"state\\":\\"pending\\"' in reason
    assert detail.startswith("var item: contains")


def test_a_long_value_is_cut_in_the_reason() -> None:
    _, reason, _ = _check({"contains": ["zzz"]}, "x" * 5000)
    assert len(reason) < 300


def test_unset_variable_fails_even_for_excludes() -> None:
    ok, reason, _ = _check({"excludes": ["boom"]}, None)
    assert not ok and "not set" in reason


def test_no_scope_fails_closed() -> None:
    a = Assertion.model_validate({"var": {"name": "v", "contains": ["x"]}})
    assert not evaluate_one([], a).ok


@pytest.mark.parametrize(
    ("cond", "ok"),
    [
        ({"path": "owner.id", "equals": 17}, True),
        ({"path": "owner.id", "equals": "17"}, True),
        ({"path": "owner.id", "equals": 42}, False),
        ({"path": "n", "equals": 1.5}, True),
        ({"path": "n", "equals": "1.5"}, True),
        ({"path": "tags[1]", "equals": "b"}, True),
        ({"path": "owner.id", "matches": r"^1\d$"}, True),
        ({"path": "owner.id", "exists": True}, True),
        ({"path": "owner.nope", "exists": True}, False),
        ({"path": "owner.nope", "notExists": True}, True),
        ({"path": "owner.id", "notExists": True}, False),
        ({"path": "owner", "equals": "x"}, False),  # an object has no scalar text
        ({"path": "tags", "matches": "a"}, False),
    ],
)
def test_json_conditions(cond: dict[str, Any], ok: bool) -> None:
    assert _check({"json": cond})[0] is ok


def test_json_mismatch_shows_expected_and_found() -> None:
    _, reason, _ = _check({"json": {"path": "owner.id", "equals": 42}})
    assert 'json owner.id expected "42", found "17"' in reason


def test_json_equals_true_and_string_true_are_one_check() -> None:
    assert _check({"json": {"path": "f", "equals": True}}, '{"f": true}')[0]
    assert _check({"json": {"path": "f", "equals": "true"}}, '{"f": true}')[0]
    assert _check({"json": {"path": "f", "equals": "null"}}, '{"f": null}')[0]


def test_invalid_json_and_oversize_fail() -> None:
    ok, reason, _ = _check({"json": {"path": "a", "exists": True}}, "not json")
    assert not ok and "not valid JSON" in reason
    ok, reason, _ = _check({"contains": ["a"]}, "a" * (1_048_576 + 1))
    assert not ok and "exceeds" in reason


def test_a_malformed_path_fails_even_under_not_exists() -> None:
    ok, reason, _ = _check({"json": {"path": "a..b", "notExists": True}}, '{"a": 1}')
    assert not ok and "malformed" in reason


def test_a_substituted_path_segment_must_be_one_segment() -> None:
    body = {"json": {"path": "${vars.k}", "notExists": True}}
    ok, reason, _ = _check(body, '{"a": {"b": 1}}', extra={"vars.k": "a.b"})
    assert not ok and "exactly one" in reason
    ok, _, _ = _check(body, '{"a": 1}', extra={"vars.k": "zz"})
    assert ok


def test_normalize_unifies_width_and_case() -> None:
    assert _check({"contains": ["ＡＢＣ"], "normalize": ["nfkc", "casefold"]}, "abc")[0]
    assert not _check({"contains": ["ＡＢＣ"]}, "abc")[0]
    assert _check({"json": {"path": "a", "equals": "Ｘ"}, "normalize": "nfkc"}, '{"a": "X"}')[0]


def test_tokens_in_arguments_are_substituted() -> None:
    ok, reason, _ = _check(
        {"contains": ["${vars.want}"], "json": {"path": "owner.id", "equals": "${vars.uid}"}},
        extra={"vars.want": "pending", "vars.uid": "17"},
    )
    assert ok, reason


def test_an_unbound_token_names_itself_and_fails() -> None:
    ok, reason, _ = _check({"contains": ["${vars.nope}"]})
    assert not ok and "${vars.nope}" in reason


def test_an_argument_that_substitutes_to_empty_fails() -> None:
    ok, reason, _ = _check({"excludes": ["${vars.e}"]}, extra={"vars.e": ""})
    assert not ok and "empty string" in reason and "${vars.e}" in reason


def test_a_substituted_value_in_matches_is_literal() -> None:
    body = {"matches": "^${vars.p}$"}
    assert not _check(body, "anything", extra={"vars.p": ".*"})[0]
    assert _check(body, "1.50", extra={"vars.p": "1.50"})[0]
    assert not _check(body, "1x50", extra={"vars.p": "1.50"})[0]


def test_a_bad_pattern_after_substitution_fails_without_quoting_it() -> None:
    # The authored text around a token is the regular expression; only the token's value is escaped.
    ok, reason, _ = _check({"matches": "(${vars.p}"}, "a", extra={"vars.p": "a"})
    assert not ok and "not a valid regular expression" in reason


@pytest.mark.parametrize(("quiet", "flagged"), [(True, False), (False, True)])
def test_a_quiet_variable_shows_no_value(quiet: bool, flagged: bool) -> None:
    secret = "hunter2-token-value"
    ok, reason, detail = _check(
        {"contains": ["zzz"], "json": {"path": "t", "equals": "nope"}},
        json.dumps({"t": secret}),
        quiet=quiet,
        flagged=flagged,
    )
    assert not ok
    assert secret not in reason and secret not in detail and "value:" not in reason


def test_a_quiet_token_argument_stays_as_written() -> None:
    ok, reason, detail = _check(
        {"contains": ["${secrets.KEY}"], "json": {"path": "owner.id", "equals": "${vars.t}"}},
        extra={"secrets.KEY": "s3cr3t", "vars.t": "tok", "vars.other": "x"},
        flagged=False,
    )
    # `vars.t` is not quiet here, `secrets.KEY` always is.
    assert not ok and "s3cr3t" not in reason and "s3cr3t" not in detail
    assert "${secrets.KEY}" in reason and '"tok"' in reason


def test_a_flagged_variable_token_argument_stays_as_written() -> None:
    derived = DerivedSecrets()
    derived.unquotable.add("login")
    a = Assertion.model_validate({"var": {"name": "item", "contains": ["${vars.login}"]}})
    scope = derived.scope({"vars.item": "x", "vars.login": "TOKEN123"})
    r = evaluate_one([], a, ctx=EvalContext(vars=scope))
    assert not r.ok and "TOKEN123" not in r.reason + r.detail and "${vars.login}" in r.reason


def test_the_scope_is_read_live() -> None:
    bindings: dict[str, str] = {}
    derived = DerivedSecrets()
    ctx = EvalContext(vars=derived.scope(bindings))
    a = Assertion.model_validate({"var": {"name": "v", "contains": ["ok"]}})
    assert not evaluate_one([], a, ctx=ctx).ok
    bindings["vars.v"] = "all ok"
    assert evaluate_one([], a, ctx=ctx).ok


# --- substitution keeps the entry as authored ---


def test_interp_asserts_keeps_a_var_entry_as_authored() -> None:
    a = Assertion.model_validate({"var": {"name": "v", "contains": ["${secrets.K}"]}})
    out = _interp_asserts([a], {"secrets.K": "hunter2"})
    assert out[0].var is not None and out[0].var.contains == ["${secrets.K}"]


def test_interp_step_keeps_a_var_entry_nested_anywhere() -> None:
    step = Step.model_validate(
        {
            "if": {
                "condition": {"var": {"name": "v", "contains": ["${secrets.K}"]}},
                "then": [{"assert": [{"var": {"name": "v", "matches": "${secrets.K}"}}]}],
            }
        }
    )
    out = _interp_step(step, {"secrets.K": "hunter2"})
    dumped = json.dumps(out.model_dump(by_alias=True, exclude_none=True))
    assert "hunter2" not in dumped and dumped.count("${secrets.K}") == 2


# --- the four evaluation sites read the live variables ---


def _run(scenario: dict[str, Any], bindings: dict[str, str] | None = None) -> Any:
    return run_scenario(
        FakeDriver([el("x", "X")]), _scenario(scenario), clock=FakeClock(), bindings=bindings
    )


def _parse(var: str, path: str, source: str) -> dict[str, Any]:
    return {"parseJson": {"from": source, "extract": [{"var": var, "path": path}]}}


def test_assert_step_reads_a_variable_an_earlier_step_wrote() -> None:
    result = _run(
        {
            "name": "s",
            "steps": [
                _parse("whole", "a", '{"a":"hello world"}'),
                {"assert": [{"var": {"name": "whole", "contains": ["hello"]}}]},
            ],
        }
    )
    assert result.ok, result.failure


def test_assert_step_failure_reports_the_reason() -> None:
    result = _run(
        {
            "name": "s",
            "steps": [
                _parse("whole", "a", '{"a":"hello"}'),
                {"assert": [{"var": {"name": "whole", "contains": ["bye"]}}]},
            ],
        }
    )
    assert not result.ok and 'contains "bye" not found' in (result.failure or "")


def test_expect_reads_a_variable_written_during_the_run() -> None:
    result = _run(
        {
            "name": "s",
            "steps": [_parse("v", "a", '{"a":"done"}')],
            "expect": [{"var": {"name": "v", "matches": "^done$"}}],
        }
    )
    assert result.ok, result.failure


def test_if_condition_reads_the_variable() -> None:
    result = _run(
        {
            "name": "s",
            "steps": [
                _parse("v", "a", '{"a":"yes"}'),
                {
                    "if": {
                        "condition": {"var": {"name": "v", "contains": ["yes"]}},
                        "then": [{"assert": [{"exists": {"id": "nope-not-there"}}]}],
                    }
                },
            ],
        }
    )
    # The condition held, so the branch ran and its failing assertion failed the scenario.
    assert not result.ok


def test_var_alone_is_not_re_polled() -> None:
    clock = FakeClock()
    run_scenario(
        FakeDriver([el("x", "X")]),
        _scenario(
            {"name": "s", "steps": [{"assert": [{"var": {"name": "gone", "contains": ["a"]}}]}]}
        ),
        clock=clock,
    )
    assert clock.now() < 1.0


# --- the unquotable flag ---


def test_http_saved_body_is_flagged_when_the_request_used_a_secret() -> None:
    d = DerivedSecrets()
    spec = HttpRequest.model_validate(
        {"url": "https://x.test", "headers": {"A": "${secrets.T}"}, "saveBody": "b"}
    )
    flag_saved_body(spec, d, completed=True)
    assert d.unquotable == {"b"} and d.secret_vars == set()


def test_http_flag_follows_a_flagged_variable_and_clears_on_a_clean_write() -> None:
    d = DerivedSecrets()
    d.unquotable.add("login")
    flagged = HttpRequest.model_validate({"url": "https://x.test/${vars.login}", "saveBody": "b"})
    flag_saved_body(flagged, d, completed=True)
    assert "b" in d.unquotable
    clean = HttpRequest.model_validate({"url": "https://x.test", "saveBody": "b"})
    flag_saved_body(clean, d, completed=False)  # not completed: keeps the flag
    assert "b" in d.unquotable
    flag_saved_body(clean, d, completed=True)
    assert "b" not in d.unquotable


def test_parse_json_carries_the_flag_without_masking() -> None:
    d = DerivedSecrets()
    d.unquotable.add("login")
    spec = ParseJson.model_validate(
        {"from": "${vars.login}", "extract": [{"var": "tok", "path": "t"}]}
    )
    record_parse_json(spec, ["tok"], {"vars.tok": "1"}, d, completed=True)
    assert d.unquotable == {"login", "tok"} and d.secret_vars == set() and d.values == []


def test_eval_carries_the_flag_through_count() -> None:
    d = DerivedSecrets()
    d.unquotable.add("login")
    spec = Eval.model_validate(
        {"from": "${vars.login}", "ops": [{"split": ","}, "count"], "into": {"var": "n"}}
    )
    record_eval(spec, {"vars.n": "3"}, d, completed=True)
    assert d.unquotable == {"login", "n"} and d.secret_vars == set()


def test_a_clean_eval_clears_the_flag() -> None:
    d = DerivedSecrets()
    d.unquotable.add("n")
    spec = Eval.model_validate({"from": "abc", "ops": ["trim"], "into": {"var": "n"}})
    record_eval(spec, {"vars.n": "abc"}, d, completed=True)
    assert d.unquotable == set()


def test_totp_otp_and_email_outputs_are_flagged_in_a_run() -> None:
    result = _run(
        {
            "name": "s",
            "steps": [
                {"totp": {"secret": "JBSWY3DPEHPK3PXP", "into": {"var": "code"}}},
                {"assert": [{"var": {"name": "code", "contains": ["zzz-never"]}}]},
            ],
        }
    )
    assert not result.ok
    code = next(o for o in result.steps if o.assertion_results).assertion_results[0]
    # The code is a generated one-time password: its value must not be quoted.
    assert "value:" not in code.reason


# --- values that can grant access are flagged whatever their inputs were ---


class _Runner:
    """Just enough of a step runner for `_flag_access_values`, which reads `state.derived` alone."""

    def __init__(self, derived: DerivedSecrets) -> None:
        self.state = SimpleNamespace(derived=derived)


def _flag(step: dict[str, Any], *, completed: bool = True) -> DerivedSecrets:
    derived = DerivedSecrets()
    runner: Any = _Runner(derived)
    _StepRunner._flag_access_values(runner, Step.model_validate(step), completed=completed)
    return derived


def test_email_totp_and_otp_outputs_are_flagged() -> None:
    email = {
        "email": {
            "match": {"subjectMatches": "code"},
            "extract": {"bodyMatches": r"\d{6}", "var": "mail_code"},
            "timeout": 5,
        }
    }
    assert _flag(email).unquotable == {"mail_code"}
    assert _flag({"totp": {"secret": "JBSWY3DPEHPK3PXP", "into": {"var": "a"}}}).unquotable == {"a"}
    assert _flag({"otp": {"from": "gen", "into": {"var": "b"}}}).unquotable == {"b"}
    # A register-only `totp` writes no variable.
    assert _flag({"totp": {"secret": "JBSWY3DPEHPK3PXP", "name": "gen"}}).unquotable == set()


def test_a_parallel_child_that_used_a_secret_flags_its_saved_body() -> None:
    step = {
        "parallel": {
            "steps": [
                {
                    "http": {
                        "url": "https://e.test/a",
                        "headers": {"A": "${secrets.T}"},
                        "saveBody": "x",
                    }
                },
                {"http": {"url": "https://e.test/b", "saveBody": "y"}},
            ]
        }
    }
    assert _flag(step).unquotable == {"x"}


def test_parse_json_clears_the_flag_only_on_a_completed_clean_write() -> None:
    d = DerivedSecrets()
    d.unquotable.add("tok")
    spec = ParseJson.model_validate({"from": '{"t":1}', "extract": [{"var": "tok", "path": "t"}]})
    record_parse_json(spec, ["tok"], {"vars.tok": "1"}, d, completed=False)
    assert d.unquotable == {"tok"}
    record_parse_json(spec, ["tok"], {"vars.tok": "1"}, d, completed=True)
    assert d.unquotable == set()


def test_a_failed_excludes_on_a_quiet_token_shows_no_excerpt() -> None:
    derived = DerivedSecrets()
    derived.unquotable.add("code")
    a = Assertion.model_validate({"var": {"name": "page", "excludes": ["${vars.code}"]}})
    scope = derived.scope({"vars.page": "hello code=839201 bye", "vars.code": "839201"})
    r = evaluate_one([], a, ctx=EvalContext(vars=scope))
    assert not r.ok and "839201" not in r.reason + r.detail and "value:" not in r.reason
    assert "${vars.code}" in r.reason


def test_json_equals_fails_when_its_token_substitutes_to_empty() -> None:
    body = {"json": {"path": "state", "equals": "${vars.want}"}}
    ok, reason, _ = _check(body, '{"state": ""}', extra={"vars.want": ""})
    assert not ok and "empty string" in reason and "${vars.want}" in reason
    # A literal empty `equals` stays a deliberate check.
    assert _check({"json": {"path": "state", "equals": ""}}, '{"state": ""}')[0]
