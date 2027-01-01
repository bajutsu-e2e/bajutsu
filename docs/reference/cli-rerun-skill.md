# CLI: rerun and skill install

This page covers two parts of the CLI reference in depth. See [cli.md](cli.md) for the rest. `run --rerun-failed` reruns what an earlier run left unconfirmed. `skill install` copies the scenario-authoring skill into a project for Claude Code.

## run --rerun-failed

`--rerun-failed <run>` runs again the cells that an earlier run left unconfirmed. The argument is a run id under `--runs-dir`. It can also be the store location that `--evidence-store` uploaded the run to, such as `s3://…`. See [`rerun.py`](../../bajutsu/run/rerun.py). A rerun needs no AI call and adds no verdict rule. The rerun is an ordinary run over a smaller set ([`cli.py`](../../bajutsu/run/cli.py)).

```bash
bajutsu run scenarios/ --target shop                          # some scenarios do not pass
bajutsu run scenarios/ --target shop --rerun-failed <run-id>  # run those cells again
```

- **What reruns.** An entry whose `ok` is not `true` in the earlier `manifest.json` runs again ([`rerun.py`](../../bajutsu/run/rerun.py)).
  That covers a cancelled scenario, a data row, and a matrix cell.
  A matrix cell is one `--browsers` engine or one device condition.
  A `notApplicable` record counts too, because nothing confirmed that cell ([`rerun.py`](../../bajutsu/run/rerun.py)).
- **The earlier run stays untouched.** `run` reads its `manifest.json` and writes nothing there.
- **The new run has its own record.** It gets its own run id and manifest.
  The manifest records `rerunOf`, the earlier run id, and `notFound` ([`run/cli.py`](../../bajutsu/run/cli.py)).
  The report and the test-result files label the run as a rerun ([`is_rerun`](../../bajutsu/common/report/manifest.py)).
- **Nothing to rerun.** An earlier run whose scenarios all passed prints a note and exits 0 ([`run/cli.py`](../../bajutsu/run/cli.py)).
- **A cell that cannot rerun fails the run.** A `notFound` entry names a cell the suite does not form now.
  A removed scenario is one example, and a dropped device condition is another.
  A `notApplicable` cell, one that no device matched, fails the same way.
  Either sets `ok: false` and exit code 1. A rerun never reads green over an unconfirmed cell ([`cli.py`](../../bajutsu/run/cli.py)).
  A selection that comes up empty still writes the manifest ([`run/cli.py`](../../bajutsu/run/cli.py)).
- **The target comes from the earlier run.** The manifest records it, so `--target` is optional.
  A `--target` that names another target exits 2.
  A run with no recorded target exits 2 too ([`cli.py`](../../bajutsu/run/cli.py)).
  A scenario that declares its own `targets:` resolves as it does in an ordinary run.
- **The engines come from the earlier run.** A `--browsers` run reruns the engines that did not pass.
  Adding `--browser` or `--browsers` next to such cells exits 2.
- **A changed scenario triggers a warning.** When a definition differs from the earlier run's record,
  `run` warns on stderr and uses the current definition.
  Compare `provenance.scenarioHash` in the two manifests to see which scenarios changed ([`rerun.py`](../../bajutsu/run/rerun.py)).
- **An ambiguous name exits 2.** Two scenarios in the suite may share the name of an unconfirmed cell.
  Then `run` cannot tell which one the earlier run meant ([`rerun.py`](../../bajutsu/run/rerun.py)).
- **An aborted run with every scenario passed exits 2.** It names no scenario to rerun.
  Run the suite again.
- **An unreadable run exits 2.** The run, its manifest, or its JSON may be missing or broken ([`rerun.py`](../../bajutsu/run/rerun.py)).

The `serve` run view has no rerun button. History commands skip rerun runs unless you pass
`--include-reruns`, as [`stats`](cli.md#stats) describes ([`reads.py`](../../bajutsu/serve/operations/reads.py)).

## skill install

`bajutsu skill install` copies Bajutsu's scenario-authoring skill into a project for Claude Code. The skill drafts a `targets.<name>` entry and the first scenarios from the project's own source. The command copies files and calls no model ([`skill.py`](../../bajutsu/cli/commands/skill.py)).

```bash
bajutsu skill install [--dest .claude/skills/bajutsu-scenario-author] [--force]
```

| Option | Meaning |
|---|---|
| `--dest` | The skill directory. Default: `.claude/skills/bajutsu-scenario-author` ([`skill.py`](../../bajutsu/cli/commands/skill.py)) |
| `--force` | Replace an existing path that no install made ([`skill.py`](../../bajutsu/cli/commands/skill.py)) |

- The copy comes from the installed `bajutsu` package ([`scenario_author_skill/`](../../bajutsu/scenario_author_skill/)) and matches its version.
  The skill holds the playbook `SKILL.md` and a `references/` folder of page copies.
  They cover the scenario, config, and selector rules plus the glossary.
- Each install leaves the marker file `.bajutsu-skill-install` in the directory ([`skill.py`](../../bajutsu/cli/commands/skill.py)).
  A later install replaces a directory that carries the marker.
  A re-run after an upgrade thus refreshes the skill.
- Any other existing path exits 1 and stays untouched, unless you pass `--force`.
- These destinations exit 1 even with `--force`: the current directory, an ancestor, home, or a root. See [`skill.py`](../../bajutsu/cli/commands/skill.py).

The skill reads the identifiers in the app's source ([`SKILL.md`](../../bajutsu/scenario_author_skill/SKILL.md)):

| Platform | Identifier |
|---|---|
| Web | `data-testid` |
| iOS | `accessibilityIdentifier` |
| Android | `android:id`, and a Compose `testTag` that the app exposes as a resource id |

A goal may need an element with no identifier. The skill then reports the identifier to add instead of guessing a selector.

The skill checks every draft with four commands before it calls the draft ready ([`SKILL.md`](../../bajutsu/scenario_author_skill/SKILL.md)).
None changes a file, and none needs a device or a model.

1. `lint`
2. `audit`
3. `trace --explain`
4. `doctor --scenario --capabilities-only`

A passing draft is well-formed, not yet passing.
A `doctor` probe and a `run` against the running app decide that.
The [AI-boundary table](../concepts.md#what-calls-an-ai-model) lists the command as Claude-free.
[AI authoring](../guides/ai-authoring.md#draft-from-source-with-claude-code) walks through the workflow.

## References

- [`bajutsu/run/rerun.py`](../../bajutsu/run/rerun.py)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
- [`bajutsu/cli/commands/skill.py`](../../bajutsu/cli/commands/skill.py)
- [`bajutsu/scenario_author_skill/`](../../bajutsu/scenario_author_skill)
- [`bajutsu/common/report/manifest.py`](../../bajutsu/common/report/manifest.py)
