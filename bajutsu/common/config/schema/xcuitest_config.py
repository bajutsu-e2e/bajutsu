"""The per-target XCUITest runner block, as written under `xcuitest:` (BE-0019)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from ._model import _Model

# How the runner synthesizes a tap. The one place the accepted values live: the schema, the resolved
# block, and the forwarding all read it, so a new mode is added here.
TapSynthesis = Literal["public", "hid", "inApp"]
DEFAULT_TAP_SYNTHESIS: TapSynthesis = "public"
# Where a tap's selector resolves and its touch is sent from (BE-0409): the host's two requests, or
# one `POST /scenario` the runner executes. The same single home for its values as `TapSynthesis`.
StepExecution = Literal["host", "device"]
DEFAULT_STEP_EXECUTION: StepExecution = "host"


class XcuitestConfig(_Model):
    """The resolved XCUITest runner block, built from `driver.runner` and `runsOn.ios.kind` (BE-0019, BE-0452)."""

    test_runner: str | None = Field(
        default=None,
        alias="testRunner",
        description="Prebuilt XCUITest runner, taken from `driver.runner.testRunner`.",
    )
    build: str | None = Field(
        default=None,
        description="Command that builds the runner, taken from `driver.runner.build`.",
    )
    # Which iOS target the same `xcodebuild` driving layer runs against (BE-0238): `simulator`
    # (the BE-0019 default) or a real `device`. It only selects the `-destination` platform and
    # whether simctl device-prep applies; an unknown value fails closed here at config load.
    device_type: Literal["simulator", "device"] = Field(
        default="simulator",
        alias="deviceType",
        description="Whether the runner drives a `simulator` or a real `device`, taken from the first kind of `runsOn.ios.kind`.",
    )
    # The host address(es) a real device reaches the network collector on, comma-separated. Unset,
    # the run offers every routable address of the host's interfaces and the app keeps the one that
    # answers; `BAJUTSU_HOST_ADDRESS` overrides this for a host whose address changes per run.
    host_address: str | None = Field(
        default=None,
        alias="hostAddress",
        description="Comma-separated host addresses a real device reaches the network collector on; every routable address when unset.",
    )
    tap_synthesis: TapSynthesis = Field(
        default=DEFAULT_TAP_SYNTHESIS,
        alias="tapSynthesis",
        description="How the runner synthesizes a tap, taken from `driver.runner.tapSynthesis`.",
    )
    step_execution: StepExecution = Field(
        default=DEFAULT_STEP_EXECUTION,
        alias="stepExecution",
        description="Where a tap resolves its selector and sends its touch from, taken from `driver.runner.stepExecution`.",
    )
    scroll_velocity: float | None = Field(
        default=None,
        alias="scrollVelocity",
        gt=0,
        allow_inf_nan=False,
        description="One fixed scroll drag speed in points per second, taken from `driver.runner.scrollVelocity`.",
    )
