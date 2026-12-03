"""Shared emit dispatch for `codegen`: scenario model -> (source, filename) for a target format.

The one place that knows which emit formats exist, that Playwright needs a web target, and which
generator + filename each format uses. Both transports — the `codegen` CLI command and the serve
`/api/codegen` endpoint (BE-0137) — call `generate_test` so they can never disagree about what
`--emit` means; each only translates a `CodegenError` into its own error surface."""

from __future__ import annotations

from pathlib import Path

from bajutsu.codegen.common import CodegenError
from bajutsu.codegen.playwright import describe_name_for, to_playwright
from bajutsu.codegen.uiautomator import class_name_for as uiautomator_class_name_for
from bajutsu.codegen.uiautomator import to_uiautomator
from bajutsu.codegen.xcuitest import class_name_for, to_xcuitest
from bajutsu.common.config import Effective, android_package, web_base_url, web_id_attributes
from bajutsu.common.runner.conditions import (
    SkippedBlock,
    condition_context,
    decide_cleanup,
    decide_setup,
)
from bajutsu.common.scenario import Scenario
from bajutsu.common.scenario.component_file import NO_CONFIG, ConfigDir
from bajutsu.common.scenario.hook_components import expand_scenario_hook_uses
from bajutsu.common.scenario.models.hook_command import HookCommand

# `CodegenError` now lives in `common` (the shared walk raises it too, BE-0297); re-exported here so
# `bajutsu.codegen.emit.CodegenError` — the path both transports import — is unchanged.
__all__ = ["EMIT_TARGETS", "CodegenError", "generate_test"]

# The emit formats `codegen` supports; the order the CLI's `--emit` help lists them in.
EMIT_TARGETS = ("xcuitest", "playwright", "uiautomator")


def _target_lists(eff: Effective, scenarios: list[Scenario]) -> dict[str, list[HookCommand]]:
    """The target's command lists some scenario still runs.

    A scenario with `inheritSetup: false` runs none of the target's scenario lists, so when every
    scenario opts out, a command only those lists hold is no reason to refuse.
    """
    inherited = any(s.preconditions.inherit_setup for s in scenarios)
    return {
        name: cmds
        for name, cmds in eff.hooks.lists.items()
        if inherited or not name.endswith("Scenario")
    }


def _reject_undecidable(eff: Effective, scenarios: list[Scenario]) -> None:
    """Refuse a target block whose condition reads the environment or a route (BE-0513).

    Both depend on the run, so no static test could decide them the way the run will. A block no
    emitted scenario folds in is no reason to refuse, the way `_target_lists` reads the commands.
    """
    inherited = any(s.preconditions.inherit_setup for s in scenarios)
    whens = [
        (f"setup[{i}]", st.when) for i, st in enumerate(eff.run_defaults.setup) if inherited
    ] + [
        (f"cleanup[{i}]", r.when)
        for i, r in enumerate(eff.run_defaults.cleanup)
        if inherited or not r.needs_preparation
    ]
    for where, when in whens:
        if when is not None and when.needs_run:
            raise CodegenError(
                f"codegen cannot decide `targets.{eff.target}.hooks.{where}`: its `when` reads the "
                "environment or a route, which only a run knows"
            )


def _fold_hooks(
    scenarios: list[Scenario], eff: Effective, *, config_dir: ConfigDir, base: Path | None
) -> list[Scenario]:
    """*scenarios* with their `hooks` components expanded and the target's setup and cleanup folded in.

    The steps a component adds are plain `setup` and `cleanup` steps by now, so the generators emit
    them as they do a scenario's own. A command a component (or the target) added has no native
    counterpart, so it is refused rather than silently left out of the emitted test (BE-0512).

    Raises:
        CodegenError: A scenario applies a component but no directory places its file, or a command
            entry came from a component.
    """
    applying = [s for s in scenarios if s.hooks is not None and s.hooks.use]
    if applying and base is None:
        raise CodegenError(
            "codegen cannot place a `hooks` component (`hooks.use`) without the scenario file's "
            f"location; affected scenario(s): {', '.join(s.name for s in applying)}"
        )
    if applying and base is not None:
        try:
            expand_scenario_hook_uses(applying, config_dir=config_dir, base=base)
        except (OSError, ValueError) as e:
            raise CodegenError(str(e)) from e
    entries = [
        (where, e)
        for where, lists in (
            ("the target", _target_lists(eff, scenarios)),
            *((f"scenario {s.name!r}", s.hooks.lists) for s in scenarios if s.hooks is not None),
        )
        for entries_ in lists.values()
        for e in entries_
        if e.origin is not None
    ]
    if entries:
        where, entry = entries[0]
        assert entry.origin is not None  # the comprehension kept only entries that carry one
        shown = Path(entry.origin.component)
        if isinstance(config_dir, Path) and shown.is_relative_to(config_dir.resolve()):
            shown = shown.relative_to(config_dir.resolve())
        raise CodegenError(
            "codegen cannot emit the command of a `hooks` component (it runs on the machine that "
            f"runs the suite, not in the native test): {where} applies {shown.as_posix()}"
        )
    context = condition_context({eff.target: eff}, known_env=False)
    _reject_undecidable(eff, scenarios)
    folded: list[Scenario] = []
    for s in scenarios:
        inherit = s.preconditions.inherit_setup
        # The run decides the target's conditional blocks against the scenario's tags before it folds
        # them in, so codegen does too; only a condition no static test can decide is refused above.
        skipped: list[SkippedBlock] = []
        target_setup = (
            decide_setup(
                eff.run_defaults.setup,
                [eff.target],
                s.tags,
                context,
                where=f"targets.{eff.target}.hooks.setup",
                skipped=skipped,
            )
            if inherit
            else []
        )
        target_cleanup = [
            r.model_copy(update={"when": None})
            for r in decide_cleanup(
                eff.run_defaults.cleanup,
                [eff.target],
                s.tags,
                context,
                where=f"targets.{eff.target}.hooks.cleanup",
                skipped=skipped,
                inherit_setup=inherit,
            )
        ]
        folded.append(
            s.model_copy(
                update={
                    "setup": [*target_setup, *s.setup],
                    "cleanup": [*s.cleanup, *target_cleanup],
                }
            )
        )
    return folded


def generate_test(
    emit: str,
    scenarios: list[Scenario],
    stem: str,
    eff: Effective,
    *,
    config_dir: ConfigDir = NO_CONFIG,
    base: Path | None = None,
) -> tuple[str, str]:
    """Generate native test source and its filename for *emit*.

    Args:
        config_dir: The directory a `hooks` component file must stay inside (BE-0549).
        base: The scenario file's directory, which a scenario's `hooks.use` resolves against.
        stem: The scenario's file stem, used to name the emitted test (its class / describe block
            and the returned filename).

    Raises:
        CodegenError: *emit* is not a known format, it is ``playwright`` on a target with no web
            base URL, ``uiautomator`` on a target with no Android package, or a scenario uses a
            runtime-only construct no target can translate (``if`` / ``forEach`` / ``extract``).
    """
    if emit not in EMIT_TARGETS:
        raise CodegenError(f"unsupported emit: {emit} (one of {', '.join(EMIT_TARGETS)})")
    scenarios = _fold_hooks(scenarios, eff, config_dir=config_dir, base=base)
    if emit == "playwright":
        base_url = web_base_url(eff)
        if not base_url:
            raise CodegenError("playwright codegen needs a web target (subject.url)")
        code = to_playwright(
            scenarios,
            describe_name_for(stem),
            base_url,
            eff.launch_env,
            web_id_attributes(eff),
        )
        return code, f"{stem}.spec.ts"
    if emit == "uiautomator":
        package = android_package(eff)
        if not package:
            raise CodegenError("uiautomator codegen needs an Android target (package)")
        class_name = uiautomator_class_name_for(stem)
        code = to_uiautomator(scenarios, class_name, package, eff.launch_env)
        return code, f"{class_name}.kt"
    class_name = class_name_for(stem)
    return to_xcuitest(scenarios, class_name, eff.launch_env), f"{class_name}.swift"
