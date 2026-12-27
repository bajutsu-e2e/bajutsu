"""The iOS target's `subject`, `runsOn`, `driver`, and `run` extension (BE-0452)."""

from __future__ import annotations

from typing import Any, Literal, Self, get_args

from pydantic import Field, field_validator, model_validator

from .._model import _Model
from ..xcuitest_config import (
    DEFAULT_STEP_EXECUTION,
    DEFAULT_TAP_SYNTHESIS,
    StepExecution,
    TapSynthesis,
)
from ._shared import (
    ANY_KIND,
    DEFAULT_BUILD_TIMEOUT_SECONDS,
    AppCommon,
    BuildTimeout,
    RangeField,
    Reinstall,
    RunsOnGroup,
    check_choices,
    check_kind,
    check_list,
)


class IosLaunch(_Model):
    """`subject.launch` on iOS: the environment and arguments the app is launched with."""

    env: dict[str, str] = Field(
        default_factory=dict, description="Environment variables the app is launched with."
    )
    args: list[str] = Field(default_factory=list, description="Arguments the app is launched with.")
    # A URL the app opens once it has launched (BE-0452); a scenario's own value replaces it.
    deeplink: str | None = Field(
        default=None,
        description="URL the app opens once it has launched; a scenario's own value replaces it.",
    )


class IosApp(AppCommon):
    """`subject` on iOS: the bundle under test, how to build and install it, and how to launch it."""

    id: str = Field(min_length=1, description="Bundle identifier of the app under test.")
    path: str | None = Field(default=None, description="Path of the built app bundle.")
    build: str | None = Field(default=None, description="Command that builds the app.")
    build_timeout: BuildTimeout = Field(
        default=DEFAULT_BUILD_TIMEOUT_SECONDS,
        alias="buildTimeout",
        description="Seconds `build` may take before it is killed.",
    )
    # The app's source repository, whose commit the run's provenance records (BE-0506).
    source_root: str | None = Field(
        default=None,
        alias="sourceRoot",
        description="The app's source repository, whose commit the run's provenance records.",
    )
    reinstall: Reinstall | None = Field(
        default=None,
        description="How much state is wiped before launch: `overwrite` keeps data, `data` wipes it and keeps the app installed, `clean` uninstalls first, `erase` wipes the whole device.",
    )
    launch: IosLaunch = Field(default_factory=IosLaunch, description="How the app is launched.")


IosKind = Literal["simulator", "device"]
# The device families `runsOn.ios.family` names, as `DeviceFacts.family` reads them (BE-0468).
IosFamily = Literal["iphone", "ipad"]


class IosDestination(_Model):
    """`runsOn.ios`: the conditions a Simulator must meet, and its device state.

    `model`, `os`, and `family` are conditions the run matches against the available devices;
    `locale` is device state the run applies. `kind` says whether the target runs on a Simulator, a
    physical device, each of them in turn (BE-0468), or whichever of them can run the scenario
    (BE-0518).
    """

    model: str | list[str] | None = Field(
        default=None, description="Device model the Simulator must be; a list is a priority list."
    )
    os: RangeField = Field(
        default=None, description="OS version or version range the Simulator must match."
    )
    # A list runs once per listed kind, and `any` once on one of them; `family` is a priority list,
    # one run on the first that fits.
    kind: IosKind | Literal["any"] | list[IosKind] = Field(
        default="simulator",
        description="Where the target runs: `simulator`, `device`, a list of them (one run each), or `any` (one of them).",
    )
    family: IosFamily | list[IosFamily] | None = Field(
        default=None, description="Device family, `iphone` or `ipad`; a list is a priority list."
    )
    locale: str | None = Field(
        default=None, description="Language of the app and the Simulator; `en_US` when unset."
    )
    # Images seeded into the Simulator's photo library on the erase path, in order, so
    # `selectPhotos` addresses a known library (BE-0452). Paths resolve against the config file; a
    # scenario's own list replaces this one, and the merged list needs an effective `subject.reinstall: erase`.
    seed_photos: list[str] = Field(
        default_factory=list,
        alias="seedPhotos",
        description="Images seeded into the Simulator's photo library on the erase path, resolved relative to the config file.",
    )

    @property
    def kinds(self) -> list[IosKind]:
        """Every kind the target may run on, in the order written; `any` reads as both."""
        if self.kind == ANY_KIND:
            return list(get_args(IosKind))
        if isinstance(self.kind, list):
            return list(self.kind)
        # `any` returned above, so the single value is one of the platform's own kinds.
        return [self.kind]

    @field_validator("model")
    @classmethod
    def _valid_model(cls, v: str | list[str] | None) -> str | list[str] | None:
        return check_list("runsOn.ios.model", v)

    @field_validator("kind", mode="before")
    @classmethod
    def _known_kind(cls, v: Any) -> Any:
        return check_kind("runsOn.ios.kind", v, get_args(IosKind))

    @field_validator("family", mode="before")
    @classmethod
    def _known_family(cls, v: Any) -> Any:
        return check_choices("runsOn.ios.family", v, get_args(IosFamily))

    @field_validator("family")
    @classmethod
    def _valid_family(
        cls, v: IosFamily | list[IosFamily] | None
    ) -> IosFamily | list[IosFamily] | None:
        # A repeat in a priority list names no fallback, so it reads as a mistake as it does in `model`.
        check_list("runsOn.ios.family", list(v) if isinstance(v, list) else v)
        return v

    @model_validator(mode="after")
    def _family_or_model(self) -> Self:
        # Both name the device a run takes, so together one would silently narrow the other. This runs
        # on the merged dictionary, so a target clears an inherited one with `null`.
        if self.family is not None and self.model is not None:
            raise ValueError(
                "runsOn.ios.family and runsOn.ios.model both name the device a run takes: "
                "declare one of them (clear an inherited one with null)"
            )
        return self

    @model_validator(mode="after")
    def _no_condition_on_a_physical_device(self) -> Self:
        # A physical iPhone's model and release are not matched before the run, so a condition on
        # them could only be ignored; it fails at load instead. `family` is read from a real device
        # too, so it stays allowed (BE-0468). This runs on the merged dictionary, so a team-wide
        # `model` default reaches here too, and the target clears it with `model: null`.
        if "device" in self.kinds:
            declared = [f for f in ("model", "os") if getattr(self, f) is not None]
            if declared:
                # Every offending field at once, so removing one never uncovers the next.
                names = " and ".join(f"runsOn.ios.{f}" for f in declared)
                verb = "is a device condition" if len(declared) == 1 else "are device conditions"
                raise ValueError(
                    f"{names} {verb}, which a target whose "
                    "kind is any or includes device cannot declare: a physical device has no pool to match"
                )
        return self


class IosRunsOn(RunsOnGroup):
    """`runsOn` on iOS: the one destination an iOS target runs on (BE-0469)."""

    ios: IosDestination = Field(
        default_factory=IosDestination, description="The iOS destination the target runs on."
    )


class IosRunner(_Model):
    """`driver.runner`: the prebuilt XCUITest runner, or the command that builds it (BE-0019)."""

    test_runner: str | None = Field(
        default=None,
        alias="testRunner",
        description="Path of a prebuilt `.xctestrun`, relative to the config file.",
    )
    build: str | None = Field(default=None, description="Command that builds the runner.")
    # The host address(es) a real device reaches the network collector on, comma-separated; the
    # former `xcuitest.hostAddress`, which moved with the rest of the runner block (BE-0452).
    host_address: str | None = Field(
        default=None,
        alias="hostAddress",
        description="Comma-separated host addresses a real device reaches the network collector on; every routable address when unset.",
    )
    # Every mode but `public` trades the public XCUITest API for a private one: faster, but an Xcode
    # or iOS update can break it, so it is opt-in (BE-0409).
    tap_synthesis: TapSynthesis = Field(
        default=DEFAULT_TAP_SYNTHESIS,
        alias="tapSynthesis",
        description="How the runner delivers a tap: `public` through the public XCUITest API; `hid` (Simulator only) and `inApp` (a Debug build linking BajutsuKit) through private API, faster and breakable by an Xcode or iOS update.",
    )
    # Independent of `tap_synthesis`: this moves where a tap is resolved, that one how its touch is
    # made, and every pairing works (BE-0409).
    step_execution: StepExecution = Field(
        default=DEFAULT_STEP_EXECUTION,
        alias="stepExecution",
        description="Where a single tap resolves its selector and sends its touch from: `host` in two requests (read the tree, then tap by handle), `device` in one request the runner executes. Any other step, and a tap `device` cannot match exactly, stays on the host.",
    )
    # The escape hatch for a device class where the runner's length-chosen speeds fling (BE-0587).
    scroll_velocity: float | None = Field(
        default=None,
        alias="scrollVelocity",
        gt=0,
        allow_inf_nan=False,
        description="One fixed speed for every `scroll` drag, in points per second; unset, the runner picks the speed from the drag length. A speed above 300 can carry the content past the requested distance.",
    )


class IosDriver(_Model):
    """`driver` on iOS: how Bajutsu drives the app through XCUITest."""

    runner: IosRunner = Field(
        default_factory=IosRunner, description="The XCUITest runner the driver uses."
    )
