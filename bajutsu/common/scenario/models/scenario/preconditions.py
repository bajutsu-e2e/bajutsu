"""A scenario's preconditions: the target's `subject` overridden, and the device state.

`subject` takes the target's name (BE-0452, BE-0470), so a field has one spelling at both levels. Where
a run happens belongs to the target alone (BE-0469): a scenario names a target that declares the
`runsOn` it needs, and sets only the device state it applies under `device`.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePath
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.web_context import WebContext

# Where each flat key of the pre-BE-0452 `preconditions` went; the loader reads none of them, and a
# stored run's plan is rewritten by `load_stored_scenario_file` instead.
FLAT_PRECONDITION_KEYS: dict[str, str] = {
    "erase": "preconditions.subject.reinstall: erase",
    "reinstall": "preconditions.subject.reinstall",
    "launchEnv": "preconditions.subject.launch.env",
    "launchArgs": "preconditions.subject.launch.args",
    "deeplink": "preconditions.subject.launch.deeplink",
    "locale": "preconditions.device.ios.locale",
    "seedPhotos": "preconditions.device.ios.seedPhotos",
}

# Where each field of the removed `preconditions.run` went (BE-0473). The loader reads none of them,
# and a stored run's plan is rewritten by `load_stored_scenario_file` instead.
PRECONDITION_RUN_KEYS: dict[str, str] = {
    "erase": "preconditions.subject.reinstall: write `erase` for true, and `clean` or `overwrite` "
    "for false",
    "systemAlertHandling": "the scenario's own `interrupts`: one `- systemAlert: <prompt>` entry "
    "with its `choice` per rule, and `choice: leave` for a prompt the scenario answers itself",
    "tipKitHandling": "the scenario's own `interrupts`: `- tipKit: dismiss` for true, "
    "`- tipKit: leave` for false",
    "inheritSetup": "preconditions.inheritSetup",
}

# The device state BE-0469 moved from `preconditions.runsOn.<platform>` to `preconditions.device.ios`.
_DEVICE_STATE = ("locale", "seedPhotos")


def _runs_on_moves(runs_on: Any) -> list[str]:
    """Where each field of a scenario's former `preconditions.runsOn` went (BE-0469).

    Device state moved to `preconditions.device.ios`; a condition has no scenario-level home, so its
    message points at the target's `runsOn` path instead.
    """
    if not isinstance(runs_on, dict):
        return ["preconditions.runsOn was removed: name a target whose runsOn declares the device"]
    moves: list[str] = []
    for platform, block in runs_on.items():
        for key in block if isinstance(block, dict) else ():
            old = f"preconditions.runsOn.{platform}.{key}"
            if key in _DEVICE_STATE and platform == "ios":
                moves.append(f"{old} moved to preconditions.device.ios.{key}")
            elif key in _DEVICE_STATE:
                # Only iOS ever read a scenario's device state, so another platform's has no home.
                moves.append(
                    f"{old} was removed: platform {platform!r} takes no scenario device state"
                )
            else:
                # The web block already sits at its destination (`browser`). This mirrors
                # `condition_path` in `common/devices/runs.py`, which the portable scenario schema
                # may not import.
                where = f"runsOn.{key}" if platform == "web" else f"runsOn.{platform}.{key}"
                moves.append(
                    f"{old} was removed: a scenario no longer declares where it runs; "
                    f"name a target whose {where} declares it"
                )
    return moves or ["preconditions.runsOn was removed: name a target that declares its runsOn"]


# A `false` that switched the guard off for one scenario has no whole-scenario form left.
_GUARD_OFF = (
    "preconditions.run.systemAlertHandling: false has no scenario form (BE-0473): write "
    "`- systemAlert: <prompt>` with `choice: leave` in the scenario's own `interrupts` for each "
    "prompt it answers itself, including each one the target answers, or pass "
    "--no-system-alert-handling for the whole run"
)


def _run_moves(run: Any) -> list[str]:
    """Where each field of a scenario's former `preconditions.run` went (BE-0473)."""
    if not isinstance(run, dict):
        return ["preconditions.run was removed (BE-0473)"]
    return [
        _GUARD_OFF
        if key == "systemAlertHandling" and run[key] is False
        else f"preconditions.run.{key} moved to {PRECONDITION_RUN_KEYS[key]} (BE-0473)"
        for key in run
        if key in PRECONDITION_RUN_KEYS
    ] or ["preconditions.run was removed (BE-0473)"]


class PreconditionsLaunch(_Model):
    """`preconditions.subject.launch`: what the scenario adds to the target's launch.

    `env` merges over the target's key by key, `args` append after the target's, and `deeplink`
    replaces the target's.
    """

    env: dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables added to the target's launch environment; a key set here wins over the target's.",
    )
    args: list[str] = Field(
        default_factory=list, description="Launch arguments the scenario adds to the target's."
    )
    deeplink: str | None = Field(default=None, description="URL the app is opened with at launch.")


class PreconditionsApp(_Model):
    """`preconditions.subject`: the scenario's override of the target's launch and install fields.

    A scenario cannot set a field that identifies or builds the app (`id`, `path`, `build`,
    `startWhen`, `idNamespaces`); the target owns those, so they fail as unknown here.
    """

    # How much state the run wipes before launch, weakest first (BE-0473): `overwrite` installs over
    # the existing app and keeps its data container, `data` wipes that container in place (BE-0592),
    # `clean` uninstalls first, `erase` wipes the whole device (on Android, the last three differ only
    # in name: all do what `clean` does). Unset inherits the target's `subject.reinstall`, then the
    # built-in `clean` (BE-0452).
    reinstall: Literal["overwrite", "data", "clean", "erase"] | None = Field(
        default=None,
        description="How much state is wiped before launch: `overwrite` keeps the data container, `data` wipes it and keeps the app installed, `clean` uninstalls first, `erase` wipes the device; unset inherits the target's.",
    )
    launch: PreconditionsLaunch = Field(
        default_factory=PreconditionsLaunch,
        description="What the scenario adds to the target's launch.",
    )
    # The web browser context's cookies and storage state (BE-0529), merged over the target's. An
    # explicit `null` drops the target's block, which `model_fields_set` tells apart from unset.
    context: WebContext | None = Field(
        default=None,
        description="Web browser context cookies and storage state merged over the target's; an explicit `null` drops the target's block.",
    )

    @field_validator("context")
    @classmethod
    def _storage_state_is_relative(cls, v: WebContext | None) -> WebContext | None:
        # The target's path is rebased and confined with the config; a scenario's resolves later
        # against the suite, so an absolute path would leave it.
        if (
            v is not None
            and v.storage_state is not None
            # Not `is_absolute`, which on Windows is False for a path from the drive's root.
            and PurePath(v.storage_state).anchor
        ):
            raise ValueError("preconditions.subject.context.storageState must be a relative path")
        return v

    def drops_context(self) -> bool:
        """Whether the scenario wrote an explicit `context: null`, discarding the target's block."""
        return self.context is None and "context" in self.model_fields_set


class PreconditionsIosDevice(_Model):
    """`preconditions.device.ios`: the iOS device state a scenario applies over its target's (BE-0469).

    Each field replaces the target's `runsOn.ios` value of the same name when set.
    """

    # The app's and the Simulator's language; a value that differs from the target's forces a cold
    # respawn (BE-0320).
    # An empty value would silently fall back to the target's locale, so it fails instead.
    locale: str | None = Field(
        default=None,
        min_length=1,
        description="App and Simulator language; a value that differs from the target's forces a cold respawn.",
    )
    # Images seeded into the photo library on the erase path, in order. Paths resolve against the
    # scenario file when it loads; None keeps the target's list, and the merged list needs an
    # effective `subject.reinstall: erase`.
    seed_photos: list[str] | None = Field(
        default=None,
        alias="seedPhotos",
        description="Images seeded into the photo library on the erase path, resolved relative to the scenario file; unset keeps the target's list.",
    )


class PreconditionsAndroidDevice(_Model):
    """`preconditions.device.android`: the Android device state a scenario applies over its target's.

    Each field replaces the target's `runsOn.android` value of the same name when set.
    """

    # The app's per-app language (BE-0478). It reaches the app alone, never the system dialogs, so it
    # leaves the system-alert label lookup on the target's locale. An empty value would silently fall
    # back to the target's locale, so it fails instead.
    locale: str | None = Field(
        default=None,
        min_length=1,
        description="Per-app language; it reaches the app only, not system dialogs.",
    )

    # Images seeded into the device's shared storage before launch, in order. Paths resolve against
    # the scenario file when it loads; None keeps the target's list. No wipe is needed: every
    # launch empties the directory Bajutsu owns before seeding, and `[]` seeds nothing.
    seed_photos: list[str] | None = Field(
        default=None,
        alias="seedPhotos",
        description="Images seeded into the device's shared storage before launch, resolved relative to the scenario file; unset keeps the target's list and `[]` seeds nothing.",
    )


class PreconditionsDevice(_Model):
    """`preconditions.device`: device state keyed by destination (BE-0469).

    A block for a platform the run does not drive has no effect.
    """

    ios: PreconditionsIosDevice = Field(
        default_factory=PreconditionsIosDevice,
        description="iOS device state applied over the target's.",
    )
    android: PreconditionsAndroidDevice = Field(
        default_factory=PreconditionsAndroidDevice,
        description="Android device state applied over the target's.",
    )


class Preconditions(_Model):
    """Per-test environment setup: the target's `subject` overridden, and the device state."""

    subject: PreconditionsApp = Field(
        default_factory=PreconditionsApp,
        description="The scenario's override of the target's launch and install fields.",
    )
    device: PreconditionsDevice = Field(
        default_factory=PreconditionsDevice, description="Device state keyed by destination."
    )
    # False skips the `hooks.setup` of every target the scenario declares (the target it runs
    # against, when it declares none). The targets' cleanup still runs, since cleanup runs on every
    # path out of a scenario.
    inherit_setup: bool = Field(
        default=True,
        alias="inheritSetup",
        description="When false, skips the `hooks.setup` of every target the scenario declares; their cleanup still runs.",
    )

    @model_validator(mode="before")
    @classmethod
    def _reject_flat_keys(cls, data: Any) -> Any:
        # BE-0452 regrouped the flat keys and reads none of them, so name each one's new home rather
        # than leaving Pydantic's generic extra-field error.
        if isinstance(data, dict):
            for old, new in FLAT_PRECONDITION_KEYS.items():
                if old in data:
                    raise ValueError(f"scenario field 'preconditions.{old}' moved to '{new}'")
            if "app" in data:
                raise ValueError(
                    "scenario field 'preconditions.app' moved to 'preconditions.subject' (BE-0470)"
                )
            if "runsOn" in data:
                raise ValueError("; ".join(_runs_on_moves(data["runsOn"])))
            if "run" in data:
                raise ValueError("; ".join(_run_moves(data["run"])))
        return data

    def _ios_device(self, platform: str) -> PreconditionsIosDevice | None:
        # The device block that applies to a target driven as *platform*; only iOS has one.
        return self.device.ios if platform == "ios" else None

    def resolved_locale(self, target_locale: str, platform: str = "ios") -> str:
        """The locale this scenario runs under: its own `device` value, else the target's locale.

        The one place the precedence lives, so everything that acts on it agrees — the app's launch
        arguments, the Simulator's own system language, and the system-alert label lookup that
        predicts what SpringBoard renders (BE-0320). Takes the target's value rather than the whole
        config, keeping the scenario schema a portable inner contract.

        Args:
            target_locale: The target's resolved `runsOn.ios.locale`.
            platform: The platform the target is driven as; only an iOS one reads the scenario's
                `device.ios.locale`.
        """
        device = self._ios_device(platform)
        locale = device.locale if device is not None else None
        return locale or target_locale

    def app_locale_for(self, platform: str) -> str | None:
        """The scenario's own per-app locale for *platform*, or None when it sets none.

        iOS's lives in `resolved_locale`, which also pins the system language; Android's reaches the
        app alone (BE-0478), so it is kept apart from the locale system alerts are matched in.
        """
        return self.device.android.locale if platform == "android" else None

    def resolve_seed_photos(self, resolve: Callable[[str], str]) -> None:
        """Rewrite `device.ios.seedPhotos` and `device.android.seedPhotos` through *resolve*, in place.

        A file loader passes the scenario-file-relative resolution `dataFile` uses (`contained_ref`),
        so a path never escapes the suite root and no later reader depends on the working directory.
        """
        for device in (self.device.ios, self.device.android):
            if device.seed_photos is not None:
                device.seed_photos = [resolve(ref) for ref in device.seed_photos]

    def seed_photos_for(self, platform: str) -> list[str] | None:
        """The scenario's `seedPhotos` for *platform*, or None when the scenario does not set them."""
        device: PreconditionsIosDevice | PreconditionsAndroidDevice | None = (
            self.device.android if platform == "android" else self._ios_device(platform)
        )
        return list(device.seed_photos) if device and device.seed_photos is not None else None
