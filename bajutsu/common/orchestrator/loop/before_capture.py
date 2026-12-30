"""Take a step's `before.png`, copying the previous `after.png` only when that is proven (BE-0588)."""

from __future__ import annotations

from dataclasses import dataclass

from bajutsu.common.drivers import base, tracing
from bajutsu.common.evidence import Artifact, EvidenceSink
from bajutsu.common.orchestrator.types import BeforeScreenshot, StepOutcome

# The declined reasons a report shows. Fixed strings, so a consumer can count them.
DECLINED_EXCLUDED_STEP = "a recovery or handleSystemAlert step always shoots fresh"
DECLINED_UNRUNNABLE = "a step that cannot run always shoots fresh"
DECLINED_DISABLED = "evidence.reuseBeforeScreenshot is never"
DECLINED_UNGUARDED_INTERRUPTS = "screen interrupts with no alert guard"
DECLINED_NO_REPORT = "the backend's reads carry no interruption report"
DECLINED_NO_PREVIOUS_TREE = "the previous step left no element tree"
DECLINED_NO_READ = "no resolving read before the step acted"
DECLINED_INTERRUPTED = "an alert or banner was reported since the last step"
DECLINED_NOT_CHECKED = "the read did not check SpringBoard"
DECLINED_TREE_CHANGED = "the element tree changed"
DECLINED_COPY_FAILED = "copying the previous after.png failed"

# The element fields selector resolution reads. `nativeZ` and `crossOriginFrame` are diagnostic.
_SELECTOR_FIELDS = ("identifier", "label", "traits", "value", "frame", "tag", "tagOnly")


def same_screen(previous: list[base.Element], current: list[base.Element]) -> bool:
    """Whether two reads agree on every field selector resolution consumes, in order.

    An empty tree identifies no screen (a snapshot taken while the UI is in flux reads empty), so it
    never matches.
    """
    return (
        bool(previous)
        and len(previous) == len(current)
        and all(
            all(a.get(field) == b.get(field) for field in _SELECTOR_FIELDS)
            for a, b in zip(previous, current, strict=True)
        )
    )


def declined_reason(previous: list[base.Element], read: base.ResolvingRead) -> str:
    """Why `read` does not prove the screen is the one `previous` showed; empty when it does.

    An alert or a banner is not in the app's tree, so the read must also report that nothing
    happened and that its own SpringBoard check ran.
    """
    drained = read.drained
    if (
        drained.tapped
        or drained.declined
        or drained.banners
        or drained.unidentified
        or drained.gave_up
        or read.withheld
    ):
        return DECLINED_INTERRUPTED
    if not read.springboard_checked:
        return DECLINED_NOT_CHECKED
    return "" if same_screen(previous, read.elements) else DECLINED_TREE_CHANGED


@dataclass
class BeforeCapture:
    """One step's `before.png`, taken exactly once: at once, or after the read that proves it.

    Every path must end in a call that takes it (`take` or `prove`, or `ensure` as the net), and
    always ahead of the step's first actuation.
    """

    sink: EvidenceSink
    driver: base.Driver
    step_id: str
    outcome: StepOutcome
    # The previous step's `after.png` and tree, captured at construction: an interrupt's recovery
    # steps overwrite the loop state while this step is still under way.
    previous_shot: Artifact | None
    previous_tree: list[base.Element] | None
    taken: bool = False

    def take(self, *, reuse: bool = False, declined: str = "") -> None:
        """Capture now; copy the previous `after.png` when `reuse` (`capture` falls back to fresh)."""
        if self.taken:
            return
        self.taken = True
        artifacts = self.sink.capture(
            self.driver,
            self.step_id,
            ["screenshot.before"],
            reuse_before_screenshot=self.previous_shot if reuse else None,
        )
        self.outcome.artifacts.extend(artifacts)
        shot = next((a for a in artifacts if a.kind == "screenshot"), None)
        if shot is None:
            return
        if reuse and self.previous_shot is not None and not shot.copied_from:
            declined = DECLINED_COPY_FAILED
        record = BeforeScreenshot(
            source="reused" if shot.copied_from else "fresh",
            declined="" if self.previous_shot is None else declined,
        )
        self.outcome.before_screenshot = record
        tracing.note_step(before_screenshot=record.source, before_declined=record.declined)

    def prove(self, read: base.ResolvingRead) -> None:
        """Capture, reusing when `read` proves the screen unchanged."""
        # A step with no previous tree has its shot already (`_StepRunner._before_capture`).
        assert self.previous_tree is not None
        reason = declined_reason(self.previous_tree, read)
        self.take(reuse=not reason, declined=reason)

    def ensure(self) -> None:
        """Take a fresh shot if no proof arrived, such as a read that raised."""
        self.take(declined=DECLINED_NO_READ)
