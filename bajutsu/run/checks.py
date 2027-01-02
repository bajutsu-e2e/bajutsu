"""Refusals `bajutsu run` makes before it touches a device."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING



import typer

from bajutsu.common.backends import (
    capabilities_for_run,
)
from bajutsu.common.capability import capability_preflight
from bajutsu.common.capability.worker_capability import WorkerCapability
from bajutsu.common.config import (
    Effective,
    IosConfig,
)
from bajutsu.common.drivers import base
from bajutsu.common.runner.conditions import ConditionContext
from bajutsu.common.runner.device_provider.tagged_udid import entries_for_platform
from bajutsu.common.runner.pipeline import with_lifecycle_phases
from bajutsu.common.runner.scenario_hooks import (
    driven_targets,
)
from bajutsu.common.scenario import (
    Scenario,
    Step,
    _scenarios_declaring_targets,
)
from bajutsu.common.scenario.step_walk import iter_steps, step_bodies
from bajutsu.run.build import _app_path, _build_problems, _select_actuator
from bajutsu.run.device_matrix import (
    TargetLanes,
    any_conditions,
    condition_problems,
)
from bajutsu.run.plan import _RunFlags, _TargetSetup


def _reject_bad_run_setup(
    target_effs: Mapping[str, Effective],
    effs: Mapping[str, Effective],
    scenarios: list[Scenario],
    all_scenarios: list[Scenario],
    engines: list[str],
    target_name: str,
    *,
    flags: _RunFlags,
) -> None:
    """Exit 2 on a flag, a hook, or a matrix this run's targets cannot honor, before any build."""
    _reject_web_flags_across_targets(
        target_effs, headed=flags.headed, browser=flags.browser, browsers=flags.browsers
    )
    _reject_kind_across_targets(target_effs, kind=flags.kind)
    # Every scenario, not only the runnable ones: the matrix still carries the failed ones to the
    # pipeline, whose own guard would otherwise raise mid-run instead of this clean exit 2.
    _reject_browser_matrix_conflicts(all_scenarios, effs, engines)
    _reject_bad_target_config_hooks(target_effs, scenarios, target_name)
    _reject_unknown_hook_tokens(effs, all_scenarios, target_name)


def _reject_self_declaring_in_dir(scenarios: list[Scenario], target_name: str) -> None:
    """Refuse a self-declaring scenario reached through the target's scenarios dir (BE-0428).

    The directory glob is `run`'s only whole-suite shorthand and it belongs to one target, so a
    file declaring its own `targets` can only ever run through an explicit `--scenario`. Rejecting
    it keeps the two bad outcomes off the table regardless of where the file sits: a mismatching
    name would fail every other scenario in the batch alongside it, and a matching one would
    silently launch every other target that file declares. It runs over the scenarios left after
    `--tag`/`--exclude`, so a suite that selects such a file away runs the rest unchanged — the
    showcase's own `--exclude multi-target` lanes depend on that. The file is named from the
    scenario's load-time source stem (BE-0417) rather than its name, which a data row renames and
    two files can share; the directory glob reads only `*.yaml`, so the stem fixes the file.
    """
    for s in scenarios:
        if s.target_names:
            where = f"{s.source_stem}.yaml" if s.source_stem else s.name
            typer.echo(
                f"{where} declares its own targets, so it cannot run through target "
                f"'{target_name}'s scenarios dir — name it with --scenario instead"
            )
            raise typer.Exit(2)


def _reject_legacy_without_target(
    scenarios: list[Scenario], target_name: str, *, explicit: bool
) -> None:
    """Refuse a legacy (targetless) scenario in a batch that supplied no `--target` (BE-0428).

    A scenario with no `targets` of its own has nothing to resolve a target from but the
    invocation's single `--target`, exactly as today. `_resolve_primary_target` already catches the
    files named on the command line; this catches the ones a `setup`/`use` expansion or a data-row
    fan-out produced after that pre-pass, so no scenario ever runs against a target it never named.
    """
    if explicit:
        return
    orphans = [s.name for s in scenarios if not s.targets]
    if orphans:
        typer.echo(
            f"--target is required: scenario(s) {', '.join(orphans)} declare no targets of their "
            f"own, so '{target_name}' would be resolved from another file — pass --target, or "
            "give them a `targets:` field"
        )
        raise typer.Exit(2)


def _uses_target(scenarios: list[Scenario], target: str) -> bool:
    """Whether any scenario runs on *target*: it declares it, or declares none and so runs on it."""
    return any(not s.target_names or target in s.target_names for s in scenarios)


def _reject_redact_pattern_conflict(target_effs: Mapping[str, Effective]) -> None:
    """Exit 2, before any device work, when two targets define one masking rule differently."""
    from bajutsu.common.runner.pipeline import RedactPatternConflict, union_redact_patterns

    try:
        union_redact_patterns(target_effs.values())
    except RedactPatternConflict as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None


def _reject_two_grid_targets(
    scenarios: list[Scenario], target_effs: Mapping[str, Effective], primary: str
) -> None:
    """Refuse a scenario that sends two targets to one Appium grid, which counts as one device.

    How many sessions one endpoint holds is left to a later item (BE-0452), so a second grid target
    would share the first one's device without saying so.

    Raises:
        typer.Exit: A scenario declares more than one target the grid serves (exit code 2).
    """
    for s in scenarios:
        names = s.target_names or [primary]
        grid = [
            n
            for n in names
            if (provider := target_effs[n].device_provider) is not None
            and provider.kind == "appium"
        ]
        if len(grid) > 1:
            typer.echo(
                f"scenario '{s.name}' sends targets {', '.join(grid)} to one appium grid, whose "
                "endpoint counts as one device; split the scenario"
            )
            raise typer.Exit(2)


def _reject_kind_across_targets(target_effs: Mapping[str, Effective], *, kind: str) -> None:
    """Refuse `--kind` when the run declares more than one iOS or Android target (BE-0468, BE-0518).

    The flag narrows the command's own target, so with a second such target it would leave that
    target's kinds as they are without a word; which target it means has no answer, as for the web
    flags (`_reject_web_flags_across_targets`).
    """
    kinded = sorted(n for n, eff in target_effs.items() if eff.platform in ("ios", "android"))
    if kind and len(kinded) > 1:
        typer.echo(
            f"--kind applies to a run's single iOS or Android target, but this run declares "
            f"{len(kinded)}: {', '.join(kinded)} — set each target's own runsOn.<platform>.kind "
            "instead"
        )
        raise typer.Exit(2)


def _reject_web_flags_across_targets(
    target_effs: Mapping[str, Effective], *, headed: bool | None, browser: str, browsers: str
) -> None:
    """Refuse the web engine flags when the run declares more than one web-platform target.

    `--headed` / `--browser` / `--browsers` each apply to a run's single web target, and this item
    leaves that axis untouched: which of two declared web targets they mean has no answer, so a
    scenario naming both rejects them outright rather than having one silently picked (BE-0428).
    """
    web = sorted(name for name, eff in target_effs.items() if eff.platform == "web")
    if len(web) < 2:
        return
    if headed is not None or browser or browsers:
        typer.echo(
            "--headed / --browser / --browsers apply to a run's single web target, but this run "
            f"declares {len(web)}: {', '.join(web)} — set each target's own `headless` / `browser` "
            "config instead"
        )
        raise typer.Exit(2)


def _reject_cross_browser_matrix_with_targets(
    scenarios: list[Scenario], engines: list[str]
) -> None:
    """Refuse `--browsers <2 engines>` on a scenario declaring `targets` (BE-0428).

    The matrix path (`run_matrix_and_report` / `_dispatch_matrix`) runs one full pass per engine
    against one pool and carries no per-target map, so it cannot launch a scenario's other declared
    targets at all. Without this check, `run_all` would raise a bare `ValueError` well after every
    device was already leased, instead of the clean exit 2 every other multi-target refusal gives.
    Extending the matrix axis to a multi-target run is separate work.
    """
    if len(engines) < 2:
        return
    affected = _scenarios_declaring_targets(scenarios)
    if affected:
        typer.echo(
            "--browsers cannot fan out a scenario declaring targets: (BE-0428); "
            f"affected scenario(s): {', '.join(affected)}"
        )
        raise typer.Exit(2)


def _reject_browser_matrix_conflicts(
    scenarios: list[Scenario], effs: Mapping[str, Effective], engines: list[str]
) -> None:
    """Refuse what a run across several browser kinds cannot carry, before any device is leased."""
    _reject_cross_browser_matrix_with_targets(scenarios, engines)
    _reject_full_page_across_kinds(scenarios, effs, engines)


def _reject_full_page_across_kinds(
    scenarios: list[Scenario], effs: Mapping[str, Effective], engines: list[str]
) -> None:
    """Refuse a `fullPage` visual assertion on a run that spans more than one browser kind (BE-0536).

    Engines differ in whether a full-page capture widens past the viewport, so one baseline would
    differ in size across them, and each approve would overwrite it with another engine's image. The
    capability preflight cannot see this: it judges one resolved `runsOn.browser.kind`. So the check
    sits here, where the kinds are still a list — `--browsers`, or a target's listed
    `runsOn.browser.kind` that the device matrix (BE-0452) fans out. `chromium` and `chrome` count as
    two, though they share an engine. The check is deliberately run-wide: kinds pool across every
    target the run declares, as the matrix itself fans out per run, not per scenario.
    """
    kinds = list(engines) if len(engines) > 1 else []
    for eff in effs.values():
        listed = eff.conditions.get("browser.kind")
        if isinstance(listed, list) and len(listed) > 1:
            kinds.extend(k for k in listed if k not in kinds)
    if len(kinds) < 2:
        return
    paths = [
        f"{s.name}: {path}"
        for s in scenarios
        for path in capability_preflight.full_page_locations(s)
    ]
    if paths:
        typer.echo(
            f"a visual assertion with fullPage: true cannot run across browser kinds "
            f"({', '.join(kinds)}): one baseline would differ in size per engine (BE-0536); "
            f"pick one kind with --browser. Affected: {'; '.join(paths)}"
        )
        raise typer.Exit(2)


def _reject_bad_device_groups(
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective],
    *,
    checkout_root: Path | None,
    rebuild: bool = False,
    built: set[str] | None = None,
    worker: WorkerCapability | None = None,
) -> None:
    """Refuse, before any device work, a device group the config cannot honor (BE-0447).

    The scenario model checks a group's shape; only the config can say whether its members can
    actually share one device and whether the builds it installs exist. Each refusal names its
    cause and exits 2, the way every other multi-target refusal here does.
    """
    problems = [
        f"scenario '{s.name}': {problem}"
        for s in scenarios
        for problem in _device_group_problems(s, target_effs)
    ]
    # Each build once for the whole run, however many scenarios install it: a failing build would
    # otherwise be retried once per scenario.
    built = set() if built is None else built
    members = sorted(
        {
            step.install_app.from_
            for s in scenarios
            for step in _install_steps(s)
            if step.install_app and target_effs[step.install_app.from_].platform != "web"
        }
    )
    for member in members:
        problems += _build_problems(
            target_effs[member],
            member,
            checkout_root=checkout_root,
            label=f"installApp from {member!r}",
            rebuild=rebuild,
            built=built,
            worker=worker,
        )
    # A group's other starting members install at lease time too, so their builds are made and
    # checked here as well; the run's primary already was. One that names no `appPath` is expected
    # on the device already, as for any target (BE-0447).
    starting = sorted(
        {
            name
            for s in scenarios
            for g in s.device_groups
            if len(g) >= 2
            for name in g
            if name != s.target_names[0] and name not in set(s.later_targets)
        }
        - set(members)
    )
    for member in starting:
        if _app_path(target_effs[member]) is not None:
            problems += _build_problems(
                target_effs[member],
                member,
                checkout_root=checkout_root,
                label=f"starting member {member!r}",
                rebuild=rebuild,
                built=built,
                worker=worker,
            )
    if problems:
        typer.echo("device group preflight failed (BE-0447):\n  " + "\n  ".join(problems))
        raise typer.Exit(2)


def _device_group_problems(s: Scenario, effs: Mapping[str, Effective]) -> Iterator[str]:
    later = set(s.later_targets)
    for group in s.device_groups:
        if len(group) < 2:
            continue
        yield from _sharing_problems(s, group, effs)
        starting = [m for m in group if m not in later]
        seen: dict[str, str] = {}
        for member in starting:
            identifier = effs[member].app_identifier
            if identifier is not None and identifier in seen:
                yield (
                    f"starting members {seen[identifier]!r} and {member!r} share the identifier "
                    f"{identifier!r}, so installing both would leave one build on the device — "
                    "start one and install the other with installApp"
                )
            elif identifier is not None:
                seen[identifier] = member
    yield from _retired_primary_problems(s, effs)


def _sharing_problems(
    s: Scenario, group: list[str], effs: Mapping[str, Effective]
) -> Iterator[str]:
    # Members share one device, so they need one platform, one route to the device, and one
    # system locale, which iOS pins Simulator-wide.
    for member in group:
        if effs[member].platform == "web":
            yield f"web target {member!r} has no device to share, so it cannot join a device group"
            return
    first, *rest = group

    def route(eff: Effective) -> tuple[object, ...]:
        config = eff.platform_config
        xcuitest = config.xcuitest if isinstance(config, IosConfig) else None
        return (
            eff.platform,
            # One device answers to one backend: `pool_demand` charges the group to its first
            # member's pool, so a member resolving to another actuator would draw from a pool
            # nothing counted.
            tuple(eff.backend),
            eff.device_provider,
            xcuitest.device_type if xcuitest is not None else None,
        )

    def locale(eff: Effective) -> str:
        return s.preconditions.resolved_locale(eff.locale, eff.platform)

    for member in rest:
        if route(effs[member]) != route(effs[first]):
            yield (
                f"device group [{', '.join(group)}]: {member!r} differs from {first!r} in platform, "
                "backend, or device route (device provider, runsOn.ios.kind), so they "
                "cannot share a device"
            )
        if locale(effs[member]) != locale(effs[first]):
            yield (
                f"device group [{', '.join(group)}]: {member!r} runs under locale {locale(effs[member])!r} but "
                f"{first!r} under {locale(effs[first])!r}, and a shared device has one system locale"
            )


def _retired_primary_problems(s: Scenario, effs: Mapping[str, Effective]) -> Iterator[str]:
    # Retirement follows the identifier, which only the config holds, so the scenario model left
    # this to run time; walked here in step order, it is refused before any device is leased.
    installed = {m for m in s.target_names if m not in set(s.later_targets)}
    retired: set[str] = set()
    # `setup` runs ahead of `steps`, so an install there retires a member just the same. A
    # conditional block is still undecided here (BE-0513), so its steps count as if it ran.
    setup = [inner for step in s.setup for inner in (step.steps if step.when else [step]) or []]
    for step in [*setup, *s.steps]:
        if step.install_app is not None:
            member = step.install_app.from_
            identifier = effs[member].app_identifier
            group = next(g for g in s.device_groups if member in g)
            retired |= (
                set()
                if identifier is None
                else {
                    m
                    for m in group
                    if m != member and m in installed and effs[m].app_identifier == identifier
                }
            )
            installed.add(member)
        elif step.set_primary_target is not None and step.set_primary_target.target in retired:
            yield (
                f"setPrimaryTarget {step.set_primary_target.target!r}: an earlier installApp "
                "retired that member, so name the member that installed its replacement"
            )


def _install_steps(s: Scenario) -> Iterator[Step]:
    """Every `installApp` step *s* holds, nested ones included."""

    def walk(steps: list[Step]) -> Iterator[Step]:
        # A `web:` / `app:` block or a `parallel` step cannot hold one, and expansion has removed
        # every `group`. A bare `steps` list is a conditional setup block, still undecided before
        # the run (BE-0513), so this walk keeps it.
        for _, step in iter_steps(steps, skip={"context", "parallel", "group"}):
            if step.install_app is not None:
                yield step

    yield from walk(s.steps)
    yield from walk(s.setup)
    for rule in s.cleanup:
        yield from walk(rule.steps)
    for entry in s.screens:
        yield from walk(entry.steps)


def _reject_bad_target_config_hooks(
    target_effs: Mapping[str, Effective], scenarios: list[Scenario], primary: str
) -> None:
    """Fail fast, with a clean CLI message, on a `target` mismatch folded in from config (BE-0428).

    `with_lifecycle_phases` re-validates its own folded result already — but only `run_all` calls
    it, deep inside a path this command's own `try` doesn't catch (its `finally` only releases the
    device lease). A `targets.<name>.hooks.setup`/`cleanup` hook step carrying a `target` that disagrees
    with the scenario it folds into would otherwise reach the operator as a raw traceback instead
    of the clean exit 2 every other scenario-loading error gets. Calling it here again, and
    discarding the result, is redundant with `run_all`'s own call on the same inputs — cheap, and
    it means passing this check guarantees `run_all` will too.
    """
    try:
        # Every conditional block counts as kept (BE-0513): the routes are not known yet, and a
        # superset of the steps any run could fold in keeps the guarantee below.
        with_lifecycle_phases(
            target_effs[primary],
            scenarios,
            target_effs,
            conditions=ConditionContext.every_block(),
        )
    except ValueError as e:
        typer.echo(f"config-level before/after hook: {e}")
        raise typer.Exit(2) from None


def _reject_unknown_hook_tokens(
    target_effs: Mapping[str, Effective], scenarios: list[Scenario], primary: str
) -> None:
    """Fail fast on a `${hooks.<name>.<key>}` token that can never resolve, then scope the rest.

    Checked when the run loads, before any device work: a token naming no `beforeRun` or
    `beforeScenario` entry of a target the scenario drives would otherwise fail halfway through the
    suite, and so would one naming a `beforeScenario` entry the scenario skips through
    `preconditions.inheritSetup: false`. Whether each *key* was written can only be known once the
    command has run, which the run loop checks per scenario. A hook name two visible entries share
    fails the same way (BE-0501).
    """
    from bajutsu.common.runner.scenario_hooks import scenario_hook_error, scope_hook_tokens

    for s in scenarios:
        if (why := scenario_hook_error(s, target_effs, primary)) is not None:
            typer.echo(f"scenario {s.name!r}: {why}")
            raise typer.Exit(2)
        # Checked above on a copy, so this cannot fail: a token reading a target's hooks component
        # now names that target's scope, under which the run stores its values (BE-0512).
        scope_hook_tokens(s, target_effs, primary)


def _reject_unmatchable_conditions(
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective],
    primary: str,
    engines: list[str],
    *,
    engine_flag: bool,
) -> None:
    """Refuse, before any device work, a condition no device of the run can be matched against.

    A physical iPhone and a target an `appium` grid serves have no pool to read, and the members of
    a device group must agree on their conditions (`condition_problems`). A `--browsers` engine list
    beside any remaining condition is refused too: engines number their versions differently, so
    the pair a target cannot write at load is not formed at run time either (BE-0452).

    Raises:
        typer.Exit: Any scenario has such a condition (exit code 2).
    """
    problems = condition_problems(scenarios, target_effs, primary, engine_flag=engine_flag)
    if len(engines) > 1:
        lanes = {n: TargetLanes(n, e, "", ()) for n, e in target_effs.items()}
        if any_conditions(scenarios, lanes, primary, engine_flag=True):
            problems.append(
                "--browsers forms an engine list, which cannot be combined with a runsOn condition "
                "such as browser.version: each engine numbers its versions differently"
            )
    if problems:
        for problem in problems:
            typer.echo(problem)
        raise typer.Exit(2)


def _reject_network_reads_without_collection(
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective],
    primary: str,
    *,
    conditions: ConditionContext,
    skip: Collection[int],
) -> None:
    """Exit 2 when a scenario reads the network on a run that collects none.

    Judged on what will execute: each target's `hooks.setup` / `hooks.cleanup` folded in and its
    `hooks.interrupts` added.

    Raises:
        typer.Exit: Any scenario that will run reads the network (exit code 2).
    """
    folded = with_lifecycle_phases(
        target_effs[primary], scenarios, target_effs, skip=skip, conditions=conditions
    )
    problems: list[str] = []
    for i, s in enumerate(folded):
        if i in skip:
            continue
        app_wide = [
            entry
            for name in driven_targets(s, primary)
            for entry in target_effs[name].run_defaults.interrupts
        ]
        one = s.model_copy(update={"interrupts": [*s.interrupts, *app_wide]})
        if paths := capability_preflight.network_read_locations(one):
            problems.append(f"  {s.name}: {', '.join(paths)}")
    if not problems:
        return
    typer.echo(
        "network collection is off, so these checks would read no traffic:\n"
        + "\n".join(problems)
        + "\nEnable it: drop --no-network (or pass --network), or remove "
        f"`targets.{primary}.evidence.collectNetwork: false`."
    )
    raise typer.Exit(2)


def _walk_visual_steps(steps: list[Step]) -> Iterator[Step]:
    """Every step reachable at runtime that a step-level `visual` assertion could sit in.

    Recurses into `if` / `forEach` / `app` — `app:` blocks run inner steps on the native driver, the
    same one a step-level `visual` capture reads. `web:` blocks are deliberately excluded: a `web:`
    step's active driver is a `WebContextDriver`, whose `screenshot` always raises
    `UnsupportedAction`, so a `visual` assertion nested there fails loudly rather than needing the
    marker channel this function decides.
    """
    for step in steps:
        yield step
        for container, body in step_bodies(step, skip={"parallel", "group"}):
            if not container.dom:
                yield from _walk_visual_steps(body)


def _reject_preinstalled_group_builds(
    scenarios: list[Scenario], setups: Mapping[str, _TargetSetup]
) -> None:
    """Refuse a device group whose builds a device provider already holds (BE-0447, BE-0236).

    A provider that hands its device over with the app already installed keeps the binary itself,
    so the local `appPath` a later member's `installApp` or a joining member's install reads does
    not exist there. Only known once the device is reserved, so this runs inside the region that
    releases every reservation on exit.
    """
    for s in scenarios:
        grouped = {name for g in s.device_groups if len(g) >= 2 for name in g}
        for name in sorted(grouped):
            if setups[name].device.provision.app_preinstalled:
                typer.echo(
                    f"scenario '{s.name}': target '{name}' is in a device group, but its device "
                    "provider hands the device over with the app preinstalled, so there is no local "
                    "build to install beside it (BE-0447)"
                )
                raise typer.Exit(2)


def _reject_unshareable_groups(
    scenarios: list[Scenario],
    target_effs: Mapping[str, Effective],
    backend: str,
    engines: list[str],
    udid: str,
    worker: WorkerCapability | None = None,
) -> None:
    """Refuse a device group on a backend that cannot share a device, before any device work.

    The pipeline refuses the same group in its own preflight (BE-0447), but only once the run has
    reserved devices and opened pools; this answers from each member's resolved actuator alone, so
    a cloud device is never reserved for a group that could not run on it.
    """
    grouped = {name for s in scenarios for g in s.device_groups if len(g) >= 2 for name in g}
    for name in sorted(grouped):
        eff = target_effs[name]
        actuator, _ = _select_actuator(backend, eff, engines, worker)
        # A worker's borrowed list is tagged by platform (BE-0511); judge this target on its own.
        own = udid
        if (provider := eff.device_provider) is not None and provider.kind == "leased":
            try:
                own = entries_for_platform(udid, eff.platform)
            except ValueError as e:
                typer.echo(str(e))
                raise typer.Exit(2) from None
        # The run-aware set: a real iPhone and a WebDriver endpoint drop `deviceGroup` there.
        if base.Capability.DEVICE_GROUP not in capabilities_for_run(actuator, eff, own):
            typer.echo(
                f"target '{name}' is in a device group, but backend '{actuator}' cannot share a "
                "device between two apps yet (BE-0447)"
            )
            raise typer.Exit(2)


def _reject_incompatible_actuator_sharing(setups: Mapping[str, _TargetSetup]) -> None:
    """Refuse two same-actuator targets whose providers resolved different devices (BE-0428).

    `_open_pools` builds one pool per actuator from whichever target it sees first, and every
    later target sharing that actuator draws from that same pool — correct when they share one
    `deviceProvider` (the common case: both `booted`, or both naming the same explicit `--udid`),
    since they then resolve the same `udid_spec` and the pool is exactly the device catalog either
    one would have built. It is wrong when a second target's own provider (BE-0236) reserved a
    *different* device: that target would run on the first target's device instead of its own,
    with its own reservation left sitting unused (and, for a device-cloud provider, billed) for the
    whole run. Checked here, once every target's device is already resolved, rather than left to
    surface as a silently wrong device — prime directive 2 rules out the substitution outright.
    """
    seen: dict[str, tuple[str, str]] = {}  # actuator -> (first target name, its udid_spec)
    for name, setup in setups.items():
        first_name, first_spec = seen.setdefault(setup.actuator, (name, setup.device.udid_spec))
        if setup.device.udid_spec != first_spec:
            typer.echo(
                f"targets '{first_name}' and '{name}' both resolve the '{setup.actuator}' "
                f"backend, but their device providers reserved different devices "
                f"({first_spec!r} vs {setup.device.udid_spec!r}) — a run does not yet support two "
                "device pools for one actuator, so give them the same deviceProvider/udid, or "
                "put one on a different actuator"
            )
            raise typer.Exit(2)
