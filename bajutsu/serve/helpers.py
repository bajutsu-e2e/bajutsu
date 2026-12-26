"""Pure query, path, and validation helpers for ``bajutsu serve``.

These functions are free of server state and fully unit-testable on their own. The CLI command
builders that once lived here now sit in `serve/commands.py` (BE-0206).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, TypeGuard

import yaml

from bajutsu.common import _yaml
from bajutsu.common.backend_cli import simctl as _simctl
from bajutsu.common.backends import KNOWN_ACTUATORS, PLATFORMS, backend_override, resolve_actuators
from bajutsu.common.capability.command_policy import ConfigSource
from bajutsu.common.capability.worker_capability import RUNNER_RESOLVE_TOKEN
from bajutsu.common.config import (
    AndroidConfig,
    Config,
    Effective,
    IosConfig,
    resolve,
    unknown_target,
)
from bajutsu.common.config.schema import DEFAULT_BUILD_TIMEOUT_SECONDS
from bajutsu.common.devices.id import is_valid_device_id
from bajutsu.common.report.library import library_summary
from bajutsu.common.report.manifest import history_summary
from bajutsu.common.run_meta.files import is_soft_deleted
from bajutsu.common.run_meta.id import valid_run_id as valid_run_id
from bajutsu.common.scenario import Scenario, load_scenario_file
from bajutsu.serve.capabilities import (
    device_requirements,
    kind_capability,
    platform_capability,
    required_capabilities,
    required_host,
)
from bajutsu.serve.orgs import OrgConfig, load_serve_config

# Tokens a `--backend` may name: a platform (ios/android/web/fake) or a known actuator (xcuitest/…).
_VALID_BACKENDS = frozenset(PLATFORMS) | frozenset(KNOWN_ACTUATORS)
# A content-addressed upload's identity (see `valid_sha256`): exactly 64 lowercase hex characters.
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


# Environment variables a stored secret must never set in a job's environment: the shell and system
# variables a job relies on, and those that make an interpreter or the dynamic loader run code a
# job did not ask for. On a worker that several orgs share, a secret named `LD_PRELOAD` or
# `PYTHONSTARTUP` would otherwise run one org's code inside every later step of its job (BE-0449).
UNSAFE_ENV_VARS = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "SHELL",
        "LANG",
        "TERM",
        "PWD",
        "OLDPWD",
        "LOGNAME",
        "TMPDIR",
        "DISPLAY",
        "IFS",
        "ENV",
        "BASH_ENV",
        "PS4",
        "PROMPT_COMMAND",
        "NODE_OPTIONS",
        "NODE_PATH",
        "RUBYOPT",
        "RUBYLIB",
        "PERL5OPT",
        "PERL5LIB",
        "JAVA_TOOL_OPTIONS",
        "_JAVA_OPTIONS",
    }
)
# Whole families of the same kind: the loaders' `LD_*` / `DYLD_*`, the interpreter's `PYTHON*`, and
# Bajutsu's own `BAJUTSU_*`, which steer the worker and the run themselves.
UNSAFE_ENV_PREFIXES = ("LD_", "DYLD_", "PYTHON", "BAJUTSU_")


def unsafe_env_name(name: str) -> bool:
    """Whether *name* is a variable a stored secret may not set in a job's environment.

    The names compare exactly on POSIX, where `ld_preload` is a different variable from
    `LD_PRELOAD` and no loader or interpreter reads it. Windows folds the case of every
    environment name, so there any spelling of a denied name is denied.
    """
    key = name.upper() if os.name == "nt" else name
    return key in UNSAFE_ENV_VARS or key.startswith(UNSAFE_ENV_PREFIXES)


class ServeStartupError(ValueError):
    """A startup check refused the server's settings: a flag, an environment variable, or a file.

    Raised at each check site (a `--port 0` for a local start, a missing or unsafe key, a
    `--baselines` directory that encloses the server's own state), so the CLI prints the reason and
    exits 2. Any other `ValueError` keeps its traceback.
    """


_warned_env_names: set[tuple[str, str]] = set()
_warned_lock = threading.Lock()


def warn_unsafe_env_name(name: str, where: str) -> None:
    """Log, once per process for each *name* and *where*, that a denied variable name was dropped.

    The name alone is logged, never a value, so an operator learns why a secret or `ai.keyEnv`
    they set has no effect without the log disclosing it (BE-0449).
    """
    with _warned_lock:
        if (name, where) in _warned_env_names:
            return
        _warned_env_names.add((name, where))
    logging.getLogger(__name__).warning(
        "%s: ignoring %r — a secret may not set a loader, interpreter, shell, or BAJUTSU_* "
        "variable (see docs/guides/self-hosting/server.md)",
        where,
        name,
    )


def mask_secret(value: str) -> str:
    """Redact a secret for display: keep a short head and tail, hide the rest.

    The revealed head and tail together stay at or below a quarter of the value (at most four
    characters each), so a value under 16 characters is fully masked, at a fixed width, and nothing useful leaks.
    """
    reveal = min(4, len(value) // 8)
    if reveal < 2:
        # A fixed width, so a short secret's preview does not publish its exact length either.
        return "•" * 8 if value else ""
    return f"{value[:reveal]}…{value[-reveal:]}"


_RANGE_RE = re.compile(r"bytes=([0-9]*)-([0-9]*)")


def parse_byte_range(range_header: str | None, total: int) -> tuple[int, int] | None:
    """Parse a single ``Range: bytes=start-end`` request header against a body of *total* bytes.

    Returns the inclusive ``(start, end)`` byte offsets to serve, or None when *range_header* is
    absent, a multi-range list, or otherwise not a plain single range — the caller then serves the
    whole body as a normal 200. Raises ValueError when the header parses as a byte-range but isn't
    satisfiable (e.g. a start past *total*), so the caller can reply 416 instead of serving garbage.

    Without this, an HTML5 `<video>` can't seek: a report's video is served over HTTP by `bajutsu
    serve`, and every browser needs 206/`Content-Range` responses to fetch into a scrub target that
    isn't buffered yet — a 200-only server makes it silently restart from 0 instead."""
    if not range_header:
        return None
    match = _RANGE_RE.fullmatch(range_header.strip())
    if match is None:
        return None  # multi-range or unrecognized syntax: ignore, serve the whole body
    start_s, end_s = match.groups()
    if not start_s and not end_s:
        raise ValueError("empty range")
    if not start_s:  # suffix range: last N bytes
        suffix_length = int(end_s)
        if suffix_length == 0:
            raise ValueError("zero-length suffix range")
        start, end = max(0, total - suffix_length), total - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else total - 1
    if start > end or start >= total:
        raise ValueError("range not satisfiable")
    return start, min(end, total - 1)


def range_reply(data: bytes, range_header: str | None) -> tuple[int, bytes, dict[str, str]]:
    """The status/body/headers for serving *data* against an incoming ``Range`` header — the one
    206/416/200 reply shape both serve backends (the stdlib handler and the FastAPI app) emit for a
    report's `<video>` Range request, so a future header change can't drift between the two."""
    try:
        byte_range = parse_byte_range(range_header, len(data))
    except ValueError:
        return 416, b"", {"Content-Range": f"bytes */{len(data)}"}
    if byte_range is None:
        return 200, data, {"Accept-Ranges": "bytes"}
    start, end = byte_range
    headers = {"Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{len(data)}"}
    return 206, data[start : end + 1], headers


# The 302's target is a signed URL: a bearer credential for one org's artifact, and short-lived.
# A compliant cache won't store a bare 302 anyway (RFC 9111 §3 — 302 isn't heuristically cacheable),
# but proxies and CDNs have been seen caching one, and stale is the harmful direction here: the
# request URL (`/runs/<id>/<rel>`) doesn't name the org — only the actor does
# (`state.for_org(state.org_of(actor))`) — and no response here sends `Vary`, so a stored redirect
# outlives its signature and can reach the wrong caller. `no-store` is what forbids retention;
# `private` states the same intent for anything that keys on it. `s-maxage=0` is for the CDN that
# derives its edge TTL from a freshness lifetime alone: finding none, it applies its own default.
SIGNED_REDIRECT_CACHE_CONTROL = "private, no-store, s-maxage=0"

# The inline-bytes reply (a local store's artifact, or a `416`) is the same org-scoped-by-actor,
# not-by-URL situation as the redirect above, but 200/206 — unlike 302 — *are* on RFC 9110 §15.1's
# heuristically-cacheable list: a shared proxy storing and replaying one across two orgs' identical
# `/runs/<id>/<rel>` request is behavior the RFC permits, not misbehavior. `private` is the bound
# rather than `no-store` because it already forbids exactly that shared-cache replay (RFC 9111 §3),
# while `no-store` would additionally block the private cache the `<video>` Range/seek path reuses.
# What that leaves: a private cache may still store, so two logins in one browser profile can reach
# each other's bytes — accepted, since these replies carry no validator and get refetched anyway.
INLINE_ARTIFACT_CACHE_CONTROL = "private"


# --- query helpers ---


def summarize_scenario(file: str, path: str, text: str) -> dict[str, Any]:
    """One scenario file's UI summary: its *file* name, the *path*/ref the run command takes, the
    file-level ``description``, and each scenario's name + description. A parse failure degrades to
    a bare entry (no descriptions/names) so a malformed file still lists.  Shared by the local dir
    listing and the object-storage backing so the two never drift (BE-0015)."""
    description: str | None = None
    scenarios: list[dict[str, Any]] = []
    try:
        sf = load_scenario_file(text)
        description = sf.description
        scenarios = [{"name": s.name, "description": s.description} for s in sf.scenarios]
    except (OSError, ValueError):
        scenarios = []  # a malformed/unparseable file still lists as a bare entry (no names)
    return {
        "file": file,
        "path": path,
        "description": description,
        "scenarios": scenarios,
        "names": [s["name"] for s in scenarios],
    }


def list_scenarios(scenarios_dir: Path) -> list[dict[str, Any]]:
    """Every ``*.yaml`` under *scenarios_dir*: a path the run command can take, the file-level
    ``description``, and each scenario's name + description (for the UI)."""
    out: list[dict[str, Any]] = []
    for path in sorted(scenarios_dir.glob("*.yaml")):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            text = ""  # an unreadable / non-UTF-8 file (ValueError) still lists as a bare entry
        out.append(summarize_scenario(path.name, str(path), text))
    return out


# Parsed-config cache, keyed by the resolved path and a freshness stamp ``(st_mtime_ns, st_size)``.
# The serve config is read on most requests (targets/scenarios listing, org resolution); without this
# each one re-reads and re-validates the YAML. The entry is invalidated whenever the file's mtime or
# size changes; an edit that preserves both (a same-size rewrite that also keeps the timestamp) won't
# be noticed, which is acceptable for an operator-edited config. A lock guards the dict since serve
# handles requests on multiple threads.
_config_cache: dict[str, tuple[tuple[int, int], Config, dict[str, OrgConfig]]] = {}
_config_cache_lock = threading.Lock()


def _load_serve_config_cached(config_path: Path) -> tuple[Config, dict[str, OrgConfig]]:
    """The parsed config *and* its org model at *config_path*, cached by resolved path + file
    mtime/size so a request parses it at most once and unchanged files aren't re-parsed across
    requests. The core `Config` drops `orgs:`; the org model is recovered here (BE-0129). Raises on a
    read/validation error (callers handle it); a malformed-YAML error is normalized to `ValueError`
    so the callers' `except (OSError, ValueError)` covers it. Only successful parses are cached, so a
    fix to a bad config is picked up at once."""
    stat = config_path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    # Canonicalize the key so the same file via a relative/absolute/symlinked path shares one entry.
    key = str(config_path.resolve())
    with _config_cache_lock:
        cached = _config_cache.get(key)
        if cached is not None and cached[0] == stamp:
            return cached[1], cached[2]
    try:
        config, orgs = load_serve_config(config_path.read_text(encoding="utf-8"), path=config_path)
    except yaml.YAMLError as e:
        raise ValueError(str(e)) from e  # so callers catching ValueError handle a malformed config
    with _config_cache_lock:
        _config_cache[key] = (stamp, config, orgs)
    return config, orgs


def _load_config_cached(config_path: Path) -> Config:
    """The parsed config at *config_path* (org model discarded); see `_load_serve_config_cached`."""
    return _load_serve_config_cached(config_path)[0]


def load_serve_config_file(config_path: Path | None) -> tuple[Config, dict[str, OrgConfig]] | None:
    """The parsed config and its org model, or None if there is none or it can't be read/validated.
    Used where the org model is needed (resolving a user/target to its org).

    A read/validation failure is logged before collapsing to None: the OAuth sign-in gate (BE-0313)
    now depends on this succeeding, so a transient filesystem error or a config typo would otherwise
    lock out every login under a "user not allowed" message with no signal pointing at the real
    cause."""
    if config_path is None:
        return None
    try:
        return _load_serve_config_cached(config_path)
    except (OSError, ValueError):
        logging.getLogger(__name__).warning(
            "failed to load serve config at %s", config_path, exc_info=True
        )
        return None


def list_targets(config_path: Path) -> list[str]:
    try:
        return sorted(_load_config_cached(config_path).targets)
    except (OSError, ValueError):
        return []


def target_build_info(config_path: Path, target: str) -> tuple[str | None, str | None]:
    """``(app_path, build)`` for *target* from config — the built app's path and the shell
    command that builds it.  Either may be ``None`` (unset, a web target, or any load/resolve
    error); the run then proceeds without a build (and the runner reports a missing binary as
    before)."""
    try:
        eff = resolve(_load_config_cached(config_path), target)
    except (OSError, ValueError, KeyError):
        return (None, None)
    native = eff.platform_config
    # An iOS or Android target carries a build; a web target has no app binary to build.
    if isinstance(native, IosConfig | AndroidConfig):
        return (native.app_path, native.build)
    return (None, None)


def target_build_timeout(config_path: Path, target: str) -> float:
    """*target*'s `subject.buildTimeout`, or the default wherever `target_build_info` finds no build."""
    try:
        native = resolve(_load_config_cached(config_path), target).platform_config
    except (OSError, ValueError, KeyError):
        return DEFAULT_BUILD_TIMEOUT_SECONDS
    if isinstance(native, IosConfig | AndroidConfig):
        return native.build_timeout
    return DEFAULT_BUILD_TIMEOUT_SECONDS


def target_batch_info(config_path: Path, target: str) -> tuple[str | None, str | None]:
    """``(platform, app_path)`` for *target* — its resolved platform axis and the app artifact the
    worker that leases the batch installs (BE-0336 Unit 3). Both ``None`` on any load/resolve error,
    so a fan-out request against an unreadable config fails closed at the endpoint rather than
    crashing dispatch. Only an iOS/Android target carries an installable ``app_path``; a web
    target's sub-config has none. The platform, not a named environment, routes the batch
    (BE-0484)."""
    try:
        eff = resolve(_load_config_cached(config_path), target)
    except (OSError, ValueError, KeyError):
        return (None, None)
    app_path = getattr(eff.platform_config, "app_path", None)
    return (eff.platform, app_path)


def target_capabilities(config_path: Path, target: str, backend: str = "") -> list[str]:
    """The capability tokens a worker must advertise to run *target* (BE-0166): its resolved
    platform axis (`platform:ios` / `platform:web`) and the host operating system its driver is bound
    to (`host:darwin` for xcuitest, BE-0450).

    *backend* is the request's checked `backend` (BE-0452), which picks the driver the run selects,
    so a run sent to the fake driver requires no host its target's own driver would.

    Empty on any load/resolve error, so a job with an unreadable config routes as before: with no
    required capabilities it is servable by any worker (an empty set is always a subset in
    `can_serve`) — including one that can't actually run it — rather than crashing dispatch. In
    practice `start_run` resolves the same config a step earlier (`target_build_info`), so this
    error path is not reached on the normal dispatch flow.

    Raises:
        ValueError: *backend* names neither the target's platform, its actuator, nor `fake`. The
            dispatcher checks the request first (`request_backend_error`), so routing never widens
            a mismatched pair to any worker.
    """
    try:
        eff = resolve(_load_config_cached(config_path), target)
    except (OSError, ValueError, KeyError):
        return []
    backends = backend_override(backend, eff.backend)
    # The actuators `run` itself selects from, so the routing requirement and the worker's own check
    # judge the same drivers (BE-0450).
    required = required_capabilities(eff.platform, host=required_host(resolve_actuators(backends)))
    # The fake driver drives no device, so a run sent to it needs none of the family's devices.
    if backends == ["fake"]:
        return required
    return sorted({*required, *_family_requirements(eff)})


def group_capabilities(config_path: Path, target: str) -> list[str]:
    """The tokens every `run-set` job of *target* requires, before its scenario's own (BE-0484).

    Its platform, and for an iOS target the family tokens and a `kind:` token for each kind its runs
    take, so a device cloud never takes a Simulator target. No `host:` token: every actuator of a
    platform runs on one host, so a worker serving the platform serves the host. Empty on any
    load/resolve error, as `target_capabilities`.
    """
    try:
        eff = resolve(_load_config_cached(config_path), target)
    except (OSError, ValueError, KeyError):
        return []
    tokens = {platform_capability(eff.platform), *_family_requirements(eff)}
    if eff.platform == "ios":
        tokens |= {kind_capability(k) for k in _ios_kinds(eff)}
    return sorted(tokens)


def _ios_kinds(eff: Effective) -> list[str]:
    """The kinds an iOS target's runs take: the listed `kind`, else the one its driver implies.

    Empty for `any`: such a target's family and kind tokens ride in each candidate route's token
    set instead (`_any_kind_tokens`), since each kind needs its own.
    """
    from bajutsu.run.device_matrix import driven_kind

    listed = eff.conditions.get("kind")
    if listed == "any":
        return []
    return list(listed) if isinstance(listed, list) else [driven_kind(eff) or "simulator"]


def _any_kind_tokens(eff: Effective, kind: str, fan_out: bool) -> list[str]:
    """What one candidate kind of a `kind: any` iOS target needs of a worker beyond its route.

    The family tokens that follow the kind today, the `kind:` token of a fan-out job, and for a real
    device the runner token: an `any` target cannot pin a `testRunner`, so only a worker that
    resolves the runner itself may take it (BE-0518). An Android target needs none.
    """
    if eff.platform != "ios":
        return []
    tokens = device_requirements([kind], eff.conditions.get("family"))
    if fan_out:
        tokens.append(kind_capability(kind))
    if kind == "device":
        tokens.append(RUNNER_RESOLVE_TOKEN)
    return tokens


def _family_requirements(eff: Effective) -> list[str]:
    """The device-family tokens an iOS target's runs need of a worker, over every kind it lists.

    A serve job runs the target's whole kind list, so one worker must hold a fitting device of each
    kind (BE-0468).
    """
    if eff.platform != "ios":
        return []
    return device_requirements(_ios_kinds(eff), eff.conditions.get("family"))


def merge_needs(*parts: dict[str, list[str]]) -> dict[str, list[str]]:
    """Several token needs as one, keeping every reason a token is needed for."""
    out: dict[str, list[str]] = {}
    for part in parts:
        for token, why in part.items():
            out.setdefault(token, []).extend(why)
    return out


def scenario_command_needs(
    text: str | None,
    source: ConfigSource,
    *,
    tags: str = "",
    exclude: str = "",
    directory: Path | None = None,
    config_dir: Path | None = None,
    config_source: ConfigSource | None = None,
) -> dict[str, list[str]]:
    """The tokens the hook commands of scenario *text* need, each with why (BE-0501).

    Read off the file alone, so a job whose target or file refs do not resolve here still routes by
    its commands. Empty when there is no text or it does not load; the run judges it either way.

    Args:
        text: The scenario file's text, or None when the server cannot read it.
        source: Where the scenario came from.
        tags: The run's `--tag` selection, comma separated.
        exclude: The run's `--exclude` selection, comma separated.
        directory: The directory the scenario's refs resolve in; None when the server holds no tree
            (storage-backed scenarios), so a `hooks` component cannot be read here.
        config_dir: The directory a `hooks` component file must stay within (BE-0549).
        config_source: Where the job's config came from, for a component file outside *directory*.
    """
    from bajutsu.common.capability.command_policy import command_requirement
    from bajutsu.common.capability.route_tokens import hook_command_needs
    from bajutsu.common.scenario import select_scenarios
    from bajutsu.common.scenario.load_expanded import load_expanded_scenarios

    if text is None:
        return {}
    try:
        scenarios = load_scenario_file(text).scenarios
    except (ValueError, yaml.YAMLError):
        return {}
    include, skip = ([t.strip() for t in raw.split(",") if t.strip()] for raw in (tags, exclude))
    selected = [s for s in select_scenarios(scenarios, include, skip) if s.hooks is not None]
    applying = [s for s in selected if s.hooks is not None and s.hooks.use]
    if applying and directory is not None and config_dir is not None:
        # The run reads each component's own entries, so route by them rather than by the use list.
        try:
            expanded = load_expanded_scenarios(
                directory / "scenario.yaml", directory, config_dir=config_dir, text=text
            )
        except (OSError, ValueError):
            pass  # the run preflight judges the file; fall back to asking for command lines
        else:
            return merge_needs(
                *(
                    _expanded_hook_needs(s, source, directory, config_source)
                    for s in select_scenarios(expanded, include, skip)
                    if s.hooks is not None
                )
            )
    return merge_needs(
        *(
            hook_command_needs(entries, source, f"{s.name}: hooks.{list_name}")
            for s in selected
            if s.hooks is not None
            for list_name, entries in s.hooks.lists.items()
        ),
        # Without the component file, the job asks for a worker that runs this source's command
        # lines rather than route by nothing.
        *({command_requirement(source): [f"{s.name}: hooks.use"]} for s in applying),
    )


def applies_hooks_component(*texts: str | None) -> bool:
    """Whether any of the YAML *texts* applies a `hooks` component through a `hooks.use` list.

    Read off the raw text, so it sees a target's `use` the config load has since expanded away.
    Text that does not parse applies none: the run reports that itself.
    """

    def walk(node: object) -> bool:
        if isinstance(node, dict):
            hooks = node.get("hooks")
            if isinstance(hooks, dict) and hooks.get("use"):
                return True
            return any(walk(v) for v in node.values())
        if isinstance(node, list):
            return any(walk(v) for v in node)
        return False

    for text in texts:
        if text is None:
            continue
        try:
            if walk(_yaml.safe_load(text)):
                return True
        except yaml.YAMLError:
            continue
    return False


def _expanded_hook_needs(
    scenario: Scenario, source: ConfigSource, directory: Path, config_source: ConfigSource | None
) -> dict[str, list[str]]:
    """The tokens an expanded scenario's hook entries need, a component's under both its sources.

    A component's command runs under the stricter mode of the applying file's source and its own
    (BE-0512), so the job needs a worker that runs both: a file inside *directory* came with the
    scenario, any other with the config.
    """
    from bajutsu.common.capability.route_tokens import hook_command_needs
    from bajutsu.common.runner.hook_commands import component_of

    assert scenario.hooks is not None
    parts: list[dict[str, list[str]]] = []
    for list_name, entries in scenario.hooks.lists.items():
        where = f"{scenario.name}: hooks.{list_name}"
        for entry in entries:
            parts.append(hook_command_needs([entry], source, where))
            component = component_of(entry)
            if component is not None and config_source is not None:
                inside = Path(component).resolve().is_relative_to(directory.resolve())
                if not inside:
                    parts.append(hook_command_needs([entry], config_source, where))
    return merge_needs(*parts)


def scenario_route_needs(
    config_path: Path,
    target: str,
    backend: str,
    text: str | None,
    directory: Path | None,
    *,
    tags: str = "",
    exclude: str = "",
    grid: bool = False,
    fan_out: bool = False,
) -> dict[str, list[str]]:
    """The `cap:`, `setting:`, and `route:` tokens a run of scenario *text* needs, each with why.

    A `kind: any` target left with several candidate routes needs one `routeset:` token instead,
    which a worker meets by holding every token of any one route (BE-0467, BE-0518).

    Read from the scenario and the target config the way the run preflight reads them, so the job
    reaches only a worker whose routes can run every step and apply every setting it needs.

    Empty when there is no text to read (an override's scenarios travel unopened) or it does not
    load, so such a job routes on its platform and host as before; the run preflight still judges it.

    Args:
        config_path: The bound config.
        target: The run's `--target`.
        backend: The run's checked `--backend`.
        text: The scenario file's text, or None when the server cannot read it.
        directory: The dir its file refs resolve in; None resolves none (server storage).
        tags: The run's `--tag` selection, comma separated.
        exclude: The run's `--exclude` selection, comma separated.
        grid: Whether the run goes to an Appium grid, which puts its iOS targets on the live route.
        fan_out: Whether the job is a `run-set` fan-out, which adds each route's `kind:` token.
    """
    if text is None:
        return {}
    import tempfile

    from bajutsu.common.target_lint import TargetRequired, required_route_tokens

    try:
        config = _load_config_cached(config_path)
    except (OSError, ValueError):
        return {}  # `target_capabilities` gives this job no routing either; dispatch reports it
    with tempfile.TemporaryDirectory() as empty:
        # An empty root keeps a file ref of a storage-backed scenario from reaching a host path.
        root = directory or Path(empty)
        try:
            return required_route_tokens(
                text,
                root / "scenario.yaml",
                lambda name: resolve(config, name),
                target,
                root=root,
                config_dir=config_path.parent if directory else root,
                backend=backend,
                tags=[t.strip() for t in tags.split(",") if t.strip()],
                exclude=[t.strip() for t in exclude.split(",") if t.strip()],
                grid=grid,
                fan_out=fan_out,
                kind_tokens=_any_kind_tokens,
            )
        except (TargetRequired, KeyError, OSError, ValueError) as e:
            # The run preflight judges the scenario anyway and fails it with the same cause, so the
            # job routes on its platform and host alone rather than being refused here.
            logging.getLogger(__name__).debug(
                "no route tokens for %s on %s: %s", config_path, target, e
            )
            return {}


def request_backend_error(config_path: Path, target: str, backend: str) -> str | None:
    """Why a request's *backend* cannot drive *target*, or None (BE-0452).

    The same check `--backend` makes: the target's platform, its actuator, or `fake`. An unreadable
    config or unknown target answers None, leaving that failure to the dispatcher's own checks.
    """
    try:
        eff = resolve(_load_config_cached(config_path), target)
    except (OSError, ValueError, KeyError):
        return None
    try:
        backend_override(backend, eff.backend)
    except ValueError as e:
        return str(e)
    return None


def target_platforms(config_path: Path) -> dict[str, str]:
    """Each target's declared platform, or an empty mapping on a load error."""
    try:
        config = _load_config_cached(config_path)
    except (OSError, ValueError):
        return {}
    return {name: t.platform for name, t in config.targets.items()}


def unknown_target_error(config_path: Path, target: str) -> str | None:
    """Why *target* names no target in the config at *config_path*, or None when it does.

    For an endpoint that would otherwise hand the name to a CLI job: the CLI's own error lists every
    target, and a job log reaches the caller, who on a multi-tenant server must not see other orgs'
    targets (BE-0471). An unreadable config answers None and is left to the job's own load error.
    """
    try:
        config = _load_config_cached(config_path)
    except (OSError, ValueError):
        return None
    return None if target in config.targets else unknown_target(config, target, list_targets=False)


def target_scenarios_dir(config_path: Path, target: str) -> Path | None:
    """The configured ``scenarios`` dir for *target*, or None (unset, or any load/resolve error).
    Mirrors ``target_build_info``; resolved relative to the run's working directory."""
    try:
        eff = resolve(_load_config_cached(config_path), target)
    except (OSError, ValueError, KeyError):
        return None
    return Path(eff.evidence_dirs.scenarios) if eff.evidence_dirs.scenarios else None


def list_fs(root: Path, sub: str | None) -> dict[str, Any]:
    """One directory listing for the UI's config picker: subdirectories and ``*.yml``/``*.yaml``
    files under *sub* (default *root*), confined to *root*.  Raises ValueError if *sub* escapes
    *root*.  ``parent`` is the dir to go up to, or None at *root* (the browse ceiling)."""
    base = root.resolve()
    here = (base / sub).resolve() if sub else base
    if here != base and base not in here.parents:
        raise ValueError("outside root")
    if not here.is_dir():
        raise ValueError("not a directory")
    dirs: list[str] = []
    files: list[str] = []
    for entry in sorted(here.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            dirs.append(entry.name)
        elif entry.suffix in (".yml", ".yaml"):
            files.append(entry.name)
    return {
        "cwd": str(here),
        "parent": None if here == base else str(here.parent),
        "dirs": dirs,
        "files": files,
    }


def list_simulators(simctl: _simctl.RunFn = _simctl.real_run) -> list[dict[str, Any]]:
    """Available simulators for the device picker (booted first): udid, name, runtime, booted.
    A run boots any picked-but-shut-down device first, so the UI can start from a cold list."""
    try:
        data = json.loads(simctl(_simctl.list_devices_cmd(), None))
    except _simctl.DeviceTimeout as exc:
        # A wedged host is folded like every other read failure here, so the picker keeps its
        # empty-on-failure contract; logging it is what keeps the wedge from passing silently,
        # matching what simctl.py's own probes do (BE-0363).
        logging.getLogger(__name__).warning("%s; reporting no simulators instead", exc)
        return []
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError, ValueError):
        return []
    sims: list[dict[str, Any]] = []
    for runtime, devices in (data.get("devices") or {}).items():
        label = _simctl.runtime_label(runtime)
        for d in devices:
            if not d.get("isAvailable", True) or not d.get("udid"):
                continue
            sims.append(
                {
                    "udid": d["udid"],
                    "name": d.get("name", "?"),
                    "runtime": label,
                    "booted": d.get("state") == "Booted",
                }
            )
    sims.sort(key=lambda s: (not s["booted"], s["name"]))
    return sims


def list_runs(runs_dir: Path) -> list[dict[str, Any]]:
    """Past runs under *runs_dir* (newest first), each summarized from its manifest.json for
    the history list.  Run ids are timestamps, so a reverse lexicographic sort is newest-first."""
    out: list[dict[str, Any]] = []
    if not runs_dir.is_dir():
        return out
    for d in runs_dir.iterdir():
        manifest = d / "manifest.json"
        if not (d.is_dir() and manifest.is_file()) or is_soft_deleted(d):
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        out.append(
            {
                "id": d.name,
                "ok": bool(data.get("ok")),
                "report": (d / "report.html").is_file(),
                # The scenario names, the counts, and any not-applicable count (BE-0452), read the
                # same way by every history list.
                **history_summary(data),
                # The failing step, evidence kinds, and thumbnail the evidence library row shows (BE-0554).
                **library_summary(data),
                # The run-history partition and the target axis (BE-0404 units 2-4). Both empty on a
                # run recorded before the stamp, which reads as "unlabeled" and so stays visible
                # under the label filter's empty-match fallback.
                "label": str(data.get("label") or ""),
                "target": str(data.get("target") or ""),
            }
        )
    out.sort(key=lambda r: r["id"], reverse=True)
    return out


def list_crawl_runs(runs_dir: Path) -> list[dict[str, Any]]:
    """Past crawl runs under *runs_dir* (newest first), each summarized from its screenmap.json.

    Unlike `list_runs`, which keys on manifest.json (a pass/fail scenario report a crawl never
    writes), this keys on screenmap.json — the one file every crawl streams regardless of outcome —
    so it is independent of whether a manifest also happens to exist. Each entry carries the
    screen/transition/crash counts the Crawl tab already shows and the names of the `crashes/*.yaml`
    and `flows/*.yaml` scenario files the run produced, so the UI can link straight to them via the
    existing `/runs/<id>/...` static mount. Run ids are timestamps, so a reverse sort is newest-first.
    """
    out: list[dict[str, Any]] = []
    if not runs_dir.is_dir():
        return out
    for d in runs_dir.iterdir():
        screenmap = d / "screenmap.json"
        if not (d.is_dir() and screenmap.is_file()) or is_soft_deleted(d):
            continue
        try:
            data = json.loads(screenmap.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        out.append(
            crawl_run_summary(
                d.name, data, _scenario_file_names(d / "crashes"), _scenario_file_names(d / "flows")
            )
        )
    out.sort(key=lambda r: r["id"], reverse=True)
    return out


def crawl_run_summary(
    run_id: str,
    screenmap: dict[str, Any],
    crash_files: list[str],
    flow_files: list[str],
) -> dict[str, Any]:
    """One crawl run's history-list entry, from its parsed screenmap.json and its crash/flow file names.

    Shared by the local filesystem scan (`list_crawl_runs`) and the object-store listing (BE-0190) so
    both backends emit an identical entry — the shape the Crawl tab consumes. *crash_files* /
    *flow_files* are the `crashes/*.yaml` / `flows/*.yaml` names the caller already resolved for its
    backend (a directory glob locally, object keys on the server).
    """
    return {
        "id": run_id,
        "screens": _list_len(screenmap.get("nodes")),
        "transitions": _list_len(screenmap.get("edges")),
        "crashes": _list_len(screenmap.get("crashes")),
        "crashFiles": crash_files,
        "flowFiles": flow_files,
        # Screens the run left with untried operations — what a full-frontier continuation
        # (BE-0181) would explore. Lets the Crawl tab offer "continue" only when >0.
        "frontier": _frontier_count(screenmap.get("plan")),
        "stopReason": str(screenmap.get("stop_reason") or ""),
    }


def _list_len(value: Any) -> int:
    """The length of *value* when it's a list, else 0 — so a missing or hand-corrupted screenmap
    count field (a dict, a scalar) summarizes as 0 instead of miscounting or raising."""
    return len(value) if isinstance(value, list) else 0


def _frontier_count(plan: Any) -> int:
    """Screens with a non-empty untried-operation list in *plan* — the size of a continuation's
    frontier. Tolerant of a missing or hand-corrupted `plan` (not a dict → 0), like `_list_len`."""
    if not isinstance(plan, dict):
        return 0
    return sum(1 for ops in plan.values() if isinstance(ops, list) and ops)


def _scenario_file_names(dir_: Path) -> list[str]:
    """Sorted `*.yaml` file names directly under *dir_* (a crawl's crashes/ or flows/), or []."""
    if not dir_.is_dir():
        return []
    # Only real files — a directory named `foo.yaml` also matches the glob and would become a dead link.
    return sorted(p.name for p in dir_.glob("*.yaml") if p.is_file())


# --- path helpers ---


def scenario_out_name(name: str) -> str:
    """A safe ``<stem>.yaml`` file name for an authored scenario.  ``name`` is the user's file name
    (or, lacking one, the goal); path separators and control chars are stripped so it can never
    escape its dir, and a blank / unusable name falls back to 'authored'.  A ``.yaml`` suffix is
    normalized so 'foo' and 'foo.yaml' name the same file.  The bare-name form, for a store with no
    filesystem dir (the server's object storage)."""
    stem = (name or "").strip().replace("/", "-").replace("\\", "-")
    if stem.endswith(".yaml"):
        stem = stem[: -len(".yaml")]
    stem = re.sub(r"[\x00-\x1f]", "", stem).strip(" .")
    if not stem or stem in {".", ".."}:
        stem = "authored"
    return f"{stem}.yaml"


def scenario_out_path(scenarios_dir: Path, name: str) -> Path:
    """A safe ``*.yaml`` path under *scenarios_dir* for an authored scenario named *name* (see
    `scenario_out_name` for the sanitization)."""
    return scenarios_dir / scenario_out_name(name)


def unique_scenario_path(
    path: Path, stamp: str | None = None, reserved: AbstractSet[Path] = frozenset()
) -> Path:
    """*path* if it's free, else the same stem with the run's date-time appended
    (``foo`` → ``foo-20260613-153045``), and a ``-2``, ``-3``… counter when that is taken too, so
    authoring a scenario never overwrites an existing one. *reserved* names paths already handed
    out whose file is not written yet (a queued record job), which count as taken."""
    if not path.exists() and path not in reserved:
        return path
    stamp = stamp or datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
    candidate = path.parent / f"{path.stem}-{stamp}.yaml"
    counter = 2
    while candidate.exists() or candidate in reserved:
        candidate = path.parent / f"{path.stem}-{stamp}-{counter}.yaml"
        counter += 1
    return candidate


def valid_backend(backend: str) -> bool:
    """Whether `backend` is one known platform/actuator token (not free text, not a list).
    Used to reject arbitrary `--backend` strings from a serve client before they reach argv; the
    spawned command then checks the token against the target's platform (BE-0452)."""
    return backend.strip() in _VALID_BACKENDS


def valid_udid(udid: str) -> bool:
    """Whether `udid` is a comma-list of safe device tokens (the shared `device_id` policy, e.g. a
    UUID, a serial, or `booted`), so a serve client can't pass surprising free text through to the
    run argv — in particular a leading `-` that xcrun/adb would read as an option."""
    tokens = [t.strip() for t in udid.split(",") if t.strip()]
    return bool(tokens) and all(is_valid_device_id(t) for t in tokens)


def valid_sha256(value: object) -> TypeGuard[str]:
    """Whether *value* is a full lowercase hex sha256 digest.

    Content-addressed uploads (BE-0243, BE-0268) name a bundle, an artifact, or a composition by such
    a digest, and every one of them becomes a path component or an object-store key. A digest that
    reaches the server from a client-shaped record, a compose request, or a queued job spec is
    untrusted, so it is checked here before it is ever joined onto a path — the shape alone rules out
    ``..``, a separator, and an absolute path. Narrowing (`TypeGuard`, not `TypeIs`) so a caller that
    guards on it need not also assert the value is a `str`: `TypeIs` is bidirectional, and a `False`
    answer here means the *shape* is wrong, which says nothing about the value not being a `str`."""
    return isinstance(value, str) and bool(_SHA256_RE.fullmatch(value))


def valid_scenario_ref(ref: str | None, *, allow_absolute: bool = False) -> bool:
    """Whether *ref* is an obviously safe scenario reference: a non-empty, NUL-free ``*.yaml`` with
    no ``..`` traversal (and, unless *allow_absolute*, a relative path).  A lightweight guard for a
    caller with no filesystem to resolve against — the server store, where a ref is a storage key —
    and for ordering the save handler's path error ahead of YAML parsing.  The local store still
    does full path-containment resolution (`_scenario_path`) on top of this, so it accepts an
    absolute path that lands inside its dir (the UI passes one)."""
    if not ref or "\x00" in ref:
        return False
    if not ref.endswith(".yaml"):
        return False
    pure = PurePosixPath(ref.replace("\\", "/"))  # treat a Windows separator as traversal too
    if ".." in pure.parts:
        return False
    return allow_absolute or not pure.is_absolute()


def valid_relative_key(key: str, *, allow_empty: bool = False) -> bool:
    """Whether *key* is a safe relative object-storage key segment (BE-0110): NUL-free, relative
    (no leading ``/``), and free of ``..`` traversal — so a client-supplied prefix or file path
    can't escape the base prefix the server prepends. *allow_empty* accepts the empty string, used
    for an optional per-run prefix (no extra segment)."""
    if not key:
        return allow_empty
    if "\x00" in key or key.startswith("/"):
        return False
    pure = PurePosixPath(key.replace("\\", "/"))  # a Windows separator counts as traversal too
    return ".." not in pure.parts and not pure.is_absolute()


def _scenario_path(scenarios_dir: Path, p: str | None) -> Path | None:
    """Resolve *p* (the path the UI passes for a scenario to read or save) to a ``*.yaml`` file
    inside *scenarios_dir*, or None if it would escape the dir or isn't a scenario file.  The
    file need not exist yet (saving a freshly authored scenario), but its parent must be the
    scenarios dir."""
    if not p:
        return None
    target = Path(p)
    if not target.is_absolute():
        target = scenarios_dir / target
    try:
        target = target.resolve()
    except ValueError:
        return None  # an invalid client path (e.g. an embedded NUL) is simply not a scenario
    base = scenarios_dir.resolve()
    if target != base and base not in target.parents:
        return None
    if target.suffix != ".yaml":
        return None
    return target
