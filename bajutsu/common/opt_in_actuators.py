"""Actuators a run reaches only by name, never through a platform's default resolution.

`backends.PLATFORMS` lists a platform's actuators in stability order, and both `--backend android`
and the scenario-aware selection walk that list. An actuator under evaluation must stay out of it: as
a second Android candidate it would change which actuator the platform token picks. This table maps
each such actuator to its platform instead, and to the established actuator whose environment,
routes, and tool checks it shares. A module that branches on that host actuator's name asks
`host_actuator` rather than naming the opt-in actuator itself, so removing one is a one-line change
here plus its own package.
"""

from __future__ import annotations

# actuator -> (platform, host actuator)
OPT_IN_ACTUATORS: dict[str, tuple[str, str]] = {
    "maestro": ("android", "adb"),
}


def host_actuator(actuator: str | None) -> str | None:
    """The actuator whose environment and routes *actuator* shares; itself when it is not opt-in."""
    if actuator is None:
        return None
    entry = OPT_IN_ACTUATORS.get(actuator)
    return entry[1] if entry is not None else actuator


def opt_in_platform(actuator: str) -> str | None:
    """The platform an opt-in actuator belongs to, or None when *actuator* is not opt-in."""
    entry = OPT_IN_ACTUATORS.get(actuator)
    return entry[0] if entry is not None else None


def opt_in_for(platform: str) -> tuple[str, ...]:
    """The opt-in actuators on *platform*, which `--backend` accepts by name."""
    return tuple(a for a, (p, _) in OPT_IN_ACTUATORS.items() if p == platform)
