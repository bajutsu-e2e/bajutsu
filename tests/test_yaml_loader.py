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
