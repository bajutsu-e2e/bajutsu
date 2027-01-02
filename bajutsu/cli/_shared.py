"""Helpers shared across CLI command modules (config loading, backend parsing).

Command-specific helpers live with their command in `commands/<name>.py`; only the
genuinely cross-command pieces belong here, so adding a command rarely edits this file.
"""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, get_args, overload

import click
import typer
from pydantic import ValidationError

from bajutsu.common.agents import ai_config, anthropic_client
from bajutsu.common.ai import credential_gap
from bajutsu.common.ai import disabled as ai_disabled
from bajutsu.common.backends import (
    backend_override,
    current_host_os,
    ensure_web_runtime,
    resolve_actuators,
    select_actuator,
)
from bajutsu.common.capability import capability_preflight
from bajutsu.common.capability.worker_capability import (
    WorkerCapability,
    WorkerCapabilityError,
    load_worker_capability,
)
from bajutsu.common.config import (
    AiConfig,
    Config,
    Effective,
    HookPhases,
    ResolvedPreconditions,
    WebConfig,
    android_package,
    check_preconditions,
    command_preconditions,
    ios_bundle_id,
    load_config_file,
    resolve,
    web_engine,
)
from bajutsu.common.config.schema.platform._shared import ANY_KIND
from bajutsu.common.config.schema.platform.android import AndroidKind
from bajutsu.common.config.schema.platform.ios import IosKind
from bajutsu.common.config.schema.platform.web import WebBrowser
from bajutsu.common.config_source import (
    DEFAULT_CONFIG as DEFAULT_CONFIG,  # re-exported: the single owner is config_source (BE-0251)
)
from bajutsu.common.config_source import (
    is_full_sha,
    materialize,
    parse_config_spec,
    source_provenance,
)
from bajutsu.common.deprecations import warn_once
from bajutsu.common.devices.browsers import BROWSER_KINDS
from bajutsu.common.devices.runs import condition_path
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.github import GitHubAccessError
from bajutsu.common.native_windows import unsupported_on_windows
from bajutsu.common.report.manifest import is_rerun
from bajutsu.common.run_meta.files import is_soft_deleted
from bajutsu.common.scenario import tip_kit_entry
from bajutsu.common.scenario.component_file import ConfigDir, MissingConfig

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Mapping, Sequence

    from bajutsu.common.agents.alerts import ClaudeAlertLocator
    from bajutsu.common.capability.command_gate import CommandGate
    from bajutsu.common.devices.facts import DeviceFacts
    from bajutsu.common.drivers import base
    from bajutsu.common.orchestrator import AlertEvent
    from bajutsu.common.runner.conditions import ConditionContext
    from bajutsu.common.runner.hook_commands import ConditionJudge
    from bajutsu.common.runner.hook_session import HookSession
    from bajutsu.common.runner.types import LeaseFn
    from bajutsu.common.scenario import CleanupRule, Scenario, Step
    from bajutsu.common.scenario.models.hook_command import HookWhen


@overload
def resolve_system_alert_handling_flag(
    system_alert_handling: bool | None, *, default: bool
) -> bool: ...
@overload
def resolve_system_alert_handling_flag(
    system_alert_handling: bool | None, *, default: None = None
) -> bool | None: ...
def resolve_system_alert_handling_flag(
    system_alert_handling: bool | None, *, default: bool | None = None
) -> bool | None:
    """Resolve the `--system-alert-handling` flag against each command's own unset behavior.

    `run` leaves it None (the guard is on unless the flag turns it off), while `record` and `crawl`
    pass on as the default; no config key switches the whole guard off (BE-0473).
    Shared by all three so the flag behaves identically on each. The `--alert-handling` /
    `--dismiss-alerts` aliases this once merged were deleted with no replacement (BE-0401).
    """
    return default if system_alert_handling is None else system_alert_handling


def _warn_onscreen_secrets(eff: Effective) -> None:
    """Disclose that on-screen secrets leak into images before an AI path that binds them starts (BE-0151).

    `record` sends the live screenshot to the AI each turn; `triage --ai` sends the captured failure
    screenshot (if any), read from the run's `runs/` evidence. The image goes to the AI provider
    resolved from config (Anthropic / Bedrock / ant). `${secrets.X}` values are masked in *text*
    evidence (network, element tree, logs) by `Redactor`, but images cannot be pixel-masked — so a
    secret the app *displays* (a typed password, an OTP, PII) stays in the raw pixels. This warns
    plainly at the point secrets are bound; it changes no behavior (visual evidence is the point) —
    an author who wants to avoid the exposure skips AI authoring for the flow, or keeps the secret
    off-screen. A no-op when the target declares no `secrets:`.
    """
    if not eff.secrets:
        return
    names = ", ".join(eff.secrets)
    webcam = (
        " A webcam clip is never masked either: it records the room as the camera sees it."
        if any(t.partition(".")[0] == "webcam" for t in eff.capture)
        else ""
    )
    typer.echo(
        f"⚠️  on-screen secrets are not redacted from images: {names} are masked in text evidence "
        "(network, element tree, logs), but a secret the app shows on screen (a typed password, an "
        "OTP, displayed PII) stays in the raw pixels of the screenshot sent to the AI — the live "
        "screen each turn under record, the captured failure screenshot under triage --ai. That "
        f"image goes to the AI provider you configured.{webcam}",
        err=True,
    )


def _credential_gap_message(gap: str, eff: Effective) -> str:
    """A provider-specific, actionable message for a missing AI credential (BE-0047 fail-closed)."""
    if gap == ai_disabled.DISABLED:
        # The kill switch (BE-0394), not a broken environment — so the message names the setting and
        # how to re-enable an AI path. It cannot name the *file* that sets it: `Effective` carries the
        # resolved config with no path back to its source, so that would need `--config` threaded here.
        return (
            "AI is disabled for this target by ai.provider: none — no AI path may run. "
            "Set ai.provider to a provider (api-key / bedrock / ant / claude-code) in the config, "
            "or drop the setting to fall back to $BAJUTSU_AI_PROVIDER."
        )
    if gap == "bedrock-model":
        return (
            "no AI credential: the Bedrock provider needs a provider-prefixed model id "
            "(set ai.model in config, or $BAJUTSU_BEDROCK_MODEL); AWS credentials authenticate it."
        )
    if gap == anthropic_client.ANT_CLI_MISSING:
        return (
            "no AI credential: the ant provider needs the Anthropic CLI — install `ant` and run "
            "`ant auth login`, or set ai.provider to api-key / bedrock."
        )
    if gap == anthropic_client.ANT_CLI_UNAUTHENTICATED:
        # Also returned when the token probe fails to exec or times out — the wording stays accurate
        # for that case too, while `ant auth login` remains the primary fix.
        return (
            "no AI credential: the Anthropic CLI (`ant`) has no active credential or could not be "
            "read — run `ant auth login`."
        )
    if gap == "anthropic-key" and (withheld := anthropic_client.key_withheld(eff.ai)):
        return f"no AI credential: {withheld}."
    return (
        f"no AI credential: set ${anthropic_client.key_env(eff.ai)} (the env var named by "
        "ai.keyEnv). Bajutsu's AI paths never fall back to a hosted default (BE-0047)."
    )


def _require_ai_credential(eff: Effective) -> None:
    """Fail closed when the resolved provider has no usable credential (BE-0047).

    Raises a clean exit-2 so an AI entry point never constructs a client that would round-trip to a
    hosted default. A no-op when a credential is present.
    """
    gap = credential_gap(eff.ai)
    if gap is not None:
        typer.echo(_credential_gap_message(gap, eff))
        raise typer.Exit(2)


def _install_usage_ledger(eff: Effective, command: str, *, scenario: str | None = None) -> None:
    """Install the AI usage/cost ledger and bind this command's attribution (BE-0196).

    The one-line entry point every AI CLI command shares: configure the ledger from `eff.ai`, then
    bind `command` (and an optional `scenario`) so each recorded event says what its tokens were
    spent on. Reporting only — never on the deterministic verdict path. `run` does not use this and
    installs no ledger: since BE-0402 nothing in it reaches a model, so it has nothing to attribute.
    """
    from bajutsu.common.analytics import ledger as usage_ledger

    usage_ledger.configure_from_ai_config(eff.ai)
    usage_ledger.bind_command(command, scenario=scenario)


def resolve_run_dir(run: str, runs_root: str) -> Path:
    """Resolve a run id or path to its directory.

    A bare id (``r1``) resolves under *runs_root*; an absolute or multi-segment value
    (``/abs/run``, ``runs/r1``) is taken verbatim — so a mistyped path is never silently
    re-rooted under the runs dir. Shared by ``export`` and ``report``.

    Returns:
        The resolved run directory path (not checked for existence).
    """
    p = Path(run)
    return p if p.is_absolute() or len(p.parts) > 1 else Path(runs_root) / run


def read_manifests(runs_dir: Path, *, include_reruns: bool = False) -> list[dict[str, object]]:
    """The parsed `manifest.json` of each run under *runs_dir*; unreadable/malformed ones are skipped.

    A `run --rerun-failed` run is skipped unless *include_reruns*, so a deliberate rerun after an
    environment repair does not read as a verdict flip (BE-0531); the run it reran stays counted.

    Shared by the read-only run-history readers (`audit --history`, `stats`): a run that can't be
    parsed carries no usable outcome, so dropping it here matches those tools' advisory tolerance —
    they never gate on completeness.
    """
    manifests: list[dict[str, object]] = []
    for d in sorted(runs_dir.iterdir()):
        manifest = d / "manifest.json"
        if not (d.is_dir() and manifest.is_file()) or is_soft_deleted(d):
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and (include_reruns or not is_rerun(data)):
            manifests.append(data)
    return manifests


def _load_effective(config: str, target_name: str) -> Effective:
    """Load and resolve the effective config for *target_name* (see `_load_effective_with_source`)."""
    return _load_effective_with_source(config, target_name)[0]


def _load_effective_with_source(
    config: str, target_name: str, *, offline: bool = False, require_pinned: bool = False
) -> tuple[Effective, dict[str, str] | None, Path | None]:
    """Load the effective config, the Git source provenance, and the checkout root when Git-sourced.

    *config* is a local path (today's behavior) or a Git source
    (``github:owner/repo@ref:path``, BE-0063), materialized at an immutable commit SHA; a Git-sourced
    config has its relative paths rebased against the checkout root. The tuple's second element is the
    repo + resolved commit (None for a local config) so `run` can stamp the manifest; the third is the
    materialized checkout root (None for a local config) so `run` can build the app from it.

    `offline` (``--config-offline``) materializes from the cache without touching the network.
    `require_pinned` (``--require-pinned-config``) rejects a Git source on a mutable ref — a gate must
    name an immutable commit SHA, since a branch (or even a tag) can move under it.

    Exits 2 (via ``typer.Exit``) for the user-friendly failures: a missing config file, an unknown
    target name, a private-repo access/auth failure (``GitHubAccessError``, BE-0224), and (with
    `require_pinned`) a Git source that isn't pinned to a commit SHA. Other errors — YAML parse /
    schema validation from ``load_config_file`` — propagate as exceptions.
    """
    loaded = _load_config_with_source(config, offline=offline, require_pinned=require_pinned)
    return _effective_for(loaded, target_name), loaded.source, loaded.root


@dataclass(frozen=True)
class LoadedConfig:
    """A parsed config file plus where it came from, ready to resolve any number of targets from.

    Separated from `_load_effective_with_source` so a multi-target scenario resolves every name it
    declares against the *same* materialized config and the same rebase root (BE-0428), instead of
    re-materializing a Git source once per declared target.
    """

    config: Config
    path: Path
    source: dict[str, str] | None
    root: Path | None


def _load_config_with_source(
    config: str, *, offline: bool = False, require_pinned: bool = False
) -> LoadedConfig:
    """Materialize and parse the config file, without resolving any target from it yet.

    See `_load_effective_with_source` for what *config*, `offline`, and `require_pinned` mean and
    which failures exit 2.
    """
    spec = parse_config_spec(config)
    source: dict[str, str] | None = None
    if spec is None:
        cfg_path = Path(config)
        root = None
    else:
        if require_pinned and not is_full_sha(spec.ref):
            typer.echo(
                f"--require-pinned-config: a Git config must pin a commit SHA, got ref "
                f"{spec.ref or '(default branch)'!r} (a branch or tag can move; pin @<40-hex-sha>)"
            )
            raise typer.Exit(2)
        try:
            mat = materialize(spec, offline=offline)
        except GitHubAccessError as e:
            # A private-repo access/auth failure gets the same friendly exit-2 as a missing config,
            # with the cause-naming message (BE-0224) instead of a raw HTTPError traceback.
            typer.echo(str(e))
            raise typer.Exit(2) from None
        cfg_path, root = mat.config_path, mat.root
        source = source_provenance(spec, mat)
    # The same friendly exit-2 for a missing config, whether local or a wrong in-repo path for a
    # Git source (the materialized tree exists but doesn't hold `spec.path`).
    if not cfg_path.exists():
        typer.echo(f"config not found: {config}")
        raise typer.Exit(2)
    # A template file stays inside the checkout for a Git source, and inside the config file's own
    # directory for a local file (BE-0452). A component stays inside that directory for both
    # (BE-0549).
    cfg = load_config_file(cfg_path, root=root)
    return LoadedConfig(config=cfg, path=cfg_path, source=source, root=root)


def component_config_dir(config: str) -> ConfigDir:
    """The directory bounding component refs for a command that otherwise reads no config (BE-0549).

    A missing local file is not an error here: a scenario naming no component file still loads,
    and one that does reports *config* as unreadable. A Git source is materialized, with the same
    exit-2 failures as `_load_config_with_source`.
    """
    if parse_config_spec(config) is not None:
        return _load_config_with_source(config).path.parent
    path = Path(config)
    return path.parent if path.is_file() and os.access(path, os.R_OK) else MissingConfig(config)


def _effective_for(loaded: LoadedConfig, target_name: str) -> Effective:
    """Resolve one target out of an already-loaded config, rebased against the config's own root.

    Split out of `_load_effective_with_source` so every target a multi-target scenario declares is
    resolved — and rebased — exactly the same way the run's primary target is (BE-0428).
    """
    cfg_path, root = loaded.path, loaded.root
    try:
        eff = resolve(loaded.config, target_name)
    except KeyError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    # A config's relative paths resolve against the file that declares them, not the caller's cwd, so
    # the same config behaves the same wherever `bajutsu` runs from (BE-0242). A Git source rebases
    # against its checkout root, confined (a fetched config can carry attacker-authored path fields);
    # a local file rebases against its own directory, unconfined (an operator typing `--config` at
    # their own terminal is operator-trusted, BE-0121, and may point at a sibling). serve's own
    # file-browser bind (`bind_config`) hands the same config file to the same `Effective.rebased`
    # with `confine=True` instead — not because that file is less trusted (it can only be one
    # `_confined_config_path` already found inside `--root`), but as a defense-in-depth consistency
    # check applied regardless of bind source; see `Effective.rebased`'s docstring for the full
    # reasoning, including why this is independent of `build:` trust.
    if root is None:
        return eff.rebased(cfg_path.resolve().parent, confine=False)
    try:
        return eff.rebased(root)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None


def _scenario_conditions(s: Scenario) -> Iterator[tuple[str, HookWhen]]:
    """Every `when` a scenario declares itself, each with where it sits (BE-0513)."""
    if s.hooks is not None:
        for list_name, entries in (
            ("beforeScenario", s.hooks.before_scenario),
            ("afterScenario", s.hooks.after_scenario),
        ):
            for i, entry in enumerate(entries):
                if entry.when is not None:
                    yield f"hooks.{list_name}[{i}].when", entry.when
    for i, step in enumerate(s.setup):
        if step.when is not None:
            yield f"setup[{i}].when", step.when
    for i, rule in enumerate(s.cleanup):
        if rule.when is not None:
            yield f"cleanup[{i}].when", rule.when


def _decided_body(
    s: Scenario,
    driven: Sequence[str],
    effs: Mapping[str, Effective],
    judge: ConditionJudge,
) -> list[object]:
    """The parts of *s* a token check reads, without a block or rule *judge* does not run.

    A token inside a setup block or cleanup rule that does not run needs no value, so it is not
    checked; one whose condition this stage cannot decide waits for the stage that can (BE-0513).
    Not the scenario's own `hooks`: a token in a command is refused outright (BE-0501), so the
    reader is told to use the variable instead, whatever the condition.
    """
    from bajutsu.common.runner.conditions import inherited_cleanup

    def runs(when: HookWhen | None, names: Sequence[str]) -> bool:
        return when is None or judge(when, names) is True

    def setup(steps: Sequence[Step], names: Sequence[str]) -> list[Step]:
        return [
            step
            for step in steps
            if runs(step.when, (step.target,) if step.target is not None else names)
        ]

    def cleanup(rules: Sequence[CleanupRule], names: Sequence[str]) -> list[CleanupRule]:
        return [rule for rule in rules if runs(rule.when, names)]

    own = s.model_copy(
        update={"setup": setup(s.setup, driven), "cleanup": cleanup(s.cleanup, driven)}
    )
    # A target's setup and cleanup steps fold into the scenario, so it reads their tokens too.
    folded = [
        step.model_dump(by_alias=True)
        for name in driven
        if name in effs
        for step in (
            *(
                setup(effs[name].run_defaults.setup, [name])
                if s.preconditions.inherit_setup
                else ()
            ),
            *(
                inner
                for rule in cleanup(
                    inherited_cleanup(
                        effs[name].run_defaults.cleanup, s.preconditions.inherit_setup
                    ),
                    [name],
                )
                for inner in rule.steps
            ),
        )
    ]
    from bajutsu.common.runner.web_context_tokens import context_tokens

    # Each target's merged context block, in place of the scenario's own: a target token the
    # scenario overrode is not read, and a component name is scoped to its target (BE-0529).
    context: list[str] = []
    for name in driven:
        if name not in effs:
            continue
        # A token that cannot be scoped is the token check's to report, as in `_scoped_reads`.
        with contextlib.suppress(ValueError):
            context += [f"${{{t}}}" for t in sorted(context_tokens(effs[name], s.preconditions))]
    body = own.model_dump(
        by_alias=True, exclude={"hooks": True, "preconditions": {"subject": {"context"}}}
    )
    return [body, *folded, context]


def _scoped_reads(s: Scenario, driven: Sequence[str], phases: Mapping[str, HookPhases]) -> Scenario:
    """A copy of *s* whose tokens read under each step's own target (BE-0512), or *s* itself.

    So a name two driven targets' components share checks the `when` of the target that reads it.
    A token that cannot be scoped is the token check's to report, so *s* comes back unchanged.
    """
    from bajutsu.common.scenario.hook_scopes import scope_scenario_tokens

    copy = s.model_copy(deep=True)
    holders: dict[str, set[str]] = {}
    for t in driven:
        for name, entry in phases[t].named().items() if t in phases else ():
            if entry.origin is not None:
                holders.setdefault(name, set()).add(t)
    try:
        scope_scenario_tokens(copy, driven[0], holders)
    except ValueError:
        return s
    return copy


def _reject_unmet_hook_conditions(
    loaded: LoadedConfig,
    scenarios: list[Scenario],
    primary: str,
    *,
    selected: Collection[Scenario],
) -> None:
    """Exit 2 on a scenario that reads the output of a hook its own condition skips (BE-0497).

    The load-time stage (BE-0513): it decides the conditions that name neither `env` nor `routes`,
    which the files alone settle, and leaves those two to `_reject_unmet_run_conditions`. It also
    refuses a scenario's own condition that names a target the config does not declare.

    Given every expanded scenario, not the selected ones alone: the mismatch is a defect in the
    files, so a run that selects a different subset reports it too. A scenario that names no target
    drives whatever `--target` says, so while deselected it is a defect only if no target of the
    config lets it run.
    """
    from bajutsu.common.config.schema._conditions import unknown_condition_targets
    from bajutsu.common.runner.conditions import ConditionContext
    from bajutsu.common.runner.hook_commands import unmet_hook_condition
    from bajutsu.common.runner.scenario_hooks import own_phases
    from bajutsu.common.scenario.interp import find_tokens
    from bajutsu.common.scenario.models.hook_command import (
        SCOPE_SEP,
        JudgedTarget,
        split_hook_token,
    )

    effs = {name: resolve(loaded.config, name) for name in loaded.config.targets}
    phases = {name: eff.hooks for name, eff in effs.items()}
    static = ConditionContext(
        {name: JudgedTarget(name, eff.schema_platform) for name, eff in effs.items()}, {}
    )

    def judge_for(s: Scenario) -> ConditionJudge:
        tags = (tuple(s.tags),)
        return lambda when, names: None if when.needs_run else static.holds(when, names, tags)

    def unmet(s: Scenario, driven: list[str]) -> str | None:
        judge = judge_for(s)
        referenced = find_tokens(
            _decided_body(_scoped_reads(s, driven, phases), driven, effs, judge)
        )
        return unmet_hook_condition(referenced, phases, driven, s.tags, own_phases(s), judge=judge)

    def runs_under(s: Scenario, target: str) -> bool:
        """Whether *target* declares every hook *s* reads and *s* meets each one's condition."""
        own = own_phases(s)
        readable = {*phases[target].named(), *(own.named() if own is not None else ())}
        names = {
            split_hook_token(t)[0].rpartition(SCOPE_SEP)[2]
            for t in find_tokens(_decided_body(s, [target], effs, judge_for(s)))
            if t.startswith("hooks.")
        }
        return names <= readable and unmet(s, [target]) is None

    chosen = {id(s) for s in selected}
    for s in scenarios:
        if (why := unknown_condition_targets(_scenario_conditions(s), effs)) is not None:
            typer.echo(f"scenario {s.name!r}: {why}")
            raise typer.Exit(2)
        why = unmet(s, list(s.target_names) or [primary])
        if why is None:
            continue
        floating = not s.target_names and id(s) not in chosen
        if floating and any(runs_under(s, target) for target in phases):
            continue
        typer.echo(f"scenario {s.name!r}: {why}")
        raise typer.Exit(2)


def _reject_unmet_run_conditions(
    scenarios: Sequence[Scenario],
    target_effs: Mapping[str, Effective],
    primary: str,
    conditions: ConditionContext,
) -> None:
    """Exit 2 on a selected scenario that reads a hook its `env` or `routes` condition skips.

    The run-time stage of the token check (BE-0513): once the run knows each route and has taken
    its environment snapshot, and before the first hook. Deselected scenarios are not judged, since
    their result depends on a machine and flags this run does not have.
    """
    from bajutsu.common.runner.hook_commands import unmet_hook_condition
    from bajutsu.common.runner.scenario_hooks import own_phases
    from bajutsu.common.scenario.interp import find_tokens

    phases = {name: eff.hooks for name, eff in target_effs.items()}
    for s in scenarios:
        tags = (tuple(s.tags),)

        def judge(
            when: HookWhen, names: Sequence[str], tags: tuple[tuple[str, ...]] = tags
        ) -> bool:
            return conditions.holds(when, names, tags)

        driven = list(s.target_names) or [primary]
        referenced = find_tokens(_decided_body(s, driven, target_effs, judge))
        why = unmet_hook_condition(referenced, phases, driven, s.tags, own_phases(s), judge=judge)
        if why is not None:
            typer.echo(f"scenario {s.name!r}: {why}")
            raise typer.Exit(2)


def _refuse_out_in_checkout(out_path: Path, checkout_root: Path | None) -> None:
    """Refuse a generated artifact path that lands inside a read-only Git checkout (BE-0063).

    `record` / `crawl` take a Git source as **read-only input**: they may read its config and
    scenarios, but their output (a scenario, a screen map) goes to a local path, never into the
    SHA-keyed content-addressed cache. A no-op for a local config (`checkout_root` is None).

    Raises:
        typer.Exit: *out_path* resolves inside *checkout_root* (exit code 2).
    """
    if checkout_root is None:
        return
    if out_path.resolve().is_relative_to(checkout_root.resolve()):
        typer.echo(
            f"a Git --config is read-only: --out must be a local path, not inside the checkout "
            f"({out_path})"
        )
        raise typer.Exit(2)


def _backends(backend: str, fallback: list[str]) -> list[str]:
    """The backend list in force: *fallback* (the target's), or the checked `--backend`, or exit 2.

    `--backend` accepts the target's platform, its actuator, or `fake` (BE-0452,
    `backends.backend_override`).
    """
    try:
        return backend_override(backend, fallback)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None


def _note_fake_conditions(eff: Effective, backends: list[str]) -> bool:
    """Say once that `--backend fake` evaluates none of the target's conditions; True when it did.

    The fake driver has no device to read, so a run under it matches no `runsOn` condition (BE-0452).
    """
    if not eff.conditions or backends != ["fake"]:
        return False
    named = ", ".join(condition_path(eff.schema_platform, field) for field in eff.conditions)
    warn_once(
        "conditions.fake",
        f"note: --backend fake evaluates no device condition; {named} of target "
        f"'{eff.target}' is not checked",
    )
    return True


def parse_engine_flag(flag: str, value: str) -> str:
    """Parse one browser named on the command line as a value of `runsOn.browser.kind` (BE-0468).

    The flag is read by the model that reads the target's own field, so the command line and the
    config accept the same browsers. An unknown one is a clean exit 2, before it reaches Playwright.

    Args:
        flag: The flag that named the browser, for the message (`--browser`, `--browsers`).
        value: The browser kind as written.

    Raises:
        typer.Exit: *value* is not one of the known browser kinds (exit code 2).
    """
    try:
        WebBrowser.model_validate({"kind": value})
    except ValidationError:
        typer.echo(f"unknown {flag} {value!r}: use one of {', '.join(BROWSER_KINDS)}")
        raise typer.Exit(2) from None
    return value


def _precondition_checks(
    loaded: LoadedConfig, scenarios: list[Scenario], target_name: str, eff: Effective
) -> list[tuple[Scenario, list[Effective]]]:
    """Pair each scenario with the targets it drives, for `_refuse_bad_preconditions` (BE-0452).

    A scenario drives its declared `targets`, else the command's own *target_name* (*eff*). Shared
    by `run` and `audit` so both commands check one suite against the same targets.

    Returns:
        Each scenario with its driven targets. A scenario whose declared names are all unknown is
        left out: the target checks that follow name the typo, which an empty platform list here
        would only obscure.
    """
    effs = {target_name: eff}
    checks: list[tuple[Scenario, list[Effective]]] = []
    for s in scenarios:
        if not s.target_names:
            checks.append((s, [eff]))
            continue
        known = [n for n in s.target_names if n in effs or n in loaded.config.targets]
        if not known:
            continue
        for name in known:
            if name not in effs:
                effs[name] = _effective_for(loaded, name)
        checks.append((s, [effs[name] for name in known]))
    return checks


def _refuse_bad_preconditions(
    checks: list[tuple[Scenario, list[Effective]]], *, erase: bool | None
) -> None:
    """Refuse every scenario whose preconditions its driven targets cannot honor (BE-0452).

    Runs before any device work, on the scenarios as written: a `subject` or iOS-only `run` field no
    driven platform has, and a merged `seedPhotos` without an effective erase
    (`check_preconditions`).

    Args:
        checks: Each scenario with the targets it drives.
        erase: The `--erase` / `--no-erase` flag, or None when absent.

    Raises:
        typer.Exit: Any scenario has a problem; each is printed with the scenario's name (exit 2).
    """
    problems: list[str] = []
    for s, targets in checks:
        problems += [
            f"{s.name}: {problem}"
            for problem in check_preconditions(
                s.preconditions,
                targets,
                erase_flag=erase,
                tip_kit=tip_kit_entry(s.interrupts) is not None,
            )
        ]
    if problems:
        for problem in problems:
            typer.echo(problem)
        raise typer.Exit(2)


def _command_preconditions_or_exit(eff: Effective, *, erase: bool) -> ResolvedPreconditions:
    """The target's preconditions for `record`, `crawl`, or `repl`, or a clean exit 2.

    A target that seeds photos needs the wipe its `--no-erase` turned off; seeding nothing would
    ignore a field the config wrote (BE-0452), so the command refuses before any device work.

    Raises:
        typer.Exit: The target seeds photos and *erase* is false (exit code 2).
    """
    try:
        return command_preconditions(eff, erase=erase)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None


def _resolve_browser(eff: Effective, browser: str) -> Effective:
    """Apply a `--browser` flag over the target's `runsOn.browser.kind` (web backend, BE-0076).

    Precedence mirrors `--headed`: an explicit flag wins, else the target's config (already on
    `eff`), else the chromium default. The flag replaces the field, so a listed engine the target
    declares stops counting as a condition once the flag names one engine.

    Raises:
        typer.Exit: *browser* is set but not one of the known engines, or not one the target lists
            (exit code 2).
    """
    if not browser:
        return eff
    parse_engine_flag("--browser", browser)
    check_listed_browsers(eff, "--browser", [browser])
    from bajutsu.run.device_matrix import apply_engine

    # `runsOn.browser` is a web-only field; a non-web target ignores the flag.
    return apply_engine(eff, browser)


def check_listed_browsers(eff: Effective, flag: str, kinds: Sequence[str]) -> None:
    """Refuse a browser that the target's own `runsOn.browser.kind` list leaves out (BE-0468).

    A list declares the browsers the target supports, so a flag picks among them rather than past
    them. A target that leaves `kind` unset, or names a single browser, takes any kind, as before.

    Raises:
        typer.Exit: The target lists its browsers and *kinds* names one it does not (exit code 2).
    """
    listed = eff.conditions.get("browser.kind")
    if not isinstance(listed, list):
        return
    missing = [k for k in kinds if k not in listed]
    if missing:
        typer.echo(
            f"{flag} {', '.join(missing)}: target '{eff.target}' lists runsOn.browser.kind "
            f"{', '.join(listed)}"
        )
        raise typer.Exit(2)


def parse_kind_flag(value: str, *, single: bool = False, platform: str = "ios") -> list[str]:
    """Parse `--kind` into an ordered, de-duplicated list of iOS or Android kinds (BE-0468, BE-0518).

    Args:
        value: One kind, or a comma list of kinds, as written.
        single: The command never multiplies runs (`record`, `crawl`, `repl`), so it takes one kind.
        platform: The target's platform, whose kinds the value is checked against.

    Raises:
        typer.Exit: The value names no kind, an entry is not a known kind, or *single* and more than
            one is named (exit code 2).
    """
    kinds = list(dict.fromkeys(k.strip() for k in value.split(",") if k.strip()))
    allowed = get_args(AndroidKind) if platform == "android" else get_args(IosKind)
    if not kinds:
        typer.echo(f"--kind {value!r} names no kind: use one of {', '.join(allowed)}")
        raise typer.Exit(2)
    for kind in kinds:
        if kind not in allowed:
            typer.echo(f"unknown --kind {kind!r}: use one of {', '.join(allowed)}")
            raise typer.Exit(2)
    if single and len(kinds) > 1:
        typer.echo(f"--kind takes one kind here, not {', '.join(kinds)}: this command runs once")
        raise typer.Exit(2)
    return kinds


def _resolve_kind(eff: Effective, kind: str, *, single: bool = False) -> Effective:
    """Apply a `--kind` flag over the target's `runsOn.<platform>.kind` (BE-0468, BE-0518).

    A target that lists its kinds runs the ones the flag names; a target with a single kind accepts
    that kind alone, so the flag may repeat it; a target whose kind is `any` takes the one kind the
    flag names. Either way the flag never adds a kind the target does not declare.

    Args:
        eff: The target's effective configuration.
        kind: The flag as written; empty leaves *eff* unchanged.
        single: The command takes one kind (`parse_kind_flag`).

    Raises:
        typer.Exit: The flag is unparsable, the target is neither an iOS nor an Android target, it
            names a kind the target does not declare, or it names more than one kind of an `any`
            target; the message names the target's kinds (exit code 2).
    """
    if not kind:
        return eff
    if eff.platform not in ("ios", "android"):
        typer.echo(
            f"--kind takes an iOS or Android target; target '{eff.target}' runs on {eff.platform}"
        )
        raise typer.Exit(2)
    any_kind = eff.conditions.get("kind") == ANY_KIND
    kinds = parse_kind_flag(kind, single=single, platform=eff.platform)
    if any_kind and len(kinds) > 1:
        # One run lands on one kind under `any` (BE-0518); a list in the config runs once per kind.
        typer.echo(
            f"--kind takes one kind of target '{eff.target}', whose runsOn.{eff.platform}.kind is "
            f"any; list the kinds under runsOn.{eff.platform}.kind to run once on each"
        )
        raise typer.Exit(2)
    from bajutsu.run.device_matrix import declared_kinds, select_kinds

    declared = declared_kinds(eff)
    missing = [k for k in kinds if k not in declared]
    if missing:
        typer.echo(
            f"--kind {', '.join(missing)}: target '{eff.target}' runs on "
            f"runsOn.{eff.platform}.kind {', '.join(declared)}"
        )
        raise typer.Exit(2)
    return select_kinds(eff, kinds)


def _without_engine_condition(eff: Effective) -> Effective:
    """*eff* with its listed `runsOn.browser.kind` no longer counted as a device condition.

    `--browsers` strips it here and `--browser` through `apply_engine`; both share one rule.
    """
    from bajutsu.run.device_matrix import without_engine_condition

    return without_engine_condition(eff)


def _resolve_language(eff: Effective, language: str) -> Effective:
    """Apply a `--language` flag over the resolved `ai.language` config (BE-0188).

    Precedence mirrors `--browser`: an explicit flag wins, else the config value (already on
    `eff.ai`), else the `auto` default. An unknown value is a clean exit 2 before it reaches an AI
    path. Governs only the language the model writes its generated prose in — never the
    deterministic run/CI verdict.

    Raises:
        typer.Exit: *language* is set but not one of the known languages (exit code 2).
    """
    # Normalize like the config/serve paths (`resolve_language`, `set_provider`) so the three input
    # surfaces agree: `--language JA` / ` ja ` is accepted, not rejected as unknown.
    normalized = language.strip().lower()
    if not normalized:
        return eff
    if normalized not in ai_config.LANGUAGES:
        known = ", ".join(ai_config.LANGUAGES)
        typer.echo(f"unknown --language {language!r}: use one of {known}")
        raise typer.Exit(2)
    if normalized == ai_config.DEFAULT_LANGUAGE:
        os.environ.pop(ai_config.LANGUAGE_ENV, None)
    return replace(eff, ai=replace(eff.ai or AiConfig(), language=normalized))


def _with_headed(eff: Effective, headed: bool | None) -> Effective:
    """Apply `--headed`/`--no-headed` over a web target's `driver.headless` (BE-0126, BE-0452).

    Web-only, like `--browser`: a non-web target's `driver` has no `headless` and ignores the flag.
    """
    if headed is None or not isinstance(eff.platform_config, WebConfig):
        return eff
    return replace(eff, platform_config=replace(eff.platform_config, headless=not headed))


def _with_erase_flag(eff: Effective, erase: bool | None) -> Effective:
    """Apply `--no-erase` over the target's `subject.reinstall`: an `erase` drops to `clean` (BE-0473).

    Each target a scenario drives merges its own `subject.reinstall`, so the flag reaches every target
    here rather than through the scenario. `--erase` needs no counterpart: it raises the scenario's
    own value, which wins over every target's.
    """
    if erase is False and eff.reinstall == "erase":
        return replace(eff, reinstall="clean")
    return eff


def _log_subsystem_default(eff: Effective) -> str:
    """The default appTrace subsystem: the iOS bundle id, the Android package, or "" for the web.

    On iOS it names the app's `os_log` subsystem (BE-0126); on Android the `logcat` tag the stream
    filters to (BE-0478). A web target has no such subsystem.
    """
    return ios_bundle_id(eff) or android_package(eff)


def _select_actuator_or_exit(
    backend: str, eff: Effective, engines: list[str], worker: WorkerCapability | None = None
) -> tuple[str, list[str]]:
    """Resolve the actuator for the requested backends, provisioning any web runtime, or exit 2 (BE-0260).

    The backend bring-up all five commands (`run` / `crawl` / `record` / `audit` / `repl`) share:
    parse the backend list, auto-install the web runtime for each engine a web run needs
    (idempotent), then select the actuator — so a bad/unavailable backend exits cleanly (2) rather than crashing later
    on a missing device CLI. `run` passes its `--browsers` matrix and keeps the web-only-axis check
    at its call site; the other four pass no engines and provision the single resolved engine.

    Before selecting, every actuator the worker cannot run — its host cannot drive the driver, or
    `worker.yaml` omits it (BE-0450) — is dropped, and the returned backend list leaves it out so a
    later per-scenario selection cannot pick it again. A fallback list such as `[ios, web]` still
    resolves to `playwright` on Linux; only an empty remainder exits 2, on the named reason.

    Args:
        backend: The `--backend` override; empty means the target's configured list.
        eff: The target's effective configuration.
        engines: The web engines to provision; empty provisions the target's one engine.
        worker: The worker capability in force; the shipped default when None.

    Returns:
        The resolved actuator and the ordered backend list.
    """
    backends = _worker_backends(_backends(backend, eff.backend), worker)
    _note_fake_conditions(eff, backends)
    try:
        # A matrix provisions every listed engine (each install idempotent); with no engines the
        # single resolved default (with one, it already equals that).
        for engine in engines or [web_engine(eff)]:
            ensure_web_runtime(backends, engine)
        actuator = select_actuator(backends)
    except RuntimeError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    return actuator, backends


def _worker_backends(backends: list[str], worker: WorkerCapability | None) -> list[str]:
    """*backends* without the actuators the worker cannot run, or exit 2 when none remains (BE-0450).

    The list comes back unchanged when nothing is dropped, so a run the worker fully supports keeps
    its platform tokens exactly as before.
    """
    if worker is None:
        worker = _load_worker_capability_or_exit(None)
    kept, reasons = capability_preflight.filter_actuators(
        resolve_actuators(backends), worker, current_host_os()
    )
    if not reasons:
        return backends
    if not kept:
        typer.echo(capability_preflight.worker_capability_failure(reasons))
        raise typer.Exit(2)
    # The fallback is the operator's own declaration at work, not a missing tool, so say why the
    # earlier backends were skipped rather than leave a run on a different platform unexplained.
    for reason in reasons:
        typer.echo(f"note: skipping a backend this worker cannot run: {reason}", err=True)
    return kept


def _load_worker_capability_or_exit(path: Path | None) -> WorkerCapability:
    """The worker capability named by `--worker-config` (the shipped default when None), or exit 2."""
    try:
        return load_worker_capability(path)
    except WorkerCapabilityError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None


WORKER_CONFIG_HELP = (
    "the worker capability file (worker.yaml) this machine runs under, used in place of the shipped "
    "default (BE-0450); its environment is `local`, or `appium` to drive one platform's targets on "
    "the grid it names (BE-0452)"
)


def _load_device_worker_or_exit(path: Path | None) -> WorkerCapability:
    """The `--worker-config` in force for a command that drives a device, or exit 2 (BE-0450).

    Such a command drives devices on its own host, on devices a lease broker lends (BE-0511), or
    through an `appium` grid (BE-0452), and never submits to a device cloud, so a file naming a batch provider describes a different kind of
    worker and is a usage error, not a silent override.
    """
    worker = _load_worker_capability_or_exit(path)
    if worker.is_batch:
        typer.echo(
            f"--worker-config: environment '{worker.environment}' is a device cloud; this command "
            "drives devices on its own host or through an appium grid, and needs "
            "`environment: local`, `environment: leased`, or `environment: appium`"
        )
        raise typer.Exit(2)
    return worker


def _reject_url_udid(udid: str) -> None:
    """Refuse a URL as `--udid`: an Appium grid is named by an `appium` environment (BE-0452).

    Raises:
        typer.Exit: *udid* holds an http(s) URL (exit code 2).
    """
    if any(t.strip().startswith(("http://", "https://")) for t in udid.split(",")):
        typer.echo(
            "--udid no longer takes a URL: name the grid in an `appium` environment of the "
            "--worker-config file (BE-0452)"
        )
        raise typer.Exit(2)


def _with_worker_device(eff: Effective, worker: WorkerCapability) -> Effective:
    """*eff* with the device provider the worker's environment gives its platform (BE-0452).

    An `appium` environment hands its grid to the targets of the grid's platform; every other
    target keeps the built-in local provider. The platform is the target's declared one, so a target
    run under `--backend fake` still reads as its own platform here.
    """
    provider = worker.device_provider_for(eff.backend[0] if eff.backend else eff.platform)
    return replace(eff, device_provider=provider) if provider is not None else eff


def _device_udid_or_exit(eff: Effective, udid: str) -> str:
    """The udid spec *eff*'s device provider hands back for *udid*, or exit 2 (BE-0236, BE-0452).

    The single route every device-driving command takes to its device, as `run` does: the `--udid`
    pool for the local provider, the grid's endpoint for an `appium` one, a borrowed device for a
    `leased` one. The lease's variables go into this process's environment, and the lease is
    released when the command ends (BE-0511).
    """
    _reject_url_udid(udid)
    # Imported here: the provider registry reaches the platform environments, which only a command
    # that drives a device needs.
    from bajutsu.common.runner.device_provider import acquire_device

    try:
        lease = acquire_device(eff, udid)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    if (context := click.get_current_context(silent=True)) is not None:
        context.call_on_close(lease.release)
    else:
        atexit.register(lease.release)
    os.environ.update(lease.env)
    return lease.udid_spec


def _first_run_or_exit(
    eff: Effective,
    actuator: str,
    udid: str,
    *,
    read_ios: Callable[[Sequence[str]], list[DeviceFacts]] | None = None,
    read_android: Callable[[Sequence[str]], list[DeviceFacts]] | None = None,
    read_browser: Callable[[str], DeviceFacts] | None = None,
) -> tuple[Effective, str]:
    """The run `record`, `crawl`, `repl`, and `doctor`'s probe take under the conditions, or exit 2.

    These commands never multiply runs (BE-0452): they take the first listed value and the newest
    major version the pool has within a range, on the first device of that run's eligible set
    (`first_run_device`). A target with no condition, and the fake backend, keep *udid* as given.

    Args:
        eff: The target's effective configuration.
        actuator: The selected actuator, which resolves each udid of the pool.
        udid: The udid spec the device provider handed back (a comma list for a pool).
        read_ios: Reads Simulator facts; injectable for tests.
        read_android: Reads Android device facts; injectable for tests.
        read_browser: Reads a web engine's launched version; injectable for tests.

    Returns:
        The configuration with the run's web engine applied, and the udid of the device it takes.

    Raises:
        typer.Exit: The target runs where no pool can be read, a device could not be read, or no
            available device fits (exit code 2).
    """
    if not eff.conditions or _note_fake_conditions(eff, ["fake"] if actuator == "fake" else []):
        return eff, udid
    from bajutsu.run.device_matrix import first_run_device

    try:
        return first_run_device(
            eff,
            actuator,
            udid,
            read_ios=read_ios,
            read_android=read_android,
            read_browser=read_browser,
        )
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None


def _claim_device_or_exit(
    eff: Effective, worker: WorkerCapability, backend: str, udid: str
) -> tuple[Effective, str, str]:
    """Pick the actuator and the device an interactive command (repl, record, crawl) starts on.

    Returns:
        The config narrowed to the worker and the first run, the actuator, and the device's udid.
    """
    eff = _with_worker_device(eff, worker)
    actuator, _ = _select_actuator_or_exit(backend, eff, [], worker)
    # The device comes through the target's provider, as in `run`: the `--udid` pool, or the grid
    # an `appium` environment names (BE-0452).
    udid = _device_udid_or_exit(eff, udid)
    # Under `runsOn` conditions the command takes the first run's device, never several (BE-0452).
    eff, udid = _first_run_or_exit(eff, actuator, udid)
    return eff, actuator, udid


CONFIG_SOURCE_HELP = (
    "internal: where the config came from (uploaded | remote | operator), which the worker that "
    "spawns this command sets so the worker.yaml commandExecution policy applies to the config's "
    "commands (BE-0492); a terminal or CI run is the operator's own"
)


def _install_command_gate_or_exit(
    config_source: str,
    worker: WorkerCapability,
    *,
    config_dir: Path | None,
    secret_values: Sequence[str] = (),
    scenario_source: str = "",
    client_roots: Sequence[Path] = (),
) -> CommandGate:
    """Install this process's command gate from `--config-source` and the worker's file, or exit 2.

    Every governed command the run meets afterwards — the server, the app build, the runner build —
    consults it, and `manifest.json` carries its record (BE-0492).
    """
    from bajutsu.common.capability import command_gate
    from bajutsu.common.capability.command_policy import (
        CONFIG_SOURCES,
        CommandPolicy,
        parse_config_source,
    )

    source = parse_config_source(config_source or "operator")
    if source is None:
        typer.echo(
            f"--config-source {config_source!r}: expected one of {', '.join(CONFIG_SOURCES)}"
        )
        raise typer.Exit(2)
    scenario = parse_config_source(scenario_source) if scenario_source else None
    if scenario_source and scenario is None:
        typer.echo(
            f"--scenario-source {scenario_source!r}: expected one of {', '.join(CONFIG_SOURCES)}"
        )
        raise typer.Exit(2)
    policy = CommandPolicy(source=source, execution=worker.command_execution)
    return command_gate.install(
        command_gate.CommandGate(
            policy=policy,
            config_dir=config_dir,
            secret_values=list(secret_values),
            scenario_source=scenario,
            client_roots=tuple(client_roots) if scenario_source else (),
        )
    )


def _report_teardown(session: HookSession) -> None:
    """Run the `afterRun` teardown at exit and say so when it failed (BE-0491).

    A command that keeps no verdict of its own still has to report a teardown that did not hold:
    dropping the phase's result would leave a test tenant undeleted with nobody told.
    """
    outcome = session.after_run("success")
    if not outcome.ok:
        typer.echo(f"afterRun failed: {outcome.reason}", err=True)


def _start_hooks_or_exit(
    eff: Effective,
    *,
    run_id: str,
    runs_dir: Path | None = None,
    run_dir: Path | None = None,
    worker: WorkerCapability | None = None,
    on_error: Callable[[], None] | None = None,
    teardown_at_exit: bool = False,
    scenarioless: bool = False,
    scenario_targets: Collection[str] = (),
    scenarios: Sequence[Scenario] = (),
    actuator: str | None = None,
    udid_spec: str = "booted",
) -> HookSession | None:
    """Run the target's `beforeRun` hooks if it declares any, or exit 2 (BE-0491).

    The run-level bring-up the scenario-less commands share (`record`, `crawl`, `repl`) and that
    `audit` reuses: start every `beforeRun` entry under the run's installed command gate (BE-0492),
    and surface a failed or refused command as a clean exit 2.

    Args:
        eff: The resolved target config, whose `hooks` decide what runs.
        run_id: Stamped into every command's `BAJUTSU_RUN_ID`, and names the raw area.
        runs_dir: Where the raw area sits; None keeps it in a private temporary directory.
        run_dir: This run's own directory, for `BAJUTSU_RUN_DIR`.
        worker: The worker whose `namedCommands` a `use:` entry resolves against.
        on_error: Runs before the exit, for the one caller that must first tear down an
            already-created device-pool lease.
        teardown_at_exit: Register the `afterRun` teardown with `atexit`, which the three commands
            that run no scenario file want (`record` / `crawl` / `repl`). `audit` leaves it off and
            calls `after_run` itself, since it knows the verdict.
        scenarioless: The command runs no scenario file, so no `beforeScenario` entry runs and a
            context token naming one is refused.
        scenario_targets: The targets a scenario's own commands may need a container of (BE-0501);
            non-empty exactly when some scenario declares a command.
        scenarios: The set a run-level `when` reads (BE-0497): what `audit` replays, and empty for
            the commands that run no scenario file, where no condition on tags matches.
        actuator: The actuator the command drives, which with *udid_spec* fixes the route a
            `when.routes` reads (BE-0513); None uses the target's own `backend`.
        udid_spec: The device spec the command drives.

    Returns:
        The session, or None when neither the target nor a scenario declares a hook command.
    """
    from bajutsu.common.evidence.sink import RunArtifactWriter
    from bajutsu.common.runner.conditions import condition_context
    from bajutsu.common.runner.hook_session import phases_of, run_tags, start_session
    from bajutsu.common.runner.web_context_tokens import context_hook_names

    # The three commands that run no scenario file run no `beforeScenario` entry either, so a
    # context token naming one can never resolve: refused here, ahead of any command.
    if scenarioless and (why := _scenarioless_context_error(eff)) is not None:
        typer.echo(why)
        if on_error is not None:
            on_error()
        raise typer.Exit(2)
    # Nothing at all for a target that declares no hook command — not even a writer. Constructing
    # one creates its run directory, so building it before this check left every `record`, `crawl`
    # and `repl` invocation with an empty `runs/<id>/` it never wrote to.
    if not phases_of({eff.target: eff}, scenario_targets):
        return None
    if (why := unsupported_on_windows("a hook command")) is not None:
        typer.echo(why)
        if on_error is not None:
            on_error()
        raise typer.Exit(2)
    # A writer even for a command that keeps no report: without one each command's log would be
    # written to the raw area and deleted unread by the teardown, so a failed hook's own error
    # message would never reach anyone. It also makes `mask: true` mean something here.
    writer = (
        RunArtifactWriter(run_dir or (runs_dir or Path()) / run_id, Redactor(eff.redact))
        if runs_dir is not None or run_dir is not None
        else None
    )
    try:
        session = start_session(
            {eff.target: eff},
            run_id=run_id,
            runs_dir=runs_dir,
            run_dir=run_dir,
            writer=writer,
            named_commands=worker.named_commands if worker is not None else None,
            base_dir=eff.base_dir,
            scenario_targets=scenario_targets,
            tags=run_tags(scenarios, eff.target),
            masked_names=context_hook_names([eff], scenarios),
            conditions=condition_context(
                {eff.target: eff},
                actuators={eff.target: actuator} if actuator is not None else None,
                udids={eff.target: udid_spec},
            ),
        )
    except ValueError as e:  # two targets sharing a hook name
        typer.echo(str(e))
        if on_error is not None:
            on_error()
        raise typer.Exit(2) from None
    if session is None:
        return None
    result = session.before_run()
    if result.ok:
        if teardown_at_exit:
            atexit.register(lambda: _report_teardown(session))
        return session
    session.after_run("failure")
    typer.echo(result.reason)
    if on_error is not None:
        on_error()
    raise typer.Exit(2) from None


def _scenarioless_context_error(eff: Effective) -> str | None:
    """Why a `${hooks.*}` token of the target's context cannot resolve without a scenario, or None."""
    from bajutsu.common.runner.web_context_tokens import context_tokens
    from bajutsu.common.scenario import Preconditions
    from bajutsu.common.scenario.models.hook_command import SCOPE_SEP, split_hook_token

    readable = {n for e in eff.hooks.before_run if (n := e.qualified_name) is not None}
    try:
        tokens = context_tokens(eff, Preconditions())
    except ValueError as e:
        return f"subject.context: {e}"
    for token in sorted(tokens):
        if not token.startswith("hooks."):
            continue
        if split_hook_token(token)[0].rpartition(SCOPE_SEP)[2] not in readable:
            known = ", ".join(sorted(readable)) or "none"
            return (
                f"subject.context: ${{{token}}} names no `beforeRun` entry; `record`, `crawl`, "
                f"and `repl` run no `beforeScenario` entry (known: {known})"
            )
    return None


def _with_context_hooks_or_exit(eff: Effective, session: HookSession | None) -> Effective:
    """*eff* with its context block filled from the `beforeRun` outputs, or exit 2 (BE-0529).

    The scenario-less counterpart of what the run does per scenario before its lease.
    """
    from bajutsu.common.runner.hook_commands import missing_hook_key
    from bajutsu.common.runner.hook_scratch import ScratchView
    from bajutsu.common.runner.web_context_tokens import context_tokens, resolve_context_tokens
    from bajutsu.common.scenario import Preconditions, Scenario

    if session is None:
        return eff
    if why := missing_hook_key(context_tokens(eff, Preconditions()), session.outputs):
        typer.echo(why)
        raise typer.Exit(2)
    area = session.scratch
    scratch = (
        ScratchView((area.run_dir,), area.root if session.sandboxes else None)
        if area is not None
        else None
    )
    try:
        resolved, _ = resolve_context_tokens(
            eff, Scenario(name="authoring", steps=[]), session.outputs.bindings(), scratch
        )
    except ValueError as e:
        typer.echo(f"subject.context: {e}")
        raise typer.Exit(2) from None
    return resolved


def _build_alert_locator(eff: Effective, redactor: Redactor) -> ClaudeAlertLocator | None:
    """The shared alert-guard locator, or None (with a note) when the provider reports a gap (BE-0260).

    The vision locator reaches Claude through the configured provider (BE-0053 / BE-0047), so a
    missing/insufficient credential prints an actionable note and returns None — the guard no-ops
    rather than constructing a client that would fall back to a hosted default, keeping the
    deterministic gate Claude-free. `ai.provider: none` (BE-0394) arrives through the same seam as a
    gap that can never close, so the switch needs no branch of its own here — only its own wording.
    Serves `_build_alert_guard` below, and through it the `crawl` / `record` path. `run` no longer
    reaches here at all: BE-0402 removed its alert guard's vision fallback.
    """
    from bajutsu.common.agents.alerts import ClaudeAlertLocator

    # The credential is provider-specific: the key named by ai.keyEnv (default ANTHROPIC_API_KEY) for
    # Anthropic, a provider-prefixed model for Bedrock (AWS credentials authenticate there), and for
    # `none` a gap that is the policy itself rather than a missing value — a key exported into the
    # shell no longer re-enables the guard. When there is a gap we don't construct the locator at all
    # and the guard no-ops rather than falling back to a hosted default. Only `record` and `crawl`
    # reach here (BE-0402), and neither has a native alert path, so each note says plainly that no
    # prompt will be cleared — the version that pointed at `run`'s native path was the right thing to
    # say only while `run` was also a caller.
    gap = credential_gap(eff.ai)
    if gap == ai_disabled.DISABLED:
        typer.echo(
            "note: alert-handling is on but the vision alert guard is off (ai.provider: none) — "
            "no screenshot is sent, and no system prompt will be cleared"
        )
    elif gap == "anthropic-key":
        missing = anthropic_client.key_withheld(eff.ai) or (
            f"${anthropic_client.key_env(eff.ai)} is unset"
        )
        typer.echo(
            f"note: alert-handling is on but {missing} — "
            "the vision alert guard will no-op, so no system prompt will be cleared"
        )
    elif gap == "bedrock-model":
        typer.echo(
            "note: alert-handling is on but no Bedrock model id is set "
            "(ai.model / BAJUTSU_BEDROCK_MODEL) — the vision alert guard will no-op, "
            "so no system prompt will be cleared"
        )
    if gap is not None:
        return None
    return ClaudeAlertLocator(ai=eff.ai, redactor=redactor)


def _build_alert_guard(
    eff: Effective, redactor: Redactor, vision_instruction: str
) -> Callable[[base.Driver], AlertEvent | None] | None:
    """The bound alert-dismiss guard for a vision-only command (`crawl` / `record`), or None (BE-0260).

    Builds the shared locator (`_build_alert_locator`) and binds it to one `SystemAlertGuard` with
    the given vision instruction (an empty one falls back to the guard's built-in dismissive
    default).
    Returns None when the credential is missing, so the caller's guard simply no-ops.
    """
    from bajutsu.common.agents.alerts import SystemAlertGuard

    locator = _build_alert_locator(eff, redactor)
    if locator is None:
        return None
    return SystemAlertGuard(locator, vision_instruction or None).dismiss


def close_pools(
    pools: Mapping[str, tuple[LeaseFn, Callable[[], None]]], *, mid_run: bool = False
) -> None:
    """Shut every pool down, letting the first wiring defect surface once they all have.

    A pool's `shutdown()` raises the first lease-teardown defect it stashed (BE-0342), and that
    must still reach the operator — but not at the cost of leaving another platform's collectors
    listening, so the remaining pools are shut down first and the earliest defect re-raised after.

    `mid_run` (set by a caller unwinding an exception of its own, or by this function's own
    `finally`-time check below) downgrades that re-raise to a warning: a teardown defect raised from
    a `finally` while a different exception is already propagating would silently replace it, the
    same failure mode `guarded_teardown`'s own `mid_run` flag exists to rule out.
    """
    first: BaseException | None = None
    for actuator, (_lease, shutdown) in pools.items():
        try:
            shutdown()
        except Exception as exc:  # noqa: BLE001  # the other pools must still shut down first
            typer.echo(f"warning: shutting down the {actuator} pool failed ({exc})", err=True)
            first = first or exc
    if first is None:
        return
    if mid_run or sys.exc_info()[0] is not None:
        typer.echo(f"warning: device pool teardown failed ({first}); continuing", err=True)
        return
    raise first
