"""Routing tokens for what each environment route can run and apply (BE-0467).

serve routes a job by capability tokens (BE-0166). Three kinds name an environment route, one of the
columns of the settings table (`settings_support.Route`):

- `cap:<route>:<capability>` — a step routed to a target on `<route>` needs the capability; a worker
  that drives `<route>` advertises every capability the route has.
- `setting:<route>:<key>` — a setting is in effect on a target on `<route>` that does not declare it
  ignored; a worker that drives `<route>` advertises every key the route supports or satisfies.
- `route:<route>` — the route itself (BE-0518). `is_route_token` leaves it out on purpose: unlike a
  `cap:` or `setting:` need, this token is the worker's own claim to drive the route right now, and a
  worker that cannot compute it must not be matched as if it could. The `can_serve` legacy fallback
  (`checks_routes`) therefore cannot strip it. Every iOS and Android job requires its route's token,
  so a worker from before BE-0467, which advertises none, takes no such job. That is the one break
  in the fallback's "an upgrade never strands a queue": upgrade the fleet together, and the server
  fails a job a retired `cap:android:` token left queued (`retire_stale_route_jobs`). A target whose
  `kind` is `any` needs one `routeset:` token (`route_set_token`) that holds each candidate route's
  whole token set, so a worker cannot take a capability from one route and a setting from another.

A platform alone is not enough, since the three iOS routes differ: a Mac serving the Simulator and an
attached iPhone advertises both routes' sets, so it never takes an `erase` job on the device route
and never turns away a Simulator job.

Both sides read the support table and the BE-0082 requirement table, the same two the run
preflight judges, so a job a worker can lease is one its run will accept. Pure: no device.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, get_args
from urllib.parse import quote

from bajutsu.common.capability import capability_preflight
from bajutsu.common.capability.command_policy import (
    COMMAND_EXECUTIONS_KEY,
    NAMED_COMMAND_PREFIX,
    ConfigSource,
    command_notices,
    command_requirement,
    named_requirement,
)
from bajutsu.common.capability.secret_scope import UNBOUND_SECRETS_KEY, unbound_notices
from bajutsu.common.capability.settings_support import (
    Route,
    route_for,
    route_settings,
    settings_in_effect,
)
from bajutsu.common.capability.worker_capability import (
    CAP_ROUTING_PREFIX,
    ROUTE_ROUTING_PREFIX,
    SETTING_ROUTING_PREFIX,
    AndroidKind,
)
from bajutsu.common.drivers import base

if TYPE_CHECKING:
    from bajutsu.common.config import Effective
    from bajutsu.common.scenario import Scenario
    from bajutsu.common.scenario.models.hook_command import HookCommand

ROUTES: tuple[Route, ...] = get_args(Route)

# Advertised by every worker that computes route tokens, even one whose drivers drive no route (a
# `fake`-only worker), so serve tells it apart from a worker built before this item, which it matches
# on today's tokens alone. No job ever requires it.
ROUTE_AWARE_TOKEN = f"{CAP_ROUTING_PREFIX}routing"

# The provenance entry serve stamps on a job a worker from before this item ran: such a worker
# matches on today's tokens alone and keeps no settings check, so the report says so.
UNCHECKED_PROVENANCE_KEY = "workerRouting"
UNCHECKED_PROVENANCE_VALUE = "unchecked"
UNCHECKED_NOTICE = (
    "this job ran on a worker that advertises no step capabilities or settings (BE-0467), so "
    "dispatch did not check them; a worker older still also skips the run's settings check"
)


# The provenance entry a worker stamps on a `run-set` job it runs: the job names no placement, so the
# report says where it ran (BE-0484).
WORKER_ENVIRONMENT_KEY = "workerEnvironment"


# The provenance key one run's hook records live under in `manifest.json` (BE-0491), so a finished
# run's report can be re-rendered offline from the manifest alone (BE-0068). Read here rather than
# in the runner, which the report's own import path must not pull in.
HOOKS_KEY = "hooks"


def report_hook_phases(records: object) -> list[dict[str, object]]:
    """The report's hook blocks, one per list and level, read from the manifest's records.

    A phase is its own block, apart from the scenario's numbered steps, the way `setup` and
    `cleanup` already are: a reader can tell what was prepared and torn down from what was under
    test. A scenario's own entries form a block apart from the targets' (BE-0501). Anything that is
    not a list of records yields no block, so an older manifest renders exactly as it did before.
    """
    if not isinstance(records, list):
        return []
    blocks: dict[tuple[str, str], dict[str, object]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        name = str(record.get("list", ""))
        scenario = record.get("declaredBy")
        level = "target" if scenario is None else "scenario"
        block = blocks.setdefault(
            (name, level), {"list": name, "level": level, "entries": [], "ok": True}
        )
        entries = block["entries"]
        assert isinstance(entries, list)
        failure = record.get("failure")
        entries.append(
            {
                "entry": str(record.get("entry", "")),
                "owner": str(record.get("target", "") if scenario is None else scenario),
                "log": record.get("log"),
                "skipped": bool(record.get("skipped")),
                # A condition's own label, apart from a verdict (`on`) or budget skip (BE-0497).
                "when": record.get("when") or "",
                "reason": record.get("reason") or failure or "",
                "ok": failure is None,
                # The `hooks` component file that added the entry (BE-0512), or empty.
                "component": record.get("component") or "",
            }
        )
        if failure is not None:
            block["ok"] = False
    return list(blocks.values())


def report_annotations(records: object) -> list[dict[str, object]]:
    """The report's annotation rows, read from the manifest's hook records (BE-0546).

    One row per `annotate` entry that did not sit out: what `on`, `when`, or a spent budget skipped
    stays in the `hook commands` block alone. A row says how the command ended and links what it
    left behind; it carries no pass or fail, which is why the block's `ok` has no counterpart here.
    """
    if not isinstance(records, list):
        return []
    rows: list[dict[str, object]] = []
    for record in records:
        if not isinstance(record, dict) or "annotate" not in record or record.get("skipped"):
            continue
        ending = []
        if record.get("cancelled"):
            ending.append("cancelled")
        elif record.get("timedOut"):
            ending.append("timed out")
        elif "exitCode" in record:
            ending.append(f"exit code {record['exitCode']}")
        if record.get("failure"):
            ending.append(str(record["failure"]))
        files = record.get("files")
        rows.append(
            {
                "name": str(record.get("annotate", "")),
                "entry": str(record.get("entry", "")),
                "owner": str(record.get("declaredBy") or record.get("target", "")),
                # Empty for a run-level row, which then belongs to no scenario's section.
                "sid": record.get("scenarioId") or "",
                "prefix": record.get("evidencePrefix") or "",
                "ending": " — ".join(ending),
                "log": _href(record.get("log")),
                "files": [
                    {
                        "name": str(f.get("path", "")).rsplit("/", 1)[-1],
                        "href": _href(f.get("stored")),
                        "reason": f.get("reason") or "",
                        "uninspected": bool(f.get("uninspected")),
                    }
                    for f in (files if isinstance(files, list) else [])
                    if isinstance(f, dict)
                ],
            }
        )
    return rows


def _href(stored: object) -> str:
    """A run-relative path as a link: quoted, since a file's name comes from outside."""
    return quote(stored) if isinstance(stored, str) else ""


def report_notices(provenance: Mapping[str, object] | None) -> list[str]:
    """The run-level notices a report shows for its manifest *provenance* (BE-0467, BE-0484, BE-0492)."""
    provenance = provenance or {}
    notices = []
    if provenance.get(UNCHECKED_PROVENANCE_KEY) == UNCHECKED_PROVENANCE_VALUE:
        notices.append(UNCHECKED_NOTICE)
    if environment := provenance.get(WORKER_ENVIRONMENT_KEY):
        notices.append(
            f"this run-set job ran on a worker whose environment is {environment!r} (BE-0484); "
            "another run of it may land elsewhere"
        )
    notices += command_notices(provenance.get(COMMAND_EXECUTIONS_KEY))
    notices += unbound_notices(provenance.get(UNBOUND_SECRETS_KEY))
    return notices


# Which routes each actuator drives on a worker's own host. `fake` drives none: it applies nothing,
# so a job on it needs no route token. adb drives both Android routes alike until a worker reads
# which kinds it holds (BE-0518).
_ACTUATOR_ROUTES: dict[str, tuple[Route, ...]] = {
    "xcuitest": ("ios-simulator",),
    "adb": ("android-emulator", "android-device"),
    "playwright": ("web",),
}


def cap_token(route: str, capability: str) -> str:
    """The token for *capability* on *route*, e.g. ``cap:ios-simulator:deviceControl.setLocation``."""
    return f"{CAP_ROUTING_PREFIX}{route}:{capability}"


def setting_token(route: str, key: str) -> str:
    """The token for setting *key* on *route*, e.g. ``setting:ios-device:locale``."""
    return f"{SETTING_ROUTING_PREFIX}{route}:{key}"


def is_route_token(token: str) -> bool:
    """Whether *token* is a `cap:` or `setting:` token."""
    return token.startswith((CAP_ROUTING_PREFIX, SETTING_ROUTING_PREFIX))


def token_route(token: str) -> str | None:
    """The route a `cap:`, `setting:`, or `route:` token names, or None for any other token."""
    if token.startswith(ROUTE_ROUTING_PREFIX):
        route = token.removeprefix(ROUTE_ROUTING_PREFIX)
        return route if route in ROUTES else None
    if not is_route_token(token):
        return None
    route = token.split(":", 2)[1]
    # `ROUTE_AWARE_TOKEN` carries the prefix but names no route.
    return route if route in ROUTES else None


def environment_route_token(route: Route) -> str:
    """The token that names *route* itself, e.g. ``route:android-device`` (BE-0518)."""
    return f"{ROUTE_ROUTING_PREFIX}{route}"


def route_tokens(route: Route) -> set[str]:
    """Every token a worker driving *route* advertises, `route:<route>` included."""
    from bajutsu.common.backends import capabilities_for_route

    caps = {cap_token(route, c) for c in capabilities_for_route(route)}
    settings = {
        setting_token(route, key)
        for key, support in route_settings(route).items()
        if support != "unsupported"
    }
    return caps | settings | {environment_route_token(route)}


# The routes a worker reaches only while a device of that kind is connected (BE-0518).
DETECTED_ROUTES: tuple[Route, ...] = ("ios-device", "android-emulator", "android-device")


def worker_routes(
    actuators: Iterable[str],
    *,
    real_devices: bool | None = None,
    appium: bool = False,
    android_kinds: Iterable[AndroidKind] | None = None,
) -> list[Route]:
    """The routes a worker drives, in `ROUTES` order.

    Args:
        actuators: The drivers the worker can run on its own host.
        real_devices: Whether its `worker.yaml` says it drives attached real iPhones too; None (not
            said) counts as yes, so a worker that served real-device jobs before still does.
        appium: Whether it drives an Appium grid, which is the live WebDriver route.
        android_kinds: The Android kinds its `worker.yaml` allows; None allows both.
    """
    routes = {r for a in actuators for r in _ACTUATOR_ROUTES.get(a, ())}
    if real_devices is not False and "xcuitest" in actuators:
        routes.add("ios-device")
    if android_kinds is not None:
        allowed = {f"android-{k}" for k in android_kinds}
        routes -= {r for r in ("android-emulator", "android-device") if r not in allowed}
    if appium:
        routes.add("ios-live")
    return [r for r in ROUTES if r in routes]


def advertised_route_tokens(routes: Iterable[Route]) -> set[str]:
    """The union of `route_tokens` over *routes*, one set per route and never intersected, plus
    `ROUTE_AWARE_TOKEN`."""
    out: set[str] = {ROUTE_AWARE_TOKEN}
    for route in routes:
        out |= route_tokens(route)
    return out


# The routes whose jobs require `route:<route>`. The web route and a Device Farm host's managed
# Simulator are left out: no job of theirs picks between kinds, so none needs the name. A worker
# still advertises the token of every route it drives, `route:web` included (`route_tokens`).
ROUTE_TOKEN_ROUTES: frozenset[str] = frozenset(
    {"ios-simulator", "ios-device", "ios-live", "android-emulator", "android-device"}
)

# One stored token for a job that may run on any of several whole token sets, written
# `routeset:<json>` (BE-0518). A `kind: any` target needs the tokens of one candidate route
# together: a capability of one route and a setting of the other would let a worker pass that
# can run neither. The members are a JSON list of token lists, since an any-of family token inside
# a set already uses `|`.
ROUTE_SET_PREFIX = "routeset:"


def route_set_token(alternatives: Iterable[Iterable[str]]) -> str:
    """The token a worker meets by holding every token of any one of *alternatives*.

    The sets are sorted, so two jobs that accept the same routes store the same token.
    """
    sets = sorted(sorted(set(a)) for a in alternatives)
    return ROUTE_SET_PREFIX + json.dumps(sets, separators=(",", ":"))


def route_set_alternatives(token: str) -> list[frozenset[str]] | None:
    """The token sets *token* accepts, or None when it is not a route-set token."""
    if not token.startswith(ROUTE_SET_PREFIX):
        return None
    return [frozenset(a) for a in json.loads(token.removeprefix(ROUTE_SET_PREFIX))]


# What the serve layer adds to one candidate route of a `kind: any` target: the family and kind
# tokens that follow the route today. Given the target, the route's kind, and whether the job is a
# `run-set` fan-out; kept a callback because those tokens belong to the server's own axes.
KindTokens = Callable[["Effective", str, bool], Iterable[str]]


def target_route_options(
    s: Scenario,
    name: str,
    actuator: str | None,
    eff: Effective,
    *,
    routed: bool,
    grouped: bool,
    udid_spec: str = "booted",
    grid: bool = False,
    fan_out: bool = False,
    kind_tokens: KindTokens | None = None,
) -> list[dict[str, list[str]]]:
    """The token sets one target of *s* may run on, each token with the constructs that need it.

    One set for a fixed kind, a list (the tokens of every listed route together, since one worker
    runs the whole list), or an `any` target left with one candidate. A `kind: any` target left
    with several candidates gets one set per candidate route, in preference order (BE-0518).

    Args:
        s: The expanded scenario, with its lifecycle hooks folded in.
        name: The target's name.
        actuator: The actuator the target runs on; None or `fake` needs no token.
        eff: The target's effective config, carrying its `runsOn.ignoredSettings`.
        routed: Whether *s* declares its targets, so only the steps naming *name* count.
        grouped: Whether *name* shares a device with another target (BE-0447).
        udid_spec: The device spec, which names a WebDriver endpoint on the live route.
        grid: Whether the job runs on an Appium grid, whose worker supplies the endpoint an iOS
            target's config does not name; such a target is on the live route.
        fan_out: Whether the job is a `run-set` fan-out.
        kind_tokens: What the server adds to each candidate route of an `any` target.

    Returns:
        The sets, empty for a backend with no route.
    """
    from bajutsu.common.config.preconditions import resolve_preconditions

    route = route_for(actuator, eff, udid_spec)
    if route is None:
        return []
    if grid and route in ("ios-simulator", "ios-device"):
        route = "ios-live"
    narrowed = capability_preflight.steps_for_target(s, name) if routed else s
    required = capability_preflight.requirements(narrowed)
    declared = eff.run_defaults.ignored_settings
    pre = resolve_preconditions(eff, s.preconditions)
    in_effect = [key for key in settings_in_effect(eff, pre, s.permissions) if key not in declared]

    def needs_for(r: Route) -> dict[str, list[str]]:
        needs = {cap_token(r, cap): why for cap, why in required.items()}
        if grouped:
            needs[cap_token(r, base.Capability.DEVICE_GROUP)] = [f"target '{name}': a device group"]
        for key in in_effect:
            needs[setting_token(r, key)] = [f"target '{name}': setting {key}"]
        if r in ROUTE_TOKEN_ROUTES:
            needs[environment_route_token(r)] = [f"target '{name}': route {r}"]
        return needs

    return _kind_options(s, eff, route, needs_for, fan_out, kind_tokens, name)


def _kind_options(
    s: Scenario,
    eff: Effective,
    route: Route,
    needs_for: Callable[[Route], dict[str, list[str]]],
    fan_out: bool,
    kind_tokens: KindTokens | None,
    name: str,
) -> list[dict[str, list[str]]]:
    """The token sets of one target, one per candidate route of a `kind: any` target (BE-0518)."""
    from bajutsu.common.capability.kind_candidates import KIND_ROUTES, kind_candidates
    from bajutsu.common.config.schema.platform._shared import ANY_KIND

    routes = KIND_ROUTES.get(eff.platform, {})
    listed = eff.conditions.get("kind")
    if route not in routes.values() or not (listed == ANY_KIND or isinstance(listed, list)):
        return [needs_for(route)]
    if isinstance(listed, list):
        merged: dict[str, list[str]] = {}
        for kind in listed:
            for token, why in needs_for(routes[kind]).items():
                merged.setdefault(token, []).extend(why)
        return [merged]
    # `any`: the candidates the run itself would pick from. With none, every kind stays. No checked
    # worker advertises a token a route lacks, so the job then finds no worker and is refused at
    # submission, naming the tokens each route lacks.
    candidates = kind_candidates(eff, s).kinds or tuple(routes)
    options: list[dict[str, list[str]]] = []
    for kind in candidates:
        needs = needs_for(routes[kind])
        for token in kind_tokens(eff, kind, fan_out) if kind_tokens is not None else ():
            needs[token] = [f"target '{name}': kind {kind}"]
        options.append(needs)
    return options


def hook_command_needs(
    entries: Iterable[HookCommand], source: ConfigSource, where: str
) -> dict[str, list[str]]:
    """The tokens a job needs for its hook *entries*, each with what needs it (BE-0492, BE-0501).

    A spelled-out `cmd` needs a worker that runs command lines from *source*. A `use` entry needs one
    that runs named commands from *source* and has that script installed.

    Args:
        entries: The hook entries, from a target or a scenario.
        source: Where the job's config came from.
        where: What declares the entries, as a refusal names it.
    """
    needs: dict[str, list[str]] = {}
    for entry in entries:
        if entry.use is None:
            tokens = [command_requirement(source)]
        else:
            tokens = [named_requirement(source), f"{NAMED_COMMAND_PREFIX}{entry.use}"]
        for token in tokens:
            needs[token] = [where]
    return needs
