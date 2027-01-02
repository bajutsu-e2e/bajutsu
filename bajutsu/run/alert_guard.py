"""Build the system-alert guard `bajutsu run` arms each scenario with."""

from __future__ import annotations

from typing import TYPE_CHECKING



import typer

from bajutsu.common.config import (
    Effective,
)
from bajutsu.common.deprecations import warn_once
from bajutsu.common.orchestrator import (
    DEFAULT_ALERT_POLL_INTERVAL,
    DEFAULT_FROZEN_SCREEN_TIMEOUT,
    AlertGuardConfig,
)
from bajutsu.common.orchestrator.types import ResolvedAlertRule
from bajutsu.common.runner.types import AlertGuardFor
from bajutsu.common.scenario import (
    Scenario,
    SystemAlertInterrupt,
    SystemAlertRule,
    system_alert_entries,
)
from bajutsu.common.scenario.system_alerts import (
    UncoveredSystemAlertLocale,
    alert_surfaces,
    covered_languages,
    system_alert_shapes,
)


def _resolve_rules(rules: list[SystemAlertRule], locale: str) -> list[ResolvedAlertRule]:
    """Each rule's prompt resolved to one entry per rendering it has under `locale`.

    A prompt renders as more than one shape when the operating system varies its buttons by context
    or by version, so one scenario rule can resolve to several matchable rules (BE-0406). Each
    carries its prompt's `AlertSurfaces` record, which is what decides later whether the in-tree
    paths may arm on it and whether it may be pushed to the interruption monitor.

    Raises:
        UncoveredSystemAlertLocale: a rule names a prompt the label table has no entry for under
            `locale`'s language — the same fail-loudly choice `handleSystemAlert`'s own
            `prompt`/`choice` resolution makes, rather than guessing at a label. Re-raised naming
            *this* surface, since the lookup's own message is phrased for that step.
    """
    resolved: list[ResolvedAlertRule] = []
    for rule in rules:
        try:
            shapes = system_alert_shapes(rule.prompt, rule.choice, locale)
        except UncoveredSystemAlertLocale as exc:
            # The lookup's message names `handleSystemAlert` and offers its `sel.label` remedy —
            # neither of which a scenario reaching here need have written. Re-scope it to the guard
            # and to the two remedies that remain for it, so a loud failure names the surface that
            # actually failed.
            covered = ", ".join(covered_languages(rule.prompt))
            raise UncoveredSystemAlertLocale(
                f"interrupts systemAlert: {rule.prompt} has no known button labels for "
                f"locale {locale!r}; covered: {covered}. Answer that prompt with a "
                "handleSystemAlert step instead, which falls back to the button's position "
                "(BE-0445), add the language to bajutsu/common/scenario/system_alerts/_functions.py, or pin a "
                "locale the table covers"
            ) from exc
        surfaces = alert_surfaces(rule.prompt)
        resolved.extend(
            ResolvedAlertRule(
                identifying_labels=shape.identifying_labels,
                tap_label=shape.tap_label,
                excluded_labels=shape.excluded_labels,
                native=surfaces["native"],
                in_tree=surfaces["in_tree"],
            )
            for shape in shapes
        )
    return resolved


def _check_flag_poll_interval(poll_interval: float | None) -> None:
    """Refuse a non-positive `--alert-poll-interval`, as a CLI error rather than a traceback.

    Raises:
        typer.Exit: The value is zero or negative.
    """
    if poll_interval is not None and poll_interval <= 0:
        typer.echo("invalid --alert-poll-interval: it must be positive")
        raise typer.Exit(2)


def _warn_target_rules_reach(
    s: Scenario,
    scenario_entries: list[SystemAlertInterrupt],
    target_entries: list[SystemAlertInterrupt],
) -> None:
    """Notice each target entry that will answer a prompt inside a scenario answering for itself.

    Composition restores a case BE-0382 removed on purpose. The behavior is correct under the
    specificity ladder — a scenario's entry replaces the target's for its own prompt, and the
    target's answer every other — but BE-0382's objection was that it is *silent*: a project-wide
    edit changes a scenario that already declares for itself. The notice keeps the composition and
    removes the silence. Only a prompt the scenario does not already name is reported, and a target
    entry that leaves its prompt answers nothing, so it is not reported either.

    Keyed on the scenario *and* the prompt, not the prompt alone: `warn_once` dedupes for the whole
    process, so a prompt-only code would warn for the first affected scenario of a run and pass over
    the rest in the very silence this removes.
    """
    if not target_entries or not scenario_entries:
        return
    named = {e.system_alert for e in scenario_entries}
    for entry in target_entries:
        if entry.system_alert in named or entry.choice == "leave":
            continue
        warn_once(
            f"interrupts.targetSystemAlert.{s.name}.{entry.system_alert}",
            f"scenario {s.name!r} declares its own systemAlert entries, and the target config's "
            f"entry for the {entry.system_alert} prompt still answers it ({entry.choice}); "
            "write the scenario's own entry for that prompt (`choice: leave` to answer nothing) "
            "to override it.",
        )


def _merged_system_alerts(
    scenario_entries: list[SystemAlertInterrupt], target_entries: list[SystemAlertInterrupt]
) -> list[SystemAlertInterrupt]:
    """The `systemAlert` entries in effect: the scenario's per prompt, then the target's (BE-0473).

    A scenario entry replaces the target's `choice` for the same prompt and inherits an omitted
    `frozenScreenTimeout` from it, since that value describes the app rather than the scenario. The
    scenario's entries come first: matching returns on the first rule whose prompt it identifies, and
    `_widest_first` keeps that order for two layers' copies of one shape.
    """
    by_prompt = {e.system_alert: e for e in target_entries}
    merged: list[SystemAlertInterrupt] = []
    for entry in scenario_entries:
        target = by_prompt.pop(entry.system_alert, None)
        inherit = entry.frozen_screen_timeout is None and target is not None
        merged.append(
            entry.model_copy(update={"frozen_screen_timeout": target.frozen_screen_timeout})
            if inherit and target is not None
            else entry
        )
    return [*merged, *by_prompt.values()]


def _layer_poll_interval(entries: list[SystemAlertInterrupt]) -> float | None:
    """One layer's `pollInterval`: the smallest its entries set, or None when none sets one.

    A shorter interval satisfies every entry that asked for a longer one, so the smallest never
    weakens another entry's request (BE-0473).
    """
    return min((e.poll_interval for e in entries if e.poll_interval is not None), default=None)


def _frozen_screen_timeout(answered: list[SystemAlertInterrupt]) -> float:
    """The guard-wide frozen-screen bound from the entries that answer a prompt.

    The guard has one bound, so the most tolerant entry wins: the largest value, and 0 (the stop
    turned off) over any value. A stricter bound would stop the wait on the screen another entry's
    app was declared to hold that long.
    """
    values = [e.frozen_screen_timeout for e in answered if e.frozen_screen_timeout is not None]
    if not values:
        return DEFAULT_FROZEN_SCREEN_TIMEOUT
    return 0.0 if 0 in values else max(values)


def _alert_guard_factory(
    eff: Effective, *, enabled: bool | None, flag_poll_interval: float | None
) -> AlertGuardFor | None:
    """Build a per-scenario alert-guard factory, or None when `--no-system-alert-handling` is passed.

    Each scenario gets its own `AlertGuardConfig`, which since BE-0402 is deterministic throughout:
    the native path (BE-0315, reusing BE-0316's `handle_system_alert`) and the in-tree dismiss, and
    nothing else. `run` reaches no model here under any flag, so no AI credential is consulted and
    none is needed.

    The guard is on unless the flag turns it off. Its answers come from the `systemAlert` entries of
    the scenario's `interrupts` layered over the target's `hooks.interrupts` (BE-0473,
    `_merged_system_alerts`); an entry whose `choice` is `leave` answers nothing. `pollInterval`
    resolves layer by layer, the scenario, then *flag_poll_interval*, then the target, and within a
    layer takes the smallest value (`_layer_poll_interval`).

    Raises:
        typer.Exit: *flag_poll_interval* is not positive.
    """
    _check_flag_poll_interval(flag_poll_interval)
    if enabled is False:
        return None
    target_entries = eff.run_defaults.system_alerts

    def _guard_for(s: Scenario) -> AlertGuardConfig | None:
        scenario_entries = system_alert_entries(s.interrupts)
        poll_interval = next(
            (
                v
                for v in (
                    _layer_poll_interval(scenario_entries),
                    flag_poll_interval,
                    _layer_poll_interval(target_entries),
                )
                if v is not None
            ),
            DEFAULT_ALERT_POLL_INTERVAL,
        )
        # The notice reads the scenario's own entries, not the merge below: that carries the
        # target's *own* entries, which would make a scenario that declares nothing look like one
        # answering for itself.
        _warn_target_rules_reach(s, scenario_entries, target_entries)
        answered = [
            e
            for e in _merged_system_alerts(scenario_entries, target_entries)
            if e.choice != "leave"
        ]
        # Resolved against this scenario's own locale — the same value the run pins the Simulator's
        # system language to — so a rule's labels are the ones actually on screen; an uncovered
        # language raises here, before this scenario's device work (caught by the runner as a
        # scenario failure).
        locale = s.preconditions.resolved_locale(eff.locale, eff.platform)
        rules = _resolve_rules(
            [
                SystemAlertRule(prompt=e.system_alert, choice=e.choice)
                for e in answered
                if e.choice != "leave"
            ],
            locale,
        )
        return AlertGuardConfig(
            rules=rules,
            poll_interval=poll_interval,
            frozen_screen_timeout=_frozen_screen_timeout(answered),
        )

    return _guard_for
