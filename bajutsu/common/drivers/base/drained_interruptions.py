"""One drain's record from the interruption monitor: what it tapped, declined, and swiped away."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .gave_up_alert import GaveUpAlert


@dataclass(frozen=True)
class DrainedInterruptions:
    """One drain's worth of what the interruption monitor did, split by what it did.

    `declined` is the button lists of alerts the policy governed but no rule identified — a monitor
    that declines still has to answer XCUITest's alert (its own default button, unchanged), so this
    is not a second dismissal outcome, only a record of what the tap was never asked to be. Reported
    so the caller can fail the step/expect that met one, naming what was on screen, rather than
    letting the run continue as if nothing had answered on the scenario's behalf (BE-0406 Unit 2b).

    `banners` is the notification text of each foreground notification banner the monitor swiped
    away (BE-0416). Kept apart from `tapped` because the two dismissals are not interchangeable: a
    tapped label names the button the scenario's own policy chose, while a banner has no button to
    name and no policy to choose it — it is answered on every run, since nothing a scenario can
    declare would identify one.

    `tapped_alerts` is, per tapped label, everything the monitor matched that alert by: its buttons
    plus its title's marker. A label alone cannot say which prompt it answered (Local Network and
    notifications both tap "Allow"), so a `handleSystemAlert` step checks the title here before it
    counts a monitor's tap as its own. Shorter than `tapped` from a runner predating it; read it
    through `alert_of`, which answers an empty list for a tap whose alert is unknown.

    `tapped_surfaces` is, per tapped label, the surface of the rule that answered it: `native` for a
    SpringBoard press, `inTree` for an application-owned prompt a resolving read tapped (BE-0461),
    so a reader can tell the two apart. Read it through `surface_of`, which answers `native` for a
    runner predating it — the only surface such a runner ever pressed.

    `unidentified` is the button lists of SpringBoard alerts a resolving read found and no rule
    identified, recorded on every check. Unlike `declined` it fails nothing: it feeds the
    blocked-screen note. `gave_up` is the showings the backend stopped pressing (BE-0461).

    `tapped_synthesis_ids` and `banner_synthesis_ids` list, per tapped label and per banner, the
    touches the backend made for it (BE-0462). `unconfirmed_taps` and `unconfirmed_banners` hold the
    positions whose every one of those touches was dropped, so the app never received the answer.
    """

    tapped: list[str]
    declined: list[list[str]]
    banners: list[str]
    tapped_alerts: list[list[str]] = field(default_factory=list)
    tapped_surfaces: list[Literal["native", "inTree"]] = field(default_factory=list)
    unidentified: list[list[str]] = field(default_factory=list)
    gave_up: list[GaveUpAlert] = field(default_factory=list)
    tapped_synthesis_ids: list[list[str]] = field(default_factory=list)
    banner_synthesis_ids: list[list[str]] = field(default_factory=list)
    unconfirmed_taps: frozenset[int] = frozenset()
    unconfirmed_banners: frozenset[int] = frozenset()

    def tapped_ids_of(self, index: int) -> list[str]:
        """The touches behind the `index`-th tap, empty when the runner did not say."""
        ids = self.tapped_synthesis_ids
        return ids[index] if index < len(ids) else []

    def banner_ids_of(self, index: int) -> list[str]:
        """The touches behind the `index`-th banner, empty when the runner did not say."""
        ids = self.banner_synthesis_ids
        return ids[index] if index < len(ids) else []

    def alert_of(self, index: int) -> list[str]:
        """What the monitor matched the `index`-th tap by, or empty when the runner did not say."""
        return self.tapped_alerts[index] if index < len(self.tapped_alerts) else []

    def surface_of(self, index: int) -> Literal["native", "inTree"]:
        """The surface of the rule behind the `index`-th tap, `native` when the runner did not say."""
        return self.tapped_surfaces[index] if index < len(self.tapped_surfaces) else "native"

    @classmethod
    def empty(cls) -> DrainedInterruptions:
        """A drain that carried nothing — and the reset every carry is cleared to."""
        return cls(tapped=[], declined=[], banners=[])

    def merged_with(self, later: DrainedInterruptions) -> DrainedInterruptions:
        """This drain followed by `later`, oldest first within each field."""
        return DrainedInterruptions(
            tapped=self.tapped + later.tapped,
            declined=self.declined + later.declined,
            banners=self.banners + later.banners,
            # Aligned per drain first, so a runner that omitted them cannot shift `later`'s alerts
            # onto this drain's taps.
            tapped_alerts=[self.alert_of(i) for i in range(len(self.tapped))]
            + [later.alert_of(i) for i in range(len(later.tapped))],
            tapped_surfaces=[self.surface_of(i) for i in range(len(self.tapped))]
            + [later.surface_of(i) for i in range(len(later.tapped))],
            unidentified=self.unidentified + later.unidentified,
            gave_up=self.gave_up + later.gave_up,
            tapped_synthesis_ids=[self.tapped_ids_of(i) for i in range(len(self.tapped))]
            + [later.tapped_ids_of(i) for i in range(len(later.tapped))],
            banner_synthesis_ids=[self.banner_ids_of(i) for i in range(len(self.banners))]
            + [later.banner_ids_of(i) for i in range(len(later.banners))],
            unconfirmed_taps=self.unconfirmed_taps
            | {len(self.tapped) + i for i in later.unconfirmed_taps},
            unconfirmed_banners=self.unconfirmed_banners
            | {len(self.banners) + i for i in later.unconfirmed_banners},
        )
