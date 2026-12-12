# Glossary: AI authoring and triage

This page defines the terms of the AI paths: `record`, `crawl`, and triage. The model authors scenarios and investigates broken runs. It never decides a verdict. The core terms are in [the glossary](glossary.md).

## Agents and providers

- **Agent protocol**: The `Agent` interface behind `record` and `crawl`. It turns an `Observation` of the screen into a `Proposal` for the next action. It may plan the goal into ordered steps first. See [recording agent](../internals/recording-agent.md#agent-protocol). See also [`agent.py`](../../bajutsu/common/agents/protocols/agent.py).
- **AI backend**: The vendor-neutral `AiBackend` interface that every model call goes through. It maps a `MessageRequest` to a `MessageResponse`. Record, crawl, and AI triage never depend on a vendor SDK. See [recording agent](../internals/recording-agent.md#provider-seam). See also [`ai_backend.py`](../../bajutsu/common/ai/base/ai_backend.py).
- **AI off switch**: The committed setting `ai.provider: none`, or `BAJUTSU_AI_PROVIDER=none`. It selects a provider that refuses to build a backend. So no AI path can run, and the deterministic `run` keeps working. See [recording agent](../internals/recording-agent.md#provider-seam). See also [`disabled.py`](../../bajutsu/common/ai/disabled.py).
- **AI output language**: The `ai.language` setting (`ja`, `en`, or `auto`). It sets the language of AI-generated prose. Scenario keys and assertions stay unchanged. See [AI authoring](../guides/ai-authoring.md). See also [`ai_config.py`](../../bajutsu/common/agents/ai_config.py).
- **Provider seam**: The single path of every model call, `AiBackend.create_message`. The registry selects the provider: `api-key`, `bedrock`, `ant`, or `claude-code`. `create_backend` is the one construction point. See [recording agent](../internals/recording-agent.md#provider-seam). See also [`registry.py`](../../bajutsu/common/ai/registry.py).
- **Usage ledger**: The JSON Lines file named by `ai.usageLedger`. It records the token and cost data of each AI call, priced by `ai.pricing`. See [config](config.md) and [`jsonl_ledger.py`](../../bajutsu/common/analytics/ledger/jsonl_ledger.py).

## Recording

- **Handoff**: The pause of a `record` loop at a CAPTCHA or a one-time code. The agent asks the person to act or to supply a value. A supplied value becomes a `${vars.*}` or `${secrets.*}` placeholder in a `type` step. An action the person takes becomes a `manual` step. With no terminal, `record` exits 3 and writes nothing. See [AI authoring](../guides/ai-authoring.md). See also [`handoff.py`](../../bajutsu/common/handoff/handoff.py).
- **Secret tokenization**: `record` writes a typed value that equals a declared secret as `${secrets.NAME}`. It never writes the literal. See [recording agent](../internals/recording-agent.md#record-loop). See also [`loop.py`](../../bajutsu/record/loop.py).
- **Vision on demand**: The `record` loop attaches a screenshot on a new screen or a degenerate tree. The agent can ask for one more with `need_screenshot`. See [recording agent](../internals/recording-agent.md#vision). See also [`loop.py`](../../bajutsu/record/loop.py).

## Crawl

- **Guide**: The pluggable callable that proposes the actions to try on each screen during a crawl. The core runs with no guide and no model. `ActionProposer` is the model-backed one. See [recording agent](../internals/recording-agent.md#crawl). See also [`action_proposer.py`](../../bajutsu/crawl/guide/action_proposer.py).
- **Screen map**: The `ScreenMap` that `crawl` returns. It holds the screens found, the transitions between them, and any app exits and alerts. The crawl core is deterministic. See [recording agent](../internals/recording-agent.md#crawl). See also [`screen_map.py`](../../bajutsu/crawl/core/screen_map.py).

## Triage

- **Flakiness**: The ranking of `bajutsu flakiness`. It orders scenarios across a run history by how often their verdict flips at one fingerprint. The ranking is deterministic. Then `triage --flaky --ai` contrasts passing and failing runs. See [CLI](cli.md#flakiness). See also [`flakiness.py`](../../bajutsu/analysis/cli/flakiness.py).
- **Rule-based triage fix**: A structured fix from the heuristic triage agent for a classified red run. The kinds are `renameId`, `addIndex`, and `raiseTimeout`. A fix is a proposal for review. It never changes a verdict. See [CLI](cli.md#triage). See also [`fix.py`](../../bajutsu/triage/heuristic/fix.py).

## References

- [AI authoring guide](../guides/ai-authoring.md)
- [Recording agent](../internals/recording-agent.md)
- [Config](config.md)
- [CLI](cli.md)
- [`bajutsu/common/ai/`](../../bajutsu/common/ai/)
- [`bajutsu/record/`](../../bajutsu/record/)
- [`bajutsu/crawl/`](../../bajutsu/crawl/)
- [`bajutsu/triage/heuristic/`](../../bajutsu/triage/heuristic/)
