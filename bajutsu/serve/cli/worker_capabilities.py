"""What a worker advertises and may serve: capability tokens, device reads, and startup checks."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

import typer

from bajutsu.common.backend_cli import simctl
from bajutsu.common.backends import PLATFORMS
from bajutsu.common.capability.settings_support import Route
from bajutsu.common.capability.worker_capability import (
    APPIUM,
    BATCH_PROVIDER_PLATFORMS,
    DEVICEFARM_HOST,
    LEASED,
    LOCAL,
    RESERVED_ROUTING_REASON,
    RUNNER_RESOLVE_TOKEN,
    WorkerCapability,
)
from bajutsu.serve.capabilities import (
    MACHINE_ID_ENV,
    RUN_INTENT_CAPABILITY,
    WORKER_CAPABILITIES_ENV,
    build_capability,
    devicectl_capabilities,
    environment_capability,
    host_capability,
    kind_capability,
    machine_capability,
    parse_capabilities,
    platform_capability,
    reserved_tokens,
    worker_capabilities,
)

_logger = logging.getLogger("bajutsu.worker")


def _advertised_capabilities(
    platform: str,
    capabilities: str,
    worker_capability: WorkerCapability | None = None,
    host: str | None = None,
) -> list[str]:
    """The sorted capability set this worker advertises (BE-0166).

    Combines its ``--platform`` axes, ``host:<os>`` for the machine it runs on (BE-0450), the
    deprecated operator override (``--capabilities`` or `WORKER_CAPABILITIES_ENV`), and, for an iOS
    worker, the installed Simulator inventory. The Simulator probe is gated on ``ios`` so a web-only
    worker (the Linux container) never shells out to an absent ``xcrun``.

    A worker whose environment is a device cloud (BE-0448) drives no device of its own: it
    advertises ``environment:<name>`` in place of any ``platform:*`` token, and refuses an explicit
    ``--platform``. An empty *platform* means ``ios`` for a local worker, which refuses a platform
    whose driver its worker.yaml omits or its host cannot run, rather than advertising a platform it
    cannot serve (BE-0450). The worker fills the ``environment:`` and ``host:`` prefixes itself, so the
    override may not carry them.

    Args:
        platform: The ``--platform`` value, a comma list.
        capabilities: The ``--capabilities`` value; `WORKER_CAPABILITIES_ENV` when empty.
        worker_capability: The worker.yaml in force; the shipped default when None.
        host: The host operating system; `backends.current_host_os()` when None (for tests).

    Raises:
        typer.BadParameter: The override carries a reserved token, or ``--platform`` names a
            platform this worker cannot serve.
    """
    from bajutsu.common.backends import current_host_os
    from bajutsu.common.capability.capability_preflight import filter_actuators
    from bajutsu.common.capability.route_tokens import (
        advertised_route_tokens,
        environment_route_token,
        worker_routes,
    )
    from bajutsu.common.capability.worker_capability import load_worker_capability
    from bajutsu.common.deprecations import warn_worker_capabilities

    cap = load_worker_capability() if worker_capability is None else worker_capability
    machine = current_host_os() if host is None else host
    if capabilities:
        warn_worker_capabilities("--capabilities")
        override: str | None = capabilities
    else:
        override = os.environ.get(WORKER_CAPABILITIES_ENV)
        if override:
            warn_worker_capabilities(f"${WORKER_CAPABILITIES_ENV}")
    if reserved := reserved_tokens(parse_capabilities(override)):
        raise typer.BadParameter(
            f"{', '.join(reserved)}: {RESERVED_ROUTING_REASON}",
            param_hint="--capabilities",
        )
    host_token = host_capability(machine)
    if cap.environment == APPIUM:
        if platform:
            raise typer.BadParameter(
                "an appium worker takes no --platform: its grid's platform is in worker.yaml",
                param_hint="--platform",
            )
        # The grid owns the device and its host, so a job routed here requires the environment
        # (BE-0452); advertising a `platform:*` token would only let a stray local job match. What
        # the live route can run and apply rides along (BE-0467), and only a grid job ever names
        # that route. The run-intent token (BE-0484) rides along too: no plain job requires it.
        return sorted(
            {
                environment_capability(APPIUM),
                RUN_INTENT_CAPABILITY,
                *advertised_route_tokens(worker_routes((), appium=True)),
            }
        )
    if not cap.is_local:
        if platform:
            raise typer.BadParameter(
                f"a worker whose environment is '{cap.environment}' drives no device of its own, so "
                "it takes no --platform; the phone belongs to the provider's host",
                param_hint="--platform",
            )
        # Its provider's platforms take a `run-set` job (BE-0484), on the device kinds its worker.yaml
        # opts into (BE-0557). No family token: the provider selects devices by platform alone.
        return sorted(
            {
                environment_capability(cap.environment),
                RUN_INTENT_CAPABILITY,
                host_token,
                *map(kind_capability, cap.device_kinds),
                *map(platform_capability, BATCH_PROVIDER_PLATFORMS.get(cap.environment, ())),
                # The route of each kind of device it reserves, which a fan-out job names (BE-0518).
                *map(
                    environment_route_token,
                    _provider_routes(
                        BATCH_PROVIDER_PLATFORMS.get(cap.environment, ()), cap.device_kinds
                    ),
                ),
                *parse_capabilities(override),
            }
        )
    platforms = _local_platforms(platform, cap)
    # Fail loudly on a typo'd platform (e.g. `--platform iso`) rather than silently advertising a
    # `platform:iso` token that matches no job — the worker would otherwise poll forever leasing
    # nothing (BE-0166, "determinism first"). The same known set the config schema registry validates.
    if unknown := [p for p in platforms if p not in PLATFORMS]:
        raise typer.BadParameter(
            f"invalid --platform {', '.join(unknown)}: use one of {', '.join(PLATFORMS)}"
        )
    # The same rule as `run`'s actuator selection: a Linux machine started with the default `ios`
    # stops here with the reason, rather than idling on jobs it could never start (BE-0450).
    for p in platforms:
        kept, reasons = filter_actuators(PLATFORMS[p], cap, machine)
        if not kept:
            hint = "--worker-config" if cap.platforms is not None else "--platform"
            raise typer.BadParameter(f"{p}: {'; '.join(reasons)}", param_hint=hint)
    # Every driver the file and host allow, not --platform's alone: a scenario's other targets run
    # on this machine too (an iOS-and-web scenario on a Mac), so their routes are this worker's.
    drivable = _drivable(cap, machine)
    return sorted(
        worker_capabilities(
            platforms,
            override=override,
            run=simctl.real_run if "ios" in platforms else None,
            # One token set per route the kept drivers drive (BE-0467), the real-device route too
            # when worker.yaml says this Mac drives attached iPhones.
            routes=worker_routes(
                drivable,
                real_devices=cap.real_devices,
                android_kinds=cap.android_kinds,
            ),
        )
        | {host_token, RUN_INTENT_CAPABILITY}
        # The platforms it runs whose app this machine also builds, so a forced build routes here.
        | {build_capability(p) for p in cap.buildable if p in platforms}
    )


def _local_platforms(platform: str, cap: WorkerCapability) -> list[str]:
    """The platforms a worker on its own host serves: ``--platform``, or a leased file's list."""
    if cap.environment != LEASED:
        return [p.strip() for p in (platform or "ios").split(",") if p.strip()]
    if platform:
        raise typer.BadParameter(
            "a leased worker takes no --platform: the platforms its broker lends are in worker.yaml",
            param_hint="--platform",
        )
    return list(cap.platforms or ())


def _command_policy_tokens_or_exit(
    capability: WorkerCapability, *, docker: bool | None = None
) -> list[str]:
    """The command-policy tokens this worker advertises, or stop when its file needs absent Docker.

    A source the file sets to `sandbox` itself promises a container this host cannot start without
    Docker, so the worker stops at startup and names the key rather than failing every such job. A
    `sandbox` that comes from the default only withholds that source's token (BE-0492).

    Args:
        capability: The worker.yaml in force.
        docker: Whether Docker is present; probed on this host when None (for tests).

    Raises:
        typer.BadParameter: A source set to `sandbox` explicitly, and no Docker on this host.
    """
    from bajutsu.common.capability.command_policy import advertised_tokens, docker_available

    execution = capability.command_execution
    present = docker_available() if docker is None else docker
    if not present and (explicit := execution.explicit_sandbox_sources()):
        keys = ", ".join(f"commandExecution.{s}" for s in explicit)
        raise typer.BadParameter(
            f"{keys} is 'sandbox', which runs a config's command in a Docker container, but no "
            "`docker` is on this host's PATH: install Docker or pick another mode",
            param_hint="--worker-config",
        )
    return advertised_tokens(execution, capability.named_commands, docker=present)


def _device_reader(
    caps: Iterable[str], worker_capability: WorkerCapability
) -> Callable[[], set[str]] | None:
    """What reads this worker's real-device tokens before each lease, or None when it has none.

    Only a local worker that advertises ``platform:ios`` connects a real device of its own; a
    device-cloud or `appium` worker's devices belong to its provider, and a web or Android worker
    has no `devicectl` to read (BE-0468).
    """
    if (
        not worker_capability.is_local
        or worker_capability.environment == LEASED  # its real devices belong to the broker
        or platform_capability("ios") not in caps
    ):
        return None
    if worker_capability.real_devices is False:
        # A Simulator-only Mac keeps an iOS device run of a `run-set` off itself (BE-0484).
        def read(*, on_error: Callable[[str], None]) -> set[str]:
            return devicectl_capabilities(on_error=on_error) - {kind_capability("device")}

        return _DeviceTokens(read)
    return _DeviceTokens()


def _device_gated_tokens(routes: Iterable[Route]) -> set[str]:
    """Every token of *routes*, the routes a worker reaches only while a device is connected."""
    from bajutsu.common.capability.route_tokens import route_tokens

    return {t for route in routes for t in route_tokens(route)}


_ANDROID_ROUTES: dict[str, Route] = {"emulator": "android-emulator", "device": "android-device"}


def _provider_routes(platforms: Iterable[str], kinds: Iterable[str]) -> list[Route]:
    """The routes a device cloud's worker drives: Android devices are physical, iOS follows *kinds*."""
    routes: list[Route] = []
    if "android" in platforms:
        routes.append("android-device")
    if "ios" in platforms:
        routes += [r for k, r in _IOS_PROVIDER_ROUTES.items() if k in kinds]
    return routes


_IOS_PROVIDER_ROUTES: dict[str, Route] = {"device": "ios-device", "simulator": "ios-simulator"}


def _gated_routes(
    devices: Callable[[], set[str]] | None, cap: WorkerCapability, host: str
) -> list[Route]:
    """The routes `_route_reader` gates on a connected device; the one place that decides.

    The real-device route rides on the `devicectl` read, so it is gated only when *devices*
    exists. A device cloud, an `appium` grid and a leased worker keep their file-stated routes.
    """
    if not cap.is_local or cap.environment == LEASED:
        return []
    drivable = _drivable(cap, host)
    routes: list[Route] = []
    if devices is not None and cap.real_devices is not False and "xcuitest" in drivable:
        routes.append("ios-device")
    if "adb" in drivable:
        allowed = ("emulator", "device") if cap.android_kinds is None else cap.android_kinds
        routes += [_ANDROID_ROUTES[k] for k in allowed]
    return routes


def _route_reader(
    devices: Callable[[], set[str]] | None, worker_capability: WorkerCapability, host: str
) -> Callable[[], set[str]] | None:
    """What reads this worker's device tokens and device-gated routes before each lease (BE-0518).

    The real-device route follows the same `devicectl` read as the `device:` tokens: it is
    advertised while that read finds an iPhone or iPad. An Android route is advertised while adb
    lists a device of that kind and `androidKinds` allows it. A device cloud, an `appium` grid and
    a leased worker keep their routes as the file states them, so they get *devices* back as is.
    """
    from bajutsu.common.capability.route_tokens import route_tokens
    from bajutsu.common.devices.facts import DeviceReadError, android_device_kinds

    gated = _gated_routes(devices, worker_capability, host)
    if not gated:
        return devices
    ios = "ios-device" in gated
    android_routes = [r for r in gated if r != "ios-device"]
    android: _DeviceTokens | None = None
    if android_routes:

        def read_android(*, on_error: Callable[[str], None]) -> set[str]:
            try:
                found = android_device_kinds()
            except DeviceReadError as e:
                on_error(str(e))
                return set()
            tokens: set[str] = set()
            for kind, route in _ANDROID_ROUTES.items():
                if route in android_routes and kind in found:
                    tokens |= route_tokens(route)
            return tokens

        android = _DeviceTokens(read_android, label="Android device")

    def read() -> set[str]:
        tokens = set(devices()) if devices is not None else set()
        if ios and kind_capability("device") in tokens:
            # A local worker that drives a real iPhone resolves the XCUITest runner itself, which a
            # job whose target pins none relies on (BE-0518).
            tokens |= route_tokens("ios-device") | {RUNNER_RESOLVE_TOKEN}
        if android is not None:
            tokens |= android()
        return tokens

    return read


class _DeviceRead(Protocol):
    """A real-device token reader that reports a failed read through *on_error*."""

    def __call__(self, *, on_error: Callable[[str], None]) -> set[str]:
        """The tokens read now; a failed read reports through *on_error* and returns none."""


# How often a worker re-reads its real devices; a device plugged in or out routes within this long.
_DEVICE_REREAD_S = 15.0


class _DeviceTokens:
    """Reads the worker's real-device tokens, and logs each change in what it reads.

    The tokens are asked for before every lease, so a failure that starts mid-session would
    otherwise only show as family jobs that stop routing here. One line per change keeps a hot-plug
    trail without repeating itself on every poll (BE-0468). devicectl is re-read at most once per
    *interval*, so an idle worker polling every few seconds does not spawn it on each poll.
    """

    def __init__(
        self,
        read: _DeviceRead | None = None,
        *,
        interval: float = _DEVICE_REREAD_S,
        clock: Callable[[], float] = time.monotonic,
        label: str = "real device",
    ) -> None:
        self._read = read or devicectl_capabilities
        self._label = label
        self._interval = interval
        self._clock = clock
        self._last: tuple[frozenset[str], str | None] | None = None
        self._read_at: float | None = None

    def __call__(self) -> set[str]:
        now = self._clock()
        fresh = self._read_at is not None and now - self._read_at < self._interval
        if self._last is not None and fresh:
            return set(self._last[0])
        self._read_at = now
        errors: list[str] = []
        tokens = self._read(on_error=errors.append)
        state = (frozenset(tokens), errors[0] if errors else None)
        if state != self._last:
            if state[1] is not None:
                _logger.warning(
                    "%s read failed: %s; advertising no %s", self._label, state[1], self._label
                )
            elif self._last is not None:
                _logger.info("%ss now: %s", self._label, ", ".join(sorted(tokens)) or "(none)")
        self._last = state
        return tokens


def _advertised(caps: list[str], devices: Callable[[], set[str]] | None) -> list[str]:
    """The set a lease advertises: the startup set plus the real devices connected right now.

    Real devices come and go, so they are read on every lease rather than once at startup; a device
    unplugged since the last lease stops pulling family jobs onto this worker (BE-0468).
    """
    return sorted({*caps, *devices()}) if devices is not None else caps


def _machine_token(
    machine_id: str, server_state_dir: Path | None, capability: WorkerCapability
) -> str | None:
    """The ``machine:<id>`` token this worker advertises, or None when it names no server machine.

    The identity comes from ``--machine-id``, or is read from the server's state directory; never
    both, so the two cannot disagree. `MACHINE_ID_ENV` stands in for the flag when neither is given. A device-cloud worker takes neither: it
    serves only its environment's jobs (`can_serve`), so the token could route it nothing.

    Raises:
        typer.BadParameter: both sources are given, the identity is malformed or unreadable, or the
            worker's environment is a device cloud.
    """
    from bajutsu.serve.server.local_keys import read_machine_id

    if machine_id and server_state_dir is not None:
        raise typer.BadParameter(
            "give the machine id or the state directory to read it from, not both",
            param_hint="--machine-id",
        )
    # The variable is a fallback for `--machine-id` alone, so an exported one never fights the
    # `--server-state-dir` that `make serve` passes.
    given = machine_id or (
        "" if server_state_dir is not None else os.environ.get(MACHINE_ID_ENV, "")
    )
    if not given and server_state_dir is None:
        return None
    if not capability.is_local:
        raise typer.BadParameter(
            f"a worker whose environment is '{capability.environment}' runs no job off the "
            "server's files, so it takes no machine id",
            param_hint="--machine-id",
        )
    try:
        return machine_capability(given or read_machine_id(server_state_dir or Path()))
    except ValueError as e:
        raise typer.BadParameter(str(e), param_hint="--machine-id") from None


def _claim_refusal(required: Any, worker_file: Path | None) -> str | None:
    """Why this worker must not run a job it just leased, judged on its routes now (BE-0467)."""
    from bajutsu.common.capability.worker_capability import WorkerCapabilityError
    from bajutsu.serve.capabilities import claim_refusal

    if not isinstance(required, list):
        return None  # a server from before BE-0467 hands over no routing set
    try:
        current = _route_tokens_now(worker_file)
    except WorkerCapabilityError as e:
        return f"this worker's worker.yaml can no longer be read, so it runs no job: {e}"
    return claim_refusal([str(t) for t in required], current)


def _route_tokens_now(worker_file: Path | None) -> set[str] | None:
    """The route tokens this worker's environment offers now, re-read from its worker.yaml.

    A changed file, or a driver its host can no longer start, narrows the routes. None for a
    cloud-batch worker, which drives no route itself.

    Raises:
        WorkerCapabilityError: The worker.yaml can no longer be read.
    """
    from bajutsu.common.backends import current_host_os
    from bajutsu.common.capability.route_tokens import advertised_route_tokens, worker_routes
    from bajutsu.common.capability.worker_capability import load_worker_capability

    cap = load_worker_capability(worker_file)
    if cap.environment == APPIUM:
        return advertised_route_tokens(worker_routes((), appium=True))
    if not cap.is_local:
        return None
    return advertised_route_tokens(
        worker_routes(
            _drivable(cap, current_host_os()),
            real_devices=cap.real_devices,
            android_kinds=cap.android_kinds,
        )
    )


def _drivable(cap: WorkerCapability, host: str) -> list[str]:
    """Every actuator *cap*'s file offers that *host* can start, across every platform."""
    from bajutsu.common.backends import PLATFORMS
    from bajutsu.common.capability.capability_preflight import filter_actuators

    return [
        a
        for platform, actuators in PLATFORMS.items()
        if cap.serves(platform)
        for a in filter_actuators(actuators, cap, host)[0]
    ]


def _worker_file_or_exit(path: Path | None) -> tuple[Path | None, WorkerCapability]:
    """Validate the worker capability file at startup; its absolute path and contents (BE-0450).

    A bad file stops the worker before it leases anything, rather than failing every job it takes.
    The path is what each spawned `run` reads, so it is resolved once here, independent of the
    per-job working directory the run starts in. None (no flag) leaves every run on the default.
    """
    from bajutsu.common.capability.worker_capability import (
        WorkerCapabilityError,
        load_worker_capability,
    )

    try:
        cap = load_worker_capability(path)
    except WorkerCapabilityError as e:
        raise typer.BadParameter(str(e), param_hint="--worker-config") from None
    return (None if path is None else path.resolve()), cap


def _register_environment_or_exit(environment: str) -> None:
    """Register the batch provider a device-cloud worker's environment names, or stop (BE-0448).

    The provider and its lifecycle hooks (BE-0435) live in the worker that submits, so the AWS role
    is held here and never by the server. A worker that cannot register it would lease jobs only to
    fail each one, so it exits at startup instead, with the reason. A `local` worker registers none,
    and neither does an `appium` one, whose grid submits nothing (BE-0452), or a `leased` one, whose
    broker only lends devices (BE-0511).
    """
    if environment in (LOCAL, LEASED, APPIUM):
        return
    if environment == DEVICEFARM_HOST:
        raise typer.BadParameter(
            f"environment '{DEVICEFARM_HOST}' is the run inside a Device Farm package, not a worker; "
            "a worker that submits to Device Farm takes `environment: devicefarm`",
            param_hint="--worker-config",
        )
    from bajutsu.serve.batch_bootstrap import register_batch_providers

    try:
        kinds = register_batch_providers()
    except Exception as e:  # noqa: BLE001  # a missing extra, a bad hook path, a client that cannot be built
        raise typer.BadParameter(
            f"environment '{environment}': cannot register its provider: {e}",
            param_hint="--worker-config",
        ) from None
    if environment not in kinds:
        raise typer.BadParameter(
            f"environment '{environment}' registered no provider: set DEVICEFARM_PROJECT_ARN "
            "(and the AWS credentials) in this worker's environment",
            param_hint="--worker-config",
        )
    typer.echo(f"  provider registered: {environment}")
