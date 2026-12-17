"""Tests for data-driven scenarios (data / dataFile + expand_data)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from bajutsu.common.lint import lint_text
from bajutsu.common.scenario import Assertion, Scenario, Step, expand_data, load_scenarios, read_csv
from bajutsu.common.scenario.load_expanded import load_expanded_scenarios


def _no_csv(_ref: str) -> list[dict[str, str]]:
    raise AssertionError("CSV resolver should not be called for inline data")


def test_inline_data_expands_per_row() -> None:
    scns = load_scenarios(
        """
- name: search
  data:
    - { q: dog }
    - { q: cat }
  steps:
    - type: { into: { id: search.field }, text: "${row.q}" }
  expect:
    - exists: { idMatches: "result.*" }
"""
    )
    out = expand_data(scns, _no_csv)
    assert len(out) == 2
    assert out[0].steps[0].type is not None and out[0].steps[0].type.text == "dog"
    assert out[1].steps[0].type is not None and out[1].steps[0].type.text == "cat"
    # Derived names carry the row, and data is cleared on the instances.
    assert out[0].name == "search [row 1: q=dog]"
    assert out[1].name == "search [row 2: q=cat]"
    assert all(s.data is None and s.data_file is None for s in out)


def test_non_data_scenario_passes_through() -> None:
    scns = load_scenarios("- name: s\n  steps:\n    - tap: { id: x }\n")
    out = expand_data(scns, _no_csv)
    assert len(out) == 1 and out[0] is scns[0]


def test_data_file_uses_resolver() -> None:
    scns = load_scenarios(
        '- name: s\n  dataFile: cases.csv\n  steps:\n    - tap: { id: "${row.target}" }\n'
    )
    rows = read_csv("target\nbtn.a\nbtn.b\n")
    out = expand_data(scns, lambda ref: rows if ref == "cases.csv" else [])
    assert [s.steps[0].tap.id for s in out] == ["btn.a", "btn.b"]  # type: ignore[union-attr]


def test_read_csv_parses_header_and_rows() -> None:
    rows = read_csv("q,lang\ndog,en\nねこ,ja\n")
    assert rows == [{"q": "dog", "lang": "en"}, {"q": "ねこ", "lang": "ja"}]


def test_data_and_datafile_are_mutually_exclusive() -> None:
    with pytest.raises(ValidationError):
        load_scenarios(
            "- name: s\n  data: [{q: a}]\n  dataFile: x.csv\n  steps:\n    - tap: { id: x }\n"
        )


def test_row_substitution_reaches_preconditions() -> None:
    scns = load_scenarios(
        """
- name: s
  data:
    - { loc: ja_JP }
  preconditions:
    device: { ios: { locale: "${row.loc}" } }
  steps:
    - tap: { id: x }
"""
    )
    out = expand_data(scns, _no_csv)
    assert out[0].preconditions.device.ios.locale == "ja_JP"


def test_row_substitution_into_multiple_fields_stays_fully_typed() -> None:
    # A single row that interpolates into several distinct fields (and several distinct steps)
    # must still yield a fully-typed Scenario — nested models built, not raw dicts left behind.
    scns = load_scenarios(
        """
- name: multi
  data:
    - { q: dog, target: btn.go, loc: en_US }
  preconditions:
    device: { ios: { locale: "${row.loc}" } }
  steps:
    - type: { into: { id: search.field }, text: "${row.q}" }
    - tap: { id: "${row.target}" }
  expect:
    - value: { sel: { id: out }, equals: "${row.q}" }
"""
    )
    out = expand_data(scns, _no_csv)
    assert len(out) == 1
    s = out[0]
    # Every substituted field carries through, and nested models are real objects (not raw dicts).
    assert s.preconditions.device.ios.locale == "en_US"
    assert s.steps[0].type is not None and s.steps[0].type.text == "dog"
    assert s.steps[1].tap is not None and s.steps[1].tap.id == "btn.go"
    assert s.expect[0].value is not None and s.expect[0].value.sel.id == "out"
    assert s.expect[0].value.equals == "dog"
    assert s.data is None and s.data_file is None


def test_expanded_rows_are_fully_typed_models() -> None:
    # The optimization hoists model_dump out of the per-row loop but keeps Scenario.model_validate
    # per row, so each derived row is a *fully constructed* model — nested fields are typed objects,
    # not raw dicts. This is the guard against regressing to model_construct(dict), which would leave
    # steps/expect as dicts (passing no value through, breaking every downstream consumer): the
    # isinstance checks below fail under that construction, and attribute access proves the
    # interpolated values landed in the typed tree.
    scns = load_scenarios(
        """
- name: guarded
  data:
    - { sub: within }
  steps:
    - tap: { idMatches: "btn.${row.sub}" }
  expect:
    - exists: { id: "panel.${row.sub}" }
"""
    )
    out = expand_data(scns, _no_csv)
    assert len(out) == 1
    s = out[0]
    assert isinstance(s.steps[0], Step)  # not a dict — full model construction, not model_construct
    assert isinstance(s.expect[0], Assertion)
    assert s.steps[0].tap is not None and s.steps[0].tap.id_matches == "btn.within"
    assert s.expect[0].exists is not None and s.expect[0].exists.sel.id == "panel.within"


def test_data_scenario_without_row_tokens_expands_per_row() -> None:
    # A data scenario whose body references no ${row.*} token still produces one fully-typed
    # instance per row, with the row name set and the data source cleared.
    scns = load_scenarios(
        """
- name: smoke
  data:
    - { unused: a }
    - { unused: b }
  steps:
    - tap: { id: x }
"""
    )
    out = expand_data(scns, _no_csv)
    assert len(out) == 2
    assert out[0].name == "smoke [row 1: unused=a]"
    assert out[1].name == "smoke [row 2: unused=b]"
    assert all(s.data is None and s.data_file is None for s in out)
    assert all(s.steps[0].tap is not None and s.steps[0].tap.id == "x" for s in out)


def test_row_instances_do_not_share_nested_models() -> None:
    # Each row is its own freshly-validated scenario, so per-scenario mutation downstream (e.g.
    # `run` sets preconditions.erase / launch_env per scenario) cannot leak across rows of the
    # same source — the shared base dict is consumed by independent model_validate calls.
    scns = load_scenarios(
        """
- name: iso
  data:
    - { unused: a }
    - { unused: b }
  steps:
    - tap: { id: x }
"""
    )
    out = expand_data(scns, _no_csv)
    assert out[0].preconditions is not out[1].preconditions
    out[0].preconditions.subject.launch.env["k"] = "v"
    assert out[1].preconditions.subject.launch.env == {}


def test_empty_inline_data_fails_to_load() -> None:
    text = (
        "- name: kept\n  steps:\n    - tap: { id: x }\n"
        "- name: per-user\n  data: []\n  steps:\n    - tap: { id: x }\n"
    )
    with pytest.raises(ValidationError, match="data has no rows"):
        load_scenarios(text)
    # Lint loads without expanding, so the load-time refusal is what it reports.
    assert any("data has no rows" in e for e in lint_text(text))


def test_expand_data_refuses_empty_inline_data_built_without_validation() -> None:
    scns = load_scenarios("- name: per-user\n  data: [{ n: a }]\n  steps:\n    - tap: { id: x }\n")
    scns[0].data = []
    with pytest.raises(ValueError, match=r"scenario 'per-user': data has no rows"):
        expand_data(scns, _no_csv)


def test_header_only_data_file_fails_instead_of_dropping_the_scenario(tmp_path: Path) -> None:
    (tmp_path / "users.csv").write_text("user,pass\n", encoding="utf-8")
    scenario = tmp_path / "s.yaml"
    scenario.write_text(
        "- name: per-user\n  dataFile: users.csv\n  steps:\n    - tap: { id: login }\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"scenario 'per-user': dataFile 'users.csv' has no rows"):
        load_expanded_scenarios(scenario)


def test_schema_publishes_the_minimum_row_count() -> None:
    # A schema-aware editor reads the exported schema, never the validator.
    assert Scenario.model_json_schema()["properties"]["data"]["minItems"] == 1


_TYPO = """
- name: login
  data:
    - {user: alice, pas: secret}
  steps:
    - type: {into: {id: password}, text: "pw-${row.pass}"}
"""


def test_token_naming_no_column_fails_instead_of_staying_literal() -> None:
    # Left as text, an assertion such as `notExists: {label: "Error for ${row.usr}"}` always passes.
    with pytest.raises(ValueError, match=r"'login': row 1 has no column for \['row\.pass'\]"):
        expand_data(load_scenarios(_TYPO), _no_csv)


def test_token_missing_from_one_row_names_that_row() -> None:
    text = """
- name: s
  data:
    - {q: a}
    - {r: b}
  steps:
    - tap: {id: "x.${row.q}"}
"""
    with pytest.raises(ValueError, match=r"row 2 has no column for \['row\.q'\]"):
        expand_data(load_scenarios(text), _no_csv)


def test_row_token_without_data_fails() -> None:
    text = """
- name: s
  steps:
    - tap: {id: "x.${row.q}"}
"""
    with pytest.raises(ValueError, match=r"'s': \['row\.q'\] used without `data` or `dataFile`"):
        expand_data(load_scenarios(text), _no_csv)


def test_other_namespaces_survive_row_expansion() -> None:
    text = """
- name: s
  data:
    - {q: a}
  steps:
    - type: {into: {id: f}, text: "${row.q}-${vars.token}"}
"""
    (out,) = expand_data(load_scenarios(text), _no_csv)
    assert out.steps[0].type is not None
    assert out.steps[0].type.text == "a-${vars.token}"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("user,pass\nalice\n", "CSV line 2: expected 2 fields to match the header, got 1"),
        ("user,pass\nalice,pw\nbob,pw,extra\n", "CSV line 3: expected 2 fields .* got 3"),
    ],
)
def test_read_csv_refuses_a_row_whose_field_count_differs_from_the_header(
    text: str, message: str
) -> None:
    # `DictReader` would fill the short row with `None`, which interpolation splices as "None".
    with pytest.raises(ValueError, match=message):
        read_csv(text)


@pytest.mark.parametrize("data", ["", "  data:\n    - {q: a}\n"])
def test_row_token_in_prose_fields_is_not_a_binding(data: str) -> None:
    # `description` and `from` reach no step, so a `${row.*}` there is a note about the feature.
    text = f"""
- name: s
  description: "proves ${{row.*}} substitution"
  from: "check that ${{row.user}} logs in"
{data}  steps:
    - tap: {{id: x}}
"""
    (out,) = expand_data(load_scenarios(text), _no_csv)
    assert out.description == "proves ${row.*} substitution"


def test_ragged_data_file_names_the_scenario_and_the_file(tmp_path: Path) -> None:
    (tmp_path / "users.csv").write_text("user,pass\nalice\n", encoding="utf-8")
    scenario = tmp_path / "s.yaml"
    scenario.write_text(
        "- name: per-user\n  dataFile: users.csv\n  steps:\n    - tap: { id: login }\n",
        encoding="utf-8",
    )
    with pytest.raises(
        ValueError, match=r"scenario 'per-user': dataFile 'users.csv': CSV line 2: expected 2"
    ):
        load_expanded_scenarios(scenario)
