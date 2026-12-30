"""Tests for recovering each scenario's verbatim YAML from its source file.

`scenario_sources` composes the raw node tree instead of re-serializing the parsed model, so a
report can show a scenario exactly as authored — comments, formatting, and all — plus each of its
steps' original line number.
"""

from __future__ import annotations

import yaml

from bajutsu.common.scenario import load_scenario_file
from bajutsu.common.scenario.raw_source import scenario_sources


def test_scenario_sources_keeps_comments_verbatim() -> None:
    text = (
        "# suite header\n"
        "- name: demo\n"
        "  # verify the happy path\n"
        "  steps:\n"
        "    - tap: { id: a }  # open it\n"
        "    - tap: { id: b }\n"
    )
    [src] = scenario_sources(text)
    assert src.text == text.rstrip("\n")
    assert src.step_lines == [5, 6]


def test_scenario_sources_attaches_a_scenario_own_leading_comment() -> None:
    # A comment directly above a scenario's own `- name:` line belongs to it and survives in its
    # slice; the file's own leading comment (separated by a blank line) does not bleed into it.
    text = (
        "# file header, unrelated to either scenario\n"
        "\n"
        "# login flow\n"
        "- name: login\n"
        "  steps:\n"
        "    - tap: { id: a }\n"
        "\n"
        "- name: logout\n"
        "  steps:\n"
        "    - tap: { id: b }\n"
    )
    login, logout = scenario_sources(text)
    assert login.text.splitlines()[0] == "# login flow"
    assert "file header" not in login.text
    assert logout.text.splitlines()[0] == "- name: logout"


def test_scenario_sources_aligns_with_load_scenario_file() -> None:
    text = "scenarios:\n  - name: a\n    steps: []\n    expect:\n      - exists:\n          id: none\n          negate: true\n  - name: b\n    steps: []\n    expect:\n      - exists:\n          id: none\n          negate: true\n"
    sources = scenario_sources(text)
    scenarios = load_scenario_file(text).scenarios
    assert len(sources) == len(scenarios) == 2


def test_scenario_sources_masks_a_literal_totp_secret() -> None:
    text = (
        "- name: 2fa\n"
        "  steps:\n"
        "    - totp:\n"
        "        secret: JBSWY3DPEHPK3PXP\n"
        "        into: { var: code }\n"
    )
    [src] = scenario_sources(text)
    assert "JBSWY3DPEHPK3PXP" not in src.text
    assert "<redacted>" in src.text


def test_scenario_sources_keeps_a_totp_secret_reference() -> None:
    text = (
        "- name: 2fa\n"
        "  steps:\n"
        "    - totp:\n"
        "        secret: ${secrets.TOTP_SEED}\n"
        "        into: { var: code }\n"
    )
    [src] = scenario_sources(text)
    assert "${secrets.TOTP_SEED}" in src.text


def test_scenario_sources_masks_a_block_scalar_totp_secret() -> None:
    # A `|`/`>` block-scalar secret spans multiple lines; the splice must keep the `secret:` key
    # (not just blank the whole line) and must not eat the sibling `into:` key that follows.
    text = (
        "- name: 2fa\n"
        "  steps:\n"
        "    - tap: { id: a }\n"
        "    - totp:\n"
        "        secret: |\n"
        "          JBSWY3DPEHPK3PXP\n"
        "        into: { var: code }\n"
        "    - tap: { id: submit }\n"
    )
    [src] = scenario_sources(text)
    assert "JBSWY3DPEHPK3PXP" not in src.text
    assert "secret: <redacted>" in src.text
    assert "into: { var: code }" in src.text  # the following sibling key survives
    assert "tap: { id: submit }" in src.text  # and the step after the totp step survives
    parsed = yaml.safe_load(src.text)
    totp_step = parsed[0]["steps"][1]
    assert totp_step["totp"]["secret"] == "<redacted>"
    assert totp_step["totp"]["into"] == {"var": "code"}


def test_scenario_sources_finds_a_nested_totp_secret() -> None:
    # `totp` can appear inside a container step's own nested steps (if/forEach/web), mirroring
    # `serialize._mask_totp_secrets`'s own reach.
    text = (
        "- name: 2fa\n"
        "  steps:\n"
        "    - if:\n"
        "        condition: { exists: { id: a } }\n"
        "        then:\n"
        "          - totp: { secret: JBSWY3DPEHPK3PXP, into: { var: code } }\n"
    )
    [src] = scenario_sources(text)
    assert "JBSWY3DPEHPK3PXP" not in src.text


def test_scenario_sources_empty_steps_yields_no_lines() -> None:
    text = "- name: demo\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n"
    [src] = scenario_sources(text)
    assert src.step_lines == []


def test_scenario_sources_leaves_an_aliased_totp_secret_alone() -> None:
    # The alias resolves to the anchored node, whose marks point into the first scenario. The
    # second scenario's slice holds no literal seed, so nothing in it changes (issue #3040).
    text = (
        "- name: first\n"
        "  steps:\n"
        "    - totp: { secret: &seed JBSWY3DPEHPK3PXP, into: { var: code } }\n"
        "    - tap: { id: a }\n"
        "    - tap: { id: b }\n"
        "    - tap: { id: c }\n"
        "- name: second\n"
        "  steps:\n"
        "    - totp: { secret: *seed, into: { var: code } }\n"
    )
    first, second = scenario_sources(text)
    assert "JBSWY3DPEHPK3PXP" not in first.text
    assert "<redacted>" in first.text
    assert second.text == (
        "- name: second\n  steps:\n    - totp: { secret: *seed, into: { var: code } }"
    )


def test_scenario_sources_survives_an_anchor_far_above_a_short_scenario() -> None:
    # With the anchor more lines above the alias than the aliasing scenario is long, the negative
    # line index used to fall outside the slice and raise IndexError.
    taps = "".join(f"    - tap: {{ id: t{i} }}\n" for i in range(12))
    text = (
        "- name: first\n"
        "  steps:\n"
        "    - totp: { secret: &seed JBSWY3DPEHPK3PXP, into: { var: code } }\n"
        f"{taps}"
        "- name: second\n"
        "  steps:\n"
        "    - totp: { secret: *seed, into: { var: code } }\n"
    )
    _, second = scenario_sources(text)
    assert second.text.splitlines()[0] == "- name: second"
    assert "<redacted>" not in second.text


def test_scenario_sources_masks_once_when_anchor_and_alias_share_a_scenario() -> None:
    text = (
        "- name: demo\n"
        "  steps:\n"
        "    - totp: { secret: &seed JBSWY3DPEHPK3PXP, into: { var: a } }\n"
        "    - totp: { secret: *seed, into: { var: b } }\n"
    )
    [src] = scenario_sources(text)
    assert src.text.splitlines()[2:] == [
        "    - totp: { secret: <redacted>, into: { var: a } }",
        "    - totp: { secret: *seed, into: { var: b } }",
    ]


def test_scenario_sources_skips_a_secret_anchored_outside_every_scenario() -> None:
    # A whole aliased `totp` mapping anchored under a top-level `x-` key: the seed's literal text
    # lies outside the scenario's slice, which must come back untouched.
    text = (
        "x-totp: &totp { secret: JBSWY3DPEHPK3PXP, into: { var: code } }\n"
        "scenarios:\n"
        "  - name: demo\n"
        "    steps:\n"
        "      - totp: *totp\n"
    )
    [src] = scenario_sources(text)
    assert src.text == "  - name: demo\n    steps:\n      - totp: *totp"


def test_scenario_sources_masks_a_seed_anchored_on_another_field() -> None:
    # The seed is a `totp.secret` only through the alias in `second`, yet its literal text sits
    # in `first`, which is where it has to be masked.
    text = (
        "- name: first\n"
        "  steps:\n"
        "    - type: { id: f, text: &seed JBSWY3DPEHPK3PXP }\n"
        "- name: second\n"
        "  steps:\n"
        "    - totp: { secret: *seed, into: { var: code } }\n"
    )
    first, second = scenario_sources(text)
    assert "JBSWY3DPEHPK3PXP" not in first.text
    assert second.text == (
        "- name: second\n  steps:\n    - totp: { secret: *seed, into: { var: code } }"
    )


def test_scenario_sources_masks_two_totp_secrets_on_one_line() -> None:
    # The placeholder is shorter than a seed, so masking left-to-right would shift the second
    # seed's columns and leave part of it in the text.
    text = (
        "- name: demo\n"
        "  steps: [{ totp: { secret: JBSWY3DPEHPK3PXP, into: { var: a } } }, "
        "{ totp: { secret: KRSXG5CTMVRXEZLU, into: { var: b } } }]\n"
    )
    [src] = scenario_sources(text)
    assert src.text.splitlines()[1] == (
        "  steps: [{ totp: { secret: <redacted>, into: { var: a } } }, "
        "{ totp: { secret: <redacted>, into: { var: b } } }]"
    )
