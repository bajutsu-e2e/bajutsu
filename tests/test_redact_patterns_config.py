"""Loading, validating, and merging `redact.patterns` (BE-0539 unit 1)."""

from __future__ import annotations

from dataclasses import replace

import pytest
from pydantic import ValidationError

from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.config.schema._merge import merge_layer
from bajutsu.common.runner.pipeline import (
    RedactPatternConflict,
    _union_redact,
    union_redact_patterns,
)
from bajutsu.common.scenario import Redact, RedactPattern, load_scenario_file

_EMAIL = {"name": "email", "regex": r"[a-z]+@[a-z]+\.com"}


def _config(*, defaults: str = "[]", target: str = "[]") -> str:
    return (
        f"defaults: {{ evidence: {{ redact: {{ patterns: {defaults} }} }} }}\n"
        "targets:\n"
        "  t:\n"
        "    platform: ios\n"
        "    subject: { id: com.x }\n"
        f"    evidence: {{ redact: {{ patterns: {target} }} }}\n"
    )


def _eff(target: str = "t", patterns: list[RedactPattern] | None = None) -> Effective:
    eff = resolve(load_config(_config()), "t")
    return replace(eff, target=target, redact=Redact(patterns=patterns or []))


def test_replace_defaults_to_the_rule_name() -> None:
    assert RedactPattern.model_validate(_EMAIL).replace == "[masked:email]"


def test_an_empty_replace_stops_the_load() -> None:
    # A masked field must still read as filled to the screen fingerprint.
    with pytest.raises(ValidationError, match="cannot be empty"):
        RedactPattern.model_validate({**_EMAIL, "replace": ""})


@pytest.mark.parametrize(
    "regex",
    ["(", r"(a)\1", r"(?=a)a", r"(?<!a)b", "a*", "^$", "x|"],
)
def test_an_unusable_regex_stops_the_load_naming_the_rule(regex: str) -> None:
    with pytest.raises(ValidationError, match="rule 'bad'"):
        RedactPattern(name="bad", regex=regex)


def test_a_nested_quantifier_loads_because_re2_matches_it_in_linear_time() -> None:
    RedactPattern(name="nested", regex="(a+)+$")


def test_duplicate_names_stop_the_load() -> None:
    with pytest.raises(ValidationError, match="two rules are named 'email'"):
        Redact.model_validate({"patterns": [_EMAIL, _EMAIL]})


def test_duplicate_names_within_one_layer_are_not_collapsed_by_the_merge() -> None:
    text = _config(
        defaults="[{ name: a, regex: x }]",
        target="[{ name: a, regex: x }, { name: a, regex: x }]",
    )
    with pytest.raises(ValueError, match="two rules are named 'a'"):
        resolve(load_config(text), "t")


def test_a_target_adds_to_the_inherited_rules() -> None:
    text = _config(defaults="[{ name: a, regex: x }]", target="[{ name: b, regex: y }]")
    assert [p.name for p in resolve(load_config(text), "t").redact.patterns] == ["a", "b"]


def test_an_empty_target_list_keeps_the_inherited_rules() -> None:
    text = _config(defaults="[{ name: a, regex: x }]")
    assert [p.name for p in resolve(load_config(text), "t").redact.patterns] == ["a"]


def test_an_identical_redefinition_collapses_into_one_rule() -> None:
    # The default `replace` written out is the same definition as leaving it out.
    text = _config(
        defaults="[{ name: a, regex: x }]",
        target="[{ name: a, regex: x, replace: '[masked:a]' }]",
    )
    assert len(resolve(load_config(text), "t").redact.patterns) == 1


@pytest.mark.parametrize("entry", ["{ name: a, regex: y }", "{ name: a, regex: x, replace: z }"])
def test_a_different_definition_under_an_inherited_name_stops_the_load(entry: str) -> None:
    with pytest.raises(ValueError, match="rule 'a' is already declared"):
        load_config(_config(defaults="[{ name: a, regex: x }]", target=f"[{entry}]"))


def test_a_null_target_list_stops_the_load() -> None:
    with pytest.raises(ValueError, match=r"evidence\.redact\.patterns: null cannot clear it"):
        load_config(_config(defaults="[{ name: a, regex: x }]", target="null"))


def test_merge_layer_refuses_a_null_patterns() -> None:
    base = {"evidence": {"redact": {"patterns": [_EMAIL]}}}
    with pytest.raises(ValueError, match="null cannot clear it"):
        merge_layer(base, {"evidence": {"redact": {"patterns": None}}})


def test_the_run_union_collapses_equal_rules() -> None:
    rule = RedactPattern.model_validate(_EMAIL)
    other = RedactPattern(name="b", regex="y")
    merged = _union_redact([_eff("app", [rule]), _eff("web", [rule, other])])
    assert merged.patterns == [rule, other]


def test_the_run_union_names_both_conflicting_targets() -> None:
    effs = [
        _eff("app", [RedactPattern(name="a", regex="x")]),
        _eff("web", [RedactPattern(name="a", regex="y")]),
    ]
    with pytest.raises(RedactPatternConflict, match="'app' and 'web' declare rule 'a'"):
        union_redact_patterns(effs)


def test_a_scenario_may_not_declare_patterns() -> None:
    text = (
        "- name: s\n"
        "  redact: { patterns: [ { name: a, regex: x } ] }\n"
        "  steps: [ { tap: { id: ok } } ]\n"
    )
    with pytest.raises(ValidationError, match="not allowed in a scenario"):
        load_scenario_file(text)


def test_a_scenario_may_still_declare_the_other_redact_lists() -> None:
    text = "- name: s\n  redact: { labels: [pin] }\n  steps: [ { tap: { id: ok } } ]\n"
    assert load_scenario_file(text).scenarios[0].redact is not None
