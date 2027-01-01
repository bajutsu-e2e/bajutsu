# Recording agent

This page describes the agent protocol behind `bajutsu record` and `bajutsu crawl`. It covers the observation and proposal types, the record loop, and how proposals become steps. It also covers screenshots and the provider seam for a new model backend. The agent authors and nothing more. The deterministic runner judges every recorded scenario.

## Agent protocol

[`Agent`](../../bajutsu/common/agents/protocols/agent.py) has two methods.

| Method | Meaning |
|---|---|
| `next_action(Observation) -> Proposal` | Propose the next move from one observation. |
| `plan(goal) -> list[str]` | Optional. Split the goal into ordered steps once before the loop. An empty list means no plan. |

[`Observation`](../../bajutsu/common/agents/protocols/observation.py):

| Field | Meaning |
|---|---|
| `goal` | The natural-language goal. |
| `screen` | The current `list[Element]`. |
| `history` | The `Step` list recorded so far. |
| `screenshot` | PNG bytes of the screen, or `None` on a text-only turn. |
| `plan` | The goal's ordered steps. |
| `vision_available` | False when the driver cannot take screenshots. |

[`Proposal`](../../bajutsu/common/agents/protocols/proposal.py) is one turn's outcome.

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

[`record`](../../bajutsu/record/loop.py) returns a `Scenario` whose `from` is the goal. Its signature:

```python
record(driver, goal, agent, *, name, max_steps=30, clock, with_screenshot=True,
       alert_guard, secret_tokens, capture_video, report, handoff)
```

Each turn:

1. Clear a blocking prompt through `alert_guard`. The agent never acts on a stale screen.
2. Read the tree and decide whether to attach a screenshot (below).
3. Ask the agent. A `need_screenshot` reply is re-issued once with an image. The loop ignores a second request. The loop repeats a call that raises, once.
4. Run the batch in order through `execute`. Abort the rest of a batch when `screen_identity` changes.
5. Append each step that ran to the history.
6. Stop on `done`, on `max_steps`, or on a stuck pattern. Stop also on a turn with no action, and on a turn whose call raised twice. A handoff the human cancelled or declined stops the loop too.

Rules:

- **Finishing.** A `done` proposal that carries an assertion returns a scenario. Every other stop raises [`RecordingIncomplete`](../../bajutsu/record/loop.py) with the reason and the steps that ran. A scenario with no assertion passes in `run` whatever the app does. A model reply with no tool call is a turn with no action, never `done` ([`_functions.py`](../../bajutsu/common/agents/claude/_functions.py)).
- **Stuck detection** ([`_is_looping`](../../bajutsu/record/loop.py)). The loop stops when the same action repeats three times. It also stops when two actions alternate (A, B, A, B). A repeat counts when the action ran against the same screen, values included. Three taps on a stepper are progress, and so are three swipes that scroll. No model decides this.
- **Handoff.** `needs_human` raises a request to the `Handoff` channel. With none, the loop fails with [`HumanHandoffUnavailable`](../../bajutsu/common/handoff/). It never hangs and never guesses.
- **Secrets.** [`_mask_scenario`](../../bajutsu/record/loop.py) masks the returned scenario. Authored text matching `secret_tokens` becomes `${secrets.X}`, and a selector keeps its `id` and `label`. Each narrated line passes the same mask. The agent and the driver still receive the real values.
- **Settling.** [`settle_step`](../../bajutsu/common/scenario/authoring.py) appends a wait on the first final assertion's target. Replay then waits for a slow screen.

## From proposal to steps

- The agent returns `Step` objects, not text.
- The Claude agent's tools build steps through the argument helpers in [`bajutsu/common/agents/claude/`](../../bajutsu/common/agents/claude/). The tools:
  - `tap`, `tap_point`, `swipe`, `type_text`
  - `wait_for`, `finish`
  - `need_screenshot`, `ask_human`
- The helper clamps a `wait_for` timeout to between 0 and 60 seconds ([`MAX_WAIT_FOR_TIMEOUT_S`](../../bajutsu/common/agents/claude/_functions.py)). The loop runs the wait live and saves it, so the bound holds while recording and on every replay.
- A proposed selector resolves when the step runs, by the algorithm in [selector resolution](selector-resolution.md).
- `finish` carries the `expect` assertions. They are the scenario's `expect`. The runner judges them at run time, not the agent.
- [`bajutsu/record/capture.py`](../../bajutsu/record/capture.py) is the no-AI path. It hit-tests a point against the tree. It emits a step with the selector ladder `id`, then `label` plus `index`.
- [`enrich`](../../bajutsu/record/enrich.py) replays authored steps on a device. Its [`EnrichmentAgent`](../../bajutsu/common/agents/protocols/enrichment_agent.py) proposes the assertions the scenario lacks.

## Vision

- The loop attaches a screenshot when the screen identity differs from the previous turn. It also attaches one when the tree is degenerate (the identity falls back to structure). The gate is in [`loop.py`](../../bajutsu/record/loop.py).
- A turn with no image skips the screenshot call. The agent can escalate one time with `need_screenshot`.
- `with_screenshot=False` keeps every turn free of images, for drivers with no screenshot capability.

## Crawl

[`crawl`](../../bajutsu/crawl/core/_functions.py) is deterministic. Its signature:

```python
crawl(driver, reset, *, max_screens=50, max_steps=200, ..., guide, ...)
```

 It walks the app and returns a `ScreenMap`. It resets and replays to backtrack.

- `Guide` is `Callable[[Driver, list[Element], GuideContext], list[Action]]`. The core runs with no guide and no model.
- The model-backed guide is [`ActionProposer`](../../bajutsu/crawl/guide/action_proposer.py). [`ClaudeActionProposer`](../../bajutsu/crawl/guide/claude_action_proposer.py) implements it.

  ```python
  ActionProposer.propose(elements, screenshot, candidates, dismissed) -> Proposal(actions, thought, tokens)
  ```

- [`ai_guide`](../../bajutsu/crawl/guide/_functions.py) repeats a model call that raises, once. When the call raises again, it explores that screen with the deterministic candidates alone. The crawl still writes its map and report.

## Provider seam

All model calls go through [`AiBackend.create_message`](../../bajutsu/common/ai/base/ai_backend.py). It maps [`MessageRequest`](../../bajutsu/common/ai/base/message_request.py) to [`MessageResponse`](../../bajutsu/common/ai/base/message_response.py).

| Type | Fields |
|---|---|
| `MessageRequest` | `system`, `messages`, `tools`, `tool_choice` (`AnyTool` or `NamedTool`), `model`, `max_tokens`, `effort`, `timeout_s` |
| `MessageResponse` | `content`, `stop_reason`, `usage`, `first_tool_use()` |

`timeout_s` is the time limit in seconds for one model call. Without one, each backend uses a default of 180 seconds. The Anthropic adapter passes the limit to the SDK as a per-attempt timeout. The SDK retries twice by default, so one call can take about three times the limit. The `claude-code` backend applies the limit to the whole CLI run.

[`bajutsu/common/ai/registry.py`](../../bajutsu/common/ai/registry.py) owns provider selection.

| Name | Backend |
|---|---|
| `api-key` | The direct Anthropic API, through the shared Anthropic adapter. |
| `bedrock` | Anthropic models on Amazon Bedrock, through the same adapter. |
| `ant` | The Anthropic CLI as an authentication variant of the same adapter. |
| `claude-code` | The `claude -p` CLI. Images pass as files, and the CLI gets no tool except `Read` on those files. It loads none of the user, project, or local settings files and no Model Context Protocol (MCP) server configuration from the machine ([`claude_code.py`](../../bajutsu/common/ai/claude_code.py)). |
| `none` | Fail-closed `DISABLED_PROVIDER` ([`disabled.py`](../../bajutsu/common/ai/disabled.py)). Not selectable. |

- A provider registers an `Adapter(factory, credential_gap, announce)` with `register(name, adapter)`. Built-ins register on first use.
- `create_backend(ai)` is the sole construction seam. `credential_gap` and `announcement` read the same adapter.
- An unknown provider raises `ValueError` at first resolution, not at config load.
- [`make_agent`](../../bajutsu/common/agents/factory.py) builds `ClaudeAgent` from the resolved `ai` config.

To add a provider:

1. Write the backend class in `bajutsu/common/ai/<name>.py` with `create_message`. See [`anthropic.py`](../../bajutsu/common/ai/anthropic.py).
2. Register an `Adapter` with `register` (built-ins use `_ensure_builtins` in `registry.py`).

The deterministic core must not import this stack. Import contract 1 in [architecture](architecture.md#import-contracts) enforces it.

## References

- [`bajutsu/record/loop.py`](../../bajutsu/record/loop.py)
- [`bajutsu/record/capture.py`](../../bajutsu/record/capture.py)
- [`bajutsu/common/agents/`](../../bajutsu/common/agents/)
- [`bajutsu/common/ai/`](../../bajutsu/common/ai/)
- [`bajutsu/crawl/core/`](../../bajutsu/crawl/core/)
- [`bajutsu/crawl/guide/`](../../bajutsu/crawl/guide/)
