# Recording agent

This page describes the agent protocol behind `bajutsu record` and `bajutsu crawl`. It covers the observation and proposal types, the record loop, and how proposals become steps. It also covers screenshots and the provider seam for a new model backend. The agent only authors. The deterministic runner judges every recorded scenario.

Source: `bajutsu/record/loop.py`, `bajutsu/record/capture.py`, `bajutsu/common/agents/`, `bajutsu/common/ai/`, `bajutsu/crawl/core/`, `bajutsu/crawl/guide/`

## Agent protocol

`Agent` (`bajutsu/common/agents/protocols/agent.py`) has two methods.

| Method | Meaning |
|---|---|
| `next_action(Observation) -> Proposal` | Propose the next move from one observation. |
| `plan(goal) -> list[str]` | Optional. Split the goal into ordered steps once before the loop. An empty list means no plan. |

`Observation`:

| Field | Meaning |
|---|---|
| `goal` | The natural-language goal. |
| `screen` | The current `list[Element]`. |
| `history` | The `Step` list recorded so far. |
| `screenshot` | PNG bytes of the screen, or `None` on a text-only turn. |
| `plan` | The goal's ordered steps. |
| `vision_available` | False when the driver cannot take screenshots. |

`Proposal` (`protocols/proposal.py`) is one turn's outcome.

| Field | Meaning |
|---|---|
| `steps` | An ordered batch the agent judges executable from the current screen. |
| `done`, `expect` | The goal is met, with the assertions that check the final screen. |
| `note`, `plan_step` | Rationale text and the 1-based plan step this move serves. |
| `needs_human`, `human_prompt` | The agent cannot proceed and asks a human. |
| `human_field`, `human_classify`, `human_var` | A value handoff: the field to fill, a proposed source (`totp`, `email`, `secret`), and a placeholder name. |
| `human_bypass` | A deterministic bridge proposed for an operation only a human can perform. |
| `need_screenshot` | Ask to see the screen on a text-only turn. |

## Record loop

`record(driver, goal, agent, *, name, max_steps=30, clock, with_screenshot=True, alert_guard, secret_tokens, capture_video, report, handoff)` returns a `Scenario` whose `from` is the goal. Each turn:

1. Clear a blocking prompt through `alert_guard` so the agent never acts on a dead screen.
2. Read the tree and decide whether to attach a screenshot (below).
3. Ask the agent. A `need_screenshot` reply is re-issued once with an image. A second request is ignored.
4. Execute the batch in order through `execute`. Abort the rest of a batch when `screen_identity` changes.
5. Append each executed step to the history.
6. Stop on `done`, on `max_steps`, on a stuck pattern, or on a handoff failure.

Rules:

- **Stuck detection.** The loop stops when the same action repeats three times, or when two actions alternate A, B, A, B. No model decides this.
- **Handoff.** `needs_human` raises a request to the `Handoff` channel. With none, the loop fails with `HumanHandoffUnavailable`. It never hangs and never guesses.
- **Secrets.** Values matching `secret_tokens` are replaced by `${secrets.X}` in the recorded steps.
- **Settling.** `settle_step` appends a wait on the first final assertion's target, so replay waits for a slow screen.

## From proposal to steps

- The agent returns `Step` objects, not text. The Claude agent's tools (`tap`, `tap_point`, `swipe`, `type_text`, `wait_for`, `finish`, `need_screenshot`, `ask_human`) build steps through the argument helpers in `bajutsu/common/agents/claude/`.
- A proposed selector resolves at execution time by the algorithm in [selector resolution](selector-resolution.md).
- `finish` carries the `expect` assertions. They are the scenario's `expect` and are judged at run time, not by the agent.
- `bajutsu/record/capture.py` is the no-AI path. It hit-tests a point against the tree and emits a step with the selector ladder `id`, then `label` plus `index`.
- `enrich` (`bajutsu/common/agents/enrich.py`) replays authored steps on a device. Its `EnrichmentAgent` proposes the assertions the scenario lacks.

## Vision

- A screenshot is attached when the screen identity differs from the previous turn, or when the tree is degenerate (the identity falls back to structure).
- A text-only turn skips the screenshot call entirely. The agent can escalate once with `need_screenshot`.
- `with_screenshot=False` keeps every turn text-only for drivers with no screenshot capability.

## Crawl

`crawl(driver, reset, *, max_screens=50, max_steps=200, ..., guide, ...)` in `bajutsu/crawl/core/_functions.py` is deterministic. It walks the app, resets and replays to backtrack, and returns a `ScreenMap`.

- `Guide` is `Callable[[Driver, list[Element], GuideContext], list[Action]]`. The core runs with no guide and no model.
- `ActionProposer.propose(elements, screenshot, candidates, dismissed) -> Proposal(actions, thought, tokens)` is the model-backed guide. `ClaudeActionProposer` implements it.

## Provider seam

All model calls go through `AiBackend.create_message(MessageRequest) -> MessageResponse` (`bajutsu/common/ai/base/`).

| Type | Fields |
|---|---|
| `MessageRequest` | `system`, `messages`, `tools`, `tool_choice` (`AnyTool` or `NamedTool`), `model`, `max_tokens`, `effort`, `timeout_s` |
| `MessageResponse` | `content`, `stop_reason`, `usage`, `first_tool_use()` |

`bajutsu/common/ai/registry.py` owns provider selection.

| Name | Backend |
|---|---|
| `api-key` | The direct Anthropic API, through the shared Anthropic adapter. |
| `bedrock` | Anthropic models on Amazon Bedrock, through the same adapter. |
| `ant` | The Anthropic CLI as an authentication variant of the same adapter. |
| `claude-code` | The `claude -p` CLI. Images pass as files. |
| `none` | Fail-closed `DISABLED_PROVIDER`. Not selectable. |

- `Adapter(factory, credential_gap, announce)` is what a provider registers with `register(name, adapter)`. Built-ins register lazily on first use.
- `create_backend(ai)` is the only construction seam. `credential_gap` and `announcement` read the same adapter.
- An unknown provider raises `ValueError` at first resolution, not at config load.
- `make_agent` in `bajutsu/common/agents/factory.py` builds `ClaudeAgent` from the resolved `ai` config.

To add a provider:

1. Write the backend class in `bajutsu/common/ai/<name>.py` with `create_message`.
2. Register an `Adapter` with `register` (built-ins use `_ensure_builtins` in `registry.py`).

The deterministic core must not import this stack. Import contract 1 in [architecture](architecture.md#import-contracts) enforces it.
