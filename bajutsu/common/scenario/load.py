"""Parse scenario / component YAML into the validated models."""

from __future__ import annotations

from typing import Any, get_args

from bajutsu.common import _yaml
from bajutsu.common.scenario.models import Component, Scenario, ScenarioFile
from bajutsu.common.scenario.models.scenario import SCHEMA_VERSION
from bajutsu.common.scenario.system_alerts import SystemAlertPrompt, alert_surfaces


def _as_schema_int(value: object) -> int | None:
    """Interpret a declared schema the way the non-strict `schema` field's int coercion would.

    Mirrors pydantic's lax int coercion (int, integral float, numeric string) so the version gate
    sees the same value validation will — otherwise `schema: "2"` or `schema: 2.0` would coerce to a
    valid int *after* the gate and slip an out-of-range version through. A value pydantic can't coerce
    (or a bool, which is not a version) is left for validation to reject with a type error.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _check_schema_version(data: dict[str, object]) -> None:
    """Reject an out-of-range schema before full validation, so the mismatch is what's reported (BE-0119)."""
    # `schema` is the on-disk key; `schema_version` is its populate_by_name spelling. An absent key
    # means the implicit version 1.
    declared = _as_schema_int(data.get("schema", data.get("schema_version")))
    if declared is None:
        return
    if declared > SCHEMA_VERSION:
        raise ValueError(
            f"scenario file uses schema {declared}, but this bajutsu understands up to "
            f"schema {SCHEMA_VERSION} — upgrade bajutsu or pin an older scenario/config version"
        )
    if declared < 1:
        raise ValueError(f"scenario file declares schema {declared}; the earliest schema is 1")


def load_scenario_file(text: str, *, check_nonempty: bool = True) -> ScenarioFile:
    """Parse a scenario file: a list of scenarios, or a `{description, scenarios}` mapping.

    Args:
        text: The file's YAML.
        check_nonempty: Refuse a scenario with no steps and no expect. A reader of what already ran
            passes False, since it judges nothing.

    Raises:
        ValueError: The top level is neither a list nor a mapping (see
            docs/reference/scenario/README.md), the file declares a schema version newer than this
            bajutsu supports (BE-0119), or (with `check_nonempty`) a scenario has no steps and no
            expect.
    """
    data = _yaml.safe_load(text)
    if isinstance(data, list):
        return _checked(ScenarioFile.model_validate({"scenarios": data}), check_nonempty)
    if isinstance(data, dict):
        _check_schema_version(data)
        return _checked(ScenarioFile.model_validate(data), check_nonempty)
    raise ValueError(
        "scenario file must be a list of scenarios or a {description, scenarios} mapping "
        "(see docs/reference/scenario/README.md)"
    )


def _checked(scenario_file: ScenarioFile, check_nonempty: bool) -> ScenarioFile:
    """*scenario_file*, refused when a scenario in it would pass without checking anything.

    On the loader, not on the model: the runner and `record` build empty scenarios in memory, and
    only a loaded one is run as a test. A Maestro flow's translation is loaded like any other
    scenario text, so it is held to this too.
    """
    for s in scenario_file.scenarios:
        if check_nonempty and not s.steps and not s.expect:
            raise ValueError(
                f"scenario {s.name!r} has no steps and no expect, so it would pass without "
                "checking anything"
            )
    return scenario_file


def raw_scenario_list(data: object) -> list[Any] | None:
    """The unvalidated scenario list in a parsed scenario file.

    Returns:
        None when the root is not a shape `load_scenario_file` takes a scenario list from.
    """
    scenarios = data.get("scenarios") if isinstance(data, dict) else data
    return scenarios if isinstance(scenarios, list) else None


def load_scenarios(text: str) -> list[Scenario]:
    """Parse a scenario file into validated Scenario objects (any file-level description dropped)."""
    return load_scenario_file(text).scenarios


def load_component(text: str) -> Component:
    """Parse a YAML string (a single component mapping) into a validated Component."""
    return Component.model_validate(_yaml.safe_load(text))


def renamed_outcome(value: Any) -> Any:
    """*value* with the failed-outcome word BE-0452 renamed (`error`) read as `failure`."""
    return "failure" if value == "error" else value


# The lifecycle phase keys BE-0452 renamed, read from a scenario plan stored before it.
_PHASE_RENAMES = {"before": "setup", "after": "cleanup"}


# A flat `preconditions` key BE-0452 regrouped, and the path it moved to inside `preconditions`; the
# group BE-0452 named `app` is `subject` since BE-0470.
_PRECONDITION_MOVES: dict[str, tuple[str, ...]] = {
    "reinstall": ("subject", "reinstall"),
    "launchEnv": ("subject", "launch", "env"),
    "launchArgs": ("subject", "launch", "args"),
    "deeplink": ("subject", "launch", "deeplink"),
    # Only iOS read a scenario's locale and seeded photos before the regrouping.
    "locale": ("device", "ios", "locale"),
    "seedPhotos": ("device", "ios", "seedPhotos"),
}

# Every prompt name, so a stored plan's unknown one is left for the model to reject rather than raising
# a KeyError from the surface table.
SYSTEM_ALERT_PROMPTS: frozenset[str] = frozenset(get_args(SystemAlertPrompt))

# The top-level run-policy keys BE-0452 moved under `preconditions.run`, which BE-0473 then removed.
_RUN_MOVES = {"systemAlertHandling": "systemAlertHandling", "iosTipKitHandling": "tipKitHandling"}


def _place(tree: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    """Set *value* at *path* in *tree*, creating each missing mapping on the way."""
    *parents, leaf = path
    for part in parents:
        child = tree.get(part)
        if not isinstance(child, dict):
            child = tree[part] = {}
        tree = child
    tree.setdefault(leaf, value)


def _upgrade_erase(pre: dict[str, Any]) -> None:
    """Fold a stored `erase` (flat, or under `run`) into `subject.reinstall` (BE-0473).

    A plan the run stored carries the concrete bool it resolved. True wipes the device whatever
    `reinstall` said, so it becomes `erase`; false left the reinstall mode alone, so it is dropped.
    """
    run = pre.get("run")
    erased = [pre.pop("erase", False)]
    if isinstance(run, dict):
        erased.append(run.pop("erase", False))
        if not run:
            del pre["run"]
    if any(erased):
        subject = pre.get("subject")
        if not isinstance(subject, dict):
            subject = pre["subject"] = {}
        subject["reinstall"] = "erase"


def _alert_entries(policy: Any) -> list[dict[str, Any]]:
    """A stored `systemAlertHandling` as `systemAlert` interrupts entries (BE-0473).

    `false` was the guard switched off, which only the run-wide flag says now; the stored run already
    ran with it, so it reads as no entry. A guard-wide `pollInterval` rides on the first entry, and a
    `frozenScreenTimeout` on each entry whose prompt can carry it; with no such entry, the value has
    nothing left to tune and is dropped. `visionInstruction` reached no `run` (BE-0402).
    """
    if not isinstance(policy, dict):
        return []
    entries: list[dict[str, Any]] = [
        {"systemAlert": rule["prompt"], "choice": rule["choice"]}
        for rule in policy.get("rules") or []
        if isinstance(rule, dict) and "prompt" in rule and "choice" in rule
    ]
    if entries and (poll := policy.get("pollInterval")) is not None:
        entries[0]["pollInterval"] = poll
    if (frozen := policy.get("frozenScreenTimeout")) is not None:
        for entry in entries:
            prompt = entry["systemAlert"]
            if prompt in SYSTEM_ALERT_PROMPTS and alert_surfaces(prompt)["in_tree"]:
                entry["frozenScreenTimeout"] = frozen
    return entries


def _upgrade_run(raw: dict[str, Any], pre: dict[str, Any]) -> None:
    """Move a stored `preconditions.run` (and its pre-BE-0452 top-level keys) to today's (BE-0473).

    The alert guard and TipKit become entries of the scenario's own `interrupts`, and `inheritSetup`
    moves up to `preconditions`. `erase` is left for `_upgrade_erase`.
    """
    stored = pre.get("run")
    run: dict[str, Any] = stored if isinstance(stored, dict) else {}
    for old, new in _RUN_MOVES.items():
        if old in raw:
            run.setdefault(new, raw.pop(old))
    entries = _alert_entries(run.pop("systemAlertHandling", None))
    tip_kit = run.pop("tipKitHandling", None)
    if tip_kit is not None:
        entries.append({"tipKit": "dismiss" if tip_kit else "leave"})
    if entries:
        interrupts = raw.get("interrupts")
        raw["interrupts"] = [*(interrupts if isinstance(interrupts, list) else []), *entries]
    if "inheritSetup" in run:
        pre.setdefault("inheritSetup", run.pop("inheritSetup"))
    if run:
        pre["run"] = run
    else:
        pre.pop("run", None)


def _upgrade_preconditions(raw: dict[str, Any]) -> None:
    """Regroup one stored scenario's `preconditions` and top-level run policy (BE-0452/0469/0470)."""
    pre = raw.get("preconditions")
    if not isinstance(pre, dict):
        pre = {}
    # A plan stored between BE-0452 and BE-0470 holds the group as `app`; a flat key below then merges
    # into the same `subject` group.
    if isinstance(app := pre.pop("app", None), dict):
        subject = pre.setdefault("subject", {})
        if isinstance(subject, dict):
            for key, value in app.items():
                subject.setdefault(key, value)
    for old, path in _PRECONDITION_MOVES.items():
        if old in pre:
            _place(pre, path, pre.pop(old))
    _upgrade_run(raw, pre)
    _upgrade_erase(pre)
    # BE-0469 removed the scenario's `runsOn`: its iOS device state moved to `device.ios`, and its
    # conditions are dropped, since they already chose the devices this stored run ran on.
    runs_on = pre.pop("runsOn", None)
    ios = runs_on.get("ios") if isinstance(runs_on, dict) else None
    for key in ("locale", "seedPhotos"):
        if isinstance(ios, dict) and key in ios:
            _place(pre, ("device", "ios", key), ios[key])
    if pre:
        raw["preconditions"] = pre


def _drop_extract_body(node: Any) -> None:
    """Remove the `extractBody` BE-0516 retired from every stored `http` step, at any depth."""
    if isinstance(node, list):
        for item in node:
            _drop_extract_body(item)
    elif isinstance(node, dict):
        if isinstance(http := node.get("http"), dict) and "url" in http:
            http.pop("extractBody", None)
        for value in node.values():
            _drop_extract_body(value)


def _upgrade_scenario(raw: Any) -> None:
    """Rewrite one stored scenario's pre-BE-0452 spellings in place, so an earlier run still loads.

    The scenario model rejects the old keys (BE-0452 reads none of them), but a run directory keeps
    the plan it ran, so only this offline reader translates them: `before` / `after` become `setup`
    / `cleanup`, the outcome word `error` in a cleanup rule's `on` and a `capturePolicy` trigger's
    `result` becomes `failure`, and the flat `preconditions` keys and the top-level
    `systemAlertHandling` / `iosTipKitHandling` move into the `subject` and `device` groups and the
    scenario's own `interrupts` (BE-0473).
    The `app` group becomes `subject` (BE-0470). A `preconditions.runsOn` keeps its device state
    under `device.ios` and drops its conditions (BE-0469). An `http` step drops `extractBody`
    (BE-0516): the offline readers re-run nothing, and rewriting it into a `parseJson` step would
    shift the step numbers the run's results are keyed by.
    """
    if not isinstance(raw, dict):
        return
    _upgrade_preconditions(raw)
    _drop_extract_body(raw)
    for old, new in _PHASE_RENAMES.items():
        if old in raw and new not in raw:
            raw[new] = raw.pop(old)
    for rule in raw.get("cleanup") or []:
        if isinstance(rule, dict):
            rule["on"] = renamed_outcome(rule.get("on"))
    for rule in raw.get("capturePolicy") or []:
        trigger = rule.get("on") if isinstance(rule, dict) else None
        if isinstance(trigger, dict) and "result" in trigger:
            trigger["result"] = renamed_outcome(trigger["result"])


def _upgraded_scenario_text(text: str) -> str:
    """*text* re-dumped with every scenario's pre-BE-0452 spellings rewritten."""
    data = _yaml.safe_load(text)
    scenarios = raw_scenario_list(data)
    if scenarios is None:
        return text  # not a shape this reader upgrades; `load_scenario_file` reports it
    for raw in scenarios:
        _upgrade_scenario(raw)
    return _yaml.safe_dump(data)


def load_stored_scenario_file(text: str) -> ScenarioFile:
    """Parse the `scenario.yaml` a finished run stored, reading pre-BE-0452 spellings as today's.

    The offline readers of a run directory (the report re-render, `trace`, `triage`) use this rather
    than `load_scenario_file`, which rejects the old names an author must rewrite.

    Raises:
        ValueError: As `load_scenario_file`.
    """
    return load_scenario_file(_upgraded_scenario_text(text), check_nonempty=False)
