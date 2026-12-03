"""Which device kinds can run a scenario on a target whose `kind` is `any` (BE-0518).

`runsOn.<platform>.kind: any` lets one run land on a virtual or a real device. Before a device is
leased, each kind's route is judged against what the run needs: the capabilities its steps use
(lifecycle hooks included) and the settings in effect. A kind whose route lacks either is no
candidate. The kinds are listed virtual first, so a pool with a free device of both kinds takes the
virtual one.

Pure: it reads the config, the scenario, and the route tables, never a device, so the choice is
deterministic and no model sits on the `run` path (prime directive 1).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from bajutsu.common.backends import capabilities_for_route
from bajutsu.common.capability import capability_preflight
from bajutsu.common.capability.settings_support import (
    Route,
    route_settings,
    settings_in_effect,
)

if TYPE_CHECKING:
    from bajutsu.common.config import Effective
    from bajutsu.common.scenario import Scenario

# Each platform's kinds, virtual first, with the route a run of that kind takes.
KIND_ROUTES: dict[str, dict[str, Route]] = {
    "ios": {"simulator": "ios-simulator", "device": "ios-device"},
    "android": {"emulator": "android-emulator", "device": "android-device"},
}


def platform_kinds(platform: str) -> tuple[str, ...]:
    """The kinds *platform* runs on, virtual first; empty for a platform with no kind."""
    return tuple(KIND_ROUTES.get(platform, ()))


def route_for_kind(platform: str, kind: str) -> Route:
    """The route a run on *kind* of *platform* takes.

    Raises:
        KeyError: *platform* has no such kind.
    """
    return KIND_ROUTES[platform][kind]


@dataclass(frozen=True)
class KindCandidates:
    """The kinds that can run one scenario on one target, and what each other kind lacks.

    Attributes:
        kinds: The candidate kinds in preference order, virtual first.
        lacking: For each kind that is no candidate, what its route cannot do.
    """

    kinds: tuple[str, ...]
    lacking: dict[str, list[str]] = field(default_factory=dict)

    def reason(self, platform: str) -> str:
        """Why no kind can run, naming what each route lacks; empty when a candidate exists."""
        if self.kinds:
            return ""
        parts = [f"{kind}: {'; '.join(why)}" for kind, why in self.lacking.items()]
        return f'runsOn.{platform}.kind  "any"  no kind can run this: {" | ".join(parts)}'

    def intersect(self, other: KindCandidates) -> KindCandidates:
        """The kinds both accept, keeping this order; what either lacks is kept for the message."""
        kept = tuple(k for k in self.kinds if k in other.kinds)
        note = "another target of its device group lacks it"
        # Copied, because the merged dict shares its lists with both operands: appending in place
        # would mutate a frozen value and repeat *note* once per further member of the group.
        lacking = {kind: list(why) for kind, why in {**other.lacking, **self.lacking}.items()}
        for kind in (*self.kinds, *other.kinds):
            if kind not in kept and note not in lacking.setdefault(kind, []):
                lacking[kind].append(note)
        return KindCandidates(kept, lacking)


def kind_candidates(
    eff: Effective, scenario: Scenario | None = None, *, platform: str | None = None
) -> KindCandidates:
    """The kinds of *eff*'s platform whose route can run *scenario* on this target.

    A kind is a candidate when its route advertises every capability the target's steps need and
    supports or satisfies every setting in effect that the target does not declare under
    `runsOn.ignoredSettings`. A command that runs no scenario (`record`, `crawl`, `repl`) passes
    None and is judged on the target's settings alone.

    Args:
        eff: The target's effective config.
        scenario: The scenario about to run, or None.
        platform: The platform to take kinds from; defaults to *eff*'s.
    """
    from bajutsu.common.config.preconditions import resolve_preconditions

    plat = platform or eff.platform
    routed = scenario
    if scenario is not None and eff.target in scenario.target_names:
        routed = capability_preflight.steps_for_target(scenario, eff.target)
    pre = resolve_preconditions(eff, scenario.preconditions if scenario is not None else None)
    in_effect = settings_in_effect(eff, pre, scenario.permissions if scenario is not None else None)
    declared: Mapping[str, str] = eff.run_defaults.ignored_settings
    kinds: list[str] = []
    lacking: dict[str, list[str]] = {}
    for kind, route in KIND_ROUTES.get(plat, {}).items():
        why: list[str] = []
        if routed is not None:
            why += capability_preflight.unsupported(routed, capabilities_for_route(route))
        table = route_settings(route)
        why += [
            f"setting '{key}' is not supported on route {route}"
            for key in in_effect
            if table[key] == "unsupported" and key not in declared
        ]
        if why:
            lacking[kind] = why
        else:
            kinds.append(kind)
    return KindCandidates(tuple(kinds), lacking)
