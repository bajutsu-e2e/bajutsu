"""Record loop (Tier 1) — drive an app with an agent and emit a scenario.

observe (query) -> agent proposes the next action -> execute it -> repeat, until
the agent signals done or max_steps is hit. The recorded steps form a deterministic
scenario that `run` later replays with no AI.
"""

from __future__ import annotations

import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Sequence
from enum import Enum
from typing import Literal, get_args, get_origin

from pydantic import BaseModel

from bajutsu.common.agents.protocols import Agent, HumanValueClass, Observation, Proposal
from bajutsu.common.analytics import usage as _usage
from bajutsu.common.cancellation import not_cancelled
from bajutsu.common.drivers import base
from bajutsu.common.drivers.elements import shows_app_ui
from bajutsu.common.handoff import Handoff, HandoffRequest, HumanHandoffUnavailable
from bajutsu.common.orchestrator import (
    BlockedHandler,
    Clock,
    RealClock,
    _action_of,
    _do_action,
    _wait,
)
from bajutsu.common.orchestrator.actions.handlers.parallel import _do_parallel
from bajutsu.common.orchestrator.types import SelectionState
from bajutsu.common.scenario import Assertion, Scenario, Selector, Step
from bajutsu.common.scenario.authoring import describe_selector, describe_step, settle_step
from bajutsu.common.scenario.models.actions import bypass_hint
from bajutsu.common.screenshots import screenshot_bytes
from bajutsu.crawl import screen_identity

_logger = logging.getLogger(__name__)

# A live-progress sink: each turn's decision is handed to it as a one-line string.
Reporter = Callable[[str], None]


def _format_elapsed(seconds: float) -> str:
    """Wall-clock duration as a compact string — `13.4s`, or `2m 03s` past a minute."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}m {secs:02d}s"


def _summarize_screen(elements: list[base.Element]) -> str:
    """A one-line summary of the screen for a handoff request (a terminal responder has no image)."""
    labels = [
        label
        for e in elements
        if (label := str(e.get("label") or e.get("identifier") or "").strip())
    ]
    tail = ", …" if len(labels) > 8 else ""
    listed = f": {', '.join(labels[:8])}{tail}" if labels else ""
    return f"{len(elements)} element(s) on screen{listed}"


class RecordingIncomplete(RuntimeError):
    """The recording ended before the agent finished with an assertion.

    A scenario with steps and no `expect` passes in `run` whatever the app does, so the loop refuses
    to return one: an author must never mistake an unverified recording for a test. `steps` holds
    what ran, for a caller that wants to show it.
    """

    def __init__(self, reason: str, steps: list[Step]) -> None:
        super().__init__(reason)
        self.reason = reason
        self.steps = steps


# What `_screen_state` reads off one screen: each element's content, and each element's origin.
_Screen = tuple[tuple[object, ...], tuple[tuple[float, float], ...]]
# One recorded action and the screen it ran against; None for a step no observation precedes.
_Signature = tuple[str, _Screen | None]


def _screen_state(elements: list[base.Element]) -> _Screen:
    """Everything the agent can observe on a screen, in the form `_same_screen` compares.

    Unlike `screen_identity`, this keeps each element's identifier, label, value, and traits: the
    loop guard needs to tell a stepper tap that moved the value from a tap that changed nothing.
    Origins ride alongside rather than inside the content, since a moved frame is progress only
    when the screen scrolled.
    """
    return (
        tuple((el["identifier"], el["label"], el["value"], tuple(el["traits"])) for el in elements),
        tuple((el["frame"][0], el["frame"][1]) for el in elements),
    )


def _same_screen(a: _Screen | None, b: _Screen | None) -> bool:
    """Whether nothing the agent could act on differs between two observed screens.

    Content must match. Geometry counts as a change only when the screen scrolled, which moves
    most elements by one shared offset: a driver that reports off-screen elements shows a scroll
    in no other way. A spinner or a settling layout moves a few elements, and is not progress.
    """
    if a is None or b is None or a[0] != b[0]:
        return False
    moves = Counter(
        (round(bx - ax), round(by - ay)) for (ax, ay), (bx, by) in zip(a[1], b[1], strict=True)
    )
    if not moves:
        return True
    shift, moved = moves.most_common(1)[0]
    return shift == (0, 0) or moved * 2 <= len(a[1])


def _repeats(a: _Signature, b: _Signature) -> bool:
    return a[0] == b[0] and _same_screen(a[1], b[1])


def _is_looping(signatures: Sequence[_Signature]) -> bool:
    """Whether the recorded steps show the agent stuck rather than progressing.

    Two deterministic patterns (no model — this must never gate on an LLM): the same action three
    times running, or a two-step A,B,A,B oscillation (the classic open-modal / close-modal cycle the
    agent falls into when a control it wants isn't where it expects). Stopping on either turns a
    silent, expensive spin (dozens of model calls) into an actionable, bounded outcome.

    A signature pairs the action with the screen it ran against, so a repeat counts only when the
    screen did not move between the actions: three taps on a stepper, or repeated swipes down a
    list, each start from a different screen and are progress.
    """
    if (
        len(signatures) >= 3
        and _repeats(signatures[-1], signatures[-2])
        and _repeats(signatures[-2], signatures[-3])
    ):
        return True
    return (
        len(signatures) >= 4
        and _repeats(signatures[-1], signatures[-3])
        and _repeats(signatures[-2], signatures[-4])
        and not _repeats(signatures[-1], signatures[-2])
    )


def _mask_secrets(text: str, secret_tokens: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Replace each declared secret literal in `text` with its `${secrets.X}` token.

    `secret_tokens` is `(literal value, "${secrets.NAME}")` pairs; the caller passes them
    longest-value-first so a value that is a substring of another is replaced before it, never
    leaving a partial literal behind. Returns the masked text and the tokens substituted.

    Done in two passes — each matched value is first swapped for a collision-proof sentinel, then
    the sentinels are expanded to their tokens — so a later value can never match text *inside* a
    token already inserted (e.g. a secret whose value equals another secret's env-var name), which
    a single sequential pass would corrupt into a malformed nested token.
    """
    substituted: list[str] = []
    expansions: list[tuple[str, str]] = []
    for i, (value, token) in enumerate(secret_tokens):
        if value and value in text:
            sentinel = f"\x00{i}\x00"  # NUL-delimited: cannot occur in typed text or a token
            text = text.replace(value, sentinel)
            expansions.append((sentinel, token))
            substituted.append(token)
    for sentinel, token in expansions:
        text = text.replace(sentinel, token)
    return text, substituted


def _tokenize_secrets(step: Step, secret_tokens: list[tuple[str, str]]) -> tuple[Step, list[str]]:
    """Rewrite a recorded secret literal in a `type` step's text as its `${secrets.X}` token.

    A non-`type` step, or a `type` text containing no declared secret, is returned unchanged.
    Returns the (possibly rewritten) step and the tokens substituted, so the record loop can tell
    the author which fields were swapped.
    """
    if step.type is None or not secret_tokens:
        return step, []
    text, substituted = _mask_secrets(step.type.text, secret_tokens)
    if not substituted:
        return step, []
    return step.model_copy(
        update={"type": step.type.model_copy(update={"text": text})}
    ), substituted


# A `${...}` reference already in recorded text: the type-step tokenization and the human-value
# placeholders write them before the scenario-wide pass below reads the same text.
_TOKEN_SPAN = re.compile(r"(\$\{[^}]+\})")


def mask_outside_tokens(text: str, secret_tokens: list[tuple[str, str]]) -> str:
    """`_mask_secrets` over `text`, leaving every `${...}` reference in it untouched.

    A second pass over already-tokenized text would otherwise match a secret whose value equals a
    token's own name and nest one token inside another.
    """
    parts = _TOKEN_SPAN.split(text)
    # `re.split` with one capturing group alternates plain text (even) and the captured token (odd).
    return "".join(
        part if i % 2 else _mask_secrets(part, secret_tokens)[0] for i, part in enumerate(parts)
    )


def _takes_free_text(annotation: object) -> bool:
    """Whether a field typed `annotation` holds authored text, not one of a fixed set of choices."""
    if get_origin(annotation) is Literal:
        return False
    return all(_takes_free_text(arg) for arg in get_args(annotation))


def _mask_value(value: object, free_text: bool, secret_tokens: list[tuple[str, str]]) -> object:
    # A selector addresses an element of the app: rewriting an `id` or a `label` that merely
    # contains a secret's value would bind the replay to that secret, so those stay as recorded.
    # `value` compares against on-screen text, like an assertion's operand, so it is masked; replay
    # substitutes the token back (`substitution._interp_step`).
    if isinstance(value, Selector):
        selector_updates: dict[str, object] = {}
        if value.value is not None:
            shown = mask_outside_tokens(value.value, secret_tokens)
            if shown != value.value:
                selector_updates["value"] = shown
        if value.within is not None:
            within = _mask_value(value.within, free_text, secret_tokens)
            if within != value.within:
                selector_updates["within"] = within
        return value.model_copy(update=selector_updates) if selector_updates else value
    if isinstance(value, BaseModel):
        return _mask_model(value, secret_tokens)
    if isinstance(value, str) and not isinstance(value, Enum):
        return mask_outside_tokens(value, secret_tokens) if free_text else value
    if isinstance(value, list):
        return [_mask_value(item, free_text, secret_tokens) for item in value]
    if isinstance(value, dict):
        return {k: _mask_value(item, free_text, secret_tokens) for k, item in value.items()}
    return value


def _mask_model[M: BaseModel](model: M, secret_tokens: list[tuple[str, str]]) -> M:
    """`model` with each declared secret literal in its authored text replaced by its token."""
    fields = type(model).model_fields
    updates: dict[str, object] = {}
    for name in model.model_fields_set:
        value = getattr(model, name)
        masked = _mask_value(value, _takes_free_text(fields[name].annotation), secret_tokens)
        if masked != value:
            updates[name] = masked
    return model.model_copy(update=updates) if updates else model


def _mask_scenario(scenario: Scenario, secret_tokens: list[tuple[str, str]]) -> Scenario:
    """Replace each declared secret literal in the text the agent authored with its token.

    The agent learns a secret from the goal or the screen, so the literal can reach any text it
    writes, not only the typed value: the name, the `from:` provenance, an assertion's operand.
    Walking every model leaves no authored field to forget. A selector's address (`id`,
    `label`) and a fixed choice are structure, not authored text, and stay as recorded.
    """
    return _mask_model(scenario, secret_tokens) if secret_tokens else scenario


def _placeholder_name(name: str | None, field: Selector | None) -> str:
    """A safe `${vars/secrets.*}` placeholder name for a human-supplied value (BE-0182).

    Prefer the agent's suggested name, else the target field's id, else a generic fallback; keep
    only identifier-safe characters so the emitted token round-trips through interpolation.
    """
    raw = name or (field.first_id() if field is not None else None) or "human_value"
    cleaned = re.sub(r"\W+", "_", raw).strip("_")
    return cleaned or "human_value"


def _unique_name(base: str, used: set[str]) -> str:
    """Disambiguate a placeholder name against ones already emitted this recording (BE-0182).

    Two human-value handoffs that derive the same fallback name (e.g. both idless and unnamed)
    would otherwise alias to one `${vars.*}` token, silently binding two distinct values together.
    A repeat gets a numeric suffix; `used` is updated with the chosen name.
    """
    name = base
    i = 2
    while name in used:
        name = f"{base}_{i}"
        i += 1
    used.add(name)
    return name


def _human_value_step(
    field: Selector, classify: HumanValueClass | None, name: str
) -> tuple[Step, str]:
    """The placeholder `type` step recorded for a human value, plus its one-line TODO (BE-0182).

    The literal the human supplied is never written into the artifact: the step carries a
    `${vars.*}` placeholder — produced at run time by a `totp` / `email` step (BE-0046) — or a
    `${secrets.*}` placeholder for a declared secret, chosen by the agent's *proposed* `classify`
    (authoring, not judging; the author confirms and wires it). The `from:` provenance (BE-0044)
    records the human-value origin and the classification so a report or the GUI editor can show
    why the step still needs wiring.
    """
    if classify == "secret":
        placeholder = f"${{secrets.{name}}}"
        todo = f"human value entered during record — declare {name} as a secret ({placeholder})"
    else:
        placeholder = f"${{vars.{name}}}"
        if classify in ("totp", "email"):
            bridge = "an email step" if classify == "email" else "a totp step"
            todo = (
                f"human value entered during record — resolve {placeholder} with {bridge} (BE-0046)"
            )
        else:
            # The agent proposed no (recognized) classification: don't assert a totp step it never
            # chose — leave a neutral TODO so the author picks the right run-time source.
            todo = (
                f"human value entered during record — classify {placeholder} and resolve it "
                "(a totp / email step, BE-0046, or declare it a secret)"
            )
    step = Step.model_validate(
        {
            "type": {
                "into": field.model_dump(exclude_none=True, by_alias=True),
                "text": placeholder,
            },
            "from": todo,
        }
    )
    return step, todo


def _manual_takeover_step(label: str, bypass: str | None) -> tuple[Step, str]:
    """The `manual` marker recorded for a human takeover, plus its one-line TODO (BE-0185).

    An operation the AI could not perform (a CAPTCHA, a biometric prompt): the human acted live and
    this records a marker of the observed transition, never the raw gesture. `bypass` — proposed by
    the agent, confirmed by the author — names a deterministic bridge to wire (a test-build flag, a
    device-control / device-state primitive, BE-0035 / BE-0052) so `run` becomes deterministic; None
    leaves an honest, unreproducible marker that fails loudly at run time rather than faking a pass.
    """
    if bypass:
        todo = f"human takeover during record — {bypass_hint(bypass)} (BE-0035 / BE-0052)"
    else:
        todo = (
            f"human takeover during record — {bypass_hint(bypass)}; the step fails at "
            "run time until a bypass is wired or it is handled out of band"
        )
    step = Step.model_validate({"manual": {"label": label, "bypass": bypass}, "from": todo})
    return step, todo


def _offer_takeover(
    handoff: Handoff,
    *,
    reason: str,
    elements: list[base.Element],
    screenshot: bytes | None,
    bypass: str | None,
) -> tuple[Step, str] | Literal["value_dropped"] | None:
    """Offer a takeover handoff and, if the human operated the device, return its `manual` marker.

    The human operates the live device directly — bajutsu never drives — and resumes; this returns the
    (`manual` step, TODO) recording the observed transition when they acted, `"value_dropped"` when the
    human supplied a value that has no field to record into (so the caller can emit a distinct message),
    or None when they cancelled, dismissed the pane without acting, or the responder timed out — in
    which case the caller stops.
    This mirrors the *shape* of the agent-signalled takeover branch in the main loop (BE-0185) — the
    same `request` + `HandoffResponse.kind` precedence — but does not share its code: that branch inlines
    the check to keep its own bypass-masking and value-drop handling. The loop-detected trigger passes
    `bypass=None`, so the marker is an honest, unreproducible one that fails loudly at run time.
    """
    response = handoff.request(
        HandoffRequest(
            reason=reason,
            screen=_summarize_screen(elements),
            screenshot=screenshot,
        )
    )
    # `kind` resolves the precedence once (cancel > value > acted) so a response carrying more than one
    # field can't bypass a cancel — the same ordering the needs_human takeover branch relies on.
    if response.kind == "cancel":
        return None
    if response.kind == "value":
        return "value_dropped"
    # `kind` defaults to "acted" whenever nothing is set, so gate on the explicit flag: a bare resume
    # (the human dismissed the pane without operating the device) must not fabricate a `manual` marker
    # for a takeover that never happened — the same guard the needs_human branch keys on the flag for.
    if not response.acted:
        return None
    return _manual_takeover_step(reason, bypass)


def _should_attach(current: str, previous: str | None) -> bool:
    """Whether this turn's observation should carry a screenshot (BE-0192, vision-on-demand).

    `current`/`previous` are `crawl.screen_identity(...)` signatures — the same transition signature
    the batch-abort check uses. Two deterministic triggers over the element tree — no model, so
    `record` stays Tier 1 (prime directive 1):

    - **New-screen**: the current signature differs from the previous turn's, or it is the first
      turn. The agent has not seen this *view* yet, so it gets the image. `screen_identity` strips
      per-element interactive state (a field's fill, a control's enabled/selected flags), so merely
      typing into a field or toggling a control on the same view does not force a re-attach — the
      trigger fires on a genuine view change, which is where the token saving comes from.
    - **Degenerate-tree**: the signature took `screen_identity`'s structural path (prefixed
      `structural:`) — too few accessibility identifiers to address by selector, the no-id, tab-bar
      case where `tap_point` is the expected path. The image is attached proactively (deliberately
      generous, so an id-poor screen never relies on an escalation round-trip).

    A view already seen whose tree is addressable by id fires neither trigger, and its turn is
    text-only — the element list alone determines the action there.
    """
    if previous is None or current != previous:
        return True
    return current.startswith("structural:")


# A validation error can quote a whole tool call; the stop reason needs its first line's worth.
_AGENT_ERROR_CHARS = 200


class _AgentTurnFailed(Exception):
    """The agent could not produce a usable proposal for a turn, even on the retry."""


def _ask_agent(agent: Agent, observation: Observation, say: Reporter, turn: int) -> Proposal:
    """Ask the agent for its next move, streaming this turn's token cost.

    Factored out so the escalation path (BE-0192) can re-issue the same turn with a screenshot
    attached without duplicating the single-threaded token accounting.

    A model call fails in ways the loop cannot name (a transport error, a CLI timeout, tool
    arguments that build no step), and the next reply to the same observation is usually sound, so
    the turn is asked once more before it counts as failed.

    Raises:
        _AgentTurnFailed: Both attempts raised. The message is the second error, on one line.
    """
    detail = ""
    for attempt in (1, 2):
        before = _usage.snapshot()
        proposal: Proposal | None = None
        try:
            proposal = agent.next_action(observation)
        except Exception as exc:  # noqa: BLE001  # a bad turn must end the recording cleanly, never as a traceback
            detail = f"{type(exc).__name__}: {' '.join(str(exc).split())}"
        # single-threaded record loop → this attempt's tokens exactly, spent even when it failed
        spent = _usage.snapshot() - before
        if spent.total_tokens:
            say(f"[{turn}] \U0001f916 agent replied · {spent.total_tokens:,} tokens")
        if proposal is not None:
            return proposal
        if attempt == 1:
            say(f"[{turn}] ! the agent's reply could not be used; asking once more")
    raise _AgentTurnFailed(detail)


def execute(
    driver: base.Driver,
    step: Step,
    clock: Clock,
    on_wait_failure: Callable[[str], None] | None = None,
    selection: SelectionState | None = None,
) -> None:
    """Replay one authored step: run a wait/action, treat an assertion as a no-op.

    Shared by `record` and `enrich` (BE-0201). The two paths differ only in how a timed-out
    `wait` is handled: `record` records forward regardless (default `on_wait_failure=None`, so
    `_wait`'s failure result is dropped), while `enrich` passes a hook that raises `_ReplayFailed`
    so a step it cannot settle stops the replay.

    `selection` carries the live text selection across steps for `copy` (BE-0265), the same state
    the run loop threads: a caller replaying a sequence passes one shared instance so a `select`
    step establishes the selection a later `copy` copies.
    """
    kind = _action_of(step)
    if kind == "wait":
        assert step.wait is not None
        ok, reason, _ = _wait(driver, step.wait, clock)
        if not ok and on_wait_failure is not None:
            on_wait_failure(reason)
    elif kind == "sleep":
        assert step.sleep is not None
        # The pause stands in for a delay nothing on screen shows, so a replay honors it too.
        clock.sleep(step.sleep.seconds)
    elif kind == "parallel":
        # No registered handler: replayed as the run loop runs it, so the requests still happen
        # and a step that does not pass stops an `enrich` replay (BE-0522).
        assert step.parallel is not None
        failure = _do_parallel(step.parallel, None, clock, not_cancelled, [])
        if failure:
            raise base.SelectorError(failure)
    elif kind == "assert_":
        return  # assertions are checks, not actions to perform while recording
    else:
        _do_action(driver, step, selection=selection)


def clear_blocking(
    driver: base.Driver,
    guard: BlockedHandler,
    clock: Clock,
    max_tries: int = 3,
    report: Reporter | None = None,
) -> list[str]:
    """Dismiss anything covering the app (e.g. a system alert) before the agent observes.

    Return the dismiss-button label(s) tapped (empty if nothing was blocking).

    A SpringBoard alert has no queryable app content and collapses the tree to a bare
    window — leaving the agent nothing to act on. While the tree stays collapsed, keep
    asking the guard to clear it: an alert caught mid-animation can be missed on the first
    screenshot. When `report` is given, the guard's detection and dismissal are streamed
    so the watcher sees it stepping in.
    """
    say = report or (lambda _msg: None)
    dismissed: list[str] = []
    announced = False
    for _ in range(max_tries):
        if shows_app_ui(driver.query()):
            break  # the app is showing actionable elements; nothing (more) blocking
        if not announced:
            say(
                "⚠️  the app screen looks blocked by a system prompt — asking the alert guard to clear it …"
            )
            announced = True
        event = guard(driver)  # try to dismiss whatever is covering the app
        if event is not None:
            label = getattr(event, "label", "")
            dismissed.append(label)
            say(
                f"🛡️  dismissed a system alert · tapped {label!r}"
                if label
                else "🛡️  dismissed a system alert"
            )
        clock.sleep(0.5)  # let it animate out before re-checking
    return dismissed


def _execute_with_recovery(
    driver: base.Driver,
    step: Step,
    clock: Clock,
    guard: BlockedHandler | None,
    report: Reporter | None = None,
    selection: SelectionState | None = None,
) -> bool:
    """Execute a step; if it fails because a prompt is covering the app, clear it and retry."""
    try:
        execute(driver, step, clock, selection=selection)
    except (
        base.SelectorError,
        base.ElementNotTappable,
        base.NotificationBannerBlocking,
        base.TouchNotDelivered,
    ):
        if guard is None:
            return False
        (report or (lambda _m: None))(
            "⚠️  a step could not act — a system prompt may be covering the app; recovering …"
        )
        clear_blocking(driver, guard, clock, report=report)
        try:
            execute(driver, step, clock, selection=selection)
        except (
            base.SelectorError,
            base.ElementNotTappable,
            base.NotificationBannerBlocking,
            base.TouchNotDelivered,
        ):
            return False
        else:
            return True
    else:
        return True


def _plan_goal(agent: Agent, goal: str, say: Reporter) -> list[str]:
    """Decompose the goal into concrete steps up front and stream them to the watcher.

    Best-effort: an agent without a `plan` method (e.g. a test fake) or a planning call that
    fails just yields no plan — the loop then runs exactly as before. When a plan is produced
    it is both explained here and fed back to the agent each turn via `Observation.plan`.
    """
    planner = getattr(agent, "plan", None)
    if planner is None:
        return []
    # Announce before the call, not after: planning is a (slow) LLM round-trip, so without
    # this the watcher stares at a silent screen between the goal and the plan appearing.
    say("\U0001f9ed thinking about how to approach the goal …")
    try:
        plan = [str(step) for step in planner(goal)]
    except Exception as exc:  # noqa: BLE001  # planning is a best-effort LLM call the loop runs without
        say(f"… could not plan the goal up front ({exc}); proceeding step by step")
        return []
    if plan:
        say(f"\U0001f5fa️  plan — {goal}")
        for i, step in enumerate(plan, 1):
            say(f"   {i}. {step}")
    return plan


def record(
    driver: base.Driver,
    goal: str,
    agent: Agent,
    *,
    name: str = "recorded",
    max_steps: int = 30,
    clock: Clock | None = None,
    with_screenshot: bool = True,
    alert_guard: BlockedHandler | None = None,
    secret_tokens: list[tuple[str, str]] | None = None,
    capture_video: bool = False,
    report: Reporter | None = None,
    handoff: Handoff | None = None,
) -> Scenario:
    """Explore toward `goal` with `agent`, returning the recorded scenario.

    If `alert_guard` is given, an unexpected OS prompt (e.g. iOS "Save Password?")
    that surfaces while authoring is dismissed so the agent keeps a clean view. The
    dismissal is environmental, not a recorded step; replay handles it with
    `run --system-alert-handling`.

    If `secret_tokens` is given (`(literal value, "${secrets.NAME}")` pairs, longest-value-first),
    a declared secret's value is recorded as its `${secrets.X}` token, never the literal, in all the
    text the agent authors: the typed text, the name, a `from:` note, an assertion's operand
    (BE-0120). A selector's `id` and `label` stay as recorded. The
    app is still driven with the real value, and the agent still reads the real goal, so the
    authenticated screen is reached. Empty/None records every value verbatim.

    If `capture_video` is set, the recorded scenario requests a scenario-wide screen video
    (`capture: [video]` on its first step) so a replay records the run — enabled for mobile
    (iOS-simulator) targets, where the recording is a `simctl` interval (BE-0028).

    If `report` is given, each turn's decision (the agent's proposed action and reason)
    is streamed to it as a one-line string, so a caller can show progress live.

    If `handoff` is given, a turn whose outcome is "needs human" (the agent cannot proceed) is
    handed to it — the human supplies a value or performs an operation, and the loop resumes by
    re-observing the live screen (BE-0179). Without a `handoff`, that outcome is a clean, labeled
    failure (`HumanHandoffUnavailable`), never a hang or an AI guess — so `record` stays
    deterministic under CI. The human is only ever in the authoring loop, never on the `run` path.
    """
    return _RecordSession(
        driver,
        goal,
        agent,
        name=name,
        max_steps=max_steps,
        clock=clock or RealClock(),
        with_screenshot=with_screenshot,
        alert_guard=alert_guard,
        secret_tokens=secret_tokens,
        capture_video=capture_video,
        report=report,
        handoff=handoff,
    ).run()


class _RecordSession:
    """One `record` call: the scenario being authored, and the turn loop that grows it."""

    def __init__(
        self,
        driver: base.Driver,
        goal: str,
        agent: Agent,
        *,
        name: str,
        max_steps: int,
        clock: Clock,
        with_screenshot: bool,
        alert_guard: BlockedHandler | None,
        secret_tokens: list[tuple[str, str]] | None,
        capture_video: bool,
        report: Reporter | None,
        handoff: Handoff | None,
    ) -> None:
        self.driver = driver
        self.goal = goal
        self.agent = agent
        self.name = name
        self.max_steps = max_steps
        self.clock = clock
        self.with_screenshot = with_screenshot
        self.alert_guard = alert_guard
        self.secret_tokens = secret_tokens
        self.capture_video = capture_video
        self.handoff = handoff
        self.say: Reporter = lambda _msg: None
        if report is not None:
            # Every narrated line passes one mask, so a line that quotes the goal or the plan carries
            # no secret literal either (BE-0120).
            stream = report
            self.say = lambda msg: stream(mask_outside_tokens(msg, secret_tokens or []))
        # Wall-clock: how long the author actually waited (model + device), planning included.
        self.started = time.monotonic()
        self.steps: list[Step] = []
        self.expect: list[Assertion] = []
        # Why the recording has no verified end yet; cleared only by a `finish` that carries an
        # assertion. Running out of turns leaves this first value in place.
        self.unfinished: str | None = f"the agent did not finish within {max_steps} turns"
        # The screen each recorded step ran against, by step index, for the loop guard. A step the
        # human supplied has no entry and so never matches another.
        self.ran_against: dict[int, _Screen] = {}
        # One selection carried across the whole recording, the same contract the run loop threads
        # (BE-0265): a `select` step the agent proposes establishes the selection a later `copy` copies.
        self.selection = SelectionState()
        # Placeholder names already emitted for human values this recording (BE-0182), so a second
        # idless/unnamed handoff doesn't alias onto the first's `${vars.*}` token.
        self.used_value_names: set[str] = set()
        self.plan = _plan_goal(agent, goal, self.say)
        self.plan_cursor = 0  # plan steps reached so far — drives the pre-observe "next" hint below
        # The previous turn's `screen_identity` signature (BE-0192 attach trigger).
        self.prev_screen: str | None = None

    def run(self) -> Scenario:
        """Take turns until the agent finishes or a guard stops them, then assemble the scenario."""
        for _ in range(self.max_steps):
            if self._turn():
                break
        return self._scenario()

    def _turn(self) -> bool:
        """Observe the screen, act on the agent's proposal, and return whether to stop."""
        n = len(self.steps) + 1
        if self.plan:
            # Before observing, name the step the loop is about to work toward. The concrete action
            # is decided from the live screen (so it can't be printed yet), but the plan says where
            # the run is headed — otherwise the watcher stares at a silent model round-trip with no
            # idea what it is doing. `plan_cursor` advances as the agent attributes actions to steps.
            upcoming = min(self.plan_cursor, len(self.plan) - 1)
            self.say(f"[{n}] ⏭️  next — plan {upcoming + 1}/{len(self.plan)}: {self.plan[upcoming]}")
        if self.alert_guard is not None:
            clear_blocking(self.driver, self.alert_guard, self.clock, report=self.say)
        elements = self.driver.query()
        if self.alert_guard is not None and not shows_app_ui(elements):
            # A prompt slipped in after the last clear: don't ask the agent to act on a
            # dead screen (it would hallucinate ids); re-clear on the next iteration.
            self.clock.sleep(0.3)
            return False
        self.say(
            f"[{n}] observing {len(elements)} elements; asking the agent (waits on the model) …"
        )
        current_screen, screenshot, proposal = self._consult_agent(elements, n)
        if proposal is None:
            return True
        if proposal.needs_human:
            return self._hand_off(proposal, elements, screenshot, n)
        return self._act_on(proposal, elements, screenshot, current_screen, n)

    def _act_on(
        self,
        proposal: Proposal,
        elements: list[base.Element],
        screenshot: bytes | None,
        current_screen: str,
        n: int,
    ) -> bool:
        """Run the proposed batch, conclude the goal if it says so, and return whether to stop."""
        plan_tag = (
            f"(plan {proposal.plan_step}/{len(self.plan)}) "
            if proposal.plan_step and self.plan
            else ""
        )
        if len(proposal.steps) > 1:
            # Make the batch visible: one observation yielded several actions (BE-0178), so say so
            # rather than letting the steps appear one-by-one as if from separate model turns.
            self.say(
                f"[{n}] \U0001f4e6 batch — {len(proposal.steps)} actions from one observation; "
                "executing in order (aborts if the screen changes)"
            )
        steps_before = len(self.steps)
        # `current_screen` is the same `screen_identity(elements)` computed for the attach gate.
        stop, rebatch = self._run_batch(proposal, elements, screenshot, current_screen, plan_tag)
        if self.plan and proposal.plan_step:
            # Advance the "next" cursor past every step this turn actually executed. The model shares
            # one plan_step across a whole batch, so a batch of K actions plausibly covered K
            # consecutive plan steps from the labelled one — pointing the next hint only past the
            # single labelled step would leave it naming work the batch already did.
            executed = len(self.steps) - steps_before
            self.plan_cursor = max(self.plan_cursor, proposal.plan_step + max(0, executed - 1))
        if stop:
            return True
        if rebatch:
            return False  # the batch was cut short; re-observe and re-plan from the new screen
        if proposal.done:
            # `finish` after the batch: the actions have run, now conclude with the goal's checks
            # (Decision 3). Its assertions verify the settled final screen exactly as before.
            note = (
                _mask_secrets(proposal.note, self.secret_tokens or [])[0] if proposal.note else ""
            )
            fin = (
                f"[{len(self.steps) + 1}] {plan_tag}\U0001f4ad {note}  →  "
                if note
                else f"[{len(self.steps) + 1}] {plan_tag}→ "
            )
            self.say(f"{fin}✓ finish · {len(proposal.expect)} assertion(s)")
            self.expect = proposal.expect
            # A `finish` with no assertion verifies nothing, so it does not end the recording as a
            # success: the scenario it would produce passes whatever the app does.
            self.unfinished = None if self.expect else "the agent finished without an assertion"
            settle = settle_step(self.expect)
            if settle is not None:
                self.steps.append(settle)  # let an async screen render before replay verifies
            return True
        if not proposal.steps:
            self.unfinished = "the agent proposed no action"
            if proposal.note:
                self.unfinished += f" ({_mask_secrets(proposal.note, self.secret_tokens or [])[0]})"
            self.say(f"[{n}] {self.unfinished}; stopping")
            return True
        return False

    def _consult_agent(
        self, elements: list[base.Element], n: int
    ) -> tuple[str, bytes | None, Proposal | None]:
        """Ask for this turn's proposal, returning it as None when the reply could not be used."""
        # Vision-on-demand (BE-0192): decide per turn whether to attach a screenshot, then capture
        # it LAZILY — only when a trigger (or the escalation below) actually needs it, so a text-only
        # turn skips the `screenshot` subprocess too. `with_screenshot=False` (a driver with no
        # screenshot capability) keeps every turn text-only, exactly as before.
        current_screen = screen_identity(elements)
        attach = self.with_screenshot and _should_attach(current_screen, self.prev_screen)
        self.prev_screen = current_screen
        screenshot = screenshot_bytes(self.driver) if attach else None
        try:
            proposal = _ask_agent(
                self.agent,
                Observation(
                    goal=self.goal,
                    screen=elements,
                    history=list(self.steps),
                    screenshot=screenshot,
                    plan=self.plan,
                    vision_available=self.with_screenshot,
                ),
                self.say,
                n,
            )
            if proposal.need_screenshot and self.with_screenshot and screenshot is None:
                # Escalation (BE-0192): the agent could not proceed from the elements alone on a
                # text-only turn. Capture the screen now and re-issue the SAME, unchanged observation
                # once with the image attached — the loop (not an LLM) re-issues, so this stays Tier 1.
                # At most one extra round-trip per turn; a second need_screenshot is ignored (the image
                # is now present) and falls through to the no-action stop below.
                self.say(
                    f"[{n}] \U0001f441️  the agent asked to see the screen; re-observing with a screenshot"
                )
                screenshot = screenshot_bytes(self.driver)
                proposal = _ask_agent(
                    self.agent,
                    Observation(
                        goal=self.goal,
                        screen=elements,
                        history=list(self.steps),
                        screenshot=screenshot,
                        plan=self.plan,
                        vision_available=self.with_screenshot,
                    ),
                    self.say,
                    n,
                )
        except _AgentTurnFailed as failed:
            # The steps so far are not written (see `RecordingIncomplete`): they end in no
            # assertion. The detail is masked like every other streamed line (BE-0120), since a
            # validation error quotes the arguments it rejected.
            # Cut after masking: a cut through a secret leaves a fragment no mask recognizes.
            detail = _mask_secrets(str(failed), self.secret_tokens or [])[0][:_AGENT_ERROR_CHARS]
            self.unfinished = f"the agent's reply could not be used ({detail})"
            self.say(f"[{n}] ! {self.unfinished}; stopping")
            return current_screen, screenshot, None
        return current_screen, screenshot, proposal

    def _hand_off(
        self, proposal: Proposal, elements: list[base.Element], screenshot: bytes | None, n: int
    ) -> bool:
        """Hand a turn the agent cannot take to a human, and return whether to stop."""
        # A third outcome (BE-0179): the agent cannot proceed and needs a human. Hand off if a
        # responder is present, then resume by re-observing; otherwise fail cleanly and labeled
        # so CI never hangs and the AI never guesses. Returning False re-observes without consuming
        # a step number, bounded by `run`'s `max_steps` loop.
        # Mask any declared secret literal before the reason is streamed / logged / raised, the
        # same way the normal step's intent is masked (BE-0120) — a handoff prompt must not leak
        # a secret into the terminal, the serve stream, or CI output.
        reason = _mask_secrets(
            proposal.human_prompt or proposal.note or "the agent cannot proceed without help",
            self.secret_tokens or [],
        )[0]
        if self.handoff is None:
            self.say(
                f"[{n}] ✋ needs human handoff: {reason} — no responder; re-record interactively"
            )
            raise HumanHandoffUnavailable(reason)
        self.say(f"[{n}] ✋ pausing for a human — {reason}")
        # Name the field the value goes into when the agent flagged one (BE-0182), so the human
        # knows where the value lands.
        target = (
            f"the {describe_selector(proposal.human_field)} field"
            if proposal.human_field is not None
            else ""
        )
        response = self.handoff.request(
            HandoffRequest(
                reason=reason,
                screen=_summarize_screen(elements),
                target=target,
                screenshot=screenshot,
            )
        )
        if response.kind == "cancel":
            self.unfinished = "handoff cancelled"
            self.say(f"[{n}] ✋ {self.unfinished}; stopping")
            return True
        if response.kind == "value" and proposal.human_field is not None:
            self._record_human_value(proposal, response.values[0], n)
        elif response.acted and not response.values:
            # The takeover pattern (BE-0185): the human operated the device for an operation the
            # AI cannot perform (a CAPTCHA, a biometric prompt). Record a `manual` marker of the
            # transition — not the opaque gesture — classified by whether the agent proposed a
            # deterministic bypass. It fails loudly at run time rather than faking a pass; the
            # author wires the bypass (BE-0035 / BE-0052) or handles it out of band.
            # Gate on the explicit `acted` flag, not `kind == "acted"` — `kind` returns "acted"
            # as its no-cancel/no-value default, so a bare resume (an empty response) must stay a
            # plain re-observe and never fabricate a run-failing marker for a human who did nothing.
            # Also require an empty `values`: a response can carry both a value and `acted` (the
            # two are independent POST-body fields, mutually exclusive only by UI convention), so
            # when the `kind == "value"` branch above did not fire (no `human_field`) this guard
            # keeps a supplied value from being silently dropped in favor of a manual marker.
            # Mask the bypass text the same way `reason` is masked (BE-0120): it is free-form
            # agent-authored prose, so it could echo a declared secret literal into the recorded
            # `manual.bypass` value and the narration below.
            bypass = (
                _mask_secrets(proposal.human_bypass, self.secret_tokens or [])[0]
                if proposal.human_bypass
                else None
            )
            self._record_takeover(reason, bypass)
        else:
            self.say(f"[{n}] ✋ handoff resolved; re-observing the live screen")
        return False

    def _record_human_value(self, proposal: Proposal, value: str, n: int) -> None:
        """Type a human's value into the live field, but record a placeholder for it."""
        assert proposal.human_field is not None
        # The value pattern (BE-0182): type the human's value into the live field so the
        # recording proceeds, but record a deterministic placeholder step — never the literal
        # (random/secret). Execute the real value against the app, then append the tokenized
        # placeholder step with its classified TODO. If the field no longer resolves, fall
        # through to re-observe rather than record a step that never ran.
        real_step = Step.model_validate(
            {
                "type": {
                    "into": proposal.human_field.model_dump(exclude_none=True, by_alias=True),
                    "text": value,
                }
            }
        )
        if _execute_with_recovery(
            self.driver,
            real_step,
            self.clock,
            self.alert_guard,
            report=self.say,
            selection=self.selection,
        ):
            # Reserve the placeholder name only now the type succeeded — a failed resolve
            # above records no step, so it must not consume a name (BE-0182). This is a
            # local, never `self.name` (the scenario name).
            placeholder_name = _unique_name(
                _placeholder_name(proposal.human_var, proposal.human_field),
                self.used_value_names,
            )
            placeholder_step, todo = _human_value_step(
                proposal.human_field, proposal.human_classify, placeholder_name
            )
            self.steps.append(placeholder_step)
            # Narrate the placeholder and the TODO, never the value — the same no-leak
            # guarantee the normal typed-secret path keeps (BE-0120).
            self.say(
                f"[{len(self.steps)}] ✋ recorded human value as {describe_step(placeholder_step)}"
            )
            self.say(f"[{len(self.steps)}] 📝 {todo}")
            return
        # The field did not resolve to a unique element — it vanished, or the agent's
        # selector is ambiguous (prime directive 2). Either way nothing was typed and no
        # step is recorded; re-observe rather than record an action that never ran.
        self.say(f"[{n}] ✋ could not resolve that field on the live screen; re-observing")

    def _record_takeover(self, reason: str, bypass: str | None) -> None:
        """Append the `manual` marker for an operation the human performed."""
        manual_step, todo = _manual_takeover_step(reason, bypass)
        self.steps.append(manual_step)
        self.say(f"[{len(self.steps)}] ✋ recorded human takeover as {describe_step(manual_step)}")
        self.say(f"[{len(self.steps)}] 📝 {todo}")

    def _run_batch(
        self,
        proposal: Proposal,
        elements: list[base.Element],
        screenshot: bytes | None,
        before_id: str,
        plan_tag: str,
    ) -> tuple[bool, bool]:
        """Execute the proposed steps in order, returning (stop recording, re-observe)."""
        # Execute the proposed steps as a batch (BE-0178). It is intra-screen by construction: after
        # each executed step the screen's identity is compared against the one the batch was planned
        # against, and the moment it changes with steps still pending, the rest is abandoned and the
        # loop re-observes — so a batch never acts on a screen that moved out from under it. Only the
        # steps that actually executed are recorded; the aborted tail is never written. The signature
        # ignores per-field state (fill/enabled/selected) so filling a form's fields — the batch's own
        # intended work — is not mistaken for a transition; only elements appearing/disappearing is.
        live = elements  # the screen the next batched step runs against
        stop = rebatch = False
        for i, proposed in enumerate(proposal.steps):
            m = len(self.steps) + 1
            # One line per step: plan tag, the step's own intent (its `from_` reason; the turn-level
            # note is the fallback for the first action), and the concrete action. The reasoning is
            # masked first so the live stream never carries a secret literal (BE-0120).
            reason = proposed.from_ or (proposal.note if i == 0 else "")
            intent = _mask_secrets(reason, self.secret_tokens or [])[0] if reason else ""
            lead = f"[{m}] {plan_tag}\U0001f4ad {intent}  →  " if intent else f"[{m}] {plan_tag}→ "
            # Tokenize a matched secret before narrating or recording — so neither the written
            # scenario nor the live stream ever carries the literal (BE-0120) — but execute the
            # agent's unmodified step, since the app needs the real value to reach its screen.
            recorded_step, tokenized = _tokenize_secrets(proposed, self.secret_tokens or [])
            self.say(f"{lead}{describe_step(recorded_step)}")
            if tokenized:
                self.say(
                    f"[{m}] \U0001f512 tokenized secret in typed text → {', '.join(tokenized)}"
                )
            if not _execute_with_recovery(
                self.driver,
                proposed,
                self.clock,
                self.alert_guard,
                report=self.say,
                selection=self.selection,
            ):
                # The step did not resolve, even after clearing prompts. If nothing in this turn
                # executed (the first proposed step did not resolve), offer a takeover; otherwise the
                # plan went stale mid-batch — abort the rest and re-observe next turn.
                if i == 0:
                    stop, rebatch = self._offer_unresolved_takeover(
                        recorded_step, elements, screenshot, m
                    )
                else:
                    self.say(
                        f"[{m}] ! a batched step no longer resolves; re-observing the new screen"
                    )
                    rebatch = True
                break
            self.ran_against[len(self.steps)] = _screen_state(live)
            self.steps.append(recorded_step)
            if _is_looping(
                [(describe_step(s), self.ran_against.get(k)) for k, s in enumerate(self.steps)]
            ):
                self.unfinished = "the agent is repeating actions without progress"
                self.say(
                    f"[{m}] ⟳ {self.unfinished}; stopping "
                    "(refine the goal, or the app may need accessibility ids for this control)"
                )
                stop = True
                break
            # A change on the last step (e.g. the submit tap) is legitimate — there is nothing left
            # to invalidate — so only abort when steps remain (Decision 2, "仕切り直し").
            if i < len(proposal.steps) - 1:
                live = self.driver.query()
                if screen_identity(live) != before_id:
                    self.say(
                        f"[{m}] ↻ the screen changed mid-batch; re-observing before the next action"
                    )
                    rebatch = True
                    break
        return stop, rebatch

    def _offer_unresolved_takeover(
        self,
        recorded_step: Step,
        elements: list[base.Element],
        screenshot: bytes | None,
        m: int,
    ) -> tuple[bool, bool]:
        """Offer a takeover for a target that will not resolve; return (stop, re-observe)."""
        # The takeover trigger (BE-0185 box 1): the agent's target will not resolve to a
        # unique element — the motivating case ("could not resolve that target"). Rather
        # than abandon the recording, offer a takeover when a responder is present. The
        # loop (not an LLM) raises this and never guesses which element to act on; the
        # human operates the device and resumes, and a `manual` marker of the transition
        # is recorded (no proposed bypass → unreproducible, so it fails loudly at run time
        # until a bypass is wired, BE-0035 / BE-0052). Mask the reason (BE-0120) before it
        # travels to the responder, the stream, or the recorded label. Without a responder,
        # keep the clean, labeled stop the non-interactive / CI path relies on.
        takeover_reason = _mask_secrets(
            f"the agent could not resolve the target for: {describe_step(recorded_step)}",
            self.secret_tokens or [],
        )[0]
        takeover = (
            _offer_takeover(
                self.handoff,
                reason=takeover_reason,
                elements=elements,
                screenshot=screenshot,
                bypass=None,
            )
            if self.handoff is not None
            else None
        )
        if isinstance(takeover, tuple):
            manual_step, todo = takeover
            self.steps.append(manual_step)
            self.say(
                f"[{len(self.steps)}] ✋ recorded human takeover as {describe_step(manual_step)}"
            )
            self.say(f"[{len(self.steps)}] 📝 {todo}")
            return False, True  # re-observe from the screen the human left
        if takeover == "value_dropped":
            self.unfinished = (
                "a value was supplied but this takeover has no field to record it into"
            )
        elif self.handoff is not None:
            # a responder was present, so a takeover was offered but not completed (a
            # cancel, a bare dismiss, or a timeout) — distinct from having no responder
            self.unfinished = "takeover not completed (declined or timed out)"
        else:
            self.unfinished = "could not resolve that target on the live screen"
        self.say(f"[{m}] ! {self.unfinished}; stopping")
        return True, False

    def _scenario(self) -> Scenario:
        """Report the elapsed time, then return the scenario or raise for an unfinished recording."""
        # Report wall-clock duration on every exit path (finish, stop, max_steps) so the console — and
        # the serve progress pane, which both stream `say` — always show how long authoring took.
        self.say(
            f"⏱  record finished in {_format_elapsed(time.monotonic() - self.started)} · {len(self.steps)} step(s)"
        )
        if self.unfinished is not None:
            raise RecordingIncomplete(self.unfinished, self.steps)
        if self.capture_video and self.steps:
            # A single step's inline `capture` starts the scenario-wide interval (requested_intervals),
            # so tag the first step — the whole replay is then recorded, not just one action's window.
            first = self.steps[0]
            kinds = list(first.capture or [])
            if "video" not in kinds:
                self.steps[0] = first.model_copy(update={"capture": [*kinds, "video"]})
        scenario = Scenario(name=self.name, steps=self.steps, expect=self.expect)
        # The goal is the scenario-level provenance (BE-0044): the natural language this whole scenario
        # was authored from. Set by attribute since the field's `from` alias is a Python keyword.
        scenario.from_ = self.goal
        return _mask_scenario(scenario, self.secret_tokens or [])
