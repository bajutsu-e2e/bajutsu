"""Keep a screenshot and an element tree of a failure that recorded none."""

from __future__ import annotations

from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers import base
from bajutsu.common.evidence import Artifact, EvidenceSink, NullSink

from ._shared import _logger


def keep_failure_evidence(
    sink: EvidenceSink,
    driver: base.Driver,
    screen_driver: base.Driver,
    step_id: str,
    artifacts: list[Artifact],
    *,
    after_only: bool = False,
) -> int | None:
    """Capture whichever of the screenshot and the tree `artifacts` lacks, appending to it.

    Best-effort: the failure being recorded is already decided, so nothing raised here (a backend
    crash included) may replace its reason or start a retry.

    Args:
        sink: Where the files go, so the tree is masked like any other evidence.
        driver: The driver the screenshot is taken from.
        screen_driver: The driver the tree is read from, which differs inside a `web` block.
        step_id: The run-relative directory the files land in.
        artifacts: What the failure has recorded so far.
        after_only: Whether a `before.png` leaves the screenshot still missing, because the step
            may have acted since it was taken.

    Returns:
        None when the screen was not read, so no query could have been interrupted. Otherwise the
        number of reads that succeeded.
    """
    if isinstance(sink, NullSink):
        return None
    if not any(
        a.kind == "screenshot" and not (after_only and a.name.endswith("/before.png"))
        for a in artifacts
    ):
        try:
            artifacts.extend(sink.capture(driver, step_id, ["screenshot.after"]))
        except device_errors.DeviceTimeout as exc:
            # The host stopped answering, so a tree read would only wait out a second deadline.
            _lost(step_id, "screenshot and element tree", exc)
            return None
        except Exception as exc:  # noqa: BLE001  # evidence never becomes a second failure
            _lost(step_id, "screenshot", exc)
    if any(a.kind == "elements" for a in artifacts):
        return None
    reads = 0
    try:
        elements = screen_driver.query()
        reads = 1
        artifacts.extend(
            sink.capture(
                driver,
                step_id,
                ["elements"],
                elements=elements,
                elements_source=screen_driver.name,
            )
        )
    except Exception as exc:  # noqa: BLE001  # evidence never becomes a second failure
        _lost(step_id, "element tree", exc)
    return reads


def _lost(step_id: str, what: str, exc: Exception) -> None:
    # The type alone: a driver's message can carry text no redactor has seen.
    _logger.warning("%s: no failure %s (%s)", step_id, what, type(exc).__name__)
