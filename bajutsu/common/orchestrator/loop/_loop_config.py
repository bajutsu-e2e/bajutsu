"""The run-invariant inputs the step loop reads but never mutates."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from bajutsu.common.assertions import EvalContext
from bajutsu.common.cancellation import CancelSource, not_cancelled
from bajutsu.common.drivers import base
from bajutsu.common.drivers.webview import DomSource
from bajutsu.common.evidence import EvidenceSink
from bajutsu.common.evidence.network import Collector, TransitionSource
from bajutsu.common.orchestrator.types import (
    AlertGuardConfig,
    Clock,
    DeviceControl,
    MailboxReader,
    NetworkSource,
    ProgressFn,
    RelaunchFn,
    StepGate,
)
from bajutsu.common.scenario import CycleSettle, Interrupt, RenderSettle, Scenario


@dataclass(frozen=True)
class _LoopConfig:
    """The run-invariant inputs the step loop reads but never mutates.

    Kept apart from `StepLoopState` (the mutable, shared bookkeeping) so a step handler takes the
    whole loop context as two values: `self.state` for what changes step to step, `self.cfg` for
    what is fixed for the run.
    """

    driver: base.Driver
    scenario: Scenario
    clock: Clock
    sink: EvidenceSink
    alert_guard: AlertGuardConfig | None
    wants_screen_changed: bool
    # Added to a monotonic `clock.now()` instant to get its wall-clock epoch — the same conversion
    # `pipeline.py` applies to network receive times (`RunResult.wall_offset_s`). The loop carries
    # only this delta, never the wall instant itself, so no timing decision can read a wall clock.
    wall_offset_s: float
    sid: str
    network: NetworkSource
    relaunch: RelaunchFn | None
    control: DeviceControl | None
    progress: ProgressFn | None
    mailbox: MailboxReader | None
    ctx: EvalContext | None
    webview_bridge: DomSource | None
    transitions: TransitionSource
    interrupts: list[Interrupt] | None
    locale: str | None
    capture: list[str] | None
    # The lease's own sweep for the platform's report of an app crash (BE-0424), called the moment a
    # driver confirms one rather than after the scenario finishes: a teardown `relaunch` in the same
    # `cleanup` phase re-stamps the launch marker the sweep matches against, so reading it any later
    # would widen the window past the crash it exists to attribute. A callable the loop only invokes,
    # like `relaunch` and `mailbox` above — never state it writes through, so it belongs here and not
    # on `StepLoopState`. `None` on every caller with no lease behind it.
    capture_app_crash: Callable[[], list[tuple[str, bytes]]] | None = None
    # Which lifecycle phase this loop is running (BE-0392): "" for the scenario's own `steps`,
    # "setup" / "cleanup" for the hook phases. Each phase counts its steps from zero, so the label
    # also namespaces their evidence `step_id`s — without it a hook's `step0` would write into the
    # directory the scenario's own first step already owns.
    phase: str = ""
    # Whether this run has been asked to stop (BE-0370). Read at each step boundary below and handed
    # to the poll loops that back `wait` / `assert`, so cancellation is noticed at a point the
    # pipeline already tolerates a pause rather than partway through an actuation.
    cancelled: CancelSource = not_cancelled
    # The in-app control channel and whether this scenario hides touch markers (BE-0365), both read
    # only by a step-level `visual` assert's capture — mirroring the same two inputs
    # `_capture_visual_actual` already takes at `expect`. `channel` is per-target (BE-0428), replaced
    # in `_config_for` from `TargetRuntime.channel`; `hide_markers` is a property of the whole
    # visual-capture group, not of one target (see `TargetRuntime`'s own docstring), so it is read
    # from the primary's launch env once and never replaced per target.
    channel: Collector | None = None
    hide_markers: bool = False
    # `evidence.reuseBeforeScreenshot` (BE-0588), replaced per target in `_config_for`: False under
    # `never`, so every step shoots its own `before.png`.
    reuse_before_screenshot: bool = True
    # The `run --step` pause hook. Consulted at each boundary of the scenario's own steps — never a
    # `setup` / `cleanup` hook phase — right beside the `cancelled` check above, for the same reason:
    # nothing has acted yet, so an operator looking at the app sees a settled screen.
    step_gate: StepGate | None = None
    # The target's `renderSettle` thresholds (BE-0547), replaced per target in `_config_for`.
    render_settle: RenderSettle = field(default_factory=RenderSettle)
    # The target's `cycleSettle` (BE-0562), replaced per target the same way.
    cycle_settle: CycleSettle = field(default_factory=CycleSettle)
    # Told when a device command ran out its deadline, so the run can spare later scenarios the same
    # wait on a host that stopped answering (BE-0374). None on a caller with no run behind it.
    on_device_timeout: Callable[[], None] | None = None
    # The run's masking, for a step that has to mask app or peer text before it cuts or escapes it.
    mask_text: Callable[[str], str] = str
