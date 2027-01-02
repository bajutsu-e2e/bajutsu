"""Resolve each target's actuator and build its app before a run."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING



import typer

from bajutsu.cli._shared import (
    _select_actuator_or_exit,
)
from bajutsu.common.capability.worker_capability import WorkerCapability
from bajutsu.common.config import (
    AndroidConfig,
    Effective,
    IosConfig,
)
from bajutsu.common.runner.build import BuildError, build_app


def _app_path(eff: Effective) -> str | None:
    """*eff*'s `appPath`, or None for a target that names none (a web target included)."""
    config = eff.platform_config
    return config.app_path if isinstance(config, IosConfig | AndroidConfig) else None


def _build_command(eff: Effective) -> str | None:
    """The target's `subject.build` command, or None for a target that declares none (or a web one)."""
    config = eff.platform_config
    return config.build if isinstance(config, IosConfig | AndroidConfig) else None


def _build_target(
    eff: Effective,
    name: str,
    *,
    checkout_root: Path | None,
    rebuild: bool,
    built: set[str],
    worker: WorkerCapability | None = None,
) -> None:
    """Build *name*'s app when it is missing, or always under *rebuild* — once per run.

    The command runs where its relative parts are rooted: a Git checkout's root (BE-0063), else the
    local config file's own directory, the anchor `rebased` already resolved `subject.path` against.
    A build the run needs must be one *worker* declares it can make (`worker.yaml` `build`), so a
    machine without the platform's toolchain stops with the reason instead of a failing build.

    Raises:
        BuildError: The build was needed and failed, the worker cannot build the target's platform,
            or the worker's command policy does not run it.
    """
    command = _build_command(eff)
    if command is None:
        return
    if eff.device_provider is not None and eff.device_provider.kind != "local":
        # Every provider a worker hands out — `devicefarm-host`, `appium` — gives the device over
        # with the app already installed, so a local build would be installed nowhere; on a Device
        # Farm host the package even leaves `subject.path` out on purpose (BE-0465).
        if rebuild:
            raise BuildError(
                f"--rebuild: target '{name}' takes its device from the "
                f"'{eff.device_provider.kind}' provider, which installs the app itself"
            )
        return
    cwd = checkout_root or eff.base_dir or Path.cwd()
    force = rebuild and name not in built
    app_path = _app_path(eff)
    needed = force or (app_path is not None and not Path(app_path).exists())
    if needed and worker is not None and not worker.can_build(eff.platform):
        raise BuildError(
            f"its {eff.platform} app needs a build, but this worker cannot build {eff.platform} "
            f"apps: its worker.yaml `build` lists {list(worker.buildable)}"
        )
    config = eff.platform_config
    assert isinstance(config, IosConfig | AndroidConfig)  # `command` came from one
    build_app(command, app_path, cwd=cwd, force=force, timeout=config.build_timeout)
    if force:
        built.add(name)


def _build_primary_or_exit(
    eff: Effective,
    name: str,
    *,
    checkout_root: Path | None,
    rebuild: bool,
    built: set[str],
    worker: WorkerCapability | None,
) -> None:
    """Build the run's primary target's app as `_build_target` does, or exit 2 with the reason.

    *built* collects the targets a forced build covered, so a device-group member that is also the
    primary is not built twice in one run.

    Raises:
        typer.Exit: `--rebuild` on a target with no `subject.build`, or a needed build that failed
            or that this worker cannot make (exit code 2).
    """
    if rebuild and _build_command(eff) is None:
        # A forced build of nothing would read as a rebuild the run never made.
        typer.echo(f"--rebuild needs target '{name}' to declare subject.build")
        raise typer.Exit(2)
    try:
        _build_target(
            eff, name, checkout_root=checkout_root, rebuild=rebuild, built=built, worker=worker
        )
    except BuildError as e:
        typer.echo(f"target '{name}': {e}")
        raise typer.Exit(2) from None


def _build_targets_or_exit(
    target_effs: Mapping[str, Effective],
    primary: str,
    *,
    checkout_root: Path | None,
    rebuild: bool,
    built: set[str],
    worker: WorkerCapability | None,
) -> None:
    """Build the app of every target the run drives: the primary first, then the others by name.

    Each declared target installs its own `subject.path` on its device, so a flat multi-target
    scenario's second target needs its build as much as the primary does. `--rebuild` requires a
    `subject.build` of the primary alone; another target without one keeps its existing app.

    Raises:
        typer.Exit: A build the run needs failed or cannot run here (exit code 2).
    """
    _build_primary_or_exit(
        target_effs[primary],
        primary,
        checkout_root=checkout_root,
        rebuild=rebuild,
        built=built,
        worker=worker,
    )
    for name in sorted(set(target_effs) - {primary}):
        try:
            _build_target(
                target_effs[name],
                name,
                checkout_root=checkout_root,
                rebuild=rebuild,
                built=built,
                worker=worker,
            )
        except BuildError as e:
            typer.echo(f"target '{name}': {e}")
            raise typer.Exit(2) from None


def _build_problems(
    eff: Effective,
    name: str,
    *,
    checkout_root: Path | None,
    label: str,
    rebuild: bool,
    built: set[str],
    worker: WorkerCapability | None = None,
) -> Iterator[str]:
    # The scenario names a target, never a path, so the build a member puts on the device is that
    # target's `appPath`, built where the run already builds the primary's.
    app_path = _app_path(eff)
    if app_path is None:
        yield f"{label}: that target defines no appPath to install"
        return
    try:
        _build_target(
            eff, name, checkout_root=checkout_root, rebuild=rebuild, built=built, worker=worker
        )
    except BuildError as e:
        yield f"{label}: {e}"
        return
    if not Path(app_path).exists():
        yield f"{label}: its appPath {app_path!r} does not exist"


def _select_actuator(
    backend: str, eff: Effective, engines: list[str], worker: WorkerCapability | None = None
) -> tuple[str, list[str]]:
    """Select the actuator for the requested backends, provisioning any web runtime, then validate.

    Validates the backend before touching the Simulator CLIs, so an unknown/unavailable actuator
    exits cleanly (2) rather than crashing on a missing `xcrun`/`simctl` — mirroring `doctor`.
    Auto-installs Playwright and each requested engine for a web run (idempotent). A multi-engine
    `--browsers` matrix on a non-web actuator is a user error caught up front. Returns the resolved
    actuator and the ordered backend list.
    """
    actuator, backends = _select_actuator_or_exit(backend, eff, engines, worker)
    # --browsers is a web-only axis: a multi-engine matrix on a non-web actuator is a user error,
    # caught up front rather than after building an iOS pool that ignores the engine list.
    if len(engines) > 1 and actuator != "playwright":
        typer.echo(f"--browsers is web-only; backend '{actuator}' has a single engine")
        raise typer.Exit(2)
    return actuator, backends
