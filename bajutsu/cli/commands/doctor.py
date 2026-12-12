"""`bajutsu doctor` — check the environment is runnable and score the current screen."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from bajutsu.cli._shared import (
    DEFAULT_CONFIG,
    WORKER_CONFIG_HELP,
    _backends,
    _device_udid_or_exit,
    _first_run_or_exit,
    _load_device_worker_or_exit,
    _load_effective,
    _reject_url_udid,
    _with_worker_device,
    _worker_backends,
)
from bajutsu.common.agents import availability as ai_availability
from bajutsu.common.ai import credential_gap
from bajutsu.common.backend_cli import adb as _adb
from bajutsu.common.backend_cli import simctl as _simctl
from bajutsu.common.backends import (
    capabilities_for_run,
    capabilities_for_run_report,
    resolve_actuators,
    select_actuator,
    select_actuator_for_scenario,
)
from bajutsu.common.capability import capability_preflight, preflight, webcam_preflight
from bajutsu.common.capability.settings_support import check_settings
from bajutsu.common.capability.version_floors import FloorMiss
from bajutsu.common.config import (
    Effective,
    android_package,
    ios_bundle_id,
    require_ios,
    web_base_url,
    web_engine,
)
from bajutsu.common.config.preconditions import (
    effective_conditions,
    remote_condition_problems,
    resolve_preconditions,
)
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.devices.emulator_floor import emulator_summary
from bajutsu.common.devices.facts import DeviceFacts
from bajutsu.common.devices.toolchain import (
    current_toolchain_facts,
    run_probe,
)
from bajutsu.common.devices.version import Version
from bajutsu.common.doctor import DoctorProbeError, probe_screen, render, score
from bajutsu.common.drivers import base
from bajutsu.common.platform_lifecycle.environments.xcuitest import (
    HOST_ADDRESS_ENV,
    HostAddressError,
    HostCandidates,
    bundled_runner_staleness_note,
    bundled_runner_toolchain_note,
    effective_device_type,
    host_candidates,
    real_device_check,
    runner_source,
)
from bajutsu.common.scenario import load_scenario_file
from bajutsu.run.device_matrix import FAKE_ACTUATOR, ListedRun, list_runs, target_pool

# How each outcome marks a listed run: the same marks the environment checklist uses.
_RUN_MARKS = {"run": "✓", "failed": "✘", "not-applicable": "–", "declared": "•"}


def check_scenarios(
    scenario_path: Path,
    capabilities: frozenset[str],
    *,
    route: tuple[str, Effective, str] | None = None,
    dropped: Mapping[str, FloorMiss] | None = None,
) -> list[str]:
    """Check every scenario in *scenario_path* against a backend capability set.

    Returns one reason per unsupported construct, prefixed with the scenario name. Pure: no device
    needed. The caller passes the *run-narrowed* set (`capabilities_for_run`), so `doctor` reports the
    same verdict `run` would — a real iOS device drops the simctl-backed capabilities rather than
    reporting a `setLocation` scenario as supported (BE-0238).

    Args:
        scenario_path: The scenario file to check.
        capabilities: The run-narrowed capability set.
        route: The actuator, target, and udid spec the run would use. When given, each scenario's
            settings are also judged by the route's settings table (BE-0467), the check that took
            `permissions` over from the capability set, so `doctor` keeps reporting them. The
            target's declared `runsOn` version range is judged against the floor table too.
        dropped: The capabilities the toolchain narrowing removed, so a reason names the floor and
            the version found (BE-0583).

    Note:
        This is a best-effort pre-check on the raw scenario tree. ``use`` components and
        ``data`` row expansion are not applied — they require config context (the component
        library, data sources, ``setup`` steps) that ``doctor --scenario`` does not have
        access to. A capability introduced only through a ``use`` expansion (e.g. a component
        that contains a ``pinch`` step) will not be detected here.

    Raises:
        FileNotFoundError: *scenario_path* does not exist.
    """
    text = scenario_path.read_text(encoding="utf-8")
    scenarios = load_scenario_file(text).scenarios
    reasons: list[str] = []
    for sc in scenarios:
        reasons.extend(
            f"[{sc.name}] {r}" for r in capability_preflight.unsupported(sc, capabilities, dropped)
        )
        if route is not None:
            actuator, eff, udid_spec = route
            reasons.extend(
                f"[{sc.name}] {r}" for r in capability_preflight.declared_version_reasons(sc, eff)
            )
            check = check_settings(
                actuator,
                eff,
                resolve_preconditions(eff, sc.preconditions),
                sc.permissions,
                udid_spec,
            )
            reasons.extend(f"[{sc.name}] {r}" for r in check.problems())
    return reasons


def actuator_resolution_summary(
    eff: Effective, backends: list[str], udid_spec: str = "booted"
) -> list[str]:
    """How the target's scenarios resolve across a multi-actuator iOS ladder (BE-0240).

    Informational only — a pure `capability_preflight` pass with no device — so a user can see, up
    front, that `backend: [ios]` will run most scenarios on the cheap actuator and escalate only the
    few whose steps need the richer one. Empty (nothing to disclose) unless the requested backends
    resolve to more than one actuator and the target has a scenarios directory to survey. `udid_spec`
    keys the live-route narrowing on the same signal `run` does (BE-0238); "booted" is never a URL.

    Note:
        Same best-effort caveat as ``check_scenarios``: the raw scenario tree is read without
        ``use`` / ``data`` expansion, so a capability introduced only through a component is not
        counted here.
    """
    if len({*resolve_actuators(backends)}) <= 1 or not eff.evidence_dirs.scenarios:
        return []
    scenarios_dir = Path(eff.evidence_dirs.scenarios)
    if not scenarios_dir.is_dir():
        return []

    # Narrow per actuator to the run's device target (BE-0238): on a real iOS device the resolver
    # sees the same reduced set `run` does, so it doesn't route a simctl-only scenario to xcuitest.
    def caps(actuator: str) -> frozenset[str]:
        return capabilities_for_run(actuator, eff, udid_spec, host=current_toolchain_facts)

    tally: dict[str, list[str]] = {}
    for path in sorted(scenarios_dir.glob("*.yaml")):
        for sc in load_scenario_file(path.read_text(encoding="utf-8")).scenarios:
            actuator = select_actuator_for_scenario(backends, sc, caps=caps)
            tally.setdefault(actuator, []).append(sc.name)
    if not tally:
        return []
    lines = ["actuator resolution (per scenario, BE-0240):"]
    for actuator, names in tally.items():
        lines.append(f"  {actuator}: {len(names)} scenario(s)")
    return lines


def _dotted(version: Version) -> str:
    """A version as the tool prints it: `16.0`, never `16`."""
    return str(version) if version.patch else f"{version.major}.{version.minor}"


def _host_toolchain() -> tuple[str | None, str | None]:
    """The host's active Xcode version and Simulator SDK version, each `None` when unavailable.

    Read through the capability layer's own reader (BE-0583), so `doctor` and preflight judge the
    same facts.
    """
    facts = current_toolchain_facts()
    if facts is None:
        return None, None
    return (
        _dotted(facts.xcode) if facts.xcode is not None else None,
        _dotted(facts.sdk) if facts.sdk is not None else None,
    )


def toolchain_summary(eff: Effective, actuator: str, udid: str = "booted") -> list[str]:
    """The Xcode this target's run is judged against, and each capability it is too old for (BE-0583).

    Informational: the same facts and floor table preflight reads, so `doctor` names a missing floor
    before a scenario needs it. Empty for any actuator other than `xcuitest`.
    """
    if actuator != "xcuitest":
        return []
    facts = current_toolchain_facts()
    if facts is None:
        return ["toolchain: no Xcode found (`xcodebuild -version` read nothing)"]
    parts = [f"Xcode {_dotted(facts.xcode)}" if facts.xcode is not None else "Xcode unknown"]
    if facts.xcode_build:
        parts[0] += f" ({facts.xcode_build})"
    if facts.sdk is not None:
        parts.append(f"iphonesimulator SDK {_dotted(facts.sdk)}")
    lines = [f"toolchain: {', '.join(parts)}"]
    report = capabilities_for_run_report(actuator, eff, udid, host=lambda: facts)
    lines.extend(f"  ⚠ {cap} needs {miss.reason}" for cap, miss in sorted(report.dropped.items()))
    return lines


def _locate_emulator() -> tuple[str | None, Path]:
    """This machine's emulator binary (None when absent) and AVD home, from the SDK environment."""
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    emulator = shutil.which("emulator") or (f"{sdk}/emulator/emulator" if sdk else None)
    user = os.environ.get("ANDROID_USER_HOME") or str(Path.home() / ".android")
    return emulator, Path(os.environ.get("ANDROID_AVD_HOME") or Path(user) / "avd")


def emulator_disclosure(
    actuator: str, locate: Callable[[], tuple[str | None, Path]] | None = None
) -> list[str]:
    """AVDs the installed Android Emulator is too old to start (BE-0583), else nothing.

    Reads nothing when there is no emulator or no AVD, so a host that only drives devices is silent.
    *locate* finds the emulator and AVD home, so a test never reads the developer's machine.
    """
    if actuator != "adb":
        return []
    emulator, avd_home = (locate or _locate_emulator)()
    if emulator is None:
        return []
    return emulator_summary(emulator, avd_home, run_probe)


def xcuitest_runner_summary(eff: Effective, actuator: str) -> list[str]:
    """Which runner-resolution tier the target's xcuitest config would use (BE-0292).

    Informational only — `runner_source` is a pure precedence check, so this discloses the source
    without running a configured `build` command, materializing the bundled runner, or rebuilding it.
    When the target resolves to the bundled runner, a second line warns if the host Xcode / Simulator
    SDK differs from the toolchain that runner was built against, naming the `testRunner` / `build`
    escape hatch; a third notes when a dev checkout's staged bundle no longer matches BajutsuKit's own
    source (it rebuilds automatically on the next run that needs it — see `ensure_bundled_runner_fresh`
    — this just surfaces that it will). Empty for any actuator other than `xcuitest`, since no other
    backend resolves a runner this way.
    """
    if actuator != "xcuitest":
        return []
    xcfg = require_ios(eff).xcuitest
    device_type = effective_device_type(xcfg)
    lines = [f"xcuitest runner: {runner_source(xcfg, device_type)}"]
    # Pass the probe, not its result: the note calls it only for the bundled tier, so a target with an
    # explicit testRunner spawns no xcodebuild/xcrun.
    if note := bundled_runner_toolchain_note(xcfg, device_type, _host_toolchain):
        lines.append(f"  ⚠ {note}")
    if staleness := bundled_runner_staleness_note(xcfg, device_type):
        lines.append(f"  ⚠ {staleness}")
    return lines


def real_device_host_addresses(
    eff: Effective,
    actuator: str,
    *,
    candidates: Callable[[str | None], HostCandidates] = host_candidates,
) -> list[str]:
    """The host addresses a real-device run would offer the app for the network collector.

    The other route, usbmuxd to the device, is a runnability check (`real_device_check`), since a
    device it cannot reach runs nothing. These addresses only matter to a scenario that records
    network exchanges, so a missing one is reported here and does not change doctor's exit status.
    Empty for the Simulator and other actuators.
    """
    if actuator != "xcuitest":
        return []
    xcfg = require_ios(eff).xcuitest
    if effective_device_type(xcfg) != "device":
        return []
    try:
        found = candidates(xcfg.host_address if xcfg is not None else None)
    except HostAddressError as exc:
        return [f"  ✘ {exc}"]
    if found.addresses:
        return [f"collector host addresses ({found.source}): {', '.join(found.addresses)}"]
    return [
        f"  ✘ no collector host address ({found.source}); set driver.runner.hostAddress or "
        f"{HOST_ADDRESS_ENV} for a scenario that records network exchanges"
    ]


def _real_device_check(eff: Effective, actuator: str, udid: str) -> preflight.Check | None:
    """The usbmuxd reachability check for a real-device iOS target, None for every other target."""
    if actuator != "xcuitest":
        return None
    return real_device_check(require_ios(eff).xcuitest, actuator, udid)


def _capability_preflight(scenario: str, actuator: str, eff: Effective, udid: str) -> bool:
    """Print the scenario's capability preflight and report whether it failed.

    When a scenario file is provided, check whether it uses constructs the chosen backend can't
    perform — pure, no device needed (BE-0024). The live-route narrowing (BE-0238) keys on the raw
    `--udid`: doctor is informational and never resolves the device provider, so `--udid https://…`
    discloses the live set, while an `appium` provider's endpoint (resolved only at run time) is
    not reflected here.
    """
    if not scenario:
        return False
    report = capabilities_for_run_report(actuator, eff, udid, host=current_toolchain_facts)
    cap_reasons = check_scenarios(
        Path(scenario), report.capabilities, route=(actuator, eff, udid), dropped=report.dropped
    )
    if not cap_reasons:
        return False
    typer.echo("capability preflight:")
    for reason in cap_reasons:
        typer.echo(f"  ✘ {reason}")
    typer.echo("")
    return True


def _print_disclosures(
    eff: Effective, backends: list[str], udid: str, actuator: str, scenario: str = ""
) -> None:
    """Print doctor's informational, non-gating disclosures.

    Every one is device-free except the runs `runsOn` conditions form, which read the pool's device
    facts when a condition applies (BE-0452).
    """
    # Per-scenario actuator resolution disclosure (BE-0240): when the ladder has more than one iOS
    # actuator, show how the target's scenarios split across them.
    summary = actuator_resolution_summary(eff, backends, udid)
    if summary:
        for line in summary:
            typer.echo(line)
        typer.echo("")

    # Which runner tier an xcuitest target resolves to (BE-0292): bundled, testRunner, or build.
    if runner_summary := xcuitest_runner_summary(eff, actuator):
        for line in runner_summary:
            typer.echo(line)
        typer.echo("")

    # The Xcode the run is judged against, beside the runner note above: both say whether the tools
    # on this Mac are new enough for what the bundled runner and the scenarios need (BE-0583).
    if toolchain := [*toolchain_summary(eff, actuator, udid), *emulator_disclosure(actuator)]:
        for line in toolchain:
            typer.echo(line)
        typer.echo("")

    # The host addresses a real device would be offered for the collector; the usbmuxd route is a
    # runnability check below, since without it nothing runs.
    if addresses := real_device_host_addresses(eff, actuator):
        for line in addresses:
            typer.echo(line)
        typer.echo("")

    if runs := runs_summary(eff, actuator, udid, scenario):
        for line in runs:
            typer.echo(line)
        typer.echo("")


def _subjects(eff: Effective, scenario: str) -> list[tuple[str, dict[str, str | list[str]]]]:
    """What `doctor` lists runs for: each scenario of *scenario*, or else the target itself.

    A scenario runs under its target's `runsOn` conditions, since a scenario declares none (BE-0469).
    """
    if not scenario:
        return [(f"target '{eff.target}'", effective_conditions(eff, engine_flag=False))]
    return [
        (s.name, effective_conditions(eff, engine_flag=False))
        for s in load_scenario_file(Path(scenario).read_text(encoding="utf-8")).scenarios
    ]


def _engines(eff: Effective, subjects: list[tuple[str, dict[str, str | list[str]]]]) -> list[str]:
    """The engines whose launched version a `browser.version` range compares, in first-seen order."""
    engines: dict[str, None] = {}
    for _name, conditions in subjects:
        if "browser.version" not in conditions:
            continue
        listed = conditions.get("browser.kind") or web_engine(eff)
        engines.update(dict.fromkeys(listed if isinstance(listed, list) else [listed]))
    return list(engines)


def _listed_line(run: ListedRun) -> str:
    label = run.label or "one run"
    named = [
        f"{name}: {value}" for name, value in (("kind", run.kind), ("family", run.family)) if value
    ]
    if named:
        label += f" [{', '.join(named)}]"
    if run.outcome == "run":
        return f"    {_RUN_MARKS['run']} {label}: {', '.join(run.devices) or 'any device'}"
    if run.outcome == "declared":
        return f"    {_RUN_MARKS['declared']} {label}"
    word = "fails" if run.outcome == "failed" else "not applicable"
    return f"    {_RUN_MARKS[run.outcome]} {label}: {word}: {run.reason}"


def runs_summary(
    eff: Effective,
    actuator: str,
    udid: str,
    scenario: str,
    read_pool: Callable[[Effective, str, str, list[str]], list[DeviceFacts]] | None = None,
) -> list[str]:
    """Each scenario's runs under its `runsOn` conditions and the devices that fit each (BE-0452).

    Informational and never gating: it forms the runs `run` would form against the same pool, so a
    misspelled model or a pool missing an OS version shows before a run. Each iOS run also names its
    kind, and the family it took under a `family` condition, when its label leaves them out
    (BE-0468). With no pool to read (a target an `appium` grid serves, a physical device under a
    condition other than `kind` or `family`, or a pool whose devices cannot be read), it lists the
    declared runs alone. Empty when no condition applies, and under the fake actuator, which
    evaluates none.

    Args:
        eff: The target's effective configuration.
        actuator: The selected actuator, which resolves each udid of the pool.
        udid: The udid spec the device provider handed back.
        scenario: The `--scenario` file, or empty to list the target's own runs.
        read_pool: Reads the pool's device facts, given the engines to launch; injectable for tests.
    """
    if actuator == FAKE_ACTUATOR:
        return []
    subjects = _subjects(eff, scenario)
    if not any(conditions for _name, conditions in subjects):
        return []
    devices: list[DeviceFacts] | None = None
    note = ""
    problems = [p for _name, c in subjects for p in remote_condition_problems(eff, c)]
    if problems:
        note = problems[0]
    else:
        reader = read_pool or (lambda e, a, u, engines: target_pool(e, a, u, engines=engines))
        try:
            devices = reader(eff, actuator, udid, _engines(eff, subjects))
        except (
            device_errors.DeviceError,
            OSError,
            LookupError,
            ValueError,
            subprocess.SubprocessError,
            # `facts.read_web` imports Playwright, an optional extra, so a base install raises
            # ModuleNotFoundError here rather than a DeviceError.
            ImportError,
        ) as e:
            note = f"could not read the device pool: {e}"
    lines = ["runs:"]
    if devices is None:
        lines.append(f"  declared runs only — {note}")
    for name, conditions in subjects:
        # Every condition is the target's, whose ranges the loader already parsed (BE-0469).
        lines.append(f"  {name}:")
        lines += [_listed_line(run) for run in list_runs(eff, conditions, devices)]
    return lines


def _check_mode_args(scenario: str, *, environment_only: bool, capabilities_only: bool) -> None:
    """Exit 2 on a caller's own input error, before any config or worker check could mask it."""
    if capabilities_only and (not scenario or environment_only):
        typer.echo("--capabilities-only needs --scenario and excludes --environment-only")
        raise typer.Exit(2)
    if scenario and not Path(scenario).is_file():
        typer.echo(f"scenario not found: {scenario}")
        raise typer.Exit(2)


def _exit_on_capabilities(cap_failed: bool, actuator: str, scenario: str) -> NoReturn:
    """End the capability-only mode (BE-0330) on the preflight's verdict alone."""
    if not cap_failed:
        typer.echo("capability preflight:")
        typer.echo(f"  ✓ {actuator} supports every construct in {scenario}")
    raise typer.Exit(1 if cap_failed else 0)


def doctor(
    target_name: str = typer.Option(..., "--target"),
    udid: str = typer.Option("booted"),
    backend: str = typer.Option(""),
    config: str = typer.Option(DEFAULT_CONFIG),
    scenario: str = typer.Option("", "--scenario"),
    environment_only: bool = typer.Option(False, "--environment-only"),
    capabilities_only: bool = typer.Option(False, "--capabilities-only"),
    worker_config: Annotated[
        Path | None, typer.Option("--worker-config", help=WORKER_CONFIG_HELP)
    ] = None,
) -> None:
    """Check the environment is runnable, then score the app's current screen.

    ``--environment-only`` stops after the runnability gate — render the `environment:` section, then
    exit 0 (gate passed) or 1 (a `✗`), without the screen probe. The probe reads the live screen (on
    iOS it spins up a short-lived XCUITest runner), so a CI lane that only needs to verify the
    *environment* gate against a real host (BE-0304) skips that cost and its unrelated failure modes —
    the runner's own startup flakiness included.

    ``--capabilities-only`` (with ``--scenario``) stops after the config gate and the capability
    preflight, before any device is acquired: exit 0 when the backend supports every construct the
    scenario uses, 1 otherwise. A scenario drafted with no device at hand (BE-0330) is checked this
    way, where ``--environment-only`` would fail on the missing device instead.
    """
    # Argument validation first: a `--scenario` that names no file is the caller's own input error,
    # reported before the worker capability check could refuse the target on this host.
    _check_mode_args(
        scenario, environment_only=environment_only, capabilities_only=capabilities_only
    )
    eff = _load_effective(config, target_name)
    worker = _load_device_worker_or_exit(worker_config)
    eff = _with_worker_device(eff, worker)
    # The same capability check `run` makes against the worker's drivers and host (BE-0450).
    backends = _worker_backends(_backends(backend, eff.backend), worker)
    # The device comes through the target's provider, as in `run`: the `--udid` pool, or the grid
    # an `appium` environment names (BE-0452). The capability-only mode never acquires one: a
    # `leased` provider would borrow a device the mode does not use, so the raw spec stands in.
    # That spec still reaches `capabilities_for_run`, where a URL would narrow the capability set,
    # so the retired URL form is refused here too.
    if capabilities_only:
        _reject_url_udid(udid)
    else:
        udid = _device_udid_or_exit(eff, udid)
    try:
        actuator = select_actuator(backends)
    except RuntimeError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    # Config gate first: a target missing the field its backend needs (iOS bundleId / web baseUrl)
    # is a usage/config error — fixable without any tool or device — so it exits 2 (distinct from a
    # genuine environment/tool failure, which exits 1) and is surfaced before any doomed probe
    # (BE-0024). The platform's `subject` model requires its own identifier at parse time; this catches
    # a `--backend` override whose actuator needs another platform's field.
    cfg_checks = preflight.config_checks(
        actuator,
        target=target_name,
        bundle_id=ios_bundle_id(eff),
        base_url=web_base_url(eff),
        package=android_package(eff),
    )
    if not preflight.passed(cfg_checks):
        typer.echo("environment:")
        typer.echo(preflight.render(cfg_checks))
        raise typer.Exit(2)

    cap_failed = _capability_preflight(scenario, actuator, eff, udid)
    if capabilities_only:
        _exit_on_capabilities(cap_failed, actuator, scenario)
    _print_disclosures(eff, backends, udid, actuator, scenario)

    # Runnability gate: the CLIs (+ a booted Simulator) the actuator needs. Fail fast here
    # with a fixable checklist instead of crashing later on a missing tool / no device. The
    # xcuitest→idb merge and the idb version-pin check live in the shared assembly so the serve
    # panel reports the same set (BE-0199).
    def booted_count() -> int:
        # Android counts attached adb devices; the iOS backends count booted Simulators.
        if actuator == "adb":
            return len(_adb.booted_serials())
        return len(_simctl.booted_udids())

    env_checks = preflight.doctor_environment_checks(
        actuator,
        booted_count=booted_count,
        web_engine=web_engine(eff),
        real_device=_real_device_check(eff, actuator, udid),
    )
    env_checks += webcam_preflight.doctor_checks(eff)
    checks = cfg_checks + env_checks
    if checks:
        typer.echo("environment:")
        typer.echo(preflight.render(checks))
        # Claude readiness is a distinct, optional section (BE-0101): the deterministic path is
        # graded above and never blocked on it, so it is reported before the environment
        # pass/fail exit and its state never changes the exit code.
        typer.echo("")
        typer.echo(_claude_readiness(eff))
        if not preflight.passed(checks):
            raise typer.Exit(1)
        typer.echo("")
    # Fail after environment is reported, so the user sees both environment and capability issues.
    if cap_failed:
        raise typer.Exit(1)
    # --environment-only stops here: the runnability gate has been rendered and (on failure) already
    # exited 1 above, so a clean run means the environment passed. Skip the screen probe and its cost
    # (BE-0304) — nothing below the gate is part of what this mode verifies.
    if environment_only:
        raise typer.Exit(0)
    # Runnability proved the tools are installed, not that the screen is reachable: a web target
    # whose app server is down still faults on navigate (ERR_CONNECTION_REFUSED). Report it as a
    # fixable error and exit non-zero rather than surfacing a stack trace — doctor diagnoses, it
    # does not crash.
    # The probe scores the screen of the target's first run, as `record` takes it (BE-0452).
    eff, udid = _first_run_or_exit(eff, actuator, udid)
    try:
        elements = _current_screen(actuator, udid, eff)
    except (device_errors.DeviceError, base.UnsupportedAction) as e:
        typer.echo(f"could not read the screen to score: {e}")
        raise typer.Exit(1) from None
    result = score(
        elements,
        eff.id_namespaces,
        ok_coverage=eff.doctor_thresholds.ok_coverage,
        fail_coverage=eff.doctor_thresholds.fail_coverage,
    )
    typer.echo(render(result))
    raise typer.Exit(0 if result.grade != "Blocked" else 1)


def _claude_readiness(eff: Effective) -> str:
    """The optional Claude-readiness section (BE-0101) — deterministic, LLM-free, never blocking.

    Reads only the provider's credential gap against the resolved provider. A gap is shown as a
    neutral "not configured (optional)" line, never the ✗ an environment failure uses, so a user with
    no AI setup is never told the deterministic path is broken.
    """
    gap = credential_gap(eff.ai)
    if gap is None:
        detail = "reachable"
    else:
        detail = f"not configured (optional) — {ai_availability.message(gap, eff.ai)}"
    return f"Claude (optional):\n  {'✓' if gap is None else '–'} {detail}"


def _current_screen(actuator: str, udid: str, eff: Effective) -> list[base.Element]:
    """The elements of the screen to score — the shared probe, with the CLI's error UX.

    Maps the probe's config error to `typer.Exit(2)` (a web target with no baseUrl is fixable,
    not a crash); a device/reachability fault raises `DeviceError`, which the caller turns into
    `typer.Exit(1)`.
    """
    try:
        return probe_screen(actuator, udid, eff)
    except DoctorProbeError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(doctor)
