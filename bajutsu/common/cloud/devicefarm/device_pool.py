"""Read which device type a Device Farm pool reserves, before a run is uploaded (BE-0557)."""

from __future__ import annotations

import json
from typing import Any, Protocol

from ._functions import DEVICE_TYPE, DeviceType, IosKind
from .device_farm_error import DeviceFarmError

_DEVICE_TYPES: dict[str, DeviceType] = {t: t for t in DEVICE_TYPE.values()}


class DevicePoolReader(Protocol):
    """The slice of the boto3 ``devicefarm`` client that reads a pool and its devices.

    Kept apart from `DeviceFarmClient`, so a caller that never checks a pool needs neither method.
    """

    def get_device_pool(self, *, arn: str) -> dict[str, Any]:
        """Fetch a pool; boto3 returns ``{"devicePool": {"rules": [...]}}``."""
        raise NotImplementedError

    def get_device(self, *, arn: str) -> dict[str, Any]:
        """Fetch a device; boto3 returns ``{"device": {"type": "PHYSICAL" | "VIRTUAL", ...}}``."""
        raise NotImplementedError


def pool_device_type(client: DevicePoolReader, pool_arn: str) -> DeviceType | None:
    """The device type every device of the pool shares, or None when the pool does not say.

    A ``DEVICE_TYPE`` rule decides it. Without one, a pool that lists its devices by ARN is read
    device by device. A pool chosen by other rules alone (a ``PLATFORM`` rule, say) stays None.
    """
    rules = client.get_device_pool(arn=pool_arn).get("devicePool", {}).get("rules") or []
    for rule in rules:
        if rule.get("attribute") == "DEVICE_TYPE" and rule.get("operator") == "EQUALS":
            values = _rule_values(rule.get("value"))
            if len(values) == 1 and values[0] in _DEVICE_TYPES:
                return _DEVICE_TYPES[values[0]]
    arns = [
        arn
        for rule in rules
        if rule.get("attribute") == "ARN" and rule.get("operator") in ("EQUALS", "IN")
        for arn in _rule_values(rule.get("value"))
    ]
    types = {client.get_device(arn=arn).get("device", {}).get("type") for arn in arns}
    return _DEVICE_TYPES.get(types.pop()) if len(types) == 1 else None


def check_pool_kind(client: DevicePoolReader, pool_arn: str, kind: IosKind) -> None:
    """Refuse a pool whose device type disagrees with the target's `runsOn.ios.kind`.

    A pool whose type cannot be read is let through, so a pool that names no type keeps working;
    a mismatch there still surfaces late, as an `xcodebuild` destination error.

    Raises:
        DeviceFarmError: The pool reserves the other device type.
    """
    found = pool_device_type(client, pool_arn)
    if found is not None and found != DEVICE_TYPE[kind]:
        raise DeviceFarmError(
            f"device pool {pool_arn} reserves {found} devices, but the target's runsOn.ios.kind is "
            f"{kind!r} ({DEVICE_TYPE[kind]}); pick a pool of the other type, or change the kind"
        )


def _rule_values(value: Any) -> list[str]:
    """A rule's value as a list: Device Farm stores it as JSON text, a string or an array of them."""
    if not isinstance(value, str):
        return []
    try:
        parsed = json.loads(value)
    except ValueError:
        return [value]
    if isinstance(parsed, list):
        return [str(item) for item in parsed]
    return [str(parsed)]
