"""Device-environment handlers (simctl-backed): relaunch, setLocation, setOrientation, push, clearKeychain,
clearClipboard, setClipboard, background, foreground, overrideStatusBar, clearStatusBar. Each needs
the injected device control (or relauncher); without one — e.g. the fake driver — it fails clearly."""

from __future__ import annotations

from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions._registry import _handler, _need_control
from bajutsu.common.orchestrator.actions.handlers.scroll import current_render_settle
from bajutsu.common.orchestrator.types import DeviceControl, RelaunchFn
from bajutsu.common.orchestrator.waits.orientation_settle import wait_orientation_settled
from bajutsu.common.orchestrator.waits.posture_settle import wait_posture_settled
from bajutsu.common.scenario import Step
from bajutsu.common.scenario.models.actions.push import PUSH_PAYLOAD_LIMIT, push_payload_size


@_handler("relaunch")
def _do_relaunch(
    _d: object, step: Step, relaunch: RelaunchFn | None, _c: object, _b: object
) -> None:
    assert step.relaunch is not None
    if relaunch is None:
        raise base.UnsupportedAction(
            "relaunch requires a real device environment (not supported on fake driver)"
        )
    relaunch(step.relaunch)


@_handler("set_location")
def _do_set_location(
    _d: object, step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    assert step.set_location is not None
    _need_control(control, "setLocation").set_location(step.set_location.lat, step.set_location.lon)


@_handler("set_posture")
def _do_set_posture(
    driver: base.Driver, step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    assert step.set_posture is not None
    posture = _need_control(control, "setPosture")
    target = step.set_posture.target_angle
    posture.set_posture(target)
    # The runner's reply lags the hinge, so the step returns only once it has arrived (BE-0582).
    bound = posture.posture_settle_timeout
    try:
        if bound is not None:
            wait_posture_settled(driver, posture, target, timeout=float(bound))
        else:
            wait_posture_settled(driver, posture, target)
    finally:
        # Also on a failed settle: the hinge may have moved, and the failure is what the clip is for.
        posture.follow_display()


@_handler("set_orientation")
def _do_set_orientation(
    driver: base.Driver, step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    assert step.set_orientation is not None
    device = _need_control(control, "setOrientation")
    before = device.get_orientation()
    device.set_orientation(step.set_orientation)
    wait_orientation_settled(
        driver, device, step.set_orientation, before, render_settle=current_render_settle()
    )


@_handler("push")
def _do_push(_d: object, step: Step, _r: object, control: DeviceControl | None, _b: object) -> None:
    assert step.push is not None
    # A `${vars.*}` / `${secrets.*}` token can grow the payload past the limit the model checked at
    # load; `_interp_step` skips re-validation so no error quotes the substituted text (BE-0498).
    # The message carries the size alone, never the payload.
    size = push_payload_size(step.push.payload)
    if size > PUSH_PAYLOAD_LIMIT:
        raise base.SelectorError(
            f"push payload is {size:,} bytes; the limit is {PUSH_PAYLOAD_LIMIT:,}"
        )
    _need_control(control, "push").push(step.push.payload)


@_handler("clear_keychain")
def _do_clear_keychain(
    _d: object, _step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    _need_control(control, "clearKeychain").clear_keychain()


@_handler("clear_clipboard")
def _do_clear_clipboard(
    _d: object, _step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    _need_control(control, "clearClipboard").clear_clipboard()


@_handler("set_clipboard")
def _do_set_clipboard(
    _d: object, step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    assert step.set_clipboard is not None
    _need_control(control, "setClipboard").set_clipboard(step.set_clipboard.text)


@_handler("background")
def _do_background(
    _d: object, _step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    _need_control(control, "background").home()


@_handler("foreground")
def _do_foreground(
    _d: object, _step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    _need_control(control, "foreground").foreground()


@_handler("override_status_bar")
def _do_override_status_bar(
    _d: object, step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    assert step.override_status_bar is not None
    osb = step.override_status_bar
    kwargs: dict[str, str | int] = {}
    if osb.time is not None:
        kwargs["time"] = osb.time
    if osb.battery_level is not None:
        kwargs["battery_level"] = osb.battery_level
    if osb.battery_state is not None:
        kwargs["battery_state"] = osb.battery_state
    if osb.cellular_bars is not None:
        kwargs["cellular_bars"] = osb.cellular_bars
    if osb.wifi_bars is not None:
        kwargs["wifi_bars"] = osb.wifi_bars
    _need_control(control, "overrideStatusBar").override_status_bar(**kwargs)


@_handler("clear_status_bar")
def _do_clear_status_bar(
    _d: object, _step: Step, _r: object, control: DeviceControl | None, _b: object
) -> None:
    _need_control(control, "clearStatusBar").clear_status_bar()
