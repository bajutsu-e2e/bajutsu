"""`bajutsu worker` — lease queued runs from the control plane and execute them (BE-0106).

The control plane (`bajutsu serve`) inserts a job row per run; this command polls
the `/api/worker/lease` endpoint over HTTP, executes the unchanged `run_job`, uploads the run tree
(including `console.log`), and posts the result back to `/api/worker/result`. No Redis or RQ, and
**no cloud credentials** (BE-0160): every object-store touch — downloading baselines before a run,
uploading the run tree and a `record` job's authored scenario after — goes through presigned URLs
the control plane signs, so the worker needs only an HTTP client.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Annotated, Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import typer

from bajutsu.common.backend_cli import simctl
from bajutsu.common.backends import PLATFORMS
from bajutsu.common.capability.settings_support import Route
from bajutsu.common.capability.worker_capability import (
    APPIUM,
    BATCH_PROVIDER_PLATFORMS,
    BATCH_PROVIDERS,
    DEVICEFARM_HOST,
    LEASED,
    LOCAL,
    RESERVED_ROUTING_REASON,
    RUNNER_RESOLVE_TOKEN,
    WorkerCapability,
)
from bajutsu.common.cloud.devicefarm import RunInterrupted
from bajutsu.common.evidence.redaction import LineCredentialMasker, Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.handoff import REQUEST_LINE_PREFIX
from bajutsu.common.native_windows import unsupported_on_windows
from bajutsu.common.run_identity.step_chain import CHAIN_LINE_PREFIX
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR
from bajutsu.common.run_meta.object_store import content_type_for
from bajutsu.common.runner.device_provider.lease_command import LeaseDeclinedError
from bajutsu.serve import InMemoryLogBus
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
from bajutsu.serve.cli.worker_devices import JobDevices
from bajutsu.serve.cli.worker_relay import ArtifactStreamer, ChainRelay, HandoffRelay
from bajutsu.serve.helpers import unsafe_env_name, valid_sha256, warn_unsafe_env_name
from bajutsu.serve.jobs import _runs_dir_of
from bajutsu.serve.operations.composition import materialize_composition, place_overrides
from bajutsu.serve.operations.worker import (
    MAX_LEASE_JOBS,
    WORKER_LOG_BATCH_BYTES,
    WORKER_LOG_MAX_LINE_CHARS,
    WORKER_LOG_MAX_LINES,
)
from bajutsu.serve.server.db import cancelled_job_result
from bajutsu.serve.server.one_shot import environment_refusal
from bajutsu.serve.server.worker_job import CancelRelay as _CancelRelay
from bajutsu.serve.server.worker_job import (
    WorkerIO,
    _materialize,
    execute_job_spec,
    resolve_run_intent,
)
from bajutsu.serve.state import Job
from bajutsu.serve.upload_artifacts import ARTIFACT_KINDS, OVERRIDE_KINDS, ArtifactOverrides
from bajutsu.serve.uploads import find_bundle_config, materialize_bundle, validate_bundle_config

_logger = logging.getLogger("bajutsu.worker")

# The key of a result that is not one: the job goes back to the queue (BE-0511).
_DECLINED = "declined"
# Tries of the decline post, together well inside the lease timeout.
_DECLINE_ATTEMPTS, _DECLINE_RETRY_SECONDS, _DECLINE_TIMEOUT_SECONDS = 3, 1.0, 20.0

# Heartbeat well under the control plane's default lease timeout (DEFAULT_LEASE_TIMEOUT_SECONDS) so
# a legitimately long run is never mistaken for a dead worker and reclaimed (BE-0016).
DEFAULT_HEARTBEAT_INTERVAL = 30.0

# How often a leased job's new log lines are posted to the control plane (BE-0449): short enough
# that the browser's console reads as live, long enough that a chatty run sends a batch, not a
# request per line.
DEFAULT_LOG_FLUSH_INTERVAL = 1.0
# How long a run that prints nothing goes before an empty log post asks whether it was cancelled.
_LOG_IDLE_POLL = 3.0

# Per-request timeout for one log batch, so a stalled control plane delays the live console and
# never the job; the final flush before the result post waits at most this long per batch.
_LOG_POST_TIMEOUT = 10.0
_LEASE_TIMEOUT_SECONDS = 30.0
# Heartbeats have stopped by the time the result posts, so every try must land well inside the
# control plane's lease timeout (120 s, `DEFAULT_LEASE_TIMEOUT_SECONDS`): 3 tries of 20 s plus 1 s and
# 2 s of backoff come to about 63 s, the same bound as the decline post. A later try would otherwise
# reach a lease already reclaimed and re-run a finished job.
_RESULT_ATTEMPTS, _RESULT_RETRY_SECONDS, _RESULT_TIMEOUT_SECONDS = 3, 1.0, 20.0
# Asking for evidence URLs comes out of that same window, ahead of the post. It is best-effort, so a
# stall costs seconds rather than a share of the lease.
_EVIDENCE_SIGN_TIMEOUT = 10.0

# The most time the last flush after a job may spend, so a slow control plane delays the result
# post by seconds rather than by one timeout per pending batch.
_LOG_FINAL_FLUSH_BUDGET = 5.0
# The shortest timeout the final flush gives a post, so a budget that is all but spent can still
# deliver the omitted-lines notice.
_LOG_MIN_POST_TIMEOUT = 1.0
# The pause between the final flush's tries of a post that failed for a transient reason.
_LOG_RETRY_DELAY = 0.5

# Lines that may wait to post before the oldest are dropped, so a run that prints faster than the
# control plane accepts cannot grow the worker's memory without bound. Twenty full batches.
_LOG_MAX_PENDING = 10_000

# Gateway timeouts: the control plane may have accepted the batch and only its answer was lost, so,
# as for a post with no answer at all, sending it again could show the lines twice.
_LOG_ANSWER_LOST = frozenset({504, 524})

# Statuses that mean the control plane predates the log route, so no later post can succeed.
_LOG_ROUTE_ABSENT = frozenset({401, 404, 405})

# Per-request timeout for the presigned upload/download paths (BE-0110/BE-0160), so a stalled
# connection can't hang the worker on a single file (evidence upload runs after heartbeats stop).
_UPLOAD_HTTP_TIMEOUT = 60.0

# Name the client instead of leaving urllib's default `Python-urllib/<x.y>`: a control plane behind
# Cloudflare answers that signature with a 403 `error code: 1010` (Browser Integrity Check) before
# the request ever reaches the auth gate, so a correctly-tokened worker leases nothing forever.
_USER_AGENT = "bajutsu-worker"

# Where `_bundle_workspace` keeps one rebuilt tree per uploaded bundle, under the worker's own
# working directory. Dot-prefixed so it is never mistaken for a run's own output, nor picked up by a
# glob over the workspace. Trees nest one level deeper, per org (see `_bundle_workspace`).
_BUNDLE_CACHE_DIR = ".bundles"
# Where a job carrying per-job artifact overrides (BE-0431) gets a tree of its own, beside the bundle
# cache rather than inside it, so a bundle's tree is still fetched once whatever overrides reuse it.
_OVERRIDE_CACHE_DIR = ".overrides"
# Where a cloud-batch job that ships no bundle gets a workspace of its own (BE-0448): the provider
# packages that directory, so it must hold this job's config and scenarios and no other job's, nor
# the bundle cache beside it. Removed once the job's evidence is uploaded.
_BATCH_JOBS_DIR = ".batch"
# How long `_LeaseCheckpoint` waits between attempts to store a run's ARN, doubling up to the cap:
# the run is already holding a device, so the first retries come quickly (BE-0448).
_CHECKPOINT_RETRY_INITIAL = 1.0
_CHECKPOINT_RETRY_MAX = 30.0
# How long `_LeaseCheckpoint` keeps retrying before it gives the run up: three of the server's
# default lease timeouts (120 seconds, `DEFAULT_LEASE_TIMEOUT_SECONDS`). Past that, the lease has
# lapsed anyway, and an unrecorded run that keeps polling would only hold a device nobody can resume.
_CHECKPOINT_DEADLINE = 360.0
# A job id the worker turns into a directory name: one plain path segment.
_SAFE_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

# The parts a lease may sign for one bundle: the whole tree as a zip (a single-zip bind, BE-0073), or
# one object per artifact kind (a composed triple, BE-0268). A name outside this set is a broken or
# hostile lease response, never a path segment to fetch into.
_BUNDLE_PART_NAMES = frozenset({"bundle", *ARTIFACT_KINDS})

# Read the fetched bytes back in blocks to hash them, so verifying a part never loads an app binary
# into memory (the same reason `_get_file` streams to disk in the first place).
_HASH_CHUNK = 1024 * 1024

# HTTP statuses on a presigned GET that mean the object is not there and never will be, so no retry
# can help. 403 is deliberately absent: S3 answers an expired signature with 403 too, so that one is
# genuinely ambiguous and is better retried than reported.
_GONE_STATUSES = frozenset({404, 410})


class _TransientFetch(Exception):
    """A bundle part could not be *downloaded*, for a reason another attempt may well get past.

    Raised only around the transfer itself (`_get_file` plus the digest check that proves it
    arrived whole), never around building the tree from bytes already on disk. That boundary is the
    classification: a download is at the mercy of the network, while extracting, placing, and
    validating are deterministic over verified bytes, so a failure there is permanent and belongs in
    a reported result. Keying off the exception *type* instead would misfile both directions — an
    `HTTPError` is an `OSError`, and so is the `FileExistsError` a bad tree raises.
    """


def _without_query(url: str) -> str:
    """A URL's scheme, host, and path only, for a message: the rest can carry a secret.

    A presigned URL's query is its signature, a login redirect's query is opaque state, and userinfo
    before the host is a credential.
    """
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"


class _RefuseRedirect(HTTPRedirectHandler):
    """Fail a control-plane POST that is answered with a redirect, instead of following it.

    On 301, 302, and 303 the stdlib handler replays the request headers at the redirect target, so
    a proxy in front of the server that redirects to another host would be handed the worker's
    bearer token; following could not have worked either, because the stdlib turns a redirected
    POST into a bodyless GET that no worker route answers. On 307 and 308 the stdlib already
    refuses a POST, but as an `HTTPError` that `_post_json` hands back as a status, which reads
    like an answer from the control plane. Refusing here reports all five as the transport error
    every caller already handles, and names the target so the operator can fix `--server-url`.
    """

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        del fp, msg, headers  # the stdlib calls this positionally with the full signature
        raise URLError(
            f"{req.full_url} answered with a redirect ({code}) to {_without_query(newurl)}; "
            "refusing to follow it with the worker token — point --server-url at the control plane's final URL"
        )


# Built once: an opener carries no per-request state.
_post_opener = build_opener(_RefuseRedirect)


def _post_json(
    url: str, body: dict[str, Any], *, token: str | None = None, timeout: float | None = None
) -> tuple[int, Any]:
    data = json.dumps(body).encode()
    headers: dict[str, str] = {"Content-Type": "application/json", "User-Agent": _USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, headers=headers)  # noqa: S310
    try:
        with _post_opener.open(req, timeout=timeout) as r:
            raw = r.read()
            if not raw:
                return r.status, {}
            try:
                return r.status, json.loads(raw)
            except json.JSONDecodeError as e:
                # A 2xx that isn't JSON came from in front of the control plane, not from it — a proxy
                # interstitial, or a login page served in place.
                # Raise it as the transport error every caller already handles: returning the text
                # would hand a `str` to callers that read the body as a mapping.
                raise URLError(f"non-JSON response from {url}: {raw[:200]!r}") from e
    except HTTPError as e:
        raw = e.read() if e.fp is not None else b""
        if not raw:
            return e.code, {}
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            # An error page from something in front of the control plane (a proxy, Cloudflare) isn't
            # JSON. Hand back its text with the status rather than raising a decode error that buries
            # the status the caller needs to report.
            return e.code, raw.decode(errors="replace")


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


def worker(
    server_url: str = typer.Option(
        "",
        "--server-url",
        help="Control-plane URL (default: $BAJUTSU_SERVER_URL / http://localhost:8765)",
    ),
    token: str = typer.Option("", "--token", help="Operator token for auth"),
    poll_interval: float = typer.Option(
        2.0, "--poll-interval", help="Seconds between lease attempts when idle"
    ),
    heartbeat_interval: float = typer.Option(
        DEFAULT_HEARTBEAT_INTERVAL,
        "--heartbeat-interval",
        help="Seconds between lease heartbeats during a run (keep it under the server lease timeout)",
    ),
    worker_id: str = typer.Option("", "--worker-id", help="Worker identifier"),
    platform: str = typer.Option(
        "",
        "--platform",
        help="Comma-list of platforms this worker can drive (ios / web / android) — the backend "
        "axis it advertises for capability routing (BE-0166). A Mac iOS worker is 'ios' (the "
        "default); the Playwright container is 'web'. A local worker refuses a platform whose "
        "driver its worker.yaml omits or its host cannot run (BE-0450). A worker whose worker.yaml "
        "environment is a device cloud takes none (BE-0448).",
    ),
    capabilities: str = typer.Option(
        "",
        "--capabilities",
        help="Deprecated (BE-0450): extra capability tokens to advertise beyond the platform + "
        "Simulator inventory (comma/space separated, e.g. 'ios18,ipad'); also read from "
        "$BAJUTSU_WORKER_CAPABILITIES. Still honored, with a notice, for this release.",
    ),
    worker_config: Annotated[
        Path | None,
        typer.Option(
            "--worker-config",
            help="The worker capability file (worker.yaml) this worker runs under, used in place "
            "of the shipped default (BE-0450) and handed to every `run` it executes.",
        ),
    ] = None,
    workdir: Annotated[
        Path | None,
        typer.Option(
            "--workdir",
            help="The directory leased jobs run in: their materials, fetched bundles, and run "
            "trees before upload. Default: a fresh temporary directory, removed when the worker "
            "stops, so a worker started in a project never writes into it (BE-0449).",
        ),
    ] = None,
    machine_id: Annotated[
        str,
        typer.Option(
            "--machine-id",
            help="The server machine's identity (its .bajutsu/machine-id), advertised as "
            "machine:<id> so this worker takes the jobs that name files by their paths on that "
            "machine — a local start's run, triage, record, and crawl (BE-0449). Give it only to a "
            "worker that sees those paths. Also read from $BAJUTSU_WORKER_MACHINE_ID.",
        ),
    ] = "",
    server_state_dir: Annotated[
        Path | None,
        typer.Option(
            "--server-state-dir",
            help="The server's state directory (.bajutsu beside its runs directory) to read "
            "--machine-id from, for a worker on the server's own machine; `make serve` passes it.",
        ),
    ] = None,
    once: Annotated[
        Path | None,
        typer.Option(
            "--once",
            help="Execute the one job spec in this JSON file on this machine, with no server, and "
            "exit with the job's exit code (BE-0449). The run tree stays local; a spec that names "
            "an uploaded bundle or artifact overrides is refused, since those arrive by signed URL. "
            "The server options are ignored.",
        ),
    ] = None,
) -> None:
    """Run a worker that leases queued `bajutsu run` jobs from the control plane over HTTP.

    Polls POST /api/worker/lease; on a job, runs execute_job_spec, uploads the run tree, and
    posts the result to POST /api/worker/result. With `--once`, executes one job spec from a file
    instead and exits with its exit code.
    """
    if (why := unsupported_on_windows("`bajutsu worker`")) is not None:
        typer.echo(why, err=True)
        raise typer.Exit(2)
    worker_file, capability = _worker_file_or_exit(worker_config)
    if once is not None:
        _register_environment_or_exit(capability.environment)
        raise typer.Exit(_run_once(once, worker_file, capability.environment))
    # Both drive sleeps/timeouts; a non-positive value would spin the poll or heartbeat loop hot.
    if poll_interval <= 0:
        raise typer.BadParameter("--poll-interval must be positive")
    if heartbeat_interval <= 0:
        raise typer.BadParameter("--heartbeat-interval must be positive")

    url = server_url or os.environ.get("BAJUTSU_SERVER_URL") or "http://localhost:8765"
    auth_token = token or os.environ.get("BAJUTSU_TOKEN") or None
    wid = worker_id or f"worker-{os.getpid()}"
    work, temporary = _workspace(workdir)
    # The capability set this worker advertises on every lease (BE-0166), computed once at startup
    # (the Simulator pool is assumed stable per worker); its real devices are re-read per lease.
    caps = _advertised_capabilities(platform, capabilities, capability)
    caps = sorted({*caps, *_command_policy_tokens_or_exit(capability)})
    if machine := _machine_token(machine_id, server_state_dir, capability):
        caps = sorted({*caps, machine})
    from bajutsu.common.backends import current_host_os

    base = _device_reader(caps, capability)
    host = current_host_os()
    devices = _route_reader(base, capability, host)
    # The reader adds these routes back while a device of their kind answers (BE-0518).
    caps = sorted(set(caps) - _device_gated_tokens(_gated_routes(base, capability, host)))
    # After the flags are checked, so a typo'd flag is reported before any AWS client is built.
    _register_environment_or_exit(capability.environment)

    typer.echo(f"bajutsu worker → polling {url}  (Ctrl-C to stop)")
    advertised = _advertised(caps, devices)
    typer.echo(f"  advertising capabilities: {', '.join(advertised) or '(none)'}")
    typer.echo(f"  workspace: {work}")
    from bajutsu.serve.server.one_shot import cancel_on_signals

    # `WorkerCapability` already refuses a local file above one, so only a device cloud gets here.
    if capability.max_job_concurrency > 1:
        typer.echo(f"  job slots: {capability.max_job_concurrency} (maxJobConcurrency)")
        shutdown = _SlotShutdown()
        try:
            with cancel_on_signals(shutdown) as signalled:
                _serve_slots(
                    url=url,
                    auth_token=auth_token,
                    wid=wid,
                    caps=caps,
                    work=work,
                    poll_interval=poll_interval,
                    heartbeat_interval=heartbeat_interval,
                    worker_file=worker_file,
                    slots=capability.max_job_concurrency,
                    shutdown=shutdown,
                    stopped=lambda: signalled() is not None,
                    environment=capability.environment,
                )
                signum = signalled()
        finally:
            if temporary:
                shutil.rmtree(work, ignore_errors=True)
        if signum is not None:
            typer.echo("  stopped; in-flight leases left to lapse")
            raise typer.Exit(128 + signum)
        return

    current = _CurrentJob(pgid_file=work / JOB_PGID_FILE)
    try:
        # A stop signal cancels the leased job the way the control plane's cancel does: gracefully
        # for a run, whose cancelled result is then posted, so the queue records it cancelled
        # rather than reclaiming the lease and running it again (BE-0449). The loop then ends; a
        # second SIGINT ends the job's group at once, as for `--once`.
        with cancel_on_signals(current) as signalled:
            _serve_leases(
                url=url,
                auth_token=auth_token,
                wid=wid,
                caps=caps,
                work=work,
                poll_interval=poll_interval,
                heartbeat_interval=heartbeat_interval,
                worker_file=worker_file,
                current=current,
                stopped=lambda: signalled() is not None,
                environment=capability.environment,
                devices=devices,
            )
            signum = signalled()
    finally:
        if temporary:
            shutil.rmtree(work, ignore_errors=True)
    if signum is not None:
        typer.echo("  stopped")
        raise typer.Exit(128 + signum)


def _serve_leases(
    *,
    url: str,
    auth_token: str | None,
    wid: str,
    caps: list[str],
    work: Path,
    poll_interval: float,
    heartbeat_interval: float,
    worker_file: Path | None,
    current: _CurrentJob,
    stopped: Callable[[], bool],
    environment: str = LOCAL,
    devices: Callable[[], set[str]] | None = None,
) -> None:
    """Lease and run jobs until *stopped* answers True; the worker's poll loop.

    *devices* reads the real-device tokens added to *caps* before each lease (`_device_reader`).
    """
    while not stopped():
        body = _lease(url, auth_token, wid, _advertised(caps, devices), environment)
        if body is None:
            time.sleep(poll_interval)
            continue

        job_id = body["job_id"]
        spec = body["spec"]
        typer.echo(f"  leased job {job_id}")

        # The worker's object I/O is brokered by presigned URLs (BE-0160): the lease already carries
        # signed GET URLs for this run's baselines, and this io asks the control plane for signed PUT
        # URLs when uploading the run tree / authored scenario — so the worker holds no credentials.
        io = PresignedWorkerIO(
            url=url,
            auth_token=auth_token,
            job_id=job_id,
            worker_id=wid,
            baseline_urls=body.get("baseline_urls"),
        )
        relay, lost = _CancelRelay(), threading.Event()
        post = functools.partial(_post_log, url, wid, job_id, auth_token, relay=relay, lost=lost)
        streamer = _LogStreamer(post)
        bus = _TeeLogBus(streamer.add)
        current.attach(relay)
        try:
            result, abandoned, job_work = _run_with_heartbeat(
                spec,
                job_id=job_id,
                work=work,
                bundle_urls=body.get("bundle_urls"),
                override_urls=_override_urls(body),
                batch_run_arn=body.get("batch_run_arn"),
                app_url=body.get("app_url"),
                bus=bus,
                url=url,
                wid=wid,
                auth_token=auth_token,
                heartbeat_interval=heartbeat_interval,
                io=io,
                worker_config=worker_file,
                claim_check=functools.partial(
                    _claim_refusal, body.get("capabilities"), worker_file
                ),
                streamer=streamer,
                secret_env=_lease_secret_env(body),
                cancel=relay,
                lost=lost,
                environment=environment,
            )
        finally:
            current.detach()
        try:
            _finish_job(
                url=url,
                auth_token=auth_token,
                wid=wid,
                job_id=job_id,
                spec=spec,
                outcome=(result, abandoned, job_work),
            )
        finally:
            _discard_batch_workspace(work, job_work)


def _lease(
    url: str, auth_token: str | None, wid: str, caps: list[str], environment: str
) -> dict[str, Any] | None:
    """Ask the control plane for one job; the lease body, or None when there is nothing to run."""
    request = {"worker_id": wid, "capabilities": caps, "environment": environment}
    body = _post_lease(url, auth_token, request)
    if not isinstance(body, dict) or not body.get("spec"):
        return None
    return dict(body)


def _lease_bundle(
    url: str, auth_token: str | None, wid: str, caps: list[str], free: int, environment: str
) -> list[dict[str, Any]]:
    """Ask for up to *free* jobs at once (BE-0484); the lease bodies, empty when there is none.

    The control plane fills them from one `run-set` group, so the slots that run them can share
    that group's uploads.
    """
    request = {
        "worker_id": wid,
        "capabilities": caps,
        "maxJobs": free,
        "environment": environment,
    }
    body = _post_lease(url, auth_token, request)
    if body is None:
        return []
    # A control plane from before BE-0484 ignores `maxJobs` and answers one body. Its job is leased
    # already, so dropping the body would strand the job until its lease lapsed.
    items = body if isinstance(body, list) else [body]
    bodies = [dict(b) for b in items if isinstance(b, dict) and b.get("spec")]
    if len(bodies) != len(items):
        _logger.warning(
            "unexpected lease body, %d item(s) not run: %.200s", len(items) - len(bodies), body
        )
    return bodies


def _post_lease(url: str, auth_token: str | None, request: dict[str, Any]) -> Any:
    """POST a lease request; the decoded body, or None on a refusal, a failure, or an empty queue."""
    try:
        code, body = _post_json(
            f"{url}/api/worker/lease", request, token=auth_token, timeout=_LEASE_TIMEOUT_SECONDS
        )
    except (URLError, OSError) as e:
        _logger.warning("lease request failed: %s", e)
        return None

    # Say why a lease was refused instead of polling on in silence: a rejected credential or a
    # proxy blocking the request looks exactly like an empty queue otherwise.
    if code >= 400:
        # Truncated: a refusal never self-resolves, so this repeats every poll, and a WAF's
        # error page is kilobytes of HTML — one refusal must stay one readable line.
        _logger.warning("lease refused with HTTP %s: %.200s", code, body)
        return None
    return None if code == 204 else body


def _serve_slots(
    *,
    url: str,
    auth_token: str | None,
    wid: str,
    caps: list[str],
    work: Path,
    poll_interval: float,
    heartbeat_interval: float,
    worker_file: Path | None,
    slots: int,
    shutdown: _SlotShutdown,
    stopped: Callable[[], bool],
    environment: str,
) -> None:
    """Lease jobs into at most *slots* concurrent slots until stopped; the slot model (BE-0448).

    A job counts against *slots* from its lease until its result is posted, so a slot that is only
    uploading evidence frees its place, and no lease request goes out while every place is taken.
    Each request asks for every free place, which the control plane fills from one `run-set` group
    when it can (BE-0484). The
    slot's own heartbeat keeps the worker live meanwhile, so its advertised set never changes. Each
    slot runs on a thread of its own, in a workspace no other running or uploading job shares.

    Once *stopped* answers True or *shutdown* is requested, the loop leases nothing more and lets
    every in-flight lease lapse (`_SlotShutdown`). It then waits for the slots to end: those uploading
    finish, and the others leave their runs. A second SIGINT ends the wait at once.
    """
    places = threading.Condition()
    busy = 0
    dirs = _SlotDirs(work)
    groups = _GroupDirs(work)
    threads: list[threading.Thread] = []

    def free() -> None:
        nonlocal busy
        with places:
            busy -= 1
            places.notify_all()

    slot: dict[str, Any] = {
        "dirs": dirs,
        "groups": groups,
        "free": free,
        "shutdown": shutdown,
        "url": url,
        "auth_token": auth_token,
        "wid": wid,
        "heartbeat_interval": heartbeat_interval,
        "worker_file": worker_file,
        "environment": environment,
    }

    try:
        while not (stopped() or shutdown.stopping):
            with places:
                free_slots = slots - busy
                if free_slots <= 0:
                    places.wait(timeout=poll_interval)
                    continue
            # The control plane refuses a larger ask; the slots past it fill on the next poll.
            bodies = _lease_bundle(
                url, auth_token, wid, caps, min(free_slots, MAX_LEASE_JOBS), environment
            )
            if not bodies:
                time.sleep(poll_interval)
                continue
            for body in bodies:
                with places:
                    busy += 1
                thread = threading.Thread(
                    target=_run_slot, kwargs={"body": body, **slot}, daemon=True
                )
                try:
                    thread.start()
                except BaseException:
                    free()  # no slot ever owned the place, so give it back here
                    raise
                threads = [t for t in threads if t.is_alive()] + [thread]
    finally:
        # Whatever ends the loop, an exception included, the leases in flight lapse as on a stop.
        shutdown.request()
        for thread in threads:
            while thread.is_alive() and not shutdown.now:
                thread.join(timeout=0.2)


def _run_slot(
    *,
    body: dict[str, Any],
    dirs: _SlotDirs,
    groups: _GroupDirs,
    free: Callable[[], None],
    shutdown: _SlotShutdown,
    url: str,
    auth_token: str | None,
    wid: str,
    heartbeat_interval: float,
    worker_file: Path | None,
    environment: str,
) -> None:
    """Run one leased job in a slot of its own, and give its place back once its result is posted.

    The slot owns everything the job touches: its workspace directory, log bus, live-log streamer,
    heartbeat, and cancel relay. Its *lost* flag is the one `_SlotShutdown` sets to let the lease
    lapse. The place is freed exactly once, after the result post or, when nothing is posted, at the
    end.
    """
    freed = False

    def post_done() -> None:
        nonlocal freed
        if not freed:
            freed = True
            free()

    # Read inside the try, so a malformed lease body still gives the place back.
    job_id = str(body.get("job_id"))
    slot_work: Path | None = None
    group: _GroupDir | None = None
    lost = threading.Event()
    try:
        spec = dict(body["spec"])
        # The lease names the job's group apart from its spec (BE-0484); the provider shares the
        # job's uploads under them. An override job runs from a tree of its own
        # (`_override_workspace`) whose binary the group's compatibility key does not digest, so it
        # shares neither the group's uploads nor its staging directory.
        if spec.get("overrides") is None:
            spec.update({k: body[k] for k in _SHARE_FIELDS if body.get(k)})
        typer.echo(f"  leased job {job_id}")
        slot_work = dirs.acquire()
        # A job that ships its files stages them with its group's; a bundle's tree already holds
        # every scenario of the target, and only a batch run packages the group's directory.
        if (
            spec.get("group_id")
            and spec.get("materials")
            and spec.get("bundle") is None
            and environment in BATCH_PROVIDERS
        ):
            try:
                group = groups.acquire(str(spec["group_id"]))
            except (OSError, RuntimeError):
                # Staged alone, the job is still correct; it only loses the group's shared package.
                _logger.warning("job %s runs without its group's directory", job_id, exc_info=True)
        io = PresignedWorkerIO(
            url=url,
            auth_token=auth_token,
            job_id=job_id,
            worker_id=wid,
            baseline_urls=body.get("baseline_urls"),
        )
        relay = _CancelRelay()
        post = functools.partial(_post_log, url, wid, job_id, auth_token, relay=relay, lost=lost)
        streamer = _LogStreamer(post)
        shutdown.attach(lost)
        try:
            result, abandoned, job_work = _run_with_heartbeat(
                spec,
                job_id=job_id,
                work=slot_work,
                bundle_urls=body.get("bundle_urls"),
                override_urls=_override_urls(body),
                batch_run_arn=body.get("batch_run_arn"),
                app_url=body.get("app_url"),
                bus=_TeeLogBus(streamer.add),
                url=url,
                wid=wid,
                auth_token=auth_token,
                heartbeat_interval=heartbeat_interval,
                io=io,
                worker_config=worker_file,
                streamer=streamer,
                secret_env=_lease_secret_env(body),
                cancel=relay,
                environment=environment,
                lost=lost,
                claim_check=functools.partial(
                    _claim_refusal, body.get("capabilities"), worker_file
                ),
                group=group,
            )
        finally:
            shutdown.detach(lost)
        _finish_job(
            url=url,
            auth_token=auth_token,
            wid=wid,
            job_id=job_id,
            spec=spec,
            outcome=(result, abandoned, job_work),
            on_posted=post_done,
        )
    except Exception:  # one slot's failure never takes the worker, or its other slots, down
        _logger.exception("slot for job %s failed", job_id)
    finally:
        # First, so a failing cleanup below never leaves the group's directory held.
        if group is not None:
            groups.release(group)
        post_done()
        if slot_work is not None:
            # The slot held this one job, so every cloud-batch tree under it is this job's: removed
            # on every exit, a failed run included, before the directory goes back to the pool.
            shutil.rmtree(slot_work / _BATCH_JOBS_DIR, ignore_errors=True)
            dirs.release(slot_work)


_SHARE_FIELDS = ("group_id", "compat_key")


# Where a slot worker keeps one workspace per slot under its own working directory (BE-0448). The
# numbered directories are reused, so a slot's bundle cache outlives the job that filled it.
_SLOTS_DIR = ".slots"


class _SlotDirs:
    """The workspace directories of a slot worker: each job gets one no other live job holds.

    A directory goes back to the pool only after its job has uploaded its evidence, so a job still
    uploading never shares its tree with the next lease, even though it no longer counts as in flight.
    """

    def __init__(self, work: Path) -> None:
        self._root = work / _SLOTS_DIR
        self._lock = threading.Lock()
        self._free: set[int] = set()
        self._next = 0

    def acquire(self) -> Path:
        """The lowest-numbered free directory, created when it is new."""
        with self._lock:
            if self._free:
                index = min(self._free)
                self._free.discard(index)
            else:
                index = self._next
                self._next += 1
        path = self._root / str(index)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def release(self, path: Path) -> None:
        """Give *path* back to the pool once its job is entirely done."""
        with self._lock:
            self._free.add(int(path.name))


# Where a slot worker stages the files a `run-set` group's jobs ship, one directory per group
# (BE-0484). Kept apart from `.slots`, which each hold one job's run output.
_GROUP_DIRS = ".batch-groups"


class _GroupDir:
    """One group's staging directory, and how many slots hold a job of the group."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.holders = 0


class _GroupDirs:
    """The staging directories of a slot worker, one per `run-set` group whose jobs it holds.

    The jobs of a group that ship their files stage them in one directory, so a package built for one
    job holds the scenarios of the others (BE-0484). The directory lives while a slot holds a job of
    the group, and goes once the last of them is done.
    """

    def __init__(self, work: Path) -> None:
        self._root = work / _GROUP_DIRS
        self._lock = threading.Lock()
        self._held: dict[str, _GroupDir] = {}

    def acquire(self, group_id: str) -> _GroupDir:
        """The group's directory, created empty when no slot holds the group yet."""
        if not _SAFE_SEGMENT.fullmatch(group_id):
            raise RuntimeError(f"job carries a group that cannot name a directory: {group_id!r}")
        with self._lock:
            group = self._held.get(group_id)
            if group is None:
                group = _GroupDir(self._root / group_id)
                # A worker killed outright may have left the directory; its files may be partial.
                shutil.rmtree(group.path, ignore_errors=True)
                group.path.mkdir(parents=True)
                self._held[group_id] = group
            group.holders += 1
        return group

    def release(self, group: _GroupDir) -> None:
        """Let go of *group*, removing its directory once no slot holds it."""
        with self._lock:
            group.holders -= 1
            if group.holders > 0:
                return
            self._held.pop(group.path.name, None)
            shutil.rmtree(group.path, ignore_errors=True)


class _SlotShutdown:
    """What a stop signal does to a slot worker: stop leasing, and let in-flight leases lapse (BE-0448).

    Unlike `_CurrentJob`, it cancels nothing. Each in-flight slot's lease is treated as lost: the
    slot stops its heartbeat and posts nothing, so the lease lapses and the job is re-leased. A run
    whose ARN the server holds keeps running, and a restart or another worker resumes it; a run whose
    ARN the server does not hold yet is stopped, since nobody could resume it. A second SIGINT ends
    the wait for the slots at once (`kill`). It serves `cancel_on_signals` as the child.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._slots: set[threading.Event] = set()
        self._stopping = threading.Event()
        self._now = threading.Event()

    @property
    def stopping(self) -> bool:
        """Whether a stop was requested: the worker leases nothing more."""
        return self._stopping.is_set()

    @property
    def now(self) -> bool:
        """Whether a second SIGINT asked the worker not to wait for its slots."""
        return self._now.is_set()

    def attach(self, lost: threading.Event) -> None:
        """Track a slot's *lost* flag, setting it at once when a stop came first."""
        with self._lock:
            self._slots.add(lost)
            stopping = self.stopping
        if stopping:
            lost.set()

    def detach(self, lost: threading.Event) -> None:
        """Stop tracking a slot whose job has ended."""
        with self._lock:
            self._slots.discard(lost)

    def request(self) -> None:
        """Stop leasing, and let the lease of every in-flight slot lapse."""
        with self._lock:
            self._stopping.set()
            slots = list(self._slots)
        for lost in slots:
            lost.set()

    def pgid(self) -> int | None:
        """No process group: a slot submits to a device cloud and spawns no run of its own."""
        return None

    def spawning(self) -> bool:
        """Never: no child is on its way."""
        return False

    def kill(self) -> None:
        """Stop waiting for the slots."""
        self._now.set()


def _finish_job(
    *,
    url: str,
    auth_token: str | None,
    wid: str,
    job_id: str,
    spec: dict[str, Any],
    outcome: tuple[dict[str, Any] | None, bool, Path],
    on_posted: Callable[[], None] | None = None,
) -> None:
    """Post a run job's result and upload its evidence, or say why neither happens.

    *on_posted* runs right after the result post, before the evidence upload: a slot worker frees
    the job's place there (BE-0448).
    """
    result, abandoned, job_work = outcome
    if abandoned:
        # The control plane reclaimed and likely re-leased this job to another worker; posting a
        # result would race that worker, so drop it (the re-run is the source of truth).
        typer.echo(f"  lease lost for job {job_id}; abandoning")
        return
    if result is None:
        # The bundle fetch hit a transient failure (a reset connection, an expired signature) —
        # logged already, inside `_run_with_heartbeat`. Posting a failure here would turn one
        # network blip into a red run for a scenario that never executed; leaving the lease to
        # lapse instead gives the queue's own reclaim-and-retry a chance to hand the job to
        # another attempt (directive 2: keep worker-side flakiness out of the verdict).
        typer.echo(
            f"  bundle fetch failed transiently for job {job_id}; leaving it to be re-leased"
        )
        return

    if _DECLINED in result:
        _post_decline(url, job_id, wid, result, auth_token)
        return

    run_id = result.get("runId")
    # Evidence goes through presigned URLs the control plane signs (BE-0110): the worker holds no
    # cloud credentials of its own. The URLs are signed against the lease, so they are asked for
    # before the post ends it.
    evidence_urls = (
        _sign_evidence(
            job_work,
            run_id,
            url=url,
            auth_token=auth_token,
            job_id=job_id,
            worker_id=wid,
            evidence_prefix=str(spec.get("evidence_prefix") or ""),
        )
        if run_id
        else {}
    )
    posted = _post_result(url, job_id, wid, result, auth_token)
    if on_posted is not None:
        on_posted()

    # The upload itself runs *after* the result is posted — heartbeats stop once the run returns,
    # so a slow upload must not delay the post and risk the lease being reclaimed. Best-effort and
    # time-bounded: a failure or stall warns and never affects the run.
    if run_id:
        _upload_evidence(job_work, run_id, urls=evidence_urls)

    # Say which way it went: a run that died on its first line ("No module named bajutsu")
    # otherwise looked exactly like a pass from this console.
    ending = "cancelled" if result.get("cancelled") else "ok" if result.get("ok") else "FAILED"
    note = "" if posted else "; result NOT delivered, the lease will lapse"
    typer.echo(f"  completed job {job_id} ({ending}){note}")


# The prefix of a temporary workspace, and the file in it naming the process that owns it: a
# workspace whose owner is gone is left over from a worker killed outright, and the next worker
# removes it (BE-0449). `scripts/serve.sh` writes the same file into the workspace it hands over.
WORKSPACE_PREFIX = "bajutsu-worker-"
OWNER_PID_FILE = ".owner-pid"
# The file in the workspace naming the process group of the job running now, so a supervisor that
# must kill this worker outright (`scripts/serve.sh` past its wait) can end the run as well; the
# run lives in a session of its own and would otherwise outlive the worker.
JOB_PGID_FILE = ".job-pgid"


def _workspace(workdir: Path | None) -> tuple[Path, bool]:
    """The directory leased jobs run in, and whether it is a temporary one to remove at exit.

    Not the current directory: a worker started in a project would otherwise extract bundles into
    it, and upload a run tree it wrote there onto the same files (BE-0449). A temporary one records
    this process as its owner, after workspaces whose owners are gone are swept.
    """
    if workdir is not None:
        workdir.mkdir(parents=True, exist_ok=True)
        return workdir.resolve(), False
    root = Path(tempfile.gettempdir())
    _sweep_stale_workspaces(root)
    work = Path(tempfile.mkdtemp(prefix=WORKSPACE_PREFIX, dir=root))
    (work / OWNER_PID_FILE).write_text(f"{os.getpid()}\n", encoding="utf-8")
    return work, True


def _sweep_stale_workspaces(root: Path) -> None:
    """Remove the temporary workspaces under *root* whose owning process has exited.

    Only a real directory of this account, named with `WORKSPACE_PREFIX`, whose owner file names
    one or more processes (one per line) that have all exited, is removed. Anything else is left
    alone, a workspace with no owner file included, since nothing says it is abandoned. Skipped on
    Windows, where `os.kill(pid, 0)` sends a console control event rather than probing.
    """
    if os.name == "nt":
        return
    uid = os.getuid()
    for path in root.glob(f"{WORKSPACE_PREFIX}*"):
        try:
            if path.is_symlink() or not path.is_dir() or path.stat().st_uid != uid:
                continue
            text = (path / OWNER_PID_FILE).read_text(encoding="utf-8")
            pids = [int(line) for line in text.split() if line]
        except (OSError, ValueError):
            continue
        if pids and not any(_process_alive(pid) for pid in pids):
            shutil.rmtree(path, ignore_errors=True)


def _group_alive(pgid: int) -> bool:
    """Whether the process group *pgid* still has a member (POSIX; assumed alive elsewhere)."""
    if os.name == "nt":
        return True
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _process_alive(pid: int) -> bool:
    """Whether a process with *pid* exists (one of another account counts as alive)."""
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


class _CurrentJob:
    """The job a stop signal cancels: the one leased now, or the next one the moment it is leased.

    The signal handlers of `cancel_on_signals` call into it from their helper threads, while the
    poll loop attaches and detaches each job's relay, so a lock orders the two.
    """

    def __init__(self, pgid_file: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._relay: _CancelRelay | None = None
        self._stopping = False
        self._pgid_file = pgid_file

    def attach(self, relay: _CancelRelay) -> None:
        """Make *relay* the job a signal cancels, cancelling it at once when a stop came first.

        With a *pgid_file*, a helper thread records the job's process group there once its child
        exists, and keeps it current while the job runs.
        """
        with self._lock:
            self._relay = relay
            stopping = self._stopping
        if self._pgid_file is not None:
            threading.Thread(target=self._record_pgid, args=(relay,), daemon=True).start()
        if stopping:
            relay.request()

    def detach(self) -> None:
        """Forget the finished job's relay, and its recorded process group."""
        with self._lock:
            self._relay = None
            if self._pgid_file is not None:
                self._pgid_file.unlink(missing_ok=True)

    def _record_pgid(self, relay: _CancelRelay) -> None:
        recorded: int | None = None
        while True:
            pgid = relay.pgid()
            with self._lock:
                if self._relay is not relay:
                    return
                # The child has gone; drop its group once nothing is left in it, so a supervisor
                # never kills a group number the system may hand to another.
                if (
                    pgid is None
                    and recorded is not None
                    and self._pgid_file is not None
                    and not _group_alive(recorded)
                ):
                    self._pgid_file.unlink(missing_ok=True)
                    recorded = None
                if pgid is not None and pgid != recorded and self._pgid_file is not None:
                    staging = self._pgid_file.with_suffix(".tmp")
                    staging.write_text(f"{pgid}\n", encoding="utf-8")
                    staging.replace(self._pgid_file)
                    recorded = pgid
            time.sleep(0.2)

    def request(self) -> None:
        """Cancel the current job gracefully, and every job leased after it."""
        with self._lock:
            self._stopping = True
            relay = self._relay
        if relay is not None:
            relay.request()

    def pgid(self) -> int | None:
        """The current job's process group, for job control."""
        with self._lock:
            relay = self._relay
        return None if relay is None else relay.pgid()

    def spawning(self) -> bool:
        """Whether the current job's child is still on its way."""
        with self._lock:
            relay = self._relay
        return relay is not None and relay.spawning()

    def kill(self) -> None:
        """End the current job's group at once."""
        with self._lock:
            relay = self._relay
        if relay is not None:
            relay.kill()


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


def _run_once(path: Path, worker_file: Path | None, environment: str = LOCAL) -> int:
    """Execute the one job spec in *path* without a server; the exit code for the caller (BE-0449).

    A spec that cannot run without a server is refused before anything runs, with exit 2 like any
    other usage error. Under a device-cloud
    *environment* the spec must be that provider's batch, submitted with no ARN stored (BE-0448).
    """
    from bajutsu.serve.server import one_shot

    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise typer.BadParameter(f"cannot read the job spec: {e}", param_hint="--once") from None
    spec = resolve_run_intent(spec, environment)
    if (reason := one_shot.refusal(spec, Path.cwd(), environment=environment)) is not None:
        raise typer.BadParameter(reason, param_hint="--once")
    try:
        return one_shot.run_spec_once(spec, worker_config=worker_file, environment=environment)
    except (
        ValueError
    ) as e:  # a spec the run could still not take, e.g. a run argv with no flag slot
        raise typer.BadParameter(str(e), param_hint="--once") from None


class _LogStreamer:
    """Posts a leased job's log lines to the control plane in batches while it runs (BE-0449).

    Best-effort by design: the uploaded ``console.log`` is the durable copy, so nothing here can
    fail or hold up the job. A batch that fails with a 5xx stays queued, within the pending cap, for
    the next flush. A post with no answer (or a gateway timeout) is not sent again, because the
    route is not idempotent. Lines the streamer gives up on are counted, and a later post says how
    many. A 409 means the lease is gone, as on the heartbeat: `lost` turns True and no further line
    is sent. A control plane older than the log route (404 / 405, or 401 from a gate that does not
    know it) turns the streamer off for the rest of the job. *post* is called with one batch and a
    ``timeout`` in seconds, and returns the HTTP status, or None when the request did not complete.
    *clock* bounds the final flush, *sleep* paces its retries, and both are injectable for tests.
    """

    def __init__(
        self,
        post: Callable[..., int | None],
        *,
        clock: Callable[[], float] = time.monotonic,
        max_pending: int = _LOG_MAX_PENDING,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._post = post
        self._sleep = sleep
        self._clock = clock
        self._max_pending = max_pending
        # One masker for the whole job, so a private key block spanning two lines (or two batches)
        # stays masked to its END line.
        self._masker = LineCredentialMasker()
        self._lock = threading.Lock()  # guards `_pending`, the counts, and the masker
        # Held for a whole flush, so the timed flusher and the final flush never interleave
        # batches and the server receives lines in the order the run printed them.
        self._flushing = threading.Lock()
        self._pending: list[str] = []
        self._dropped = 0  # lines discarded because the control plane fell behind
        self._omitted = 0  # lines given up on that the live log has not been told about
        self._lost = threading.Event()
        self._disabled = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def lost(self) -> bool:
        """Whether the log route answered 409: the lease is no longer this worker's."""
        return self._lost.is_set()

    @property
    def dropped(self) -> int:
        """How many lines were discarded because more than the pending cap waited to post."""
        with self._lock:
            return self._dropped

    def add(self, line: str) -> None:
        """Queue one line for the next flush, masked and cut to the server's line length."""
        if self._lost.is_set() or self._disabled.is_set():
            return
        with self._lock:
            self._pending.append(self._masker.mask(line)[:WORKER_LOG_MAX_LINE_CHARS])
            self._trim()

    def _trim(self) -> None:
        """Cut the queue to its cap; the caller holds `_lock`."""
        overflow = len(self._pending) - self._max_pending
        if overflow > 0:
            # Keep the newest lines: a live console is about what the run does now.
            del self._pending[:overflow]
            self._dropped += overflow
            self._omitted += overflow

    def _requeue(self, lines: list[str]) -> None:
        """Put unsent *lines* back ahead of what arrived since, to post in the order printed."""
        with self._lock:
            self._pending[:0] = lines
            self._trim()

    def flush(self, *, deadline: float | None = None) -> None:
        """Post every queued line, in batches the server accepts, until *deadline* on the clock.

        A post refused for what it holds counts its lines as omitted and the flush carries on.
        Without a deadline a 5xx or an unanswered post ends the flush, and the next one carries
        on. With one, an unanswered post (a 504 or 524 too) is not resent, any other 5xx is
        retried until the deadline, and what is then left is reported as omitted.
        """
        with self._flushing:
            with self._lock:
                batch, self._pending = self._pending, []
            self._report_omitted(deadline)
            start = 0
            while start < len(batch):
                if self._lost.is_set() or self._disabled.is_set():
                    return
                if deadline is None and self._stop.is_set():
                    # A background flush yields to `stop`: the rest goes back to the front of the
                    # queue for the final flush, which posts it within its own budget, so `stop`
                    # never waits on a long backlog here.
                    self._requeue(batch[start:])
                    return
                if deadline is not None and self._clock() >= deadline:
                    _logger.warning(
                        "log flush ran out of time; dropping %d lines", len(batch) - start
                    )
                    with self._lock:
                        self._omitted += len(batch) - start
                    break
                end = _post_end(batch, start)
                code = self._send(batch[start:end], deadline)
                if code is not None and code >= 500 and code not in _LOG_ANSWER_LOST:
                    if deadline is None:
                        self._requeue(batch[start:])
                        return
                    self._sleep(min(_LOG_RETRY_DELAY, max(0.0, deadline - self._clock())))
                    continue
                if code != 200 and code != 409 and code not in _LOG_ROUTE_ABSENT:
                    # Refused for what it holds, or unanswered and perhaps already published:
                    # either way it is not sent again.
                    with self._lock:
                        self._omitted += end - start
                    if deadline is None and (code is None or code in _LOG_ANSWER_LOST):
                        # Keep the backlog for a control plane that answers.
                        self._requeue(batch[end:])
                        return
                start = end
            if deadline is not None:
                self._report_omitted(deadline)

    def _send(self, lines: list[str], deadline: float | None) -> int | None:
        """Post one batch, acting on the answers that end the stream."""
        timeout = _LOG_POST_TIMEOUT
        if deadline is not None:
            # The final flush's posts share its budget: the lease is no longer renewed by then.
            timeout = min(timeout, max(_LOG_MIN_POST_TIMEOUT, deadline - self._clock()))
        code = self._post(lines, timeout=timeout)
        if code == 409:
            self._lost.set()
        elif code in _LOG_ROUTE_ABSENT:
            _logger.warning(
                "the control plane has no worker log route (HTTP %s); "
                "streaming the live log is off for this job",
                code,
            )
            self._disabled.set()
        return code

    def _report_omitted(self, deadline: float | None) -> None:
        """Tell the live log how many lines it is missing; the count stays until a post lands."""
        with self._lock:
            count = self._omitted
        if not count or self._lost.is_set() or self._disabled.is_set():
            return
        if self._send([f"[{count} lines omitted from the live log]"], deadline) == 200:
            with self._lock:
                self._omitted -= count

    def start(self, interval: float) -> None:
        """Flush every *interval* seconds on a background thread until `stop`."""
        self._thread = threading.Thread(target=self._run, args=(interval,), daemon=True)
        self._thread.start()

    def stop(self, *, flush: bool, budget: float = _LOG_FINAL_FLUSH_BUDGET) -> None:
        """End the background flushes, then post what is still queued when *flush* is True.

        A post already in flight finishes first; the final flush then spends about *budget*
        seconds, plus at most `_LOG_MIN_POST_TIMEOUT` for each post started as it runs out.
        """
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        if flush:
            self.flush(deadline=self._clock() + budget)
        if self.dropped:
            _logger.warning("the live log dropped %d lines it could not post in time", self.dropped)

    def _run(self, interval: float) -> None:
        quiet = 0.0
        while not self._stop.wait(interval):
            with self._lock:
                waiting = bool(self._pending)
            self.flush()
            quiet = 0.0 if waiting else quiet + interval
            if quiet >= _LOG_IDLE_POLL and not (self._lost.is_set() or self._disabled.is_set()):
                quiet = 0.0
                self._send([], None)


def _post_end(batch: list[str], start: int) -> int:
    """Where the post beginning at *start* ends: within the server's line count and body size.

    Sized the way `_post_json` encodes the lines, so a batch heavy in escaped characters is split
    before the server would refuse its body. A post always carries at least one line, and one line
    cut to `WORKER_LOG_MAX_LINE_CHARS` always fits.
    """
    end = min(len(batch), start + WORKER_LOG_MAX_LINES)
    size = 0
    for i in range(start, end):
        size += len(json.dumps(batch[i])) + 2  # the quoted line and its ", " separator
        if size > WORKER_LOG_BATCH_BYTES and i > start:
            return i
    return end


class _TeeLogBus(InMemoryLogBus):
    """The worker's log buffer, which also hands each line to the live stream (BE-0449).

    The buffer still becomes ``console.log`` after the run, unchanged. A handoff request line
    (BE-0179) stays out of the live log: it goes to *on_request* instead, the handoff relay that
    carries it to the page on a route of its own and brings the person's answer back (unit 8).
    """

    def __init__(self, on_line: Callable[[str], None]) -> None:
        super().__init__()
        self._on_line = on_line
        # Set by `_run_with_heartbeat` once the job's handoff relay exists; until then, and for a
        # job with no relay, a request line is dropped.
        self.on_request: Callable[[str], None] | None = None
        # The relay of a supervised run's step hashes (BE-0581): a chain line goes there and nowhere
        # else, so it neither reaches the live log nor fills `console.log`.
        self.on_chain: Callable[[str], None] | None = None

    def publish(self, job_id: str, line: str) -> None:
        if self._relay_chain(line):
            return
        super().publish(job_id, line)
        self._tee([line])

    def publish_many(self, job_id: str, lines: list[str]) -> None:
        lines = [line for line in lines if not self._relay_chain(line)]
        super().publish_many(job_id, lines)
        self._tee(lines)

    def _relay_chain(self, line: str) -> bool:
        """Hand a step-hash line to the chain relay; whether *line* was one (BE-0581)."""
        if not line.startswith(CHAIN_LINE_PREFIX):
            return False
        if self.on_chain is not None:
            self.on_chain(line)
        return True

    def _tee(self, lines: list[str]) -> None:
        for line in lines:
            if not line.startswith(REQUEST_LINE_PREFIX):
                self._on_line(line)
            elif self.on_request is not None:
                self.on_request(line)


def _post_relay(
    url: str,
    wid: str,
    job_id: str,
    auth_token: str | None,
    path: str,
    body: dict[str, Any],
    *,
    timeout: float = _LOG_POST_TIMEOUT,
) -> tuple[int | None, Any]:
    """Post one relay request for the job (BE-0449 unit 8); ``(None, None)`` when it failed.

    The relays are best effort, like the live log: a failure is logged and never reaches the job.
    """
    try:
        return _post_json(
            f"{url}{path}",
            {"worker_id": wid, "job_id": job_id, **body},
            token=auth_token,
            timeout=timeout,
        )
    except Exception as e:  # noqa: BLE001  # a relay post must never reach the job, whatever went wrong
        _logger.warning("relay post %s failed for job %s: %s", path, job_id, e)
        return None, None


def _post_log(
    url: str,
    wid: str,
    job_id: str,
    auth_token: str | None,
    lines: list[str],
    *,
    timeout: float = _LOG_POST_TIMEOUT,
    relay: _CancelRelay | None = None,
    lost: threading.Event | None = None,
) -> int | None:
    """Post one batch of log lines; the HTTP status, or None when the post failed (logged).

    A reply carrying ``cancel`` cancels the run through *relay*, and a 409 sets *lost* first.
    """
    try:
        code, body = _post_json(
            f"{url}/api/worker/log",
            {"worker_id": wid, "job_id": job_id, "lines": lines},
            token=auth_token,
            timeout=timeout,
        )
    except Exception as e:  # noqa: BLE001  # a live-log post must never reach the job, whatever went wrong
        _logger.warning("log post failed for job %s; dropping %d lines: %s", job_id, len(lines), e)
        return None
    if code not in (200, 409):
        _logger.warning("log post for job %s answered HTTP %s; dropping it", job_id, code)
    if code == 409:
        _abandon_run(relay, lost)
    elif relay is not None and isinstance(body, dict) and body.get("cancel") is True:
        relay.request()
    return code


def _abandon_run(relay: _CancelRelay | None, lost: threading.Event | None) -> None:
    """Stop a run whose lease another worker may now hold; its result is dropped."""
    # *lost* first: a cloud-batch poll seeing both leaves the remote run to the new holder.
    if lost is not None:
        lost.set()
    if relay is not None:
        relay.request()


def _run_with_heartbeat(
    spec: dict[str, Any],
    *,
    job_id: str,
    work: Path,
    bundle_urls: Any,
    bus: InMemoryLogBus,
    url: str,
    wid: str,
    auth_token: str | None,
    heartbeat_interval: float,
    io: WorkerIO | None = None,
    override_urls: dict[str, str] | None = None,
    worker_config: Path | None = None,
    streamer: _LogStreamer | None = None,
    log_flush_interval: float = DEFAULT_LOG_FLUSH_INTERVAL,
    secret_env: dict[str, str] | None = None,
    cancel: _CancelRelay | None = None,
    environment: str = LOCAL,
    batch_run_arn: Any = None,
    app_url: Any = None,
    lost: threading.Event | None = None,
    claim_check: Callable[[], str | None] | None = None,
    group: _GroupDir | None = None,
) -> tuple[dict[str, Any] | None, bool, Path]:
    """Run the job on a background thread while heart-beating its lease from this one.

    The bundle fetch (`_workspace_or_failure`) runs on this same thread, ahead of `execute_job_spec`,
    so the heartbeat covers it too. It is the single largest transfer in the whole job — an app
    binary, up to the 1 GiB on-the-wire upload cap — and it used to run *before* this function
    was even called, with nothing renewing the lease while it downloaded; a fetch slower than the
    lease timeout tripped a reclaim this worker never noticed, and ran the job anyway alongside
    whichever worker won the re-lease. Object I/O (baseline download, run-tree/scenario upload) runs
    here too through *io*, for the same reason.

    Returns ``(result, abandoned, job_work)``. *abandoned* is True when the control plane reclaimed
    the lease mid-run (HTTP 409): another worker now owns the job, and *result* should be dropped.
    A `None` *result* means the bundle fetch failed transiently (already logged): nothing to post,
    and the lease is left to lapse rather than reported as a failed job (directive 2 — a network
    blip must not surface as a red run for a scenario that never executed). *job_work* is *work*
    itself for a job that ships no bundle, or meaningless alongside a `None` result.

    A reclaim seen while the fetch is still running must stop the run from ever starting, not merely
    get dropped once it finishes: without *lost*, the run thread would walk straight from a finished
    fetch into `execute_job_spec` — installing the app and driving the device beside whichever worker
    won the re-lease — and only discard the result afterward. The fetch is the one point past which
    nothing has touched the device yet, so returning early there costs nothing.

    With a *streamer*, a flusher thread posts the job's log lines every *log_flush_interval*
    seconds, and one last flush runs after the job, before this returns, so every line is on the
    server ahead of the result. A 409 on the log route abandons the job like a 409 on the heartbeat.

    *secret_env* is the org's stored secrets from the lease (BE-0449); it reaches the job's child
    environment alone and is never logged. *cancel* is the relay a stop signal cancels the job
    through, as the heartbeat's cancel does; a fresh one when the caller has none. A job that does
    not belong to this worker's *environment* (BE-0448) fails before anything is fetched.

    A cloud-batch job stores its run's ARN through the server (`_LeaseCheckpoint`), resumes the run
    *batch_run_arn* names when the lease carries one, and has its application fetched from *app_url*
    when the job names a stored one (BE-0448). The same *lost* flag that keeps a run from starting
    tells its poll to leave the run to the worker that holds the job now. A slot worker passes its
    own *lost*, which its shutdown sets to let the lease lapse; a fresh one when the caller has none.

    *claim_check* re-checks the job's route tokens against this worker's environment now (BE-0467);
    a job it refuses fails before anything is fetched or any device leased.

    With a *group*, the job's files are staged in the group's directory, which the provider packages,
    while the run lands in the job's own workspace (BE-0484).
    """
    spec = resolve_run_intent(spec, environment)
    holder: dict[str, Any] = {"work": work}
    lost = lost if lost is not None else threading.Event()
    cancel = cancel if cancel is not None else _CancelRelay()
    # The live relays of `record` and `crawl` (BE-0449 unit 8). Both are bound to the job once it
    # exists and stay idle for every other kind.
    relay_post = functools.partial(_post_relay, url, wid, job_id, auth_token)
    handoff = HandoffRelay(relay_post, cancel=cancel)
    artifacts = ArtifactStreamer(relay_post)
    chain = ChainRelay(relay_post)
    if isinstance(bus, _TeeLogBus):
        bus.on_request = handoff.offer
        bus.on_chain = chain.offer

    def on_job(job: Job) -> None:
        cancel.bind(job)
        handoff.bind(job)
        artifacts.bind(job, holder["work"])

    checkpoint = (
        _LeaseCheckpoint(
            url=url,
            auth_token=auth_token,
            wid=wid,
            job_id=job_id,
            stored=batch_run_arn if isinstance(batch_run_arn, str) and batch_run_arn else None,
            lost=lost,
            cancelled=lambda: cancel.requested,
        )
        if spec.get("batch") is not None
        else None
    )

    def _run() -> None:
        reason = environment_refusal(spec, environment)
        if reason is None and claim_check is not None:
            reason = claim_check()
        if reason is not None:
            holder["result"] = {"ok": False, "error": reason}
            return
        try:
            job_work, failure = _workspace_or_failure(
                work, spec, bundle_urls, override_urls, app_url=app_url, group=group
            )
        except _TransientFetch as e:
            _logger.warning(
                "bundle fetch failed for job %s; leaving the lease to lapse: %s", job_id, e
            )
            holder["transient"] = True
            return
        holder["work"] = job_work
        if failure is not None:
            holder["result"] = failure
            return
        if lost.is_set():  # the lease is already gone — never start the run
            return
        if cancel.requested:  # cancelled during the fetch — nothing has touched the device yet
            holder["result"] = cancelled_job_result(job_id)
            return
        # Borrowed on this heart-beaten thread and after the fetch, so the claim stays renewed
        # while a broker is slow and no device sits idle through a download (BE-0511).
        devices = (
            JobDevices(
                worker_file=worker_config,
                cwd=job_work,
                stop=lambda: lost.is_set() or cancel.requested,
                log=functools.partial(bus.publish, job_id),
            )
            if environment == LEASED
            else None
        )
        execute = functools.partial(
            execute_job_spec,
            spec,
            popen=subprocess.Popen,
            simctl=simctl.real_run,
            cwd=job_work,
            bus=bus,
            io=io,
            worker_config=worker_config,
            on_job=on_job,
            secret_env=secret_env,
            batch_checkpoint=checkpoint,
            lease_lost=lost,
            batch_dir=group.path if group is not None else None,
            before_upload=functools.partial(_finish_job_log, job_work, bus, devices),
        )
        holder["result"] = _job_result(
            execute,
            devices,
            job_id=job_id,
            environment=environment,
            cancel=cancel,
            log=functools.partial(bus.publish, job_id),
        )

    runner = threading.Thread(target=_run, daemon=True)
    runner.start()
    artifacts.start(log_flush_interval)
    chain.start(log_flush_interval)
    try:
        abandoned = _beat_and_stream(
            runner,
            beat=lambda: _heartbeat(url, wid, job_id, auth_token, heartbeat_interval, cancel, lost),
            interval=heartbeat_interval,
            lost=lost,
            streamer=streamer,
            log_flush_interval=log_flush_interval,
        )
    finally:
        handoff.stop()
        # The last snapshot goes out ahead of the result, which closes the job's event stream.
        artifacts.stop(final=not lost.is_set())
        # Before the result, so serve holds every hash the run reported when it compares them.
        chain.stop(final=not lost.is_set())

    if holder.get("transient"):
        return None, abandoned, holder["work"]
    result = holder.get("result", {"ok": False, "error": "worker produced no result"})
    return result, abandoned, holder["work"]


def _finish_job_log(work: Path, bus: InMemoryLogBus, devices: JobDevices | None, job: Job) -> None:
    """Complete the job's log before the run tree uploads: console.log travels with it and is the
    durable copy the server's log stream falls back to (BE-0449)."""
    if devices is not None:
        devices.report_problems()
    _write_job_console_log(work, bus, job)


def _job_result(
    execute: Callable[..., Job],
    devices: JobDevices | None,
    *,
    job_id: str,
    environment: str,
    cancel: _CancelRelay,
    log: Callable[[str], None],
) -> dict[str, Any]:
    """Run the job and say how it ended, holding a `leased` worker's *devices* only while it runs."""
    try:
        job = execute(prepare=devices.prepare if devices is not None else None)
        result = job.view()
        result.pop("lines", None)
        # A job `prepare` stopped never started: a cancel records it cancelled, and a lost lease
        # drops the result.
        if devices is not None and job.exit_code is None and cancel.requested:
            result = cancelled_job_result(job_id)
    except LeaseDeclinedError as e:
        # Into the job's live log, so a waiting job says what it waits for; never into a verdict.
        log(f"waiting for a device: {e}")
        return {_DECLINED: str(e), "environment": environment}
    except Exception as e:  # a worker keeps running past one job's failure
        _logger.exception("job %s failed", job_id)
        return {"ok": False, "error": str(e)}
    else:
        return result
    finally:
        if devices is not None:
            devices.release()


def _beat_and_stream(
    runner: threading.Thread,
    *,
    beat: Callable[[], int | None],
    interval: float,
    lost: threading.Event,
    streamer: _LogStreamer | None,
    log_flush_interval: float,
) -> bool:
    """`_beat_until_done`, with the live log flushed alongside; True when the lease was lost.

    The streamer is stopped whatever happens, so its thread never outlives the job. Its tail is
    posted here, before the caller posts the result, so the result route closes a stream that
    already holds every line; a heartbeat loop that raised or lost the lease posts no tail.
    """
    if streamer is None:
        return _beat_until_done(runner, beat=beat, interval=interval, lost=lost, streamer=None)
    abandoned: bool | None = None
    streamer.start(log_flush_interval)
    try:
        abandoned = _beat_until_done(
            runner, beat=beat, interval=interval, lost=lost, streamer=streamer
        )
    finally:
        streamer.stop(flush=abandoned is False)
    return abandoned or streamer.lost


def _beat_until_done(
    runner: threading.Thread,
    *,
    beat: Callable[[], int | None],
    interval: float,
    lost: threading.Event,
    streamer: _LogStreamer | None,
) -> bool:
    """Heartbeat every *interval* until *runner* ends; True when the lease was lost on the way.

    A 409 from the heartbeat or from the log route both mean another worker may now own the job.
    So does *lost* set from outside, by a slot worker's shutdown: the lease is left to lapse.
    """
    while runner.is_alive():
        runner.join(timeout=interval)
        if not runner.is_alive():
            return lost.is_set()
        if lost.is_set() or beat() == 409 or (streamer is not None and streamer.lost):
            lost.set()  # seen in time, this stops _run before it ever calls execute_job_spec
            runner.join()  # wait it out so this worker never runs two jobs at once
            return True
    # Reached when *runner* had already ended at the first check: a shutdown that set *lost* first
    # still leaves the lease to lapse, the same answer as the exit inside the loop.
    return lost.is_set()


def _heartbeat(
    url: str,
    wid: str,
    job_id: str,
    auth_token: str | None,
    interval: float,
    cancel: _CancelRelay,
    lost: threading.Event,
) -> int | None:
    """Renew the lease once; the HTTP status, or None on a transport failure (logged), which the
    loop rides out until the next beat.

    A reply carrying ``cancel`` stops the run through *cancel*, which still reports a cancelled
    result. A 409 sets *lost* as well: the lease is another worker's now, so the run stops and its
    result is dropped rather than posted.
    """
    try:
        code, beat = _post_json(
            f"{url}/api/worker/heartbeat",
            {"worker_id": wid, "job_id": job_id},
            token=auth_token,
            # Bounded by one interval: without a timeout a stalled connection blocks the loop
            # indefinitely and the lease lapses anyway — the failure the loop exists to prevent,
            # arriving through the renewal path itself.
            timeout=interval,
        )
    except (URLError, OSError) as e:
        _logger.warning("heartbeat failed for job %s: %s", job_id, e)
        return None
    if code == 200 and isinstance(beat, dict) and beat.get("cancel") is True:
        # The loop keeps heart-beating afterwards: the row stays leased while a `run` winds down
        # gracefully, and only this worker's cancelled result finishes it (BE-0449).
        cancel.request()
    elif code == 409:
        _abandon_run(cancel, lost)
    return code


def _write_job_console_log(work: Path, bus: InMemoryLogBus, job: Job) -> None:
    """`_write_console_log` for a finished job, when it produced a run.

    The file goes into the runs directory the run wrote, which is the workspace's for a job that
    shipped its files, and the server's own for a local start's run that names it by path (BE-0449),
    where the server reads it without an upload.
    """
    if job.run_id:
        runs = _runs_dir_of(job.cmd, job.cwd or work)
        _write_run_console_log(runs / job.run_id, bus, job.id)


def _write_console_log(work: Path, run_id: str, bus: InMemoryLogBus, job_id: str) -> None:
    """Write the job's buffered log to runs/<run_id>/console.log under *work* for upload."""
    _write_run_console_log(work / DEFAULT_RUNS_DIR / run_id, bus, job_id)


def _write_run_console_log(run_dir: Path, bus: InMemoryLogBus, job_id: str) -> None:
    """Write the job's buffered log to *run_dir*/console.log.

    The log is whatever the run printed, so it goes through the sink like every other run artifact
    (BE-0331). The redactor is inert here and only the sink's pattern backstop, which needs no
    configuration, reaches this text; the run masks its own `${secrets.X}` values as it prints them.
    """
    if not run_dir.is_dir():
        return
    lines = list(bus.stream(job_id, timeout=0.0))
    if not lines:
        return
    RunArtifactWriter(run_dir, Redactor(None)).write_text(
        "console.log",
        # The bus carries lines without their newline (`jobs.py` strips it), and a viewer that
        # missed the live stream replays this file line by line.
        "".join(line if line.endswith("\n") else f"{line}\n" for line in lines if line is not None),
    )


def _evidence_files(run_dir: Path) -> list[str]:
    """Relative POSIX paths of every real file under *run_dir* (the keys an upload endpoint signs).

    Shared by the artifact and evidence uploads. Symlinks and non-files are skipped, and each
    resolved path must stay under the run dir, so nothing outside the tree is offered for upload.
    """
    base = run_dir.resolve()
    files: list[str] = []
    for path in sorted(run_dir.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        resolved = path.resolve()
        if not resolved.is_relative_to(base):
            continue
        files.append(resolved.relative_to(base).as_posix())
    return files


class _UploadRedirectedError(URLError):
    """The object store answered a presigned PUT with a redirect.

    Its own type so `_put_tree_files` can log the reason on the best-effort path: this message is
    built without either URL's query, while another upload error's text may quote the signed URL.
    """


class _RefuseUploadRedirect(HTTPRedirectHandler):
    """Fail a presigned PUT that is answered with a redirect, naming the cause and the target.

    The stdlib follows no redirected PUT; left alone it raises a bare `HTTPError` with the redirect's
    status, which reads like a rejection by the store. Replaying the PUT at the target is not done
    either: the signature binds the host and region the server signed for, so a store that redirects
    (a bucket addressed through the wrong endpoint or region) would reject the replay, and the fix
    is in the server's storage settings, not in the worker.
    """

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        del fp, msg, headers  # the stdlib calls this positionally with the full signature
        raise _UploadRedirectedError(
            f"the object store answered the presigned upload to {_without_query(req.full_url)} "
            f"with a redirect ({code}) to {_without_query(newurl)}; refusing to follow it — the server's "
            "object-store endpoint or region likely does not match the bucket"
        )


# Built once: an opener carries no per-request state.
_put_opener = build_opener(_RefuseUploadRedirect)


def _put_file(url: str, path: Path, content_type: str, *, timeout: float | None = None) -> None:
    """Upload one file to a presigned PUT *url*, streaming it from disk.

    The Content-Type must match what the control plane signed into the URL (the presigned signature
    covers it), so send the same value. *timeout* bounds a stalled connection. The file is streamed
    (``http.client`` reads the open handle in blocks) with an explicit Content-Length, so a large run
    artifact like a video never loads wholly into memory. A redirect is refused with an error that
    names its target (`_RefuseUploadRedirect`).
    """
    headers = {"Content-Length": str(path.stat().st_size), "User-Agent": _USER_AGENT}
    if content_type:
        headers["Content-Type"] = content_type
    with path.open("rb") as body:
        req = Request(url, data=body, method="PUT", headers=headers)  # noqa: S310
        with _put_opener.open(req, timeout=timeout):
            pass


def _get_file(url: str, dest: Path, *, timeout: float | None = None) -> None:
    """Download a presigned GET *url* into *dest*, streaming it to disk.

    Streamed rather than read whole: a baseline is a small image, but a bundle zip carries a built
    app binary and would otherwise sit in memory in full.
    """
    req = Request(url, method="GET", headers={"User-Agent": _USER_AGENT})  # noqa: S310
    with urlopen(req, timeout=timeout) as r, dest.open("wb") as out:  # noqa: S310
        shutil.copyfileobj(r, out)


def _request_upload_urls(
    url: str,
    endpoint: str,
    body: dict[str, Any],
    auth_token: str | None,
    *,
    timeout: float = _UPLOAD_HTTP_TIMEOUT,
) -> dict[str, Any]:
    """Ask the control plane for a presigned PUT URL per file (BE-0110 evidence, BE-0160 artifacts).

    Returns the ``{rel: url}`` mapping. Raises on a transport/HTTP error or a malformed response, so
    the caller decides whether to swallow it (evidence, uploaded after the verdict) or fail the run
    (artifacts). An empty mapping means the destination isn't configured — nothing to upload.
    """
    code, resp = _post_json(f"{url}{endpoint}", body, token=auth_token, timeout=timeout)
    if code != 200:
        raise RuntimeError(f"{endpoint} returned {code}")
    urls = resp.get("urls")
    if not isinstance(urls, dict):
        raise RuntimeError(f"{endpoint} returned an unexpected response shape")  # noqa: TRY004  # invalid external payload, not a caller type error
    return urls


def _put_tree_files(run_dir: Path, urls: dict[str, Any], *, best_effort: bool) -> int:
    """PUT each ``rel -> presigned url`` file under *run_dir*, returning how many uploaded.

    Each returned key is confined under *run_dir* and required to be a string URL, so a malformed or
    hostile response can't read files outside the tree. With *best_effort* a bad entry or a failed
    PUT is logged and skipped (evidence, already past the verdict); otherwise it raises — a report
    artifact the control plane can't serve must fail the run loudly, not vanish (BE-0160).
    """
    base = run_dir.resolve()
    uploaded = 0
    for rel, put_url in urls.items():
        # Require a string key + URL and confine the key under the run dir, so a malformed or hostile
        # response can neither crash the loop (a non-string key would blow up the path-join) nor read
        # a file outside the tree. Check the types before the join so a bad key hits this guard.
        ok = isinstance(rel, str) and isinstance(put_url, str)
        src = (run_dir / rel).resolve() if ok else base
        if not ok or not src.is_relative_to(base):
            if not best_effort:
                raise RuntimeError(f"unexpected upload entry {rel!r}")
            _logger.warning("skipping unexpected upload entry %r under %s", rel, run_dir)
            continue
        try:
            _put_file(put_url, src, content_type_for(rel), timeout=_UPLOAD_HTTP_TIMEOUT)
        except _UploadRedirectedError as e:
            if not best_effort:
                raise
            _logger.warning("upload failed for %s: %s", rel, e.reason)
        except Exception:
            if not best_effort:
                raise
            _logger.warning("upload failed for %s", rel)
        else:
            uploaded += 1
    return uploaded


def _post_result(
    url: str, job_id: str, worker_id: str, result: dict[str, Any], auth_token: str | None
) -> bool:
    """Post a finished (or unstartable) job's result; True once the control plane accepted it.

    A transport error or 5xx is retried with a bounded backoff, since losing the verdict makes the
    server re-queue a job that already ran. Any other non-200 (a 409 for a lost lease included) is
    terminal, except that a 409 after a try that got no answer counts as delivered: that try most
    likely committed before its reply was lost. Never raises; a failure is logged and the lease is
    left to lapse.
    """
    body = {"job_id": job_id, "result": result, "worker_id": worker_id}
    failure = ""
    unanswered = False
    for attempt in range(_RESULT_ATTEMPTS):
        if attempt:
            time.sleep(_RESULT_RETRY_SECONDS * 2 ** (attempt - 1))
        try:
            code, resp = _post_json(
                f"{url}/api/worker/result",
                body,
                token=auth_token,
                timeout=_RESULT_TIMEOUT_SECONDS,
            )
        except (URLError, OSError) as e:
            failure = str(e)
            unanswered = True
            continue
        if code == 200 or (code == 409 and unanswered):
            return True
        unanswered = False
        failure = f"HTTP {code}: {str(resp)[:200]}"
        if code < 500:
            break
    _logger.warning("result post failed for job %s (%s)", job_id, failure)
    return False


def _post_decline(
    url: str, job_id: str, wid: str, declined: dict[str, Any], auth_token: str | None
) -> None:
    """Give back a job whose devices could not be borrowed (BE-0511).

    A post that keeps failing, a control plane without the route included, leaves the lease to
    lapse, which returns the job to the queue at the cost of a lease attempt.
    """
    reason = str(declined[_DECLINED])
    typer.echo(f"  declined job {job_id}: {reason}")
    request = {
        "worker_id": wid,
        "job_id": job_id,
        "reason": reason,
        "environment": declined["environment"],
    }
    failure = ""
    for attempt in range(_DECLINE_ATTEMPTS):
        if attempt:
            time.sleep(_DECLINE_RETRY_SECONDS)
        try:
            code, body = _post_json(
                f"{url}/api/worker/decline",
                request,
                token=auth_token,
                timeout=_DECLINE_TIMEOUT_SECONDS,
            )
        except (URLError, OSError) as e:
            failure = str(e)
            continue
        # A 409 after a try that got no answer means that try most likely declined the job already.
        if code == 200 or (code == 409 and failure):
            return
        failure = f"HTTP {code}: {body}"
        if code < 500:  # a refusal a retry cannot change, an older server's 404 included
            break
    _logger.warning(
        "could not decline job %s (%s); its lease will lapse, which spends one of its attempts",
        job_id,
        failure,
    )


def _safe_org(org: Any) -> str:
    """*org* reduced to one safe path segment for the bundle cache, or ``default`` when unusable.

    The org travels in the job spec, so it is server-authored — but it becomes a directory name here,
    and a leased spec is still remote input. An allowlist of the characters an org id may hold keeps
    a separator or a `..` out of the path rather than trusting the value's provenance.

    An org id is operator-authored (`orgs:` or the database) and already reaches object-store keys
    unsanitized through `org_prefix`, so a space, a non-ASCII character, or a 70-character id is legal
    upstream — and stripping it down here can't be allowed to collide two such ids onto one directory.
    An id returns as-is only when it is already a safe segment: nothing stripped, at most 64
    characters, and lowercase. Anything else — a stripped character, an over-long id, or any
    uppercase — is disambiguated by a digest of the *raw* value instead, so two ids that would
    otherwise share one segment (`"acme corp"` / `"acmecorp"`, two ids agreeing on their first 64
    characters, or `"Acme"` / `"acme"` on a case-insensitive filesystem, which is the default on a
    macOS worker) never share the mutable tree underneath — the isolation this cache exists to give
    each tenant.

    The digest encodes with ``surrogatepass`` because a lone surrogate survives `json.loads` into a
    `str` that strict UTF-8 refuses: without it this sanitizer would raise, and
    `_workspace_or_failure` would classify that as a permanent failure and post a red run for a
    scenario that never executed. Surrogates are the only strs strict UTF-8 rejects, and the
    error handler is injective over them, so collision resistance is unchanged.
    """
    raw = org if isinstance(org, str) else ""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "", raw).strip(".")
    if cleaned == raw and cleaned == cleaned.lower() and len(cleaned) <= 64:
        return cleaned or "default"
    digest = hashlib.sha256(raw.encode("utf-8", "surrogatepass")).hexdigest()
    return f"{cleaned[:51] or 'org'}-{digest[:12]}"


def _lease_secret_env(lease: dict[str, Any]) -> dict[str, str]:
    """The environment variables the lease relayed from the org's stored secrets (BE-0449).

    Only string names and values are kept, so a malformed lease cannot put anything but text into
    the child's environment. An older control plane sends none, and the job then runs with the
    worker's own environment alone, as before.
    """
    raw = lease.get("secret_env")
    if not isinstance(raw, dict):
        return {}
    # A control plane is trusted to send values, never to rewrite how this worker's own processes
    # load and run, so a variable on the deny list is dropped whoever sent it.
    kept: dict[str, str] = {}
    for k, v in raw.items():
        if not (isinstance(k, str) and k and isinstance(v, str)):
            continue
        if unsafe_env_name(k):
            warn_unsafe_env_name(k, "the lease's secret_env")
            continue
        kept[k] = v
    return kept


def _override_urls(lease: dict[str, Any]) -> dict[str, str]:
    """The lease's signed override GETs (``binary_url`` / ``scenarios_url``), keyed by kind."""
    return {
        kind: url for kind in OVERRIDE_KINDS if isinstance(url := lease.get(f"{kind}_url"), str)
    }


def _workspace_or_failure(
    work: Path,
    spec: dict[str, Any],
    bundle_urls: Any,
    override_urls: dict[str, str] | None = None,
    *,
    app_url: Any = None,
    group: _GroupDir | None = None,
) -> tuple[Path, dict[str, Any] | None]:
    """The workspace to run this job from, or the failed result to post when none can be prepared.

    A job whose bundle cannot be fetched for a reason no worker can ever get past — an invalid
    bundle id, a lease that signed no url, a bundle that fails validation — is reported as failed
    rather than left to crash the poll loop: the control plane would otherwise keep re-leasing a job
    this worker can never start, and the user would wait on a run that never returns a verdict. The
    returned path is meaningless when a failure comes back with it.

    Raises `_TransientFetch` instead when the *download* failed — a reset connection, a stalled
    socket, a body that arrived truncated: another worker, or this one a minute later, would likely
    succeed, so the caller lets the lease lapse rather than turning one network blip into a
    permanent failed job. Everything after the download is deterministic over verified bytes, so it
    keeps the permanent classification.

    With a *group*, the job's materials and application are staged in the group's directory
    (`_stage_in_group`), which the provider packages in place of the returned workspace. That
    workspace still receives the materials `execute_job_spec` writes, and the run's output.
    """
    try:
        base = _bundle_workspace(work, spec, bundle_urls)
        if group is None:
            _place_batch_app(base, spec, app_url)
        else:
            _stage_in_group(group, spec, app_url)
    except _TransientFetch:
        raise
    except Exception as e:
        _logger.exception("could not materialize the job's bundle")
        return work, {"ok": False, "error": f"bundle unavailable: {e}"}
    try:
        return _override_workspace(work, base, spec, override_urls or {}), None
    except _TransientFetch:
        raise
    except Exception as e:
        _logger.exception("could not place the job's artifact overrides")
        return work, {"ok": False, "error": f"artifact override unavailable: {e}"}


def _job_overrides(spec: dict[str, Any]) -> ArtifactOverrides | None:
    """The job's per-job artifact overrides (BE-0431), re-validated, or None when it names none.

    Server-authored, but each sha becomes a directory key and is checked against a download, and a
    leased spec is still remote input.
    """
    raw = spec.get("overrides")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        # The spec's provenance still names the overrides, so running the binding would misreport it.
        raise RuntimeError(f"job carries malformed overrides: {raw!r}")  # noqa: TRY004  # invalid external payload, not a caller type error
    shas = {kind: raw.get(kind) for kind in OVERRIDE_KINDS if raw.get(kind) is not None}
    if not shas:
        return None
    for kind, sha in shas.items():
        if not valid_sha256(sha):
            raise RuntimeError(f"job carries an invalid {kind} override: {sha!r}")
    target = raw.get("target")
    if not isinstance(target, str) or not target:
        raise RuntimeError("job carries artifact overrides but names no target")
    return ArtifactOverrides(target, binary=shas.get("binary"), scenarios=shas.get("scenarios"))


def _override_workspace(work: Path, base: Path, spec: dict[str, Any], urls: dict[str, str]) -> Path:
    """The tree a job carrying artifact overrides runs from, or *base* when it carries none.

    The overrides are placed into a tree of the job's own — a copy of the cached bundle's, or a
    fresh directory for a materials-based job — never into *base*: *base* is shared with every
    later job off the same bundle, or is the worker's own working directory, and an override left
    there would reach the next job with nothing announcing it. The tree is keyed by what it was built
    from, the target, and the overrides' identity, so an identical job reuses it and two jobs that
    differ in any of them never share one. Built aside and renamed into place, so a failed fetch or
    placement leaves nothing a later job could mistake for a finished tree.
    """
    overrides = _job_overrides(spec)
    if overrides is None:
        return base
    bundle = spec.get("bundle")
    raw_materials = spec.get("materials")
    materials: dict[str, str] = raw_materials if isinstance(raw_materials, dict) else {}
    source = (
        bundle["id"]
        if isinstance(bundle, dict)
        # Only the config decides where the overrides land; every other material is re-written into
        # the tree by `execute_job_spec` on each run, so keying on them would re-fetch the binary
        # once per scenario of a single CI fan-out.
        else hashlib.sha256(materials.get("bajutsu.config.yaml", "").encode()).hexdigest()
    )
    key = hashlib.sha256(f"{source}:{overrides.target}:{overrides.identity}".encode()).hexdigest()
    cache = work / _OVERRIDE_CACHE_DIR / _safe_org(spec.get("org"))
    tree = cache / key
    if tree.exists():
        return tree
    for kind, sha in overrides.shas.items():
        if kind not in urls:
            raise RuntimeError(
                f"job needs {kind} artifact {sha}, but the lease signed no url for it"
            )
    cache.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=cache, prefix=f".{key}.tmp-"))
    try:
        if isinstance(bundle, dict):
            # Copy the config's tree without the runs earlier jobs wrote into it: an override is a
            # local copy of the cached bundle, never a second download of it.
            shutil.copytree(
                base,
                tmp,
                dirs_exist_ok=True,
                ignore=lambda d, _names: [DEFAULT_RUNS_DIR] if Path(d) == base else [],
            )
        else:
            # Only the config material is keyed (see `source` above); writing the rest here too
            # would let one job's scenario text leak into a tree a later, differently-scenario'd
            # job reuses, since nothing else refreshes it once the tree exists.
            _materialize(tmp, {"bajutsu.config.yaml": materials.get("bajutsu.config.yaml", "")})
        with tempfile.TemporaryDirectory(dir=cache, prefix=".fetch-") as raw:
            parts: dict[str, Path] = {}
            for kind, sha in overrides.shas.items():
                parts[kind] = Path(raw) / kind
                _fetch_part(urls[kind], parts[kind], sha)
            place_overrides(
                tmp, overrides.target, binary=parts.get("binary"), scenarios=parts.get("scenarios")
            )
        try:
            tmp.rename(tree)
        except OSError:
            # A concurrent build of the same key won the rename; its tree is equivalent, so drop ours.
            if not tree.exists():
                raise
            shutil.rmtree(tmp, ignore_errors=True)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return tree


def _bundle_workspace(work: Path, spec: dict[str, Any], bundle_urls: Any) -> Path:
    """The directory to run this job from: the uploaded bundle's root, or *work* when it ships none.

    A hosted `serve` binds an uploaded zip (or a composed triple) whose config names its `appPath`
    binary, its scenarios, and its baselines relative to the bundle root. The worker holds no project
    on disk, so it fetches what the lease signed and rebuilds that tree here. Running the job *from
    the bundle root* is what makes every one of those relative paths resolve, with no rewriting on
    either side.

    The tree is keyed by the bundle id, so a second job off the same bundle reuses it and fetches
    nothing. One tree therefore serves every job off one bundle, and each run writes its `runs/` and
    console log inside it — the worker already shares one working directory across jobs, and this
    keeps that property rather than paying a copy of an app binary per job.

    A cloud-batch or run-intent job that ships no bundle gets a fresh tree of its own instead
    (BE-0448, BE-0484).

    Raises rather than falling back to *work*: a run started against a missing binary fails opaquely
    at install time, far from this cause (directive 2).
    """
    bundle = spec.get("bundle")
    if not isinstance(bundle, dict):
        return _batch_workspace(work, spec) if spec.get("batch") or spec.get("intent") else work
    bundle_id = bundle.get("id")
    if not valid_sha256(bundle_id):
        # Server-authored, so this is purely defensive — but the id becomes a directory name below,
        # and a leased job spec is still remote input.
        raise RuntimeError(f"job carries an invalid bundle id: {bundle_id!r}")
    urls = bundle_urls if isinstance(bundle_urls, dict) else {}
    # Scoped per org, mirroring the control plane's own `_org_uploads_dir` / `_org_compositions_dir`.
    # A content-derived id makes a cross-org hit imply identical bytes, so what this buys is not
    # isolation of the bundle: the tree is *mutable* — each run writes its `runs/` inside it — and one
    # tenant's run evidence has no business landing in another tenant's directory.
    cache = work / _BUNDLE_CACHE_DIR / _safe_org(spec.get("org"))
    tree = cache / bundle_id
    if not tree.exists():
        if not urls:
            # The lease signed nothing: a control plane with no object store configured has nowhere
            # to have stored this bundle, so no worker can ever run the job. Say that here.
            raise RuntimeError(f"job needs bundle {bundle_id}, but the lease signed no url for it")
        tree = _fetch_bundle(cache, bundle_id, bundle, urls)
    config = find_bundle_config(tree)
    if config is None:
        raise RuntimeError(f"bundle {bundle_id} holds no bajutsu.config.yaml")
    return config.parent


def _batch_workspace(work: Path, spec: dict[str, Any]) -> Path:
    """A fresh directory of this cloud-batch job's own under *work* (see `_BATCH_JOBS_DIR`)."""
    job_id = str(spec.get("job_id") or "")
    if not _SAFE_SEGMENT.fullmatch(job_id):
        raise RuntimeError(f"job carries an id that cannot name a directory: {job_id!r}")
    tree = work / _BATCH_JOBS_DIR / job_id
    # A re-leased job may find the tree of its earlier attempt; a stale material would ride along.
    shutil.rmtree(tree, ignore_errors=True)
    tree.mkdir(parents=True)
    return tree


def _place_batch_app(tree: Path, spec: dict[str, Any], app_url: Any) -> None:
    """Fetch the stored application a cloud-batch or run-intent job names into *tree* (BE-0448).

    The job ships its config and scenario as materials and no bundle, so the lease's signed URL is
    the only way its binary reaches this worker. The `appPath` comes from a leased spec, so it must
    name a place strictly inside *tree*; the bytes must hash to the sha the job names, as a bundle
    part must. A job naming no stored application, or carrying a bundle, is left alone, so *tree* is
    always the job's own fresh workspace (`_batch_workspace`).

    Raises:
        RuntimeError: The job names an invalid sha or an `appPath` outside *tree*, or the lease
            signed no URL for it; no worker can get past any of these.
        _TransientFetch: The download failed or arrived corrupted; another attempt may succeed.
    """
    sha = spec.get("batch_app")
    # A bundle's tree is shared with every later job off it, so nothing is placed into one.
    if sha is None or spec.get("bundle") is not None:
        return
    if not valid_sha256(sha):
        raise RuntimeError(f"job carries an invalid application sha: {sha!r}")
    named = spec.get("batch") or spec.get("intent")
    rel = named.get("app_path") if isinstance(named, dict) else None
    if not isinstance(rel, str) or not rel:
        raise RuntimeError("job names a stored application but no app_path to place it at")
    dest = tree / rel
    if Path(rel).is_absolute() or tree.resolve() not in dest.resolve().parents:
        raise RuntimeError(f"application path {rel!r} is outside this job's workspace")
    if not isinstance(app_url, str) or not app_url:
        raise RuntimeError(f"job needs application {sha}, but the lease signed no url for it")
    dest.parent.mkdir(parents=True, exist_ok=True)
    _fetch_part(app_url, dest, sha)


def _stage_in_group(group: _GroupDir, spec: dict[str, Any], app_url: Any) -> None:
    """Add a group job's materials and application to its group's staging directory (BE-0484).

    Another slot may be packaging the directory meanwhile, so each file appears whole or not at all:
    it is written aside and renamed into place. A file already there with the same content stays,
    and the application is fetched once per group; its digest is the group's, fixed at registration.

    Raises:
        RuntimeError: A material names a path outside the directory, or another job of the group
            staged different content there; or as `_place_batch_app` does.
        _TransientFetch: As `_place_batch_app` does; nothing partial is left behind.
    """
    with group.lock:
        base = group.path.resolve()
        for rel, content in (spec.get("materials") or {}).items():
            dest = (group.path / rel).resolve()
            # Unlike a workspace's skipped material, a missing one here leaves a shared package short.
            if base not in dest.parents:
                raise RuntimeError(f"material {rel!r} names a path outside its group's directory")
            if dest.is_file():
                # One group ships one config and distinct scenarios, so a difference is a defect.
                if dest.read_text(encoding="utf-8") != content:
                    raise RuntimeError(f"jobs of group {group.path.name} ship different {rel!r}")
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(dir=group.path.parent)
            aside = Path(name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as tmp:
                    tmp.write(content)
                aside.replace(dest)
            except BaseException:
                aside.unlink(missing_ok=True)
                raise
        named = spec.get("batch") or spec.get("intent")
        rel = named.get("app_path") if isinstance(named, dict) else None
        if isinstance(rel, str) and rel and not Path(rel).is_absolute() and (base / rel).is_file():
            return
        with tempfile.TemporaryDirectory(dir=group.path.parent) as fetched:
            _place_batch_app(Path(fetched), spec, app_url)
            if isinstance(rel, str) and (Path(fetched) / rel).is_file():
                (base / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(fetched) / rel).replace(base / rel)


class _CheckpointLostError(RuntimeError):
    """The server answered 409 (or the heartbeat saw it): this worker no longer holds the lease."""


class _CheckpointRefusedError(RuntimeError):
    """The server refused the ARN with a 4xx other than 409: a server or configuration error."""


class _CheckpointTimeoutError(RuntimeError):
    """The server could not be reached to store the ARN before `_CHECKPOINT_DEADLINE` ran out."""


class _LeaseCheckpoint:
    """A leased cloud-batch job's `BatchCheckpoint`, kept by the server (BE-0448).

    `load` answers the ARN the lease carried, so a re-leased job resumes the run an earlier attempt
    scheduled. `save` posts the new ARN to the lease-owner-checked route and retries until the
    server stores it, refuses it, or the retry deadline runs out; the worker never holds a database
    connection for it. Every way `save` gives up raises, and the provider then stops the run: a run
    whose ARN the server does not hold cannot be resumed by anyone, so it must not keep a device.
    """

    def __init__(
        self,
        *,
        url: str,
        auth_token: str | None,
        wid: str,
        job_id: str,
        stored: str | None,
        lost: threading.Event,
        cancelled: Callable[[], bool] = lambda: False,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        deadline: float = _CHECKPOINT_DEADLINE,
    ) -> None:
        self._url = url
        self._auth_token = auth_token
        self._wid = wid
        self._job_id = job_id
        self._stored = stored
        self._lost = lost
        self._cancelled = cancelled
        self._sleep = sleep
        self._clock = clock
        self._deadline = deadline

    def load(self) -> str | None:
        """The run ARN the lease carried, or the one this attempt stored."""
        return self._stored

    def save(self, run_arn: str) -> None:
        """Store *run_arn* on the server, retrying a transport failure or a server error.

        Raises:
            RunInterrupted: The job was cancelled while the save was retrying.
            _CheckpointLostError: The lease is gone, by the route's 409 or by the heartbeat's.
            _CheckpointRefusedError: The route answered another 4xx, which no retry changes.
            _CheckpointTimeoutError: The deadline ran out before the server answered.
        """
        give_up_at = self._clock() + self._deadline
        delay = _CHECKPOINT_RETRY_INITIAL
        while True:
            # Checked on every attempt, so a cancel never waits out the backoff.
            if self._cancelled():
                raise RunInterrupted("stop", run_arn)
            # A lost lease still asks once more: the route answers 200 for an ARN it already holds,
            # so a save whose answer was lost before a reclaim must not stop a run the next
            # holder's lease already carries (`worker_batch_run`). The 409 or the check below the
            # refusals then ends it without waiting out the backoff.
            code, body = self._post(run_arn)
            if code == 200:
                self._stored = run_arn
                return
            if code == 409:
                raise _CheckpointLostError(
                    f"lease on job {self._job_id} lost before run {run_arn} was stored"
                )
            if code is not None and 400 <= code < 500:
                # Not a lease question: the route is missing, the token is refused, or the request
                # is malformed. Durability cannot be had, so the run stops and the job fails loudly.
                _logger.error(
                    "server refused to store run %s for job %s (HTTP %s): a server or "
                    "configuration error, not a lost lease: %.200s",
                    run_arn,
                    self._job_id,
                    code,
                    body,
                )
                raise _CheckpointRefusedError(
                    f"server or configuration error storing run {run_arn} for job "
                    f"{self._job_id}: HTTP {code}: {body!s:.200}"
                )
            if self._lost.is_set():
                raise _CheckpointLostError(
                    f"lease on job {self._job_id} lost before run {run_arn} was stored"
                )
            if self._clock() + delay > give_up_at:
                raise _CheckpointTimeoutError(
                    f"could not store run {run_arn} for job {self._job_id} within "
                    f"{self._deadline:.0f}s (last: {code if code is not None else body})"
                )
            _logger.warning(
                "storing run %s for job %s failed (%s); retrying in %.0fs",
                run_arn,
                self._job_id,
                code if code is not None else body,
                delay,
            )
            self._sleep(delay)
            delay = min(delay * 2, _CHECKPOINT_RETRY_MAX)

    def _post(self, run_arn: str) -> tuple[int | None, Any]:
        """One attempt at the route: its status and body, or None and the transport error."""
        try:
            return _post_json(
                f"{self._url}/api/worker/batch-run",
                {"worker_id": self._wid, "job_id": self._job_id, "run_arn": run_arn},
                token=self._auth_token,
                timeout=_UPLOAD_HTTP_TIMEOUT,
            )
        except (URLError, OSError) as e:
            return None, str(e)


def _discard_batch_workspace(work: Path, job_work: Path) -> None:
    """Remove a cloud-batch job's own directory once its result and evidence are posted."""
    if job_work.parent == work / _BATCH_JOBS_DIR:
        shutil.rmtree(job_work, ignore_errors=True)


def _expected_digest(bundle: dict[str, Any], name: str) -> str | None:
    """The sha256 the fetched *name* part must hash to, or None when the job names none for it.

    Both bind kinds hand over a real content digest: a single-zip bind's `id` *is* its zip's sha256,
    and a composed triple names one per leg. A composed bind's own `id` is a derived composition key
    with no single file behind it, so it is deliberately not used as a part digest here.
    """
    artifacts = bundle.get("artifacts")
    if artifacts is None:
        return bundle["id"] if name == "bundle" else None
    return artifacts.get(name) if isinstance(artifacts, dict) else None


def _fetch_part(url: str, dest: Path, expected_sha256: str | None) -> None:
    """Download one bundle part and prove it arrived whole, or raise `_TransientFetch`.

    The digest check is what makes a truncated download visible at all: a short body is *not* an
    error to `http.client`, which drops `IncompleteRead` on a `Content-Length` mismatch rather than
    raising, so `_get_file` returns happily with a partial file. Left unchecked, a truncated zip
    surfaces as a permanent "invalid bundle" — the network blip landing in the verdict by the other
    door — and a truncated raw binary (an `.ipa`, an `.apk`) is worse still: nothing downstream reads
    its bytes, so the corrupt tree is committed to the cache and every later job off that bundle
    reuses it without re-downloading.

    A `404`/`410` is re-raised untouched, so the caller reports it: the object is not there and no
    retry will conjure it.
    """
    try:
        _get_file(url, dest, timeout=_UPLOAD_HTTP_TIMEOUT)
    except HTTPError as e:
        if e.code in _GONE_STATUSES:
            raise
        raise _TransientFetch(f"HTTP {e.code} fetching {dest.name}") from e
    except (URLError, OSError) as e:
        raise _TransientFetch(f"could not fetch {dest.name}: {e}") from e
    if expected_sha256 is None:
        return
    digest = hashlib.sha256()
    with dest.open("rb") as f:
        while chunk := f.read(_HASH_CHUNK):
            digest.update(chunk)
    if digest.hexdigest() != expected_sha256:
        raise _TransientFetch(
            f"{dest.name} did not match its digest (truncated or corrupted in transit)"
        )


def _fetch_bundle(
    cache: Path, bundle_id: str, bundle: dict[str, Any], urls: dict[str, Any]
) -> Path:
    """Download the bundle's stored objects and rebuild its tree at ``cache/<bundle_id>``.

    A single-zip bind arrives as one ``bundle`` zip and goes through `materialize_bundle`; a composed
    triple arrives as its legs and goes through `materialize_composition`. Both are the control
    plane's own functions, so the worker reproduces its tree by running that code rather than
    re-implementing it, and both apply `validate_bundle_config` — the check that confines every
    target's paths to the tree (BE-0051).

    The downloads land in a temporary directory that is removed either way: the rebuilt tree is what
    persists, and a half-fetched set of parts must not look like a cache entry.
    """
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache, prefix=".fetch-") as raw:
        parts: dict[str, Path] = {}
        for name, url in urls.items():
            # Control-plane-authored names, re-checked because a lease response is remote input and
            # each one is joined onto a path below.
            if name not in _BUNDLE_PART_NAMES or not isinstance(url, str):
                raise RuntimeError(f"unexpected bundle part {name!r} in the lease response")
            parts[name] = Path(raw) / name
            _fetch_part(url, parts[name], _expected_digest(bundle, name))
        if bundle.get("artifacts") is None:
            if "bundle" not in parts:
                raise RuntimeError(f"bundle {bundle_id} was signed with no zip to fetch")
            return materialize_bundle(
                parts["bundle"], cache, bundle_id, validate=validate_bundle_config
            )
        if "config" not in parts:
            raise RuntimeError(f"composed bundle {bundle_id} was signed with no config artifact")
        return materialize_composition(
            parts["config"],
            parts.get("scenarios"),
            parts.get("binary"),
            compositions_dir=cache,
            composition_id=bundle_id,
            scenarios_filename=bundle.get("scenarios_filename"),
        )


def _download_baselines(work: Path, baseline_urls: dict[str, Any]) -> None:
    """Download each ``name -> presigned GET url`` baseline into ``work/baselines`` before the run.

    The dir is cleared first — the workspace is reused across jobs, so a baseline renamed/removed in
    storage must not linger and skew the comparison — and each name is confined under it. A download
    failure raises: a run that silently dropped its visual baselines would compare against nothing.
    """
    baselines = work / "baselines"
    if baselines.exists():
        shutil.rmtree(baselines, ignore_errors=True)
    if not baseline_urls:
        return
    base = baselines.resolve()
    for name, get_url in baseline_urls.items():
        # The control plane signs only safe baseline names, so a non-string name/URL or an escaping
        # name is a broken/hostile lease: fail loudly rather than silently drop a baseline (which
        # would leave the run comparing against nothing). Validate the types before the path-join so
        # a bad name raises this RuntimeError, not a TypeError, and never place a file outside the dir.
        if not isinstance(name, str) or not isinstance(get_url, str):
            raise RuntimeError(f"baseline {name!r} has a non-string name or URL")  # noqa: TRY004  # invalid external payload, not a caller type error
        dest = (baselines / name).resolve()
        if base not in dest.parents:
            raise RuntimeError(f"baseline {name!r} escapes the baselines dir")
        dest.parent.mkdir(parents=True, exist_ok=True)
        _get_file(get_url, dest, timeout=_UPLOAD_HTTP_TIMEOUT)


class PresignedWorkerIO:
    """The worker's object I/O over the control plane's presigned URLs (BE-0160), the `WorkerIO` seam.

    Holds no cloud credentials — only the control-plane URL, the operator token, the leased job id,
    and the signed baseline GET URLs the lease returned. The org is fixed server-side from the leased
    job, so this can never touch another tenant's prefix. Uploads fail loudly (they feed the report),
    unlike the best-effort post-verdict evidence upload.
    """

    def __init__(
        self, *, url: str, auth_token: str | None, job_id: str, worker_id: str, baseline_urls: Any
    ) -> None:
        self._url = url
        self._token = auth_token
        self._job_id = job_id
        self._worker_id = worker_id
        self._baseline_urls = baseline_urls if isinstance(baseline_urls, dict) else {}

    def download_baselines(self, work: Path) -> None:
        _download_baselines(work, self._baseline_urls)

    def upload_run(self, work: Path, run_id: str) -> None:
        run_dir = work / DEFAULT_RUNS_DIR / run_id
        if not run_dir.is_dir():
            return
        files = _evidence_files(run_dir)
        if not files:
            return
        urls = _request_upload_urls(
            self._url,
            "/api/worker/artifact-urls",
            {
                "job_id": self._job_id,
                "worker_id": self._worker_id,
                "run_id": run_id,
                "files": files,
            },
            self._token,
        )
        _put_tree_files(run_dir, urls, best_effort=False)

    def save_scenario(self, work: Path, out_path: str, app: str, ref: str) -> None:
        src = (work / out_path).resolve()
        # Confine to the workspace: a crafted spec with an absolute / `..` out_path must not read &
        # upload a host file outside it (the control plane never builds such a path).
        if work.resolve() not in src.parents:
            return
        # A `record` job that reached here was expected to author a scenario; if the file is missing,
        # fail loudly rather than report success having persisted nothing (BE-0160 / fail loud).
        if not src.is_file():
            raise RuntimeError(f"record job authored no scenario at {out_path!r}")
        code, resp = _post_json(
            f"{self._url}/api/worker/scenario-url",
            {"job_id": self._job_id, "worker_id": self._worker_id, "app": app, "ref": ref},
            token=self._token,
            timeout=_UPLOAD_HTTP_TIMEOUT,
        )
        if code != 200:
            raise RuntimeError(f"scenario-url returned {code}")
        put_url = resp.get("url")
        if not isinstance(put_url, str):
            raise RuntimeError("scenario-url returned no URL")  # noqa: TRY004  # invalid external payload, not a caller type error
        _put_file(put_url, src, content_type_for(ref), timeout=_UPLOAD_HTTP_TIMEOUT)


def _sign_evidence(
    work: Path,
    run_id: str,
    *,
    url: str,
    auth_token: str | None,
    job_id: str,
    worker_id: str,
    evidence_prefix: str,
) -> dict[str, Any]:
    """Ask the control plane for a presigned PUT URL per file of this run's evidence.

    Asked while this worker still holds the job's lease, which the endpoint requires, so before the
    result post ends it. Best-effort (BE-0110): a failure is logged and nothing is uploaded, and the
    call is bounded tightly, since heartbeats have stopped and the result is still to be posted. When
    no evidence store is configured the endpoint returns no URLs.
    """
    run_dir = work / DEFAULT_RUNS_DIR / run_id
    if not run_dir.is_dir():
        return {}
    files = _evidence_files(run_dir)
    if not files:
        return {}
    try:
        return _request_upload_urls(
            url,
            f"/api/runs/{run_id}/upload-urls",
            # Sent for an older control plane, which still reads the prefix from the body; a
            # current one takes it from the leased job and ignores this.
            {
                "job_id": job_id,
                "worker_id": worker_id,
                "files": files,
                "evidence_prefix": evidence_prefix,
            },
            auth_token,
            timeout=_EVIDENCE_SIGN_TIMEOUT,
        )
    except Exception as e:  # noqa: BLE001  # evidence upload is best effort, never the verdict
        _logger.warning("evidence upload-urls failed for run %s: %s", run_id, e)
        return {}


def _upload_evidence(work: Path, run_id: str, *, urls: dict[str, Any]) -> None:
    """Upload this run's tree to the URLs `_sign_evidence` got.

    Best-effort by design (BE-0110): the run's result is already posted, so any failure here is
    logged and dropped, never raised, and every PUT is time-bounded so a stall can't strand the
    worker.
    """
    uploaded = _put_tree_files(work / DEFAULT_RUNS_DIR / run_id, urls, best_effort=True)
    if uploaded:
        typer.echo(f"  uploaded {uploaded} evidence file(s) for run {run_id}")


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(worker)
