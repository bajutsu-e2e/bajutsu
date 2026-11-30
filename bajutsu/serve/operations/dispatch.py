"""Run / record / crawl dispatch serve operations (BE-0127)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import uuid
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from bajutsu.common.capability.command_policy import (
    HOOKS_FIELD,
    OPERATOR,
    ConfigSource,
)
from bajutsu.common.capability.route_tokens import hook_command_needs
from bajutsu.common.capability.worker_capability import APPIUM
from bajutsu.common.cloud.devicefarm import (
    DeviceFarmError,
    build_package,
    is_package_excluded,
)
from bajutsu.common.config import load_config_file, resolve
from bajutsu.common.report.manifest import MAX_LABEL_LENGTH
from bajutsu.common.run_meta.id import new_run_id
from bajutsu.common.scenario import load_scenario_file
from bajutsu.serve import oplog
from bajutsu.serve.authz import _record_audit
from bajutsu.serve.capabilities import (
    RUN_INTENT_CAPABILITY,
    build_capability,
    environment_capability,
    route_refusal,
)
from bajutsu.serve.commands import _float, _int, crawl_command, record_command, run_command
from bajutsu.serve.helpers import (
    group_capabilities,
    merge_needs,
    request_backend_error,
    scenario_command_needs,
    scenario_route_needs,
    target_batch_info,
    target_build_info,
    target_capabilities,
    target_platforms,
    target_scenarios_dir,
    unknown_target_error,
    valid_relative_key,
    valid_run_id,
    valid_scenario_ref,
    valid_sha256,
)
from bajutsu.serve.operations._common import _device_args, _resolve_org_or_forbid
from bajutsu.serve.operations.composition import scenarios_zip_strays
from bajutsu.serve.operations.config import launch_label, resolve_provider_env
from bajutsu.serve.operations.upload import _fetch_artifact, artifact_presence
from bajutsu.serve.scenarios import Runnable, ScenarioScope
from bajutsu.serve.server.object_store import upload_store_key
from bajutsu.serve.state import ConfigBinding, Job, ServeState
from bajutsu.serve.state.job import RunIntent
from bajutsu.serve.upload_artifacts import ArtifactKind, ArtifactOverrides, artifact_store_key

_logger = logging.getLogger("bajutsu.serve.operations")

# The name `find_bundle_config` looks for first, so a worker finds the config a fan-out bundles.
_BUNDLE_CONFIG = "bajutsu.config.yaml"


def _config_source(binding: ConfigBinding) -> ConfigSource:
    """Where *binding*'s config came from, the label the worker's command policy reads (BE-0492).

    An uploaded bundle is `uploaded`; a Git config a Web UI user bound after startup is `remote`,
    since a cross-site request could have bound it (BE-0121); every other binding is the operator's
    own choice. The config itself has no way to set its label.
    """
    if binding.upload is not None:
        return "uploaded"
    return "remote" if binding.git_from_api else OPERATOR


def _source_flag(binding: ConfigBinding) -> str:
    """The `--config-source` value a spawned command takes; empty for the operator's own config."""
    source = _config_source(binding)
    return "" if source == OPERATOR else source


def _command_needs(cfg: Path, target: str, binding: ConfigBinding) -> dict[str, list[str]]:
    """The route need a job adds when its config declares a governed command line (BE-0492).

    Only a command line the config spells out (a `hooks.*` entry's `cmd`, BE-0491) routes, to a
    worker that runs commands from the config's source. An entry that names a worker-installed
    script with `use:` routes on the `named-command:<name>` token instead, which the worker
    advertises per script. Whether a build runs depends on whether the worker already
    holds the binary, which `serve` cannot know, so the worker decides that at run time. A config
    that does not resolve adds nothing here; the run's own check still judges it.
    """
    try:
        eff = resolve(load_config_file(cfg), target)
    except (OSError, ValueError, KeyError, yaml.YAMLError):
        return {}
    source = _config_source(binding)
    needs: dict[str, list[str]] = {}
    for name, entries in eff.hooks.lists.items():
        where = f"its {source} config declares {HOOKS_FIELD}.{name}"
        for token, why in hook_command_needs(entries, source, where).items():
            needs.setdefault(token, []).extend(why)
    return needs


def _rebuild_flag(
    body: dict[str, Any], target: str, build: str | None, overrides: ArtifactOverrides | None
) -> tuple[bool, tuple[Any, int] | None]:
    """The run request's `rebuild` flag, or the 400 that refuses it.

    A forced build needs a `subject.build` to force: without one the request would silently run the
    existing binary, which is what `rebuild` was asked to prevent. Whether the build may run is the
    worker's command policy (BE-0492), which refuses it there by name. A stored `binaryArtifact` replaces
    the app the build makes, so forcing the build alongside one would build an app the run never
    installs. A value that is not a boolean is refused rather than read as off: unlike `erase`, there
    is no CLI default to fall back on, so dropping it would run the stale binary the caller meant to
    replace.
    """
    raw = body.get("rebuild")
    if raw is not None and not isinstance(raw, bool):
        return False, ({"error": "rebuild must be a boolean"}, 400)
    if raw is not True:
        return False, None
    if build is None:
        return False, (
            {"error": f"rebuild needs target '{target}' to declare a subject.build"},
            400,
        )
    if overrides is not None and overrides.binary is not None:
        return False, ({"error": "rebuild cannot be combined with binaryArtifact"}, 400)
    return True, None


def _run_label(
    binding: ConfigBinding, body: dict[str, Any]
) -> tuple[str | None, tuple[Any, int] | None]:
    """The run-history label to stamp, and the 400 to return when the request's override is invalid.

    Defaults to the label the launcher derives from the bound config, which is what partitions two
    configs a deployment is restarted between (BE-0404 unit 2). The label is opaque: never parsed,
    never matched against config, never consulted by authorization — only its length is checked.
    """
    raw = body.get("label")
    if raw is not None:
        if not isinstance(raw, str):
            return None, ({"error": "label must be a string"}, 400)
        override = raw.strip()
        if len(override) > MAX_LABEL_LENGTH:
            return None, ({"error": f"label must be at most {MAX_LABEL_LENGTH} characters"}, 400)
        if override:
            return override, None
    if binding.config is None:
        return None, None
    # Bounded, unlike the override above: this default is spawned as `run --label`, whose own guard
    # would refuse an over-long value and fail every run from that deployment with a usage error for
    # a label the operator never typed. "Refuse, never truncate" protects an operator's own input —
    # a value the tool derived from a long file stem or a deep in-repo path is the tool's to trim.
    return launch_label(binding.config, binding.provenance)[:MAX_LABEL_LENGTH], None


def _boot_targets(udid: str) -> list[str]:
    """The concrete devices to boot before a run/record/crawl. Picked devices are booted (and
    waited on) first; the "booted" alias names whatever is already up, so it's not a boot target."""
    return [u.strip() for u in udid.split(",") if u.strip() and u.strip() != "booted"]


def _escapes(rel_path: str) -> bool:
    """Whether a `relpath`-computed package path climbs out of the run directory (a leading ``..``).

    The batch provider packages the run directory at the package root, so a path outside it can't be
    packaged; the fan-out rejects it loudly rather than shipping a `../…` the cloud host can't find.
    """
    return rel_path == os.pardir or rel_path.startswith(os.pardir + os.sep)


def _bool_flag(body: dict[str, Any], key: str) -> bool | None:
    """A tri-state flag from the request body: True/False when explicitly set, else None (so the
    spawned CLI applies the scenario/CLI default rather than being forced either way)."""
    value = body.get(key)
    return value if isinstance(value, bool) else None


def _system_alert_handling_flag(
    body: dict[str, Any],
) -> tuple[bool | None, tuple[Any, int] | None]:
    """The `systemAlertHandling` request flag.

    The `alertHandling` (originally BE-0317) and `dismissAlerts` aliases this once also accepted were
    deleted with the schema aliases they mirrored (BE-0401). A request still naming one is rejected
    loudly, the same as every other layer's removed spellings, rather than silently dropped: `run`'s
    unset behaviour is per-scenario "on", so dropping a caller's `{removed: false}` would arm the
    guard on a request that asked to disable it. Returns ``(value, None)`` or ``(None, (error, 400))``.

    Shared by `start_run`, `start_record`, and `start_crawl`, so it holds only what all three
    reject. `alertVisionInstruction` is `run`'s alone (`_reject_run_vision_instruction` below):
    `record` and `crawl` keep the vision guard that reads it.
    """
    for removed in ("alertHandling", "dismissAlerts"):
        if removed in body:
            return None, ({"error": f"'{removed}' was removed; use 'systemAlertHandling'"}, 400)
    return _bool_flag(body, "systemAlertHandling"), None


def _run_alert_flags(
    body: dict[str, Any],
) -> tuple[bool | None, tuple[Any, int] | None]:
    """`run`'s alert-key checks: the shared `systemAlertHandling` flag, then its own refusal.

    One entry point so `start_run` spends a single early return on the pair — `record` / `crawl` call
    `_system_alert_handling_flag` alone, since the refusal below is `run`'s.
    """
    value, err = _system_alert_handling_flag(body)
    if err:
        return None, err
    return value, _reject_run_vision_instruction(body) or _reject_run_alert_labels(body)


def _reject_run_vision_instruction(body: dict[str, Any]) -> tuple[Any, int] | None:
    """Refuse an `alertVisionInstruction` on a `run` request, or None when the body carries none.

    BE-0402 retired the flag this key rendered. Dropping it silently would leave the HTTP API the one
    entry point that inverts a caller's intent without saying so: a request sending "tap Allow" to
    *grant* a permission would fall through to the built-in dismissive labels and deny it, which is
    exactly the outcome the scenario and target-config layers now exit 2 to prevent. `run` only —
    `record` and `crawl` still take the free-text form on their own `--alert-vision-instruction`
    flag, so a body naming this key must not fail their jobs (serve does not surface it to them yet,
    so it is simply unused there).
    """
    if "alertVisionInstruction" not in body:
        return None
    return {
        "error": "'alertVisionInstruction' is not supported by run (BE-0402); "
        "write the scenario's own `- systemAlert: <prompt>` interrupts entries instead"
    }, 400


def _reject_run_alert_labels(body: dict[str, Any]) -> tuple[Any, int] | None:
    """Refuse an `alertLabels` on a `run` request, or None when the body carries none.

    BE-0406 retired the flag this key rendered, along with the `labels` schema key itself. Dropped
    silently, a request naming the buttons it expects tapped would run with no policy at all and
    leave every prompt to whatever XCUITest answers by default — the same inversion of intent the
    refusal above exists to prevent, and the same treatment the scenario layer gives `labels`.
    """
    if "alertLabels" not in body:
        return None
    return {
        "error": "'alertLabels' is not supported by run (BE-0406); name the prompts you expect "
        "with the scenario's own `- systemAlert: <prompt>` interrupts entries instead"
    }, 400


def _target_device_args(
    cfg: Path, target: str, body: dict[str, Any]
) -> tuple[str, str, tuple[Any, int] | None]:
    """`_device_args`, with the request's `backend` checked against *target* like `--backend`.

    A mismatched pair (a web backend on an iOS target, say) is a 400 here rather than a job that
    routes to any worker and fails on it (BE-0452).
    """
    backend, udid, err = _device_args(body)
    if err is None and backend and (why := request_backend_error(cfg, target, backend)):
        err = ({"error": why}, 400)
    return backend, udid, err


def _register_and_dispatch(
    state: ServeState,
    job: Job,
    *,
    binding: ConfigBinding | None = None,
    ship_bundle: bool = True,
) -> tuple[Job | None, tuple[Any, int] | None]:
    """Register *job* under the concurrency cap and dispatch it, the tail shared by every start_*
    endpoint. Returns ``(job, None)`` once dispatched, or ``(None, (error, 429))`` when the cap is
    hit. The atomic count+create in `try_register` is what keeps concurrent dispatches under the cap.

    *binding* is the configuration the caller resolved for its own session, whose `cwd` the job is
    frozen against (BE-0393 unit 2). Passing it here rather than in each dispatcher keeps the freeze
    at the one tail they all funnel through, and passing it *at all* is what makes the job's working
    directory agree with the `--config` already on its command line: both then come from the session
    that asked. Omitted only by a caller with no session binding of its own, which falls through to
    the deployment's in `try_register`.

    *ship_bundle* False keeps an uploaded bundle off a job whose command line names its files by
    absolute path on the server's disk (`triage`, BE-0449), so a worker does not download the whole
    bundle, application binary included, for a job that reads none of it."""
    _prepare_job(state, job, binding=binding, ship_bundle=ship_bundle)
    registered = state.try_register(job)
    if registered is None:
        oplog.log_event(
            _logger,
            "quota.rejected",
            "concurrency cap hit; job rejected",
            org=job.org,
            actor=job.actor,
        )
        return None, ({"error": "too many concurrent jobs; try again shortly"}, 429)
    state.executor.dispatch(state, registered)
    _log_dispatched(registered)
    return registered, None


def _log_dispatched(job: Job) -> None:
    oplog.log_event(
        _logger, "run.dispatched", "job dispatched", job_id=job.id, org=job.org, actor=job.actor
    )


def _prepare_job(
    state: ServeState, job: Job, *, binding: ConfigBinding | None, ship_bundle: bool = True
) -> None:
    """Fill in what a dispatched job carries beyond its request (see `_register_and_dispatch`)."""
    # Resolve the requesting org's AI provider selection into this job's env overlay (BE-0229), so
    # the spawn uses that org's provider/model/effort without the serve process mutating its shared
    # os.environ. Empty when no provider is selected (the zero-config path). Travels in the job spec,
    # so a remote worker needs no settings of its own. Done here — the single tail every start_*
    # endpoint (run / record / crawl / triage) funnels through — so every AI-capable job is covered.
    job.env_overlay = resolve_provider_env(state, job.org)
    # The worker applies its own command policy to the config's commands (BE-0492), so the source
    # label travels with the job — the one tail every start_* endpoint funnels through. Taken from
    # the binding the job will actually spawn against, so a caller that omits `binding` and inherits
    # the deployment's in `_freeze_binding` cannot fail open.
    job.config_source = _config_source(binding if binding is not None else state.binding)
    if binding is not None:
        job.cwd = binding.cwd
        if binding.upload is not None and ship_bundle:
            # A remote worker has no project on disk, so `job.cwd` means nothing there. Carry the
            # bundle's identity as well, and the lease signs a GET for its stored zip — without it
            # the run starts against an `appPath` no worker ever received.
            job.bundle = binding.upload.worker_ref


# The request fields naming a per-job artifact override, and the artifact kind each one names.
_OVERRIDE_FIELDS: dict[str, ArtifactKind] = {
    "binaryArtifact": "binary",
    "scenariosArtifact": "scenarios",
}


def _artifact_overrides(
    state: ServeState, body: dict[str, Any], cfg: Path, target: str, org: str
) -> tuple[ArtifactOverrides | None, tuple[Any, int] | None]:
    """The request's per-job artifact overrides (BE-0431), or the error that refuses them.

    None when the request names neither field, which leaves the job exactly as before. A named
    artifact must already be stored for *org*: a confirmed miss is a 400 before any job exists, and
    a store that could not answer is a retryable 503 rather than a claim the upload never happened.
    """
    named = {field: body[field] for field in _OVERRIDE_FIELDS if body.get(field) is not None}
    if not named:
        return None, None
    # Only the HTTP-lease worker (`bajutsu worker`, which needs the jobs table) places overrides; an
    # executor that runs `execute_job_spec` directly would install the bound binary while the manifest
    # records the override. A state with no queue runs no job at all (BE-0449).
    if state.repository is None:
        return None, (
            {
                "error": f"{' and '.join(named)} require a job queue and its workers; this server "
                "has no queue — start it with `bajutsu serve` and run a `bajutsu worker`"
            },
            400,
        )
    shas: dict[ArtifactKind, str] = {}
    for field, raw in named.items():
        kind = _OVERRIDE_FIELDS[field]
        if not valid_sha256(raw):
            return None, ({"error": f"{field} must be a full lowercase hex sha256 digest"}, 400)
        present = artifact_presence(state, org, kind, raw)
        if present is None:
            return None, (
                {"error": f"could not confirm {field} {raw} is stored; try again shortly"},
                503,
            )
        if not present:
            return None, ({"error": f"{field} {raw} is not stored for this org"}, 400)
        shas[kind] = raw
    if "binary" in shas and target_batch_info(cfg, target)[1] is None:
        return None, (
            {"error": f"binaryArtifact needs target '{target}' to name a subject.path"},
            400,
        )
    return ArtifactOverrides(
        target, binary=shas.get("binary"), scenarios=shas.get("scenarios")
    ), None


# A scenario larger than this is not read for routing; the worker's own check still judges it.
_MAX_ROUTED_SCENARIO = 1_000_000


def _zip_text(archive: zipfile.ZipFile, entry: str) -> str | None:
    """The text of one zip entry, or None when it is too large, unreadable, or not text."""
    if archive.getinfo(entry).file_size > _MAX_ROUTED_SCENARIO:
        return None
    try:
        return archive.read(entry).decode("utf-8")
    except (UnicodeDecodeError, RuntimeError, OSError, zipfile.BadZipFile, zlib.error):
        # An encrypted or oddly compressed member (`NotImplementedError` is a `RuntimeError`), or
        # corrupt data: read for routing alone, so it degrades to "unread" and the worker judges it.
        return None


def _scenario_source(runnable: Runnable) -> ConfigSource | None:
    """Where *runnable*'s text came from when that is not the config's own source (BE-0501)."""
    return "uploaded" if runnable.client_written else None


@dataclass(frozen=True)
class _OverrideListing:
    """A `scenarios` override zip, checked once and listed by normalized entry name (BE-0431)."""

    path: Path
    rel: PurePosixPath
    entries: dict[str, str]

    def names(self) -> list[str]:
        """Every scenario directly under the target's scenarios dir, as a bare fan-out runs them."""
        listed = (PurePosixPath(entry) for entry in self.entries)
        return sorted(e.name for e in listed if e.parent == self.rel and valid_scenario_ref(e.name))

    def runnables(self, names: list[str]) -> dict[str, Runnable | None]:
        """Each of *names* resolved against the listing, None where the zip holds no such entry.

        The worker extracts the zip at the job's root, as compose does, so a scenario runs from
        `<target's scenarios dir>/<name>` relative to the config. The client string is reduced to a
        basename and matched against the listing, so it never becomes a path by itself (BE-0051).
        """
        with zipfile.ZipFile(self.path) as archive:
            return {name: self._runnable(archive, name) for name in names}

    def _runnable(self, archive: zipfile.ZipFile, scenario: str) -> Runnable | None:
        name = PurePosixPath(scenario.replace("\\", "/")).name
        if not valid_scenario_ref(name):
            return None
        wanted = str(self.rel / name)
        if wanted not in self.entries:
            return None
        # Read for routing alone (BE-0501): the worker still places the whole artifact.
        text = _zip_text(archive, self.entries[wanted])
        return Runnable(arg=wanted, client_written=True, text=text)


def _override_listing(
    state: ServeState, org: str, cfg: Path, target: str, sha: str
) -> tuple[_OverrideListing | None, tuple[Any, int] | None]:
    """Fetch and judge *target*'s `scenarios` override once, however many scenarios resolve on it."""
    path, code = _fetch_artifact(state, org, "scenarios", sha)
    if not isinstance(path, Path):
        return None, (path, 400 if code == 404 else 503)
    if not zipfile.is_zipfile(path):
        # A single YAML carries no name here — the request holds only its digest — so it would land
        # under a generated name the request's `scenario` could never match.
        return None, ({"error": "scenariosArtifact must be a zip of the scenario tree"}, 400)
    scenarios_dir = target_scenarios_dir(cfg, target)
    rel = PurePosixPath(scenarios_dir.as_posix()) if scenarios_dir is not None else None
    if rel is None or not rel.parts or rel.is_absolute() or ".." in rel.parts:
        return None, (
            {
                "error": f"scenariosArtifact needs target '{target}' to name a scenarios dir "
                "relative to its config"
            },
            400,
        )
    try:
        with zipfile.ZipFile(path) as archive:
            entries = {str(PurePosixPath(entry)): entry for entry in archive.namelist()}
        strays = scenarios_zip_strays(path, rel)
    except zipfile.BadZipFile:
        return None, ({"error": "scenariosArtifact is not a readable zip"}, 400)
    if strays:
        return None, (
            {"error": f"scenariosArtifact entries must all sit under {rel}/: {strays[:3]}"},
            400,
        )
    return _OverrideListing(path=path, rel=rel, entries=entries), None


def _override_runnable(
    state: ServeState, org: str, cfg: Path, target: str, sha: str, scenario: str
) -> tuple[Runnable | None, tuple[Any, int] | None]:
    """Resolve *scenario* against the `scenarios` override's own entry listing (BE-0431).

    No scenario text ships as materials: the worker places the whole artifact instead. Returns a
    None runnable when the name matches no entry, for the caller's existing confinement error.
    """
    listing, err = _override_listing(state, org, cfg, target, sha)
    if listing is None:
        return None, err
    return listing.runnables([scenario])[scenario], None


class _OverrideScope:
    """A fan-out's scenarios resolved against its `scenariosArtifact` rather than the bound store.

    Shaped like the `ScenarioScope` calls `_run_intents` and `_group_routes` make, so both read the
    override's own entries. Each runnable names its absolute place under the config's directory,
    which `_run_intents` makes relative to the bundle as it does a bound scenario on disk.
    """

    def __init__(self, cfg: Path, runnables: dict[str, Runnable]) -> None:
        self._runnables = {
            name: replace(r, arg=str(cfg.parent / r.arg)) for name, r in runnables.items()
        }

    def runnable(self, name: str) -> Runnable | None:
        return self._runnables.get(name)

    def read(self, name: str) -> str | None:
        runnable = self._runnables.get(name)
        return runnable.text if runnable is not None else None

    def directory(self) -> None:
        # The zip's component refs are not on disk here; the bound dir's would route by stale needs.
        return None


def _override_scope(
    cfg: Path, listing: _OverrideListing, names: list[str]
) -> tuple[_OverrideScope | None, tuple[Any, int] | None]:
    """Resolve every named scenario against the override, all or nothing, as a bound set is."""
    runnables: dict[str, Runnable] = {}
    for name, runnable in listing.runnables(names).items():
        if runnable is None:
            return None, (
                {"error": f"scenario '{name}' is not a .yaml in the scenariosArtifact"},
                400,
            )
        runnables[name] = runnable
    return _OverrideScope(cfg, runnables), None


def _provenance(
    binding: ConfigBinding, overrides: ArtifactOverrides | None
) -> dict[str, str] | None:
    """The manifest provenance a run records: the bound bundle's, plus each override it installed."""
    merged = {
        **(binding.upload.provenance if binding.upload is not None else {}),
        **(overrides.provenance if overrides is not None else {}),
    }
    return merged or None


# Each return is a distinct validation guard's HTTP status — the early-return shape RET505 asks for
# (BE-0386), the same reason `start_run_set` below carries this suppression. Those same guards are
# what push the complexity count past the ceiling, so C901 is exempted for the same reason.
def start_run(  # noqa: C901, PLR0911
    state: ServeState,
    body: dict[str, Any],
    *,
    actor: str | None = None,
    session: str | None = None,
    machine_org: str | None = None,
    ci_job: dict[str, str] | None = None,
) -> tuple[Any, int]:
    binding = state.binding_for(session, state.org_for(actor, machine_org))
    cfg = binding.config
    if cfg is None:
        return {"error": "open a config first"}, 400
    if not body.get("scenario") or not body.get("target"):
        return {"error": "scenario and target are required"}, 400
    target = str(body["target"])
    org, forbidden = _resolve_org_or_forbid(state, target, actor, session, machine_org)
    if forbidden:
        return forbidden
    overrides, override_err = _artifact_overrides(state, body, cfg, target, org)
    if override_err:
        return override_err
    runnable: Runnable | None
    if overrides is not None and overrides.scenarios is not None:
        runnable, scenario_err = _override_runnable(
            state, org, cfg, target, overrides.scenarios, str(body["scenario"])
        )
        if scenario_err:
            return scenario_err
    else:
        # Confine the scenario to the target's own scenarios dir: a serve client must not be able to
        # run an arbitrary file path on the host (BE-0051 / BE-0015 / BE-0016 prerequisite). The
        # scenario store is scoped to the actor's org so the run reads that org's scenarios.
        scope = state.for_org(org).scenarios.scope(target, session=session, org=org)
        if scope is None:
            return {"error": f"target '{target}' has no scenarios dir"}, 400
        # The store resolves the client value to a trusted runnable — never the client string — so
        # no client-controlled value reaches a filesystem path (BE-0051 arbitrary-path guard). On
        # the server backend it also carries the scenario text as `materials` for a remote worker.
        runnable = scope.runnable(str(body["scenario"]))
    if runnable is None:
        return {
            "error": "scenario must be an existing .yaml inside the target's scenarios dir"
        }, 400
    scenario_source = _scenario_source(runnable)
    backend, udid, err = _target_device_args(cfg, target, body)
    if err:
        return err
    grid_capabilities, environment_err = _run_environment(body)
    if environment_err is None and grid_capabilities is not None:
        environment_err = _grid_mix_refusal(
            cfg, target, _scenario_text(state, org, session, target, body, overrides)
        )
    if environment_err:
        return environment_err
    system_alert_handling, alert_err = _run_alert_flags(body)
    if alert_err:
        return alert_err
    label, label_err = _run_label(binding, body)
    if label_err:
        return label_err
    # When the scenario ships as materials (server backend), the worker has no project on disk, so
    # the config travels too and the run uses workspace-relative paths; locally nothing materializes
    # and the run uses the real config / baselines paths. An override job is workspace-relative even
    # with no scenario materials: only a worker ever runs it (BE-0431).
    materials = dict(runnable.materials)
    on_worker = bool(materials) or overrides is not None
    config_arg = "bajutsu.config.yaml" if on_worker else str(cfg)
    if on_worker:
        materials[config_arg] = cfg.read_text(encoding="utf-8")
    # Always point --runs-dir at serve's own store (`state.runs_dir`, absolutized at launch in
    # ServeState), so the run writes exactly where the store, `jobs`, and `triage` read — never the
    # run's cwd-relative default. That default diverges from the store whenever the run's cwd isn't
    # the launch dir: a Git checkout / uploaded bundle (BE-0063/BE-0073), or a subdir config that
    # repoints `cwd` to the config's dir (BE-0242) and would otherwise strand the report as
    # not-found. Local path only — a server-backend run materializes into a worker workspace instead.
    runs_dir = "" if on_worker else str(state.runs_dir)
    # On the worker, baselines are downloaded into a workspace-relative dir before the run (the
    # control plane's baselines live in object storage); locally the real dir is used directly.
    cmd = run_command(
        runnable.arg,
        target,
        label=label or "",
        backend=backend,
        udid=udid,
        workers=_int(body.get("workers"), 1),
        erase=_bool_flag(body, "erase"),
        system_alert_handling=system_alert_handling,
        config=config_arg,
        # An uploaded bundle is self-contained: omit --baselines so its config's `baselines` drives
        # (resolved against the bundle cwd), like the rest of its relative paths (BE-0073).
        baselines=""
        if binding.upload is not None
        else ("baselines" if on_worker else str(state.baselines_dir)),
        headed=_bool_flag(body, "headed"),
        runs_dir=runs_dir,
        # Where the config came from, so the run applies the worker's command policy (BE-0492).
        config_source=_source_flag(binding),
        # The rest of `run`'s flag surface, now reachable from the request body (BE-0134). These are
        # safe to take from the client: tag selectors, the web engine axis (the CLI validates the
        # engine names), the network toggle, the post-verdict --zip, and the alert/log knobs.
        tag=str(body.get("tag") or ""),
        exclude=str(body.get("exclude") or ""),
        browser=str(body.get("browser") or ""),
        browsers=str(body.get("browsers") or ""),
        network=_bool_flag(body, "network"),
        zip_run=_bool_flag(body, "zip"),
        alert_poll_interval=_float(body.get("alertPollInterval")),
        log_predicate=str(body.get("logPredicate") or ""),
        log_subsystem=str(body.get("logSubsystem") or ""),
        # Deliberately NOT sourced from the client body: --schemas / --goldens are host directory
        # paths, and taking them from a serve request is the arbitrary-path hole BE-0051 closes
        # (baselines is serve-computed above for the same reason); --config-offline /
        # --require-pinned-config govern how the operator-opened Git config is fetched. run_command
        # can emit all four (the flag surface stays complete), but they stay config-driven here.
    )
    app_path, build = target_build_info(cfg, target)
    rebuild, rebuild_err = _rebuild_flag(body, target, build, overrides)
    if rebuild_err:
        return rebuild_err
    build_platform = target_batch_info(cfg, target)[0] if build else None
    # Per-run evidence-upload prefix (BE-0110): CI passes it to select the cloud lifecycle policy. It
    # becomes a storage key segment, so reject a non-string, a leading `/`, or `..` traversal here —
    # the same guard the upload-urls endpoint re-applies to the worker-relayed value.
    raw_prefix = body.get("evidence_prefix")
    if raw_prefix is not None and not isinstance(raw_prefix, str):
        return {"error": "evidence_prefix must be a string"}, 400
    evidence_prefix = raw_prefix or ""
    if not valid_relative_key(evidence_prefix, allow_empty=True):
        return {"error": "invalid evidence_prefix"}, 400
    capabilities, route_err = _run_capabilities(
        state,
        org,
        session,
        cfg,
        target,
        backend,
        body,
        overrides,
        grid_capabilities,
        rebuild_platform=build_platform if rebuild else None,
        command_needs=merge_needs(
            _command_needs(cfg, target, binding),
            scenario_command_needs(
                runnable.text
                if overrides is not None and overrides.scenarios is not None
                else _scenario_text(state, org, session, target, body, overrides),
                scenario_source or _config_source(binding),
                tags=str(body.get("tag") or ""),
                exclude=str(body.get("exclude") or ""),
            ),
        ),
    )
    if route_err:
        return route_err
    job, capped = _register_and_dispatch(
        state,
        Job(
            cmd=cmd,
            udids=_boot_targets(udid),
            app_path=app_path,
            build=build,
            rebuild=rebuild,
            build_platform=build_platform,
            materials=materials,
            scenario_source=scenario_source or "",
            # An uploaded bundle ships its own baselines and runs from its own tree, so the org's
            # stored baselines must not be materialized over them — `_download_baselines` clears the
            # destination dir first, which would delete the bundle's. Same reasoning that omits
            # `--baselines` above: the bundle is self-contained (BE-0073).
            materialize_baselines=on_worker and binding.upload is None,
            provenance=_provenance(binding, overrides),
            overrides=overrides,
            actor=actor,
            org=org,
            evidence_prefix=evidence_prefix,
            capabilities=capabilities,
            # Resolve the label once, at enqueue, and carry it on the job (BE-0404 unit 2): the run
            # keeps the partition it started under even if `serve` is rebound before it finishes, and
            # a remote worker's `_persist_run` stamps it without consulting anything.
            label=label,
            # A cancelled `run` is finished cooperatively so it still lands in the history as a failed
            # run (BE-0370). Only a `run` job declares this: it is the only kind with a pass/fail
            # verdict and a manifest to preserve.
            graceful_cancel=True,
        ),
        binding=binding,
    )
    if capped:
        return capped
    assert job is not None
    _record_audit(
        state,
        actor,
        org,
        "run",
        f"{target}/{body['scenario']}",
        {"backend": backend or None},
        ci_job=ci_job,
    )
    return {"jobId": job.id}, 200


def _run_intents(
    scope: ScenarioScope | _OverrideScope,
    names: list[str],
    *,
    bundle_dir: Path,
    target: str,
    config_arg: str,
    platform: str,
    app_path: str,
) -> tuple[
    list[tuple[RunIntent, dict[str, str]]],
    dict[str, ConfigSource | None],
    tuple[Any, int] | None,
]:
    """Resolve every named scenario to a `RunIntent`, the materials it ships, and its own source.

    Paths are relative to the job's bundle directory (BE-0448): a scenario that travels as materials
    already names its place in the worker's workspace, and one on disk is made relative to
    *bundle_dir*, the config's own directory. The source (BE-0501) comes off the one resolution that
    also gave the materials, so a scenario's label and the text it ships never disagree. All-or-nothing,
    so `start_run_set` never dispatches a partial fan-out for a set that names one bad scenario.
    """
    requests: list[tuple[RunIntent, dict[str, str]]] = []
    sources: dict[str, ConfigSource | None] = {}
    for name in names:
        runnable = scope.runnable(name)
        if runnable is None:
            return (
                [],
                {},
                (
                    {
                        "error": f"scenario '{name}' must be an existing .yaml inside the target's scenarios dir"
                    },
                    400,
                ),
            )
        scenario_arg = (
            runnable.arg if runnable.materials else os.path.relpath(runnable.arg, bundle_dir)
        )
        if _escapes(scenario_arg):
            return (
                [],
                {},
                (
                    {"error": f"scenario '{name}' is not under the config's directory"},
                    400,
                ),
            )
        # Judged on the resolved path, since a scope may resolve two spellings to one file (BE-0484).
        if any(r.scenario == scenario_arg for r, _ in requests):
            return [], {}, ({"error": f"scenario '{name}' is named more than once"}, 400)
        sources[name] = _scenario_source(runnable)
        requests.append(
            (
                RunIntent(
                    scenario=scenario_arg,
                    target=target,
                    config=config_arg,
                    platform=platform,
                    app_path=app_path,
                ),
                dict(runnable.materials),
            )
        )
    return requests, sources, None


def _batch_application(
    state: ServeState, binding: ConfigBinding, org: str, app_path: str, *, ships_files: bool
) -> tuple[str | None, tuple[Any, int] | None]:
    """Store a fan-out's application for a worker that receives no copy of it, or say why not.

    Returns the stored binary's sha256, which the lease signs a GET for (BE-0448, BE-0413), or None
    when there is no binary (a web target, BE-0484) or the worker already receives it: an uploaded
    bundle carries it, and a job that ships no files names the config's directory, which a worker on
    this machine reads. A job whose files travel as materials with no bundle has only the config's
    directory on this server to take the binary from, so the `appPath` must name a file inside it —
    never an absolute path, or one that leaves through `..` or a symbolic link, since the server
    would otherwise hand a file of its own host to the worker and to Device Farm (BE-0051).
    """
    if not app_path or not ships_files or binding.upload is not None:
        return None, None
    if state.object_store is None:
        return None, (
            {
                "error": "the target's appPath cannot reach a worker: this server has no object "
                "store to deliver the application through"
            },
            400,
        )
    root = binding.cwd.resolve()
    app = Path(app_path)
    resolved = (root / app).resolve()
    if app.is_absolute() or not resolved.is_relative_to(root):
        return None, ({"error": f"appPath {app_path!r} is not under the config's directory"}, 400)
    if not resolved.is_file():
        return None, ({"error": f"appPath {app_path!r} names no file on this server"}, 400)
    # Hash and upload one snapshot of the bytes: a build that rewrites the file in between would
    # otherwise store bytes under a digest they do not have, and the worker's check would refuse them.
    with tempfile.TemporaryDirectory(prefix="bajutsu-app-") as tmp:
        snapshot = Path(tmp) / "app"
        shutil.copyfile(resolved, snapshot)
        sha = _sha256(snapshot)
        key = artifact_store_key(state.object_store_prefix, org, "binary", sha)
        refusal = _put_once(
            state, key, snapshot, "application/octet-stream", what="the application", of=resolved
        )
    return (None, refusal) if refusal is not None else (sha, None)


def _sha256(path: Path) -> str:
    """*path*'s sha256, read in chunks so a large binary never sits in memory whole."""
    digest = hashlib.sha256()
    with path.open("rb") as src:
        while chunk := src.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _put_once(
    state: ServeState, key: str, path: Path, content_type: str, *, what: str, of: Path
) -> tuple[Any, int] | None:
    """Store *path* under its content-addressed *key* unless it is already there, or say why not."""
    assert state.object_store is not None  # each caller refused a server without one
    try:
        if not state.object_store.exists(key):
            state.object_store.put_file(key, path, content_type=content_type)
    except Exception as e:  # SDK-specific errors vary by backend (S3 vs GCS), as `bind_artifact`
        _logger.warning("could not store %s %s", what, of, exc_info=True)
        return {"error": f"could not store {what}: {e}"}, 502
    return None


def _bundle_refusal(
    cfg: Path, root: Path, requests: list[RunIntent], *, needs_app: bool = True
) -> tuple[Any, int] | None:
    """Why the config's directory cannot travel as a fan-out's bundle, or None.

    Each refusal names what the worker would otherwise only find on the device cloud, after the
    upload.
    """
    if cfg.resolve().parent != root.resolve():
        return {"error": f"config is not at the root of its directory {root}"}, 400
    try:
        loaded = load_config_file(cfg)
    except (OSError, ValueError, yaml.YAMLError) as e:
        return {"error": f"cannot read the config: {e}"}, 400
    # The worker confines the bundle's config to wherever it extracts it (`validate_bundle_config`),
    # so confine against a directory that is not this one: an absolute path into this directory
    # passes here and escapes there.
    with tempfile.TemporaryDirectory(prefix="bajutsu-bundle-root-") as elsewhere:
        for name in loaded.targets:
            try:
                resolve(loaded, name).rebased(Path(elsewhere), confine=True)
            except ValueError as e:
                return {"error": f"target '{name}': {e}"}, 400
    first = requests[0]
    for rel in (first.app_path, *(r.scenario for r in requests)):
        if is_package_excluded(PurePosixPath(rel).parts):
            return {"error": f"{rel!r} is under a directory a Device Farm package leaves out"}, 400
    if needs_app and first.app_path and not (root / first.app_path).is_file():
        return {"error": f"appPath {first.app_path!r} names no file on this server"}, 400
    return None


def _store_config_dir(
    state: ServeState, cfg: Path, root: Path, org: str
) -> tuple[str | None, tuple[Any, int] | None]:
    """Zip *root* into the object store under *org*'s upload key, returning the archive's sha256."""
    assert state.object_store is not None  # `_config_dir_bundle` refused a server without one
    with tempfile.TemporaryDirectory(prefix="bajutsu-bundle-") as tmp:
        archive = Path(tmp) / "bundle.zip"
        try:
            # A worker finds a bundle's config by its conventional name, so the config travels
            # under it whatever this server calls the file.
            build_package(
                [(root, ".")],
                archive,
                extra_texts={_BUNDLE_CONFIG: cfg.read_text(encoding="utf-8")},
                exclude_arcnames={_BUNDLE_CONFIG},
            )
        except (OSError, DeviceFarmError) as e:
            return None, ({"error": f"could not package the config's directory: {e}"}, 500)
        sha = _sha256(archive)
        key = upload_store_key(state.object_store_prefix, org, sha)
        refusal = _put_once(
            state, key, archive, "application/zip", what="the config's directory", of=root
        )
    return (None, refusal) if refusal is not None else (sha, None)


def _config_dir_bundle(
    state: ServeState,
    binding: ConfigBinding,
    org: str,
    requests: list[tuple[RunIntent, dict[str, str]]],
    *,
    ships_files: bool,
    needs_app: bool = True,
) -> tuple[dict[str, Any] | None, list[tuple[RunIntent, dict[str, str]]], tuple[Any, int] | None]:
    """Ship the config's directory as the bundle of a fan-out off the server's disk, or say why not.

    A job naming its files by their paths here is pinned to a worker on this machine, and a
    device-cloud worker takes no such pin, so the job would never lease (BE-0465). The directory
    travels whole, minus what a Device Farm package leaves out, so a scenario keeps the fixtures,
    components, and binary it references. Returns the bundle reference every job of the fan-out
    shares, in `Upload.worker_ref`'s shape, and the requests renamed to the bundled config. A job
    that already ships its files, or an uploaded bundle, gets no bundle and its requests unchanged.
    """
    if ships_files or binding.upload is not None:
        return None, requests, None
    if state.object_store is None:
        return (
            None,
            requests,
            (
                {
                    "error": "the config's directory cannot reach a worker: this server has no object "
                    "store to deliver it through"
                },
                400,
            ),
        )
    cfg, root = binding.config, binding.cwd
    assert cfg is not None  # start_run_set refused a binding with no config
    if refused := _bundle_refusal(cfg, root, [r for r, _ in requests], needs_app=needs_app):
        return None, requests, refused
    sha, store_err = _store_config_dir(state, cfg, root, org)
    if store_err:
        return None, requests, store_err
    bundled = [(replace(r, config=_BUNDLE_CONFIG), m) for r, m in requests]
    return {"id": sha, "artifacts": None, "scenarios_filename": None}, bundled, None


# A caller-chosen group key (BE-0484): wide enough for a CI run's coordinates, `gha/<run>/<attempt>`.
_GROUP_KEY = re.compile(r"[A-Za-z0-9._/:-]{1,128}")
# The commit a `github-check` selection checks: a full lowercase SHA-1, as the event payload names it.
_HEAD_SHA = re.compile(r"[0-9a-f]{40}")


def _notify_selections(
    state: ServeState, raw: object, actor: str | None
) -> tuple[list[dict[str, str]] | None, str | None, tuple[Any, int] | None]:
    """The sinks a `run-set` request selects and the repository its checks go to (BE-0500).

    A selection names a sink the operator defined, never a URL, so no request can make the server
    send a request anywhere the operator did not list. The repository is the one the caller's
    machine session verified, so a workflow writes checks to its own repository alone.
    """
    from bajutsu.serve.group_notify import GITHUB_CHECK
    from bajutsu.serve.sessions.principal import machine_repository

    if raw is None:
        return None, None, None
    if not isinstance(raw, list) or not all(isinstance(s, dict) for s in raw):
        return None, None, ({"error": "notify must be a list of sink selections"}, 400)
    selections: list[dict[str, str]] = []
    for item in raw:
        name = item.get("sink")
        sink = state.group_sinks.get(name) if isinstance(name, str) else None
        if sink is None:
            return (
                None,
                None,
                ({"error": f"notify names no sink this server defines: {name!r}"}, 400),
            )
        if any(s["sink"] == name for s in selections):
            return None, None, ({"error": f"notify selects sink {name!r} more than once"}, 400)
        extra = set(item) - {"sink", "headSha"}
        if extra:
            return None, None, ({"error": f"notify takes no {', '.join(sorted(extra))}"}, 400)
        head_sha = item.get("headSha")
        if sink.format == GITHUB_CHECK and not (
            isinstance(head_sha, str) and _HEAD_SHA.fullmatch(head_sha)
        ):
            return (
                None,
                None,
                (
                    {"error": f"sink {name!r} needs headSha: 40 lowercase hexadecimal digits"},
                    400,
                ),
            )
        selections.append({"sink": name, "headSha": str(head_sha)})
    repository = machine_repository(actor)
    if selections and repository is None:
        return (
            None,
            None,
            (
                {
                    "error": "notify needs a machine session (a CI job's OIDC exchange): the checks go "
                    "to the repository it verified"
                },
                400,
            ),
        )
    # Sorted, so a retry listing the same sinks in another order matches the request digest.
    return sorted(selections, key=lambda s: s["sink"]) or None, repository, None


def _run_set_refusal(state: ServeState, body: dict[str, Any]) -> tuple[Any, int] | None:
    """Why `run-set` refuses *body* on this server before reading any target, or None."""
    if body.get("deviceBudget") is not None:
        return {
            "error": "deviceBudget was removed (BE-0452): the device-cloud worker bounds its jobs "
            "with maxJobConcurrency in its worker.yaml"
        }, 400
    key = body.get("groupKey")
    if key is not None and not (isinstance(key, str) and _GROUP_KEY.fullmatch(key)):
        return {"error": "groupKey must be 1-128 characters of letters, digits, and . _ / : -"}, 400
    if body.get("environment") is not None:
        return {
            "error": "run-set takes no environment (BE-0484): each job routes by its target's "
            "platform to any worker that serves it"
        }, 400
    if state.repository is None:
        # The server runs no job itself (BE-0449), so a fan-out needs the queue.
        return {
            "error": "run-set needs a queue and a worker serving the target's platform; this "
            "server has no queue"
        }, 400
    return None


def _group_routes(
    state: ServeState,
    cfg: Path,
    target: str,
    scope: ScenarioScope | _OverrideScope,
    names: list[str],
    command_needs: dict[str, list[str]],
    sources: Mapping[str, ConfigSource],
) -> tuple[list[list[str]], tuple[Any, int] | None]:
    """Each named scenario's routing tokens, or the refusal naming one no live worker can run.

    A group job routes as a plain run does, by its target's tokens and its scenario's `cap:` and
    `setting:` tokens, plus the run-intent token (BE-0484). The live workers are read once, and each
    distinct scenario text's needs once, so registration costs one parse per distinct scenario.
    """
    assert state.repository is not None  # _run_set_refusal refused a server with no queue
    base = [*group_capabilities(cfg, target), RUN_INTENT_CAPABILITY]
    live = list(state.repository.live_worker_capabilities())
    directory = scope.directory()
    needs_of: dict[tuple[str | None, ConfigSource], dict[str, list[str]]] = {}
    routes: list[list[str]] = []
    for name in names:
        text = scope.read(name)
        key = (text, sources[name])
        if key not in needs_of:
            needs_of[key] = {
                **scenario_route_needs(cfg, target, "", text, directory),
                **merge_needs(command_needs, scenario_command_needs(text, sources[name])),
            }
        needs = needs_of[key]
        capabilities = sorted({*base, *needs})
        if missing := route_refusal(capabilities, live):
            lines = [f"{token} (needed by {'; '.join(needs.get(token, []))})" for token in missing]
            return [], (
                {
                    "error": f"no live worker can run scenario '{name}' on its route; missing "
                    + ", ".join(lines),
                    "missing": missing,
                },
                400,
            )
        routes.append(capabilities)
    return routes, None


def _run_capabilities(
    state: ServeState,
    org: str,
    session: str | None,
    cfg: Path,
    target: str,
    backend: str,
    body: dict[str, Any],
    overrides: ArtifactOverrides | None,
    grid_capabilities: list[str] | None,
    *,
    rebuild_platform: str | None = None,
    command_needs: dict[str, list[str]] | None = None,
) -> tuple[list[str], tuple[Any, int] | None]:
    """The tokens a run job routes by, or the refusal when no live worker's routes can run it.

    Beside its platform and host (or its grid's environment), the job requires a `cap:` token for
    each capability its steps need and a `setting:` token for each setting it puts in effect, on the
    route each target resolves to (BE-0467). A forced build (*rebuild_platform*) requires
    `build:<platform>`, so only a worker whose `worker.yaml` builds that platform's app takes it. A job no live worker can serve stays queued; it is
    refused only when a live worker drives its route and none advertises every token it needs.
    """
    base_caps = (
        grid_capabilities
        if grid_capabilities is not None
        else target_capabilities(cfg, target, backend)
    )
    scope = state.for_org(org).scenarios.scope(target, session=session, org=org)
    needs = scenario_route_needs(
        cfg,
        target,
        backend,
        _scenario_text(state, org, session, target, body, overrides),
        scope.directory() if scope is not None else None,
        tags=str(body.get("tag") or ""),
        exclude=str(body.get("exclude") or ""),
        grid=grid_capabilities is not None,
    )
    if rebuild_platform:
        needs = {**needs, build_capability(rebuild_platform): ["rebuild"]}
    needs = {**needs, **(command_needs or {})}
    capabilities = sorted({*base_caps, *needs})
    if state.repository is not None and (
        missing := route_refusal(capabilities, state.repository.live_worker_capabilities())
    ):
        lines = [f"{token} (needed by {'; '.join(needs.get(token, []))})" for token in missing]
        return capabilities, (
            {
                "error": "no live worker can run this scenario on its route; missing "
                + ", ".join(lines),
                "missing": missing,
            },
            400,
        )
    return capabilities, None


def _scenario_text(
    state: ServeState,
    org: str,
    session: str | None,
    target: str,
    body: dict[str, Any],
    overrides: ArtifactOverrides | None,
) -> str | None:
    """The requested scenario file's text from the target's own store, or None when unreadable.

    An override's scenarios travel as a stored artifact the server does not open here, so it gives
    None too.
    """
    if overrides is not None and overrides.scenarios is not None:
        return None
    scope = state.for_org(org).scenarios.scope(target, session=session, org=org)
    return scope.read(str(body["scenario"])) if scope is not None else None


def _grid_mix_refusal(cfg: Path, target: str, text: str | None) -> tuple[Any, int] | None:
    """Why an `appium` run of *text* cannot dispatch: a scenario mixing a grid and a local target.

    The job routes by `environment:appium` alone, so a worker the grid serves has no claim on the
    host a local target needs; such a scenario runs through `--worker-config` on a machine that has
    both (BE-0452). The grid serves iOS targets today.
    """
    if text is None:
        return None
    try:
        scenarios = load_scenario_file(text).scenarios
    except (ValueError, yaml.YAMLError):
        return None  # the run itself reports a malformed file
    platforms = target_platforms(cfg)
    for scenario in scenarios:
        local = [n for n in scenario.target_names or [target] if platforms.get(n, "ios") != "ios"]
        if local:
            return {
                "error": f"scenario '{scenario.name}' mixes the appium grid's iOS targets with "
                f"local target(s) {', '.join(local)}; run it with --worker-config on a machine "
                "that has both"
            }, 400
    return None


def _run_environment(body: dict[str, Any]) -> tuple[list[str] | None, tuple[Any, int] | None]:
    """The routing the plain run request's `environment` asks for: ``(capabilities, error)``.

    Absent, the job stays local and routes as before (None). `appium` alone is accepted (BE-0452):
    the job then requires `environment:appium` and no `platform:*` or `host:*` token, since the grid
    owns the device and its host, as for a Device Farm job.
    """
    environment = body.get("environment")
    if environment is None:
        return None, None
    if environment != APPIUM:
        return None, (
            {"error": f"environment must be {APPIUM!r} on a run request, not {environment!r}"},
            400,
        )
    return [environment_capability(APPIUM)], None


# Each return is a distinct HTTP status from a validation guard — the early-return shape RET505
# itself asks for (BE-0386). Those guards are also what the complexity and branch counts tally, so
# C901 and PLR0912 are exempted for the same reason; the self-contained steps, `_batch_requests` and
# `_batch_application`, are already split.
def start_run_set(  # noqa: C901, PLR0911, PLR0912
    state: ServeState,
    body: dict[str, Any],
    *,
    actor: str | None = None,
    session: str | None = None,
    machine_org: str | None = None,
    ci_job: dict[str, str] | None = None,
) -> tuple[Any, int]:
    """Fan out a scenario-set request into one job per scenario (BE-0336 Unit 3).

    A neutral dispatch surface: the request names a `target`, the batch provider its runs go to as
    `environment` (BE-0452: where a run happens is a choice per run, not a property of the target),
    and, optionally, a `scenarios` subset (omitted = every scenario in the target's dir, or in the
    `scenariosArtifact` zip when one is named). `binaryArtifact` / `scenariosArtifact` override
    those legs for every job, as on `start_run` (BE-0431). Each
    scenario becomes its own Job carrying a per-scenario run intent (BE-0484). The jobs are written
    as one group, all or nothing, and the concurrency caps apply when a worker leases them. Returns
    the job ids and the id of the group they form, which `job_group_view` reads back. An optional
    `groupKey` makes a retry idempotent: the same key and request return the existing group, and the
    same key with a different request is refused with 409.

    Each job requires `environment:<provider>` (BE-0448) until BE-0484 unit 5, and `job:run-intent`,
    so only a worker that registered the provider and resolves an intent leases it. It ships what a
    worker without the project needs: the config and scenario as materials when the scenario store
    yields them, else the bound bundle or the config's directory, which the job names as its own.
    """
    binding = state.binding_for(session, state.org_for(actor, machine_org))
    cfg = binding.config
    if cfg is None:
        return {"error": "open a config first"}, 400
    if not body.get("target"):
        return {"error": "target is required"}, 400
    if refused := _run_set_refusal(state, body):
        return refused
    assert state.repository is not None  # _run_set_refusal refused a server with no queue
    target = str(body["target"])
    org, forbidden = _resolve_org_or_forbid(state, target, actor, session, machine_org)
    if forbidden:
        return forbidden
    scope = state.for_org(org).scenarios.scope(target, session=session, org=org)
    if scope is None:
        return {"error": f"target '{target}' has no scenarios dir"}, 400
    platform, app_path = target_batch_info(cfg, target)
    if platform not in ("android", "ios", "web"):
        return {"error": f"run-set supports android, ios, or web targets, not {platform!r}"}, 400
    # A device-cloud worker serving the platform could lease the job and would have nothing to
    # install; a browser installs nothing.
    if not app_path and platform != "web":
        return {"error": f"target '{target}' has no subject.path to install on the device"}, 400
    overrides, override_err = _artifact_overrides(state, body, cfg, target, org)
    if override_err:
        return override_err
    listing: _OverrideListing | None = None
    if overrides is not None and overrides.scenarios is not None:
        if scope.directory() is None and binding.upload is None:
            # This store ships scenarios as materials, so an override would leave nothing for them
            # to travel in but the config's whole directory, a Git checkout included (#2646).
            return {
                "error": "scenariosArtifact on run-set needs an uploaded config bundle when this "
                "server's scenarios travel as materials"
            }, 400
        listing, listing_err = _override_listing(state, org, cfg, target, overrides.scenarios)
        if listing_err:
            return listing_err
    # Which scenarios to fan out: the requested subset, or every scenario in the target's dir (or
    # in the override zip).
    requested = body.get("scenarios")
    if requested is None and listing is not None:
        names = listing.names()
        if not names:
            return {
                "error": f"scenariosArtifact holds no .yaml directly under {listing.rel}/, "
                f"the scenarios dir of target '{target}'"
            }, 400
    elif requested is None:
        names = [entry["file"] for entry in scope.list()]
    elif isinstance(requested, list) and all(isinstance(s, str) for s in requested):
        names = requested
    else:
        return {"error": "scenarios must be a list of scenario file names"}, 400
    if not names:
        return {"error": f"target '{target}' has no scenarios to run"}, 400
    # Resolve every scenario to its trusted runnable *before* dispatching any, so an unknown name
    # fails the whole request closed rather than leaving a partial fan-out behind (BE-0051 confines
    # each to the target's own dir). The config's directory is the bundle the worker packages, so
    # the request's paths are relative to it. The appPath stays as the config writes it, a logical
    # reference the worker resolves against the same directory (BE-0448).
    config_arg = os.path.relpath(cfg, binding.cwd)
    if _escapes(config_arg):
        return {"error": f"config is not under its bundle directory {binding.cwd}"}, 400
    resolved: ScenarioScope | _OverrideScope = scope
    if listing is not None:
        # An override's entries ship no materials, so the fan-out takes a bundle's path below and
        # the worker copies that tree, binary included, before placing the override.
        override_scope, scope_err = _override_scope(cfg, listing, names)
        if scope_err:
            return scope_err
        assert override_scope is not None
        resolved = override_scope
    requests, sources, requests_err = _run_intents(
        resolved,
        names,
        bundle_dir=binding.cwd,
        target=target,
        config_arg=config_arg,
        platform=platform,
        app_path=app_path or "",
    )
    if requests_err:
        return requests_err
    routes, route_err = _group_routes(
        state,
        cfg,
        target,
        resolved,
        names,
        _command_needs(cfg, target, binding),
        {name: source or _config_source(binding) for name, source in sources.items()},
    )
    if route_err:
        return route_err
    label, label_err = _run_label(binding, body)
    if label_err:
        return label_err
    fail_fast = body.get("failFast", False)
    if not isinstance(fail_fast, bool):
        return {"error": "failFast must be a boolean"}, 400
    selections, repository, notify_err = _notify_selections(state, body.get("notify"), actor)
    if notify_err:
        return notify_err
    notify = (
        {"repository": repository, "target": target, "sinks": selections} if selections else None
    )
    # Last of the checks: snapshotting the binary reads and copies it whole, so every plain body
    # refusal above stays free.
    ships_files = bool(requests[0][1])
    if overrides is not None and ships_files:
        # The worker builds an override tree from the config material of this name alone
        # (`_override_workspace`), as `start_run` names it.
        requests = [(replace(r, config=_BUNDLE_CONFIG), m) for r, m in requests]
    # A binary override replaces the bound binary, so neither the snapshot nor the bundle check
    # needs it on this server.
    bound_app = "" if overrides is not None and overrides.binary is not None else app_path or ""
    batch_app, app_err = _batch_application(state, binding, org, bound_app, ships_files=ships_files)
    if app_err:
        return app_err
    bundle, requests, bundle_err = _config_dir_bundle(
        state, binding, org, requests, ships_files=ships_files, needs_app=bool(bound_app)
    )
    if bundle_err:
        return bundle_err
    config_text = cfg.read_text(encoding="utf-8")
    app_digest = _app_digest(batch_app, bundle, binding)
    config_source = _source_flag(binding)
    jobs: list[Job] = []
    for name, (request, materials), capabilities in zip(names, requests, routes, strict=True):
        if materials:
            # The scenario store ships the scenario text, so the worker has no project on disk: the
            # config travels too, at the bundle-relative path the request names.
            materials[request.config] = config_text
        job = Job(
            intent=replace(request, config_source=config_source),
            materials=materials,
            scenario_source=sources[name] or "",
            materialize_baselines=binding.upload is None,
            provenance=_provenance(binding, overrides),
            overrides=overrides,
            actor=actor,
            org=org,
            label=label,
            capabilities=capabilities,
            batch_app=batch_app,
            bundle=bundle,
        )
        _prepare_job(state, job, binding=binding)
        jobs.append(job)
    return _register_group(
        state,
        jobs,
        key=str(body.get("groupKey") or uuid.uuid4().hex),
        digest=_request_digest(
            target,
            [r.scenario for r, _ in requests],
            config_text,
            app_digest,
            label,
            fail_fast,
            notify,
            overrides,
        ),
        compat_key=_compat_key(config_text, app_digest, platform, target),
        fail_fast=fail_fast,
        notify=notify,
        audit=(actor, org, target, ci_job),
    )


def _register_group(
    state: ServeState,
    jobs: list[Job],
    *,
    key: str,
    digest: str,
    compat_key: str,
    fail_fast: bool,
    notify: dict[str, Any] | None,
    audit: tuple[str | None, str, str, dict[str, str] | None],
) -> tuple[Any, int]:
    """Write *jobs* to the queue as one group, all or nothing, and admit them once written (BE-0484).

    The jobs bypass `try_register`: the caps apply when a worker leases them, so none cuts a group
    short, and a retry of the key never meets a half-written fan-out.
    """
    from bajutsu.serve.server.db import QueuedJob
    from bajutsu.serve.server.worker_job import job_spec

    assert state.repository is not None  # _run_set_refusal refused a server with no queue
    actor, org, target, ci_job = audit
    rows: list[QueuedJob] = []
    group_id = uuid.uuid4().hex
    for job, job_id in zip(jobs, state.reserve_job_ids(len(jobs)), strict=True):
        job.id, job.group_id, job.compat_key = job_id, group_id, compat_key
        spec = job_spec(job)
        if spec["cwd"] is not None:
            # A job naming files on the server's disk would need its `machine:` token, which no
            # group job carries; every fan-out ships its files, so this is a defect, not a request.
            raise ValueError(f"run-set job {job_id} ships none of its files")
        rows.append(
            QueuedJob(id=job_id, spec=spec, capabilities=sorted(set(job.capabilities)), actor=actor)
        )
    held = state.repository.register_job_group(
        group_id,
        org_id=org,
        key=key,
        digest=digest,
        compat_key=compat_key,
        jobs=rows,
        fail_fast=fail_fast,
        notify=notify,
    )
    if held is None:
        return {"error": f"groupKey {key!r} already names a different run-set request"}, 409
    if held != group_id:
        return {
            "groupId": held,
            "jobIds": [j["id"] for j in state.repository.group_jobs(held)],
        }, 200
    for job in jobs:
        _log_dispatched(state.admit(job))
    _record_audit(state, actor, org, "run-set", target, {"count": len(jobs)}, ci_job=ci_job)
    return {"groupId": group_id, "jobIds": [j.id for j in jobs]}, 200


def _request_digest(
    target: str,
    scenarios: list[str],
    config_text: str,
    app_digest: str | None,
    label: str | None,
    fail_fast: bool,
    notify: dict[str, Any] | None = None,
    overrides: ArtifactOverrides | None = None,
) -> str:
    """What a `run-set` request asks to run, so a repeated group key tells a retry from another
    request (BE-0484). The scenarios are a set: a retry need not list them in the same order. The
    notify selections and their repository join only when present (BE-0500), so a group registered
    before them keeps its digest."""
    config_digest = hashlib.sha256(config_text.encode()).hexdigest()
    parts: list[Any] = [target, sorted(scenarios), config_digest, app_digest, label, fail_fast]
    if notify is not None:
        parts.append(notify)
    if overrides is not None:
        # Joins only when present, as notify does, so a group registered before it keeps its digest.
        parts.append({"overrides": overrides.provenance})
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _app_digest(
    batch_app: str | None, bundle: dict[str, Any] | None, binding: ConfigBinding
) -> str | None:
    """The digest the fan-out's binary travels under: a stored snapshot, or the bundle holding it."""
    if batch_app is not None:
        return batch_app
    if bundle is not None:
        return str(bundle["id"])
    return binding.upload.sha256 if binding.upload is not None else None


def _compat_key(config_text: str, app_digest: str | None, platform: str, target: str) -> str:
    """What a worker may share between a group's jobs: the same config, binary, platform, target."""
    return hashlib.sha256(
        json.dumps([config_text, app_digest, platform, target]).encode()
    ).hexdigest()


def start_record(
    state: ServeState, body: dict[str, Any], *, actor: str | None = None, session: str | None = None
) -> tuple[Any, int]:
    """Author a scenario from a natural-language goal (the Record tab).  The authored file lands in
    the selected target's configured scenarios dir."""
    binding = state.binding_for(session, state.org_of(actor))
    cfg = binding.config
    if cfg is None:
        return {"error": "open a config first"}, 400
    if not body.get("goal") or not body.get("target"):
        return {"error": "goal and target are required"}, 400
    target = str(body["target"])
    org, forbidden = _resolve_org_or_forbid(state, target, actor, session)
    if forbidden:
        return forbidden
    scope = state.for_org(org).scenarios.scope(target, session=session, org=org)
    if scope is None:
        return {"error": f"target '{body['target']}' has no scenarios dir"}, 400
    authored = scope.authored(str(body.get("name") or "generated"))
    # Validate the device args the same way start_run does (BE-0051): no free-text backend or udid
    # reaches the spawned `bajutsu record` argv. The output path is confined by `authored` above.
    backend, udid, err = _target_device_args(cfg, target, body)
    if err:
        return err
    system_alert_handling, alert_err = _system_alert_handling_flag(body)
    if alert_err:
        return alert_err
    # On the server backend (authored.save set) the worker has no project on disk: ship the config
    # and use workspace-relative --out / --config; the worker persists the authored file afterward.
    on_worker = authored.save is not None
    materials: dict[str, str] = {}
    config_arg = str(cfg)
    if on_worker:
        config_arg = "bajutsu.config.yaml"
        materials[config_arg] = cfg.read_text(encoding="utf-8")
    cmd = record_command(
        authored.out,
        body["target"],
        str(body["goal"]),
        backend=backend,
        udid=udid,
        erase=_bool_flag(body, "erase"),
        system_alert_handling=system_alert_handling,
        headed=_bool_flag(body, "headed"),
        config=config_arg,
        config_source=_source_flag(binding),
    )
    app_path, build = target_build_info(cfg, body["target"])
    job, capped = _register_and_dispatch(
        state,
        Job(
            cmd=cmd,
            udids=_boot_targets(udid),
            app_path=app_path,
            build=build,
            build_platform=target_batch_info(cfg, str(body["target"]))[0] if build else None,
            out_path=authored.out,
            materials=materials,
            record_save=authored.save,
            actor=actor,
            org=org,
            capabilities=sorted(
                {
                    *target_capabilities(cfg, str(body["target"]), backend),
                    *_command_needs(cfg, str(body["target"]), binding),
                }
            ),
        ),
        binding=binding,
    )
    if capped:
        return capped
    assert job is not None
    _record_audit(state, actor, org, "record", str(body["target"]), {"goal": str(body["goal"])})
    # Report the saved ref on the server (what the UI loads), else the on-disk path.
    return {"jobId": job.id, "path": authored.save[1] if authored.save else authored.out}, 200


def start_crawl(
    state: ServeState, body: dict[str, Any], *, actor: str | None = None, session: str | None = None
) -> tuple[Any, int]:
    """Explore a target breadth-first and build a screen map (the Crawl tab).  The screen map is
    streamed into ``runs/<runId>/screenmap.json``; the returned ``runId`` lets the UI poll it."""
    binding = state.binding_for(session, state.org_of(actor))
    cfg = binding.config
    if cfg is None:
        return {"error": "open a config first"}, 400
    if not body.get("target"):
        return {"error": "target is required"}, 400
    target = str(body["target"])
    org, forbidden = _resolve_org_or_forbid(state, target, actor, session)
    if forbidden:
        return forbidden
    # run and record reject an unknown target through their scenarios scope; crawl has none, so it
    # checks here before the CLI's target-listing error can reach the job log.
    if unknown := unknown_target_error(cfg, target):
        return {"error": unknown}, 400
    # Two ways to warm-start an existing run (both take its runId from the UI): resume one pruned
    # branch tapped in the graph, or continue the whole remaining frontier (BE-0181). They're
    # mutually exclusive — one names a single branch, the other means "everything left". Anything
    # else is a fresh run under a new timestamp id.
    resume_src = str(body.get("resumeSrc", "") or "")
    resume_key = str(body.get("resumeKey", "") or "")
    resuming = bool(resume_src and resume_key and body.get("runId"))
    # Parse `continue` as a strict boolean (only a literal JSON `true` counts), like the other
    # tri-state flags, so a stray string such as "false" can't read as truthy.
    wants_continue = _bool_flag(body, "continue") is True
    # `continue` names an existing run to pick up, so it's meaningless without a runId — reject that
    # rather than silently reinterpreting it as a fresh crawl (which would leave the user's target run
    # untouched with no error).
    if wants_continue and not body.get("runId"):
        return {"error": "continue requires the runId of the crawl to continue"}, 400
    continuing = wants_continue and bool(body.get("runId"))
    if resuming and continuing:
        return {"error": "resume and continue are mutually exclusive"}, 400
    reuse_run = resuming or continuing
    run_id = str(body["runId"]) if reuse_run else new_run_id()
    # A reused run takes runId from the client; reject anything but a safe path segment so
    # `runs_dir / run_id` (the crawl's --out) can't escape runs_dir (BE-0051).
    if reuse_run and not valid_run_id(run_id):
        return {"error": "invalid runId"}, 400
    backend, udid, err = _target_device_args(cfg, target, body)
    if err:
        return err
    system_alert_handling, alert_err = _system_alert_handling_flag(body)
    if alert_err:
        return alert_err
    cmd = crawl_command(
        target,
        out=str(state.runs_dir / run_id),
        backend=backend,
        udid=udid,
        workers=_int(body.get("workers"), 1),
        max_screens=_int(body.get("maxScreens"), 50),
        max_steps=_int(body.get("maxSteps"), 200),
        erase=_bool_flag(body, "erase"),
        system_alert_handling=system_alert_handling,
        headed=_bool_flag(body, "headed"),
        config=str(cfg),
        resume_src=resume_src if resuming else "",
        resume_key=resume_key if resuming else "",
        continue_crawl=continuing,
        config_source=_source_flag(binding),
    )
    app_path, build = target_build_info(cfg, target)
    # Cap concurrency like run/record: crawl is long and device-heavy (BE-0051 slice 5).
    job, capped = _register_and_dispatch(
        state,
        Job(
            cmd=cmd,
            udids=_boot_targets(udid),
            app_path=app_path,
            build=build,
            build_platform=target_batch_info(cfg, target)[0] if build else None,
            actor=actor,
            org=org,
            capabilities=sorted(
                {
                    *target_capabilities(cfg, target, backend),
                    *_command_needs(cfg, target, binding),
                }
            ),
        ),
        binding=binding,
    )
    if capped:
        return capped
    assert job is not None
    _record_audit(state, actor, org, "crawl", target, {"runId": run_id})
    return {"jobId": job.id, "runId": run_id}, 200
