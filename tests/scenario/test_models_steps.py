"""Tests for the scenario step (step / extract / if / forEach) models."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from bajutsu.common.scenario import (
    Group,
    HandleSystemAlert,
    Step,
)


def test_step_requires_exactly_one_action() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"tap": {"id": "a"}, "wait": {"for": {"id": "b"}, "timeout": 1}})
    with pytest.raises(ValidationError):
        Step.model_validate({"capture": ["screenshot"]})  # no action


def test_back_step_parses() -> None:
    # A no-argument navigation action, expressed like the other no-arg steps (`back: {}`).
    step = Step.model_validate({"back": {}})
    assert step.back is not None


def test_back_step_is_one_action() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"back": {}, "tap": {"id": "a"}})


def test_unknown_key_rejected() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"tapp": {"id": "a"}})  # typo rejected by extra=forbid


# --- name (a real filesystem path segment downstream: loop.py's step_id, reads.py's editor
# lookup) is rejected at load time if it could escape the run directory --------------------------


@pytest.mark.parametrize("name", ["..", ".", "a/b", "/etc/passwd", "../../../etc/passwd", "a\\b"])
def test_step_rejects_unsafe_name(name: str) -> None:
    with pytest.raises(ValidationError, match="name must not"):
        Step.model_validate({"tap": {"id": "a"}, "name": name})


@pytest.mark.parametrize("name", ["opens home", "step 1", "v1.2", "a-b_c"])
def test_step_accepts_ordinary_name(name: str) -> None:
    step = Step.model_validate({"tap": {"id": "a"}, "name": name})
    assert step.name == name


# --- `use` expands away wholesale, so a modifier beside it would be silently dropped -------------


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("capture", ["screenshot"]),
        ("extract", {"x": {"sel": {"id": "f"}}}),
        ("name", "log in"),
        ("from", "log in as alice"),
    ],
)
def test_use_step_rejects_modifier(key: str, value: object) -> None:
    with pytest.raises(ValidationError, match=f"use steps take no modifiers, got {key} "):
        Step.model_validate({"use": {"component": "login.yaml"}, key: value})


def test_use_step_names_every_modifier_it_rejects() -> None:
    with pytest.raises(ValidationError, match="got capture, name "):
        Step.model_validate(
            {"use": {"component": "login.yaml"}, "capture": ["screenshot"], "name": "x"}
        )


def test_use_step_without_modifiers_parses() -> None:
    step = Step.model_validate({"use": {"component": "login.yaml", "with": {"user": "a"}}})
    assert step.use is not None and step.use.with_ == {"user": "a"}


def test_extract_on_step() -> None:
    step = Step.model_validate(
        {"tap": {"id": "counter.inc"}, "extract": {"count": {"sel": {"id": "counter.value"}}}}
    )
    assert step.extract is not None
    assert "count" in step.extract
    assert step.extract["count"].sel.id == "counter.value"
    assert step.extract["count"].prop == "value"


def test_extract_with_explicit_prop() -> None:
    step = Step.model_validate(
        {"tap": {"id": "ok"}, "extract": {"title": {"sel": {"id": "header"}, "prop": "label"}}}
    )
    assert step.extract is not None and step.extract["title"].prop == "label"


def test_extract_rejects_invalid_prop() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate(
            {"tap": {"id": "ok"}, "extract": {"x": {"sel": {"id": "f"}, "prop": "color"}}}
        )


def test_extract_requires_sel() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"tap": {"id": "ok"}, "extract": {"x": {"prop": "value"}}})


def test_step_without_extract() -> None:
    step = Step.model_validate({"tap": {"id": "ok"}})
    assert step.extract is None


# --- if / forEach schema ---


def test_if_step_parses() -> None:
    step = Step.model_validate(
        {
            "if": {
                "condition": {"exists": {"id": "dialog"}},
                "then": [{"tap": {"id": "dialog.dismiss"}}],
                "else": [{"tap": {"id": "home.start"}}],
            },
        }
    )
    assert step.if_ is not None and len(step.if_.then) == 1 and step.if_.else_ is not None


def test_foreach_step_parses() -> None:
    step = Step.model_validate(
        {
            "forEach": {
                "sel": {"idMatches": "item.*"},
                "as": "current",
                "steps": [{"tap": {"id": "${vars.current}"}}],
            },
        }
    )
    assert step.for_each is not None and step.for_each.as_ == "current"


def test_if_rejects_capture_modifier() -> None:
    with pytest.raises(ValidationError, match="capture"):
        Step.model_validate(
            {
                "if": {"condition": {"exists": {"id": "x"}}, "then": []},
                "capture": ["screenshot.after"],
            }
        )


def test_foreach_rejects_extract_modifier() -> None:
    with pytest.raises(ValidationError, match="extract"):
        Step.model_validate(
            {
                "forEach": {"sel": {"id": "x"}, "as": "y", "steps": []},
                "extract": {"v": {"sel": {"id": "z"}}},
            }
        )


# --- web (WebView context) ---


def test_web_step_parses() -> None:
    step = Step.model_validate(
        {
            "web": {
                "within": {"id": "checkout.webview"},
                "steps": [
                    {"tap": {"id": "place-order"}},
                    {"assert": [{"exists": {"id": "order-confirmation"}}]},
                ],
            },
        }
    )
    assert step.web is not None
    assert step.web.within.id == "checkout.webview"
    assert len(step.web.steps) == 2


def test_web_step_requires_within() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate(
            {
                "web": {
                    "steps": [{"tap": {"id": "ok"}}],
                },
            }
        )


def test_web_step_requires_steps() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate(
            {
                "web": {
                    "within": {"id": "wv"},
                },
            }
        )


def test_web_rejects_capture_modifier() -> None:
    with pytest.raises(ValidationError, match="capture"):
        Step.model_validate(
            {
                "web": {
                    "within": {"id": "wv"},
                    "steps": [{"tap": {"id": "ok"}}],
                },
                "capture": ["screenshot.after"],
            }
        )


def test_web_rejects_extract_modifier() -> None:
    with pytest.raises(ValidationError, match="extract"):
        Step.model_validate(
            {
                "web": {
                    "within": {"id": "wv"},
                    "steps": [{"tap": {"id": "ok"}}],
                },
                "extract": {"v": {"sel": {"id": "z"}}},
            }
        )


def test_manual_step_parses_unreproducible() -> None:
    # A human-takeover marker (BE-0185) with no deterministic bypass: `bypass` defaults to None.
    step = Step.model_validate({"manual": {"label": "solve the CAPTCHA"}})
    assert step.manual is not None
    assert step.manual.label == "solve the CAPTCHA"
    assert step.manual.bypass is None


def test_manual_step_parses_bypassable() -> None:
    step = Step.model_validate(
        {"manual": {"label": "approve Face ID", "bypass": "disable biometrics behind a test flag"}}
    )
    assert step.manual is not None
    assert step.manual.bypass == "disable biometrics behind a test flag"


def test_manual_step_requires_label() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"manual": {}})


def test_manual_step_is_one_action() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"manual": {"label": "x"}, "tap": {"id": "a"}})


def test_clear_step_parses() -> None:
    step = Step.model_validate({"clear": {"into": {"id": "form.note"}}})
    assert step.clear is not None
    assert step.clear.into is not None and step.clear.into.id == "form.note"


def test_delete_step_parses() -> None:
    step = Step.model_validate({"delete": {"into": {"id": "form.note"}, "count": 3}})
    assert step.delete is not None
    assert step.delete.count == 3
    assert step.delete.into.id == "form.note"


def test_delete_rejects_non_positive_count() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"delete": {"into": {"id": "f"}, "count": 0}})


def test_select_step_parses_mode_all_default() -> None:
    step = Step.model_validate({"select": {"into": {"id": "form.note"}}})
    assert step.select is not None
    assert step.select.mode == "all"
    assert step.select.into.id == "form.note"


def test_select_rejects_unknown_mode() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"select": {"into": {"id": "f"}, "mode": "word"}})


def test_copy_step_parses() -> None:
    # A no-argument action expressed like the other no-arg steps (`copy: {}`).
    step = Step.model_validate({"copy": {}})
    assert step.copy_ is not None


def test_text_editing_steps_are_one_action() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"copy": {}, "clear": {"into": {"id": "a"}}})


# --- handleSystemAlert (BE-0316) -----------------------------------------------------------------


def test_handle_system_alert_parses_with_label_selector() -> None:
    step = Step.model_validate({"handleSystemAlert": {"sel": {"label": "Allow"}, "timeout": 5}})
    assert step.handle_system_alert is not None
    assert step.handle_system_alert.sel is not None
    assert step.handle_system_alert.sel.label == "Allow"
    assert step.handle_system_alert.timeout == 5.0


@pytest.mark.parametrize(
    "sel",
    [
        pytest.param({"labelMatches": "Allo.*"}, id="labelMatches"),
        pytest.param({"label": "OK", "index": 1}, id="label-and-index"),
    ],
)
def test_handle_system_alert_accepts_labelmatches_and_index(sel: Any) -> None:
    step = Step.model_validate({"handleSystemAlert": {"sel": sel, "timeout": 5}})
    assert step.handle_system_alert is not None


@pytest.mark.parametrize(
    "field",
    [
        {"id": "perm.allow"},
        {"idMatches": "perm.*"},
        {"traits": ["button"]},
        {"value": "Allow"},
        {"within": {"label": "Alert"}},
    ],
)
def test_handle_system_alert_rejects_non_label_selector_fields(field: dict[str, object]) -> None:
    # A SpringBoard alert button carries only its visible text, so any id/trait/value/within field is
    # a scenario error caught at parse time, not a match that can never succeed at run time.
    with pytest.raises(ValidationError, match="handleSystemAlert sel accepts only"):
        Step.model_validate({"handleSystemAlert": {"sel": field, "timeout": 5}})


def test_handle_system_alert_requires_timeout() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({"handleSystemAlert": {"sel": {"label": "Allow"}}})


def test_handle_system_alert_is_one_action() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate(
            {"handleSystemAlert": {"sel": {"label": "Allow"}, "timeout": 5}, "tap": {"id": "a"}}
        )


def test_handle_system_alert_parses_the_prompt_and_choice_form() -> None:
    # BE-0320: the intent form, for the prompts a `permissions` preset cannot pre-answer. `sel`
    # stays unset until the run resolves it against its locale.
    step = Step.model_validate(
        {"handleSystemAlert": {"prompt": "notifications", "choice": "grant", "timeout": 5}}
    )
    assert step.handle_system_alert is not None
    assert step.handle_system_alert.sel is None
    assert step.handle_system_alert.prompt == "notifications"
    assert step.handle_system_alert.choice == "grant"


def test_handle_system_alert_rejects_a_prompt_this_step_can_never_see() -> None:
    # BE-0406: this step resolves its selector against the SpringBoard query alone, and iOS raises
    # the save-password prompt inside the application's own process — so a step naming it would poll
    # an empty button list until its deadline and then report a prompt that never appeared. Rejected
    # at parse time instead, naming the declaration that does reach it.
    with pytest.raises(ValidationError, match="interrupts: \\[\\{ systemAlert: savePassword"):
        Step.model_validate(
            {"handleSystemAlert": {"prompt": "savePassword", "choice": "deny", "timeout": 5}}
        )


def test_handle_system_alert_resolves_the_prompt_form_against_a_locale() -> None:
    step = Step.model_validate(
        {"handleSystemAlert": {"prompt": "notifications", "choice": "deny", "timeout": 5}}
    )
    assert step.handle_system_alert is not None
    resolved = step.handle_system_alert.resolved("ja_JP")
    assert resolved.sel is not None and resolved.sel.label == "許可しない"
    # The prompt/choice pair is consumed, so the resolved step satisfies the same one-way-to-name-
    # the-button invariant a hand-written `sel` step does.
    assert resolved.prompt is None and resolved.choice is None
    HandleSystemAlert.model_validate(resolved.model_dump(by_alias=True, exclude_none=True))


def test_handle_system_alert_leaves_a_sel_form_untouched_when_resolved() -> None:
    step = Step.model_validate({"handleSystemAlert": {"sel": {"label": "Allow"}, "timeout": 5}})
    assert step.handle_system_alert is not None
    assert step.handle_system_alert.resolved("ja_JP") is step.handle_system_alert


@pytest.mark.parametrize(
    "payload",
    [
        # Both forms at once: which one wins would be silent and arbitrary.
        {"sel": {"label": "Allow"}, "prompt": "notifications", "choice": "grant", "timeout": 5},
        {"timeout": 5},  # neither form: nothing names a button
        {"prompt": "notifications", "timeout": 5},  # a prompt with no choice
        {"choice": "grant", "timeout": 5},  # a choice with no prompt
    ],
)
def test_handle_system_alert_names_its_button_exactly_one_way(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="handleSystemAlert"):
        Step.model_validate({"handleSystemAlert": payload})


def test_handle_system_alert_rejects_an_unknown_prompt() -> None:
    # The lookup covers a few named prompts by design; anything else is a scenario error at parse
    # time, not a run-time miss.
    with pytest.raises(ValidationError):
        Step.model_validate(
            {"handleSystemAlert": {"prompt": "camera", "choice": "grant", "timeout": 5}}
        )


# --- group (a named run of steps, folded in report.html) ---


def test_group_step_parses() -> None:
    step = Step.model_validate(
        {
            "group": {
                "name": "login",
                "steps": [{"tap": {"id": "auth.open"}}, {"tap": {"id": "auth.submit"}}],
            },
        }
    )
    assert step.group is not None
    assert step.group.name == "login"
    assert len(step.group.steps) == 2


def test_group_requires_a_non_empty_name() -> None:
    with pytest.raises(ValidationError):
        Group.model_validate({"name": "", "steps": [{"tap": {"id": "a"}}]})


def test_group_requires_at_least_one_step() -> None:
    with pytest.raises(ValidationError):
        Group.model_validate({"name": "login", "steps": []})


def test_group_is_one_action() -> None:
    with pytest.raises(ValidationError):
        Step.model_validate(
            {
                "group": {"name": "login", "steps": [{"tap": {"id": "a"}}]},
                "tap": {"id": "b"},
            }
        )


def test_group_rejects_capture_modifier() -> None:
    with pytest.raises(ValidationError, match="capture"):
        Step.model_validate(
            {
                "group": {"name": "login", "steps": [{"tap": {"id": "a"}}]},
                "capture": ["screenshot.after"],
            }
        )


def test_group_rejects_extract_modifier() -> None:
    with pytest.raises(ValidationError, match="extract"):
        Step.model_validate(
            {
                "group": {"name": "login", "steps": [{"tap": {"id": "a"}}]},
                "extract": {"v": {"sel": {"id": "z"}}},
            }
        )


def test_report_group_round_trips_through_dump_and_revalidate() -> None:
    # `expand()` tags a flattened step via `model_copy(update=...)`, which makes `report_group` a
    # *set*, non-default field — `exclude_defaults=True` keeps it in the dump, exactly what the
    # fold needs (`rows.py` reads it back out of `scenario_dict`). The run path re-validates that
    # same dump twice (`redact_totp_secrets`, and `load_run`'s reload of its own `scenario.yaml`),
    # so this round trip must succeed rather than be rejected — see the field's own docstring.
    step = Step.model_validate({"tap": {"id": "a"}})
    tagged = step.model_copy(update={"report_group": "login", "report_group_id": 0})
    dumped = tagged.model_dump(by_alias=True, exclude_none=True, exclude_defaults=True)
    assert dumped["_reportGroup"] == "login"
    assert dumped["_reportGroupId"] == 0
    revalidated = Step.model_validate(dumped)
    assert revalidated.report_group == "login"
    assert revalidated.report_group_id == 0


def test_report_group_survives_a_model_copy_update() -> None:
    # `expand()` tags a flattened step this way; `model_copy(update=...)` bypasses field
    # validators, unlike `model_validate`, so the internal write must still succeed.
    step = Step.model_validate({"tap": {"id": "a"}})
    tagged = step.model_copy(update={"report_group": "login", "report_group_id": 0})
    assert tagged.report_group == "login"
    assert tagged.report_group_id == 0


def test_report_group_is_excluded_from_the_json_schema() -> None:
    schema = Step.model_json_schema()
    defs = schema["$defs"][schema["$ref"].rsplit("/", 1)[-1]]
    assert "_reportGroup" not in defs["properties"]
    assert "_reportGroupId" not in defs["properties"]
    assert "group" in defs["properties"]
