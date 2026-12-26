# Author and investigate with AI

Three commands use a model. `record` writes a scenario from a goal and `crawl` maps the screens. `triage` diagnoses a run that did not pass. Each produces a scenario or report for a person to review. `run` never calls a model, so a verdict never depends on AI ([concepts](../concepts.md)).

## Prerequisites

1. Install the `ai` extra, or `bedrock` for Amazon Bedrock. The base install has no model SDK.
2. Choose a provider with `ai.provider` under `defaults.ai` or `targets.<name>.ai`. `BAJUTSU_AI_PROVIDER` is the fallback ([`ai_config.py`](../../bajutsu/common/agents/ai_config.py)).
3. Provide the credential the provider needs. A missing credential stops the command with exit 2.

| `ai.provider` | Credential | Notes |
|---|---|---|
| `api-key` (default) | The env var named by `ai.keyEnv`, default `ANTHROPIC_API_KEY` | `ai.baseUrl` points the SDK at a gateway |
| `bedrock` | The AWS credential chain | Needs `ai.model` or `BAJUTSU_BEDROCK_MODEL`, a provider-prefixed model id ([`anthropic.py`](../../bajutsu/common/ai/anthropic.py)) |
| `ant` | The `ant` CLI installed and signed in with `ant auth login` | |
| `claude-code` | The `claude` CLI on `PATH` | Honors `ai.effort`. The call ignores `~/.claude/settings.json`, so export a proxy or CA variable in the environment, not in that file's `env` block ([`claude_code.py`](../../bajutsu/common/ai/claude_code.py)) |
| `none` | None | Disables every AI path ([`disabled.py`](../../bajutsu/common/ai/disabled.py)) |

Keys never go in the config. Other `ai` keys are `model`, `language`, `usageLedger`, and `pricing`. [config](../reference/generated/config.md#aisettings) lists them all. `BAJUTSU_AI_MODEL` sets a model by env var ([`ai_config.py`](../../bajutsu/common/agents/ai_config.py)). [`registry.py`](../../bajutsu/common/ai/registry.py) resolves the provider.

## Record a scenario from a goal

`record` ([`cli.py`](../../bajutsu/record/cli.py), [`loop.py`](../../bajutsu/record/loop.py)) drives the app toward a natural-language goal. It proposes one action at a time, runs it, and writes the steps it ran as a scenario.

1. Make the app launchable on the device or browser the target names. `record` erases the device first unless you pass `--no-erase`.
2. Run the command.

```bash
bajutsu record --target web --backend web --config demos/web/demo.config.yaml \
  --goal "get started, sign in, increment twice, check the counter shows 2" \
  --out tmp/counter.yaml --no-erase
```

3. Read the file. `recorded N steps -> <path>` names it and token use goes to stderr.
4. Run `bajutsu lint <file>`, edit the steps, then replay with `bajutsu run --scenario <file>`.

Without `--out`, the tool names the file from the goal under `paths.scenarios`. It never overwrites a file. A write-protected Git `--config` writes under the current directory. The file looks like this:

```yaml
- name: Get started, sign in, increment twice, check the counter shows 2
  from: Get started, sign in, increment twice, check the counter shows 2
  steps:
  - tap: { id: onboarding.start }
  - type: { text: a@b.com, into: { id: auth.email } }
  - tap: { id: counter.increment }
  expect:
  - value: { sel: { id: counter.value }, equals: '2' }
```

The scenario name and `from:` carry the goal. The agent finishes by proposing the `expect` assertions. A recording that ends without them exits 1 and writes no file ([`record`](../reference/cli.md#record)).

**Secrets.** The tool writes the value of a declared secret as `${secrets.NAME}` ([`loop.py`](../../bajutsu/record/loop.py)). It replaces that value in the text the agent writes. That text is the typed value, the scenario name, each `from:` note, and each assertion operand. A selector keeps its `id` and `label` as recorded. The progress output carries the same token. The auto-named file spells the secret by its name, as in `log in with password PASSWORD.yaml`. The path holds no `$`, `{`, or `}`, which a shell expands. A path you pass with `--out` stays as you wrote it.

**Human handoff.** At a CAPTCHA or a one-time code, the agent cannot proceed. A terminal run then pauses and asks you to act on the device. A value you supply becomes a `${vars.*}` or `${secrets.*}` placeholder in a `type` step. An action you take becomes a `manual` step. Each carries a `from:` note on what to wire. With no terminal, `record` exits 3 and writes nothing ([`cli.py`](../../bajutsu/record/cli.py)).

| Flag | Effect |
|---|---|
| `--max-steps N` | Caps authoring turns, and so worst-case spend. Default 30 ([`cli.py`](../../bajutsu/record/cli.py)) |
| `--no-screenshot` | Sends the element tree only. Cheaper, and enough for a fully instrumented app |
| `--no-system-alert-handling` | Skips the OS-prompt guard, which also uses the model |
| `--language ja\|en\|auto` | Language of the authored prose |
| `--headed`, `--browser`, `--kind` | Choose the browser or the device kind |

Every flag is in [cli](../reference/generated/cli.md#bajutsu-record). On-screen secrets stay in the screenshots sent to the model, and the command warns about it.

## Crawl the app

`crawl` ([`cli.py`](../../bajutsu/crawl/cli.py), [`core/`](../../bajutsu/crawl/core/)) explores breadth-first and writes a screen map. The engine decides what a screen is. The model merely proposes which actions to try, such as a valid email for a form.

```bash
bajutsu crawl --target web --backend web --config demos/web/demo.config.yaml \
  --max-screens 20 --max-steps 100 --out runs/crawl-1
```

| Output under `--out` | Content |
|---|---|
| `screenmap.json` | Screens, transitions, abnormal exits, and dismissed alerts |
| `screenmap.html` | Self-contained report of the map |
| `crashes/crash-NNN.yaml` | A scenario per abnormal exit it can replay |
| `flows/flow-NNN.yaml` | A candidate scenario per reachable screen |

The limits default to 50 screens and 200 actions ([`cli.py`](../../bajutsu/crawl/cli.py)). `--workers N` crawls in parallel. `--continue` resumes an existing run named by `--out` and takes its remaining frontier. Crawl output is discovery, never a verdict. Review the generated scenarios before you keep them. The output files come from [`serialize.py`](../../bajutsu/crawl/serialize.py), [`flows.py`](../../bajutsu/crawl/flows.py), and [`repro.py`](../../bajutsu/crawl/repro.py).

## Triage a run that did not pass

`triage` ([`cli.py`](../../bajutsu/triage/cli.py)) reads a finished run and names the cause of the first scenario that did not pass. It never edits anything unless you ask. With no run argument it takes the newest under `runs/`.

✅ needs a model, ❌ needs none.

| Mode | Command | Needs a model |
|---|---|---|
| Rule-based | `bajutsu triage runs/<id>` | ❌ |
| AI | `bajutsu triage runs/<id> --ai --target <name>` | ✅ |
| Flaky | `bajutsu triage --flaky --scenario <name> --history runs --ai` | ✅ |

The rule-based agent ([`heuristic/`](../../bajutsu/triage/heuristic/)) sorts the cause into `selector`, `timing`, `assertion`, or `unknown`. When an id is missing but a similar one is on screen, it suggests the rename. It can also propose three fixes: `renameId`, `addIndex`, and `raiseTimeout`.

`--flaky` contrasts the passing and failing runs of one scenario in `--history`. It compares runs of the same scenario content alone. With no passing or no failing run it exits 0 with a note. Without `--ai` it exits 2 ([`cli.py`](../../bajutsu/triage/cli.py)). The AI agents are in [`claude_triage/`](../../bajutsu/common/agents/claude_triage/).

To apply a suggested fix:

1. Run with `--apply <scenario.yaml>` to print the diff. It writes nothing.
2. Add `--write` to write the file. A fix that would weaken or break the scenario is [never written](../reference/cli.md#triage).
3. Add `--rerun --target <name>` to run the patched scenario once.

`--json <path>` also writes the diagnosis as JSON. `triage` exits 2 when it finds no run, and exits 0 when every scenario in the run passed ([`cli.py`](../../bajutsu/triage/cli.py)).

## Draft from source with Claude Code

`record` needs a running app. A coding agent can draft from the app's source before the app runs. Claude Code is Anthropic's coding agent, and it runs inside your repository. Bajutsu ships a skill for it ([`skill.py`](../../bajutsu/cli/commands/skill.py), [`scenario_author_skill/`](../../bajutsu/scenario_author_skill/)).

1. Copy the skill into the app's repository. It writes `.claude/skills/bajutsu-scenario-author/`.

    ```bash
    uv run bajutsu skill install
    ```

2. Ask Claude Code, in that repository, to draft Bajutsu scenarios for the app. The skill reads the identifiers in the source and drafts from them alone. The draft holds the target entry and the scenarios.
3. A goal may need an element with no identifier. The skill reports the one to add, not a fragile guess.
4. The skill checks the draft with `lint`, `audit`, `trace --explain`, and `doctor --capabilities-only`.
   None needs a device or a model.

A draft that passes is well-formed, not yet passing. A `bajutsu doctor` probe and a first `bajutsu run` against the app decide that. [The skill reference](../reference/cli-rerun-skill.md#skill-install) lists the options and the identifiers each platform reads.

## References

- [`bajutsu/record/`](../../bajutsu/record/)
- [`bajutsu/crawl/`](../../bajutsu/crawl/)
- [`bajutsu/triage/`](../../bajutsu/triage/)
- [`bajutsu/common/ai/`](../../bajutsu/common/ai/)
- [`bajutsu/common/agents/`](../../bajutsu/common/agents/)
