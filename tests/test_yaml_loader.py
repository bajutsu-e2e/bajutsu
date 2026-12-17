"""Tests for the private YAML loader (bajutsu.common._yaml)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
import yaml.resolver

from bajutsu.common import _yaml


def test_true_false_still_resolve_to_bool() -> None:
    assert _yaml.safe_load("a: true\nb: false\nc: TRUE\nd: False\n") == {
        "a": True,
        "b": False,
        "c": True,
        "d": False,
    }


def test_on_off_yes_no_stay_strings() -> None:
    loaded = _yaml.safe_load("on: a\noff: b\nyes: c\nno: d\n")
    assert list(loaded) == ["on", "off", "yes", "no"]


def test_loader_owns_its_resolver_mapping() -> None:
    # The customisation must land in `_Loader.__dict__`; the mapping it starts from is inherited
    # from `yaml.resolver.Resolver` and shared with every other loader in the process.
    assert (
        _yaml._Loader.yaml_implicit_resolvers is not yaml.resolver.Resolver.yaml_implicit_resolvers
    )


def test_base_loader_keeps_yaml_1_1_bools() -> None:
    # Importing `bajutsu.common._yaml` (`tests/conftest.py` pulls in `bajutsu` for every test) must not
    # change what a plain `yaml.safe_load` elsewhere in the process returns — a leak here turns
    # `x is True` assertions into permanently-passing dead code.
    assert yaml.safe_load("a: true\nb: false\nc: on\nd: yes\n") == {
        "a": True,
        "b": False,
        "c": True,
        "d": True,
    }


def test_safe_dump_emits_plain_booleans() -> None:
    # The dump side shares the resolver: `yaml.safe_dump`'s `SafeDumper` re-resolves each scalar to
    # pick its style, so with bool resolution stripped the emitter fell back to `!!bool 'false'` in
    # every recorded scenario (`bajutsu/common/scenario/serialize.py`). Every other serialize test
    # round-trips through `load_scenarios`, which accepts `!!bool 'false'` too — nothing else pins
    # the emitted form.
    assert _yaml.safe_dump({"erase": False, "negate": True}) == "erase: false\nnegate: true\n"


def _nested_aliases(depth: int, width: int = 9) -> str:
    """A mapping whose every entry is a list of *width* aliases to the entry before it."""
    lines = [f"a0: &a0 [{', '.join(['x'] * width)}]"]
    lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * width)}]" for i in range(1, depth)]
    return "\n".join(lines) + "\n"


def test_an_anchor_reused_a_few_times_loads() -> None:
    text = "seed: &seed {secret: s, digits: 6}\nfirst: *seed\nsecond: {<<: *seed, digits: 8}\n"
    assert _yaml.safe_load(text) == {
        "seed": {"secret": "s", "digits": 6},
        "first": {"secret": "s", "digits": 6},
        "second": {"secret": "s", "digits": 8},
    }


def test_a_large_file_without_aliases_loads() -> None:
    # The bound is on what aliases add, never on the size of the text itself.
    count = _yaml.MAX_ALIAS_EXPANSION + 1
    assert len(_yaml.safe_load("- x\n" * count)) == count


def test_aliases_up_to_the_bound_load() -> None:
    # 9 + 81 + 729 + 6561 scalars, each list counted once per reference: well under the bound.
    assert len(_yaml.safe_load(_nested_aliases(4))["a3"]) == 9


@pytest.mark.parametrize("depth", [7, 40])
def test_nested_aliases_past_the_bound_are_refused(depth: int) -> None:
    with pytest.raises(_yaml.AliasExpansionError, match="aliases expand to more than 100000"):
        _yaml.safe_load(_nested_aliases(depth))


def test_the_refusal_is_a_yaml_error_and_a_value_error() -> None:
    # Callers catch one or the other for "this file does not load"; both must see the refusal.
    with pytest.raises(yaml.YAMLError):
        _yaml.safe_load(_nested_aliases(40))
    with pytest.raises(ValueError, match="aliases expand"):
        _yaml.safe_load(_nested_aliases(40))


def test_nested_merge_keys_past_the_bound_are_refused() -> None:
    lines = ["m0: &m0 {k: v}"]
    lines += [f"m{i}: &m{i} {{<<: [*m{i - 1}, *m{i - 1}]}}" for i in range(1, 40)]
    with pytest.raises(_yaml.AliasExpansionError):
        _yaml.safe_load("\n".join(lines) + "\n")


def test_every_entry_point_of_the_loader_is_bounded() -> None:
    text = _nested_aliases(40)
    with pytest.raises(_yaml.AliasExpansionError):
        _yaml.compose_documents(text)
    with pytest.raises(_yaml.AliasExpansionError):
        yaml.compose(text, Loader=_yaml._Loader)
    with pytest.raises(_yaml.AliasExpansionError):
        _yaml.compose_documents("a: 1\n---\n" + text)


@pytest.mark.parametrize("text", ["&a [*a, x]\n", "&a {k: {again: *a}}\n", "- &a [[*a]]\n- *a\n"])
def test_a_recursive_alias_is_refused(text: str) -> None:
    with pytest.raises(_yaml.AliasExpansionError, match="refers to a node that contains it"):
        _yaml.safe_load(text)


def test_the_bound_covers_every_document_of_a_stream() -> None:
    # Each document alone stays under the bound; the stream together passes it.
    half = _nested_aliases(5)
    assert len(_yaml.compose_documents(half)) == 1
    with pytest.raises(_yaml.AliasExpansionError, match="aliases expand to more than"):
        _yaml.compose_documents(half + "---\n" + half)


def test_the_repository_yaml_stays_under_the_bound() -> None:
    root = Path(__file__).resolve().parent.parent
    paths = [p for d in ("demos", "tests/fixtures") for p in (root / d).rglob("*.y*ml")]
    assert paths
    for path in paths:
        try:
            _yaml.compose_documents(path.read_text(encoding="utf-8"))
        except _yaml.AliasExpansionError:
            pytest.fail(f"{path} exceeds the alias bound")
        except (yaml.YAMLError, UnicodeDecodeError):
            continue  # a fixture that is malformed on purpose


# --- repeated mapping keys (issue #2980) --- #

_DUPLICATE_EXPECT = """\
name: dup-expect
steps:
  - tap: {id: submit}
expect:
  - exists: {id: a}
expect:
  - exists: {id: b}
"""


def test_a_repeated_key_is_refused_naming_the_key_and_both_lines() -> None:
    with pytest.raises(_yaml.DuplicateKeyError) as caught:
        _yaml.safe_load(_DUPLICATE_EXPECT)
    error = caught.value
    assert "the key 'expect' is repeated (first written on line 4)" in str(error)
    assert error.problem_mark is not None and error.problem_mark.line + 1 == 6


@pytest.mark.parametrize(
    "text",
    [
        "- tap: {id: a}\n  assert: [x]\n  assert: [y]\n",  # a step, nested in a sequence
        "outer: {k: 1, k: 2}\n",  # flow style
        "a: 1\n'a': 2\n",  # quoting does not make a different string key
        "base: &b {k: 1, k: 2}\nuse: *b\n",  # inside an anchored node
        "a: 1\n---\nk: 1\nk: 2\n",  # a later document of a stream
    ],
)
def test_a_repeated_key_is_refused_at_any_depth(text: str) -> None:
    with pytest.raises(_yaml.DuplicateKeyError):
        _yaml.compose_documents(text)


def test_the_repeat_nearest_the_top_of_the_file_is_the_one_reported() -> None:
    text = "a:\n  - {k: 1, k: 2}\n  - x: {m: 1, m: 2}\nb:\n  j: 1\n  j: 2\n"
    with pytest.raises(_yaml.DuplicateKeyError, match="the key 'k' is repeated"):
        _yaml.safe_load(text)
    # A repeat nested under a mapping that repeats a key further down is still the nearest.
    with pytest.raises(_yaml.DuplicateKeyError, match="the key 'k' is repeated"):
        _yaml.safe_load("a: {k: 1, k: 2}\nb: 1\nb: 2\n")


def test_the_duplicate_refusal_is_a_yaml_error_and_a_value_error() -> None:
    with pytest.raises(yaml.YAMLError):
        _yaml.safe_load("k: 1\nk: 2\n")
    with pytest.raises(ValueError, match="is repeated"):
        _yaml.safe_load("k: 1\nk: 2\n")


def test_composing_alone_refuses_a_repeated_key() -> None:
    # The lint and edit paths compose without constructing.
    with pytest.raises(_yaml.DuplicateKeyError):
        yaml.compose("k: 1\nk: 2\n", Loader=_yaml._Loader)


def test_overriding_a_merged_key_is_not_a_repeat() -> None:
    text = (
        "base: &base {k: 1, other: 2}\n"
        "mid: &mid\n  <<: *base\n  k: 3\n"
        "top:\n  <<: *mid\n  k: 4\n"
        "both:\n  <<: [*base, *mid]\n"
        "two:\n  <<: *base\n  <<: *mid\n"
    )
    loaded = _yaml.safe_load(text)
    assert loaded["mid"] == {"k": 3, "other": 2}
    assert loaded["top"] == {"k": 4, "other": 2}
    assert loaded["both"] == {"k": 1, "other": 2}
    # Two `<<:` entries in one mapping are merges, not a repeat; the later one wins.
    assert loaded["two"] == {"k": 3, "other": 2}


def test_keys_of_different_types_or_mappings_are_not_repeats() -> None:
    assert _yaml.safe_load("1: a\n'1': b\n") == {1: "a", "1": "b"}
    assert _yaml.safe_load("a: {k: 1}\nb: {k: 2}\n") == {"a": {"k": 1}, "b": {"k": 2}}


def test_a_scenario_with_two_expect_blocks_fails_to_load() -> None:
    from bajutsu.common.scenario.load import load_scenario_file

    with pytest.raises(ValueError, match="the key 'expect' is repeated"):
        load_scenario_file(_DUPLICATE_EXPECT)


def test_a_config_with_a_repeated_key_fails_to_load() -> None:
    from bajutsu.common.config.resolve import load_config

    text = "targets:\n  t:\n    platform: web\n    subject: {url: 'http://x/'}\n    subject: {url: 'http://y/'}\n"
    with pytest.raises(ValueError, match="the key 'subject' is repeated"):
        load_config(text)


def test_the_repository_yaml_repeats_no_key() -> None:
    root = Path(__file__).resolve().parent.parent
    paths = [p for d in ("demos", "tests/fixtures") for p in (root / d).rglob("*.y*ml")]
    assert paths
    for path in paths:
        try:
            _yaml.compose_documents(path.read_text(encoding="utf-8"))
        except _yaml.DuplicateKeyError as e:
            pytest.fail(f"{path} repeats a key: {e.problem}")
        except (yaml.YAMLError, UnicodeDecodeError):
            continue  # a fixture that is malformed on purpose
