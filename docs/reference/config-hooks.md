# Config hooks reference

External commands that a target's `hooks` block runs around a run and around each scenario.
It also covers the policy that decides whether they run at all.
A hook is an exit code and an output file, never a verdict.
The scenario's assertions still decide pass or fail, as [concepts.md](../concepts.md) says.
[config.md](config.md#hooks) covers the step lists of the same block.
Scenarios declare their own lists in [phases](scenario/phases.md).

Source: `bajutsu/common/config/schema/hooks.py`, `bajutsu/common/scenario/models/hook_command.py`, `bajutsu/common/scenario/models/hook_component.py`, `bajutsu/common/runner/hook_commands.py`, `bajutsu/common/runner/hook_session.py`, `bajutsu/common/capability/command_policy.py`

## Lifecycle

Key tables: [Hooks](generated/config.md#hooks), [HookCommand](generated/config.md#hookcommand),
[HookUse](generated/config.md#hookuse), [HookSandbox](generated/config.md#hooksandbox).

| List | Runs | Failure effect |
|---|---|---|
| `beforeRun` | Once, before the first device lease. | Later `beforeRun` entries are skipped and `afterRun` runs. Every scenario fails with the reason, the report is written, and the run exits 2. |
| `beforeScenario` | Before each scenario, ahead of its device lease and app launch. | Later entries are skipped. The scenario's launch and steps are skipped and it fails. |
| `afterScenario` | After each scenario's verdict exists. | The scenario's verdict becomes a failure, with the reason appended. Later entries still run. |
| `afterRun` | Once, after the last scenario. | Verdicts stay as they were. The run prints `afterRun failed: <reason>` and exits 2. Later entries still run. |

- Entries run in declaration order and each runs to completion before the next starts.
- With several targets, `before` lists run in declared target order and `after` lists in reverse.
- A scenario's `beforeScenario` outputs reach its `afterScenario`. A teardown can undo what the setup made.
- `record`, `crawl`, and `repl` run `beforeRun` and `afterRun` only. A `${hooks.*}` token in `subject.context` that names a `beforeScenario` entry exits 2.

## Entry fields

An entry names exactly one of `cmd` or `use`. Names, `when`, and `on` are checked when the config loads.

| Field | Behavior |
|---|---|
| `cmd` | A command line, split with shell quoting rules and run with no shell. Pipes, `&&`, and `$VAR` expansion do not apply: call a script. |
| `use` | The name of a script the worker lists under `namedCommands`. `cwd` is ignored and `env` may set only the variables that entry lists. |
| `name` | Required when a scenario or a later command reads the entry's outputs. Starts with a letter, holds letters, digits, and `_`, and never contains `__`. Unique across all four lists of every target the run drives; a clash exits 2. |
| `cwd` | Resolved from the config file's directory. |
| `env` | Extra variables, laid over the worker's environment and the `BAJUTSU_*` ones below. |
| `timeout` | Seconds, default 300, above 0. On expiry the command's process group gets `SIGTERM`, then `SIGKILL` after 5 seconds, and the entry fails with `timed out`. |
| `on` | `always` (default), `success`, or `failure`: the verdict an `after` entry answers. Not allowed on `before` lists. |
| `mask` | `true` masks the entry's output values in evidence as a `${secrets.*}` value is. |
| `when` | Runs the entry only where the condition holds. See [when](#when). |
| `annotate`, `files` | Turns the entry into a review outside the verdict. See [Annotations](#annotations). |

## Execution

The runner starts each command in its own process group and waits for it. Output goes to files, never
to a pipe, so a server a script leaves running cannot hold the run open.
Each command's log is copied into the run's evidence under `hooks/`.
Secrets and masked values are replaced in the copy.

A readiness check belongs to the command. A script that starts a server exits once the server answers.
The command receives these variables on top of the worker's own:

| Variable | Value |
|---|---|
| `BAJUTSU_RUN_ID`, `BAJUTSU_TARGET` | The run id and the target the entry belongs to. |
| `BAJUTSU_RUN_DIR` | The run directory. Unset under a sandbox. |
| `BAJUTSU_SCRATCH_DIR` | A directory for generated files: the run's for run lists, the scenario's for scenario lists. |
| `BAJUTSU_SCENARIO`, `BAJUTSU_SCENARIO_FILE` | The scenario's name and file, on scenario lists. |
| `BAJUTSU_WORKER` | The worker index under `run --workers`. |
| `BAJUTSU_VERDICT` | `success` or `failure`, on `after` lists only. |
| `BAJUTSU_OUTPUT` | Path of the file the command writes its values to. |
| `BAJUTSU_HOOK__<name>__<key>` | A value an earlier entry wrote. |

An entry writes one `key=value` per line to `$BAJUTSU_OUTPUT`. Blank lines are skipped, and a value
keeps everything after the first `=`. A line without `=`, a key that breaks the name rule, or a
repeated key fails the entry. Values from a failed entry are kept.
A teardown can then read what a half-finished setup created.

A scenario reads a value as `${hooks.<name>.<key>}`.
A token that names no entry exits 2 before any device work.

## when

`when` limits an entry to where a condition holds. A list matches with "or" and different fields with "and". Every field is a string comparison, never a probe.

| Field | Matches |
|---|---|
| `tags`, `exclude` | The scenario's tags, as `--tag` and `--exclude` select. A run-level entry holds when any selected scenario matches. |
| `targets`, `platforms`, `routes` | The judged target's name, platform, or route (`ios-simulator`, `ios-managed-simulator`, `ios-device`, `ios-live`, `android-emulator`, `android-device`, `web`). |
| `env` | The `bajutsu run` process environment. A value must be a quoted string, and `null` asks for an unset variable. |

An empty `when` fails the load, and so does `exclude` without `tags` on a run-level entry. A skipped
entry appears in the report with its condition.

## Annotations

An `after` entry with `annotate: <name>` reviews the run from outside the verdict. Its exit code and
timeout fail nothing, and the report's annotation panel shows it under that name. A malformed
`$BAJUTSU_OUTPUT` or a command that cannot start still counts as a failure. `files` lists paths the
command wrote. They are copied into the run directory and linked beside the annotation.
The copy needs a policy that runs the entry on the host. Else the report says why.

## Components

`hooks.use` applies a component file: one preparation and its teardown.

| Key | Behavior |
|---|---|
| `hook` | Path of the component file, inside the config's directory. |
| `with` | Values for the component's `params`, read as `${params.<name>}` in `cmd`, `env`, and steps. |
| `as` | An alias that qualifies the component's entry names, so one file can apply twice. |
| `when` | A condition that must hold along with each entry's own. |

A component holds `params` and any of the four command lists, `setup`, and `cleanup`.
It needs at least one entry. It cannot hold `use`, `interrupts`, or `sandbox`.
The loader expands it into the target's lists and empties `hooks.use`.
Entry names are scoped to the target. A command reads its own application's outputs by local names.

## Execution policy

The worker decides whether a config's commands run, by where the config came from. `commandExecution`
in `worker.yaml` sets one mode per source. See [self-hosting workers](../guides/self-hosting/workers.md).

| Source | Config from | Default mode |
|---|---|---|
| `operator` | A terminal or CI run, or the config `serve` started with. | `allow` |
| `remote` | A Git config bound in the web UI. | `sandbox` |
| `uploaded` | A bundle a browser user uploaded. | `sandbox` |

| Mode | `cmd` entries | `use` entries |
|---|---|---|
| `allow` | Run on the host. | Run on the host. |
| `sandbox` | Run in a container. | Run on the host. |
| `named` | Refused. | Run on the host. |
| `deny` | Refused. | Refused. |

A refused entry exits 2 before any device work. A component file is judged by the stricter of its own
source and the config's.

Under `sandbox` the target must declare `hooks.sandbox`, else the run exits 2 naming the block.
Give exactly one of `dockerImage` or `dockerfile`, a path inside the config's directory.
`ports` (1 to 65535) are published on the worker's loopback interface.
One container per target lives from before `beforeRun` to after `afterRun`.
A server the first script starts keeps serving. It mounts only the config's directory.

## Example

```yaml
targets:
  shop:
    platform: web
    subject: { url: "http://127.0.0.1:8787/index.html" }
    paths: { scenarios: scenarios }
    hooks:
      sandbox:
        dockerImage: node:22
        ports: [8787]
      beforeRun:
        - name: server
          cmd: "./scripts/start-server.sh --port 8787"
        - name: seed
          cmd: "./scripts/seed.sh"
          mask: true
          when: { tags: [needs-data], platforms: [web] }
      afterRun:
        - cmd: "./scripts/stop-server.sh"
```
