"""Tests for scenario loading, serialization round-trips, and setup expansion."""

from __future__ import annotations

import pytest

from bajutsu.common.scenario import (
    Scenario,
    Step,
    dump_scenario_file,
    dump_scenarios,
    load_scenario_file,
    load_scenarios,
    redact_totp_secrets,
    system_alert_entries,
)
from bajutsu.common.scenario.models.scenario import SCHEMA_VERSION

# A valid base32 TOTP seed used across the redaction tests below.
_TOTP_SEED = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"

# Top-level example.
SCENARIO_YAML = """
- name: open settings and reindex
  preconditions:
    subject:
      reinstall: erase
      launch: { env: { SAMPLE_SCREEN: "settings" }, deeplink: "bajutsusample://settings" }
    device:
      ios: { locale: "ja_JP" }
  steps:
    - tap: { id: settings.open }
    - tap: { id: settings.reindex }
      capture: [screenshot.after, deviceLog]
  expect:
    - exists: { label: "Normalization setting changed", negate: true }
"""


def test_scenario_file_descriptions() -> None:
    text = (
        "description: file-level note\n"
        "scenarios:\n"
        "  - name: a\n"
        "    description: per-scenario note\n"
        "    steps:\n"
        "      - tap: { id: x }\n"
    )
    sf = load_scenario_file(text)
    assert sf.description == "file-level note"
    assert sf.scenarios[0].description == "per-scenario note"
    # load_scenarios still returns just the scenarios (file description dropped)
    assert load_scenarios(text)[0].description == "per-scenario note"


def test_scenario_file_bare_list_has_no_description() -> None:
    sf = load_scenario_file("- name: a\n  steps:\n    - tap: { id: x }\n")
    assert sf.description is None and sf.scenarios[0].name == "a"
    assert sf.scenarios[0].description is None


def test_scenario_file_round_trips_with_descriptions() -> None:
    sf = load_scenario_file(
        "description: top\nscenarios:\n  - name: a\n    description: d\n    steps:\n      - tap: { id: x }\n"
    )
    rt = load_scenario_file(dump_scenario_file(sf.scenarios, sf.description))
    assert rt.description == "top" and rt.scenarios[0].description == "d"
    # without a file description, dump_scenario_file emits the bare list form
    assert load_scenario_file(dump_scenario_file(sf.scenarios)).description is None


def test_explicit_current_schema_loads() -> None:
    # A scenario declaring the schema this bajutsu supports parses like any other — the version
    # field is not rejected by extra="forbid" (BE-0119).
    text = (
        f"schema: {SCHEMA_VERSION}\nscenarios:\n  - name: a\n    steps:\n      - tap: {{ id: x }}\n"
    )
    sf = load_scenario_file(text)
    assert sf.scenarios[0].name == "a"


def test_missing_schema_is_implicitly_version_one() -> None:
    # Every existing scenario file has no `schema` key; it is treated as schema 1, unchanged (BE-0119).
    sf = load_scenario_file("- name: a\n  steps:\n    - tap: { id: x }\n")
    assert sf.scenarios[0].name == "a"


def test_future_schema_raises_actionable_error() -> None:
    # A scenario from a newer bajutsu fails with a clear upgrade-path message, not the opaque
    # extra="forbid" "Extra inputs are not permitted" error (BE-0119).
    future = SCHEMA_VERSION + 1
    text = f"schema: {future}\nscenarios:\n  - name: a\n    steps:\n      - tap: {{ id: x }}\n"
    with pytest.raises(ValueError, match=rf"schema {future}") as excinfo:
        load_scenario_file(text)
    message = str(excinfo.value)
    assert f"schema {SCHEMA_VERSION}" in message  # names the supported ceiling
    assert "upgrade" in message.lower()  # tells the user what to do


def test_future_schema_as_coercible_string_or_float_is_still_gated() -> None:
    # The `schema` field is non-strict, so pydantic would coerce `"2"` / `2.0` to int during
    # validation — the gate must apply the same coercion first, or an out-of-range version slips
    # through as a string/float (BE-0119).
    future = SCHEMA_VERSION + 1
    for value in (f'"{future}"', f"{future}.0"):
        text = f"schema: {value}\nscenarios:\n  - name: a\n    steps:\n      - tap: {{ id: x }}\n"
        with pytest.raises(ValueError, match=rf"schema {future}"):
            load_scenario_file(text)


def test_in_range_string_schema_loads() -> None:
    # A coercible in-range value (a quoted current version) passes the gate and validates normally.
    text = f'schema: "{SCHEMA_VERSION}"\nscenarios:\n  - name: a\n    steps:\n      - tap: {{ id: x }}\n'
    assert load_scenario_file(text).scenarios[0].name == "a"


def test_below_one_schema_is_rejected() -> None:
    # No schema below 1 has ever existed, so `schema: 0` is a malformed version, not an implicit v1
    # — it fails loudly rather than being stored verbatim (BE-0119).
    text = "schema: 0\nscenarios:\n  - name: a\n    steps:\n      - tap: { id: x }\n"
    with pytest.raises(ValueError, match="earliest schema is 1"):
        load_scenario_file(text)


def test_typo_in_supported_scenario_still_fails_loudly() -> None:
    # The version check must not swallow a real typo in an in-support scenario: with a supported
    # `schema` declared (so the version gate runs and passes), an unknown key keeps failing with
    # pydantic's extra="forbid" error (BE-0119).
    text = (
        f"schema: {SCHEMA_VERSION}\nscenarios:\n  - name: a\n    stpes:\n      - tap: {{ id: x }}\n"
    )
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        load_scenario_file(text)


def test_step_name_path_traversal_fails_to_load() -> None:
    # A step `name` becomes a real filesystem path segment downstream (the run's step_id and the
    # editor's artifact lookup both join it onto the run directory) — a `..`-shaped name must fail
    # to load, not silently produce a traversal-shaped id.
    text = "- name: s\n  steps:\n    - tap: { id: x }\n      name: ../../../etc/passwd\n"
    with pytest.raises(ValueError, match="name must not"):
        load_scenarios(text)


def test_load_scenario_example() -> None:
    scenarios = load_scenarios(SCENARIO_YAML)
    assert len(scenarios) == 1
    s = scenarios[0]
    assert s.name == "open settings and reindex"
    assert s.preconditions.subject.reinstall == "erase"
    assert s.preconditions.subject.launch.env == {"SAMPLE_SCREEN": "settings"}
    assert len(s.steps) == 2
    assert s.steps[1].capture == ["screenshot.after", "deviceLog"]
    assert s.expect[0].exists is not None
    assert s.expect[0].exists.negate is True
    assert s.expect[0].exists.sel.label == "Normalization setting changed"


def test_step_capture_accepts_raw_tree_kind() -> None:
    # `rawTree` (base.RawSourceProvider) is a diagnostic opt-in capture kind, not in any default
    # capture list — a scenario must be able to request it by name like any other kind.
    text = """
- name: capture the raw tree
  steps:
    - tap: { id: settings.open }
      capture: [rawTree]
"""
    scenarios = load_scenarios(text)
    assert scenarios[0].steps[0].capture == ["rawTree"]


def test_capture_policy_on_key_is_not_yaml_bool() -> None:
    # `on` must stay a string key, not YAML 1.1 boolean True.
    yaml_text = """
- name: rules
  steps:
    - tap: { id: home.title }
  capturePolicy:
    - on: { action: tap, idMatches: "*.submit" }
      capture: [network]
"""
    s = load_scenarios(yaml_text)[0]
    assert s.capture_policy[0].on.action == "tap"


def test_dump_round_trip() -> None:
    text = """
- name: round trip
  preconditions:
    subject: { launch: { env: { K: "1" } } }
  steps:
    - tap: { id: home.go }
    - type: { text: "hi", into: { id: home.field } }
    - wait: { for: { id: home.done }, timeout: 5 }
    - assert:
        - exists: { id: home.done }
  expect:
    - value: { sel: { id: counter }, equals: "3" }
    - exists: { id: spinner, negate: true }
  capturePolicy:
    - on: { action: tap, idMatches: "*.go" }
      capture: [elements]
"""
    reloaded = load_scenarios(dump_scenarios(load_scenarios(text)))
    assert len(reloaded) == 1
    s = reloaded[0]
    assert s.name == "round trip"
    assert s.steps[0].tap is not None and s.steps[0].tap.id == "home.go"
    assert s.steps[1].type is not None and s.steps[1].type.into is not None
    assert s.expect[0].value is not None and s.expect[0].value.equals == "3"
    assert s.expect[1].exists is not None and s.expect[1].exists.negate is True
    assert s.capture_policy[0].on.action == "tap"


def test_provenance_from_round_trips_at_every_level() -> None:
    # `from:` (BE-0044) is provenance attached to the scenario, each step, each expect assertion,
    # and each capturePolicy rule; it must survive load -> dump -> load by its `from` alias.
    text = """
- name: open settings and reindex
  from: Open settings, reindex, and confirm the normalization setting is gone
  steps:
    - tap: { id: settings.open }
      from: Open settings
  expect:
    - exists: { label: "Normalization setting changed", negate: true }
      from: The normalization setting is gone
  capturePolicy:
    - on: { action: tap, idMatches: "*.submit" }
      capture: [screenshot.after]
      from: Capture a screenshot on every submit
"""
    s = load_scenarios(dump_scenarios(load_scenarios(text)))[0]
    assert s.from_ == "Open settings, reindex, and confirm the normalization setting is gone"
    assert s.steps[0].from_ == "Open settings"
    assert s.expect[0].from_ == "The normalization setting is gone"
    assert s.capture_policy[0].from_ == "Capture a screenshot on every submit"


def test_provenance_is_pruned_when_absent() -> None:
    # A hand-authored scenario carries no provenance, so a dumped scenario stays clean — no stray
    # `from:` keys appear.
    text = "- name: plain\n  steps:\n    - tap: { id: home.go }\n"
    dumped = dump_scenarios(load_scenarios(text))
    assert "from:" not in dumped


def test_dump_keeps_null_and_empty_list_inside_a_free_form_payload() -> None:
    # `push.payload` is arbitrary JSON (`dict[str, Any]`), author data that pydantic's own
    # exclude_none/exclude_defaults never look inside. A `null` or an already-empty list nested
    # there can be semantically meaningful to whatever reads the payload (e.g. an APNs `badge:
    # null` clears the badge), so a dump must keep it verbatim rather than guessing it away —
    # dropping it would send a different push notification on a re-run than the one recorded.
    text = (
        "- name: t\n"
        "  steps:\n"
        "    - push: { payload: { aps: { alert: hi, badge: null, tags: [] } } }\n"
    )
    reloaded = load_scenarios(dump_scenarios(load_scenarios(text)))[0]
    assert reloaded.steps[0].push is not None
    assert reloaded.steps[0].push.payload == {"aps": {"alert": "hi", "badge": None, "tags": []}}


def test_a_fieldless_step_action_round_trips() -> None:
    # `back` (and the other zero-argument actions) always dump to `{}` — a step's action key must
    # survive that even though its value is empty, or re-validation fails the one-action rule
    # (§6.2) on reload. Regression for the `bajutsu report` re-render failure this was found from.
    text = "- name: go back\n  steps:\n    - back: {}\n"
    dumped = dump_scenarios(load_scenarios(text))
    assert "back: {}" in dumped
    reloaded = load_scenarios(dumped)[0]
    assert reloaded.steps[0].back is not None


def _step(sid: str) -> Step:
    return Step.model_validate({"tap": {"id": sid}})


def test_redact_totp_secrets_masks_a_literal_seed() -> None:
    # A literal base32 seed written straight into the scenario must not survive into an
    # evidence snapshot: it is masked with the fixed placeholder (BE-0152).
    scn = Scenario.model_validate(
        {"name": "a", "steps": [{"totp": {"secret": _TOTP_SEED, "into": {"var": "code"}}}]}
    )
    redacted = redact_totp_secrets(scn)
    assert redacted.steps[0].totp is not None
    assert redacted.steps[0].totp.secret == "<redacted>"
    assert (
        scn.steps[0].totp is not None and scn.steps[0].totp.secret == _TOTP_SEED
    )  # original intact


def test_redact_totp_secrets_keeps_a_secret_reference() -> None:
    # A `${secrets.*}` reference is not the seed — the resolved value is scrubbed by the run-level
    # secret pass (BE-0032) — so the reference is kept as-is, reviewable in the snapshot.
    scn = Scenario.model_validate(
        {"name": "a", "steps": [{"totp": {"secret": "${secrets.SEED}", "into": {"var": "code"}}}]}
    )
    redacted = redact_totp_secrets(scn)
    assert redacted.steps[0].totp is not None
    assert redacted.steps[0].totp.secret == "${secrets.SEED}"


def test_redact_totp_secrets_reaches_nested_steps() -> None:
    # totp can sit inside a control-flow block (forEach / if / web); the mask must reach it there.
    scn = Scenario.model_validate(
        {
            "name": "a",
            "steps": [
                {
                    "forEach": {
                        "sel": {"id": "rows"},
                        "as": "row",
                        "steps": [{"totp": {"secret": _TOTP_SEED, "into": {"var": "code"}}}],
                    }
                }
            ],
        }
    )
    redacted = redact_totp_secrets(scn)
    for_each = redacted.steps[0].for_each
    assert for_each is not None and for_each.steps[0].totp is not None
    assert for_each.steps[0].totp.secret == "<redacted>"
    assert _TOTP_SEED not in dump_scenarios([redacted])


@pytest.mark.parametrize(
    "entries",
    [
        [{"systemAlert": "notifications", "choice": "grant"}],
        [{"systemAlert": "notifications", "choice": "leave", "pollInterval": 2}],
        [{"systemAlert": "savePassword", "choice": "deny", "frozenScreenTimeout": 0}],
        [{"tipKit": "dismiss"}],
        [],
    ],
    ids=["grant", "leave-with-poll", "frozen-zero", "tipKit", "empty"],
)
def test_redact_totp_secrets_round_trips_every_interrupt_shape(
    entries: list[dict[str, object]],
) -> None:
    # Re-validating a model's own dump must not be able to fail. A field whose validator rejects its
    # own default is how that used to happen — the alert guard's `labels` rejected `[]` while `[]`
    # was also its default (BE-0401), so a policy steering the guard by anything else died here, on
    # the `run` path, after the steps had passed. The invariant outlives that field.
    scn = Scenario.model_validate({"name": "a", "steps": [], "interrupts": entries})
    assert redact_totp_secrets(scn).model_dump() == scn.model_dump()


def test_redact_totp_secrets_preserves_an_explicit_system_alert_entry() -> None:
    # Dropping default-valued fields on the way out must not drop a declared one on the way back.
    scn = Scenario.model_validate(
        {
            "name": "a",
            "steps": [{"totp": {"secret": _TOTP_SEED, "into": {"var": "code"}}}],
            "interrupts": [
                {"systemAlert": "notifications", "choice": "grant", "pollInterval": 0.5}
            ],
        }
    )
    entries = system_alert_entries(redact_totp_secrets(scn).interrupts)
    assert [(e.system_alert, e.choice, e.poll_interval) for e in entries] == [
        ("notifications", "grant", 0.5)
    ]


def test_dump_scenario_file_round_trips_an_exact_visual_assertion() -> None:
    # `VisualMatch._engine_fields` rejects colorTolerance/antialiasing alongside `compare: exact`
    # by reading `model_fields_set`, which a dump emitting every default makes unusable — the
    # snapshot written beside a run's results then failed to reload, against this function's own
    # round-trip contract.
    scn = load_scenarios(
        "- name: home\n"
        "  steps: [{ tap: { id: go } }]\n"
        "  expect:\n"
        "    - visual: { baseline: home.png, compare: exact }\n"
    )
    text = dump_scenario_file(scn)
    assert "colorTolerance" not in text and "antialiasing" not in text
    assert load_scenarios(text)[0].expect[0].visual == scn[0].expect[0].visual


def test_dump_scenario_file_keeps_a_declared_pixelmatch_tuning() -> None:
    # Dropping defaults must not drop a value the author wrote, even one a stricter engine needs.
    scn = load_scenarios(
        "- name: home\n"
        "  steps: [{ tap: { id: go } }]\n"
        "  expect:\n"
        "    - visual:\n"
        "        baseline: home.png\n"
        "        compare: pixelmatch\n"
        "        colorTolerance: 0.4\n"
        "        antialiasing: false\n"
    )
    visual = load_scenarios(dump_scenario_file(scn))[0].expect[0].visual
    assert visual is not None
    assert visual.color_tolerance == 0.4
    assert visual.antialiasing is False


def _aliased_body_scenario(depth: int) -> str:
    """A scenario whose `request.body` matcher nests *depth* levels of nine-fold aliases."""
    parts = [f"a0: &a0 [{', '.join(['x'] * 9)}]"]
    parts += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]" for i in range(1, depth)]
    body = "{ " + ", ".join(parts) + " }"
    return (
        "- name: s\n  steps:\n    - wait: { until: { request: "
        f"{{ method: POST, path: /p, body: {body} }} }}, timeout: 1 }}\n"
    )


def test_a_scenario_with_nested_aliases_past_the_bound_fails_to_load() -> None:
    with pytest.raises(ValueError, match="YAML aliases expand to more than"):
        load_scenarios(_aliased_body_scenario(10))


def test_a_scenario_reusing_an_anchor_loads() -> None:
    text = (
        "- name: a\n  steps:\n    - &open { tap: { id: home.open } }\n"
        "- name: b\n  steps:\n    - *open\n    - *open\n"
    )
    assert [len(s.steps) for s in load_scenarios(text)] == [1, 2]
    assert len(load_scenarios(_aliased_body_scenario(3))) == 1
