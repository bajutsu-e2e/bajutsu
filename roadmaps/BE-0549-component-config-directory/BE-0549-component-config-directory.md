**English** · [日本語](BE-0549-component-config-directory-ja.md)

# BE-0549 — Bound scenario component refs by the config file's directory

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0549](BE-0549-component-config-directory.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0549") |
| Implementing PR | [#2694](https://github.com/bajutsu-e2e/bajutsu/pull/2694) |
| Topic | Scenario authoring features |
| Related | [BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md), [BE-0422](../BE-0422-inline-scenario-components/BE-0422-inline-scenario-components.md), [BE-0512](../BE-0512-reusable-hook-components/BE-0512-reusable-hook-components.md) |
<!-- /BE-METADATA -->

## Introduction

A scenario reuses steps through a component file, written as `use: { component: <path> }`. This
item makes the directory of the config file the single boundary for that path. A ref can reach any
file below that directory and nothing outside it. The rule holds for a Git-sourced config too.

Wider reach inside that directory needs tighter reading rules. This item also refuses hidden paths for component refs.
It keeps file contents out of component load errors, too. A path inside a component file
resolves against that file's own directory.

## Motivation

Bajutsu confines every file ref to a suite root
([BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md)). The
rule stops a scenario from reading arbitrary files. But the suite root depends on how the run
starts:

| How the scenario is loaded | Suite root today |
|---|---|
| `run` with one `--scenario` file, including every run from the web UI | The directory of that file |
| `run` with several `--scenario` files | Their common parent directory |
| `run` over a whole target | The `paths.scenarios` directory |
| `trace --explain` and `audit` | The directory of that file |

A team that keeps shared components beside `paths.scenarios` cannot use them at all today. Two targets
with separate scenario directories cannot share one login component. The team copies the file, and
the copies drift apart.

Nested refs add a second problem. A nested `use` starts from the scenario's directory. It ignores
where the component lives. Say a component calls its neighbor as `./inner.yaml`. That component
loads from one scenario and breaks from another.

The outcome to look for is concrete: one shared directory. A component folder below the config file serves every
target in the config. Given the same config, one scenario loads through `run`, the web UI, and `audit` alike.

## Detailed design

### The component boundary

A component ref passes when its resolved real path stays inside the directory of the config file.
We call that directory the config directory. No other rule admits a component ref. The suite roots
in the table above stop applying to components.

The boundary is the same for each kind of config source. A Git source uses the directory of the
config file, even when the checkout holds more above it. Components that a config's `hooks` block
calls follow the same boundary.

The check runs on the resolved path. Absolute paths and symlinks that leave the directory stay
rejected.

Some refs that load today will stop loading:

- a component beside a scenario that sits outside the config directory
- a component under a `paths.scenarios` that points outside the config directory
- a `hooks` component above the config file in a Git checkout

The teams in those cases have to move the component below the config file.

The boundary covers component refs alone. Those are `use.component` in its path form and
`use.hook`. A `dataFile` and the seeded photos keep today's suite root. Such a ref can name any
text or binary file. The contents then reach the app under test.

### Hidden paths

Bajutsu refuses a component ref whose resolved path holds a part that starts with a dot. The check
checks the parts below the config directory and no others. A project under a hidden directory keeps working. `.env`, `.git`, and `.ssh` stay out of reach, even when a config file sits in a home
directory. The same applies to a plainly named symlink that points at `.env`.

The rule also covers the config's `hooks` components, which share the resolver. A team that keeps components
in a hidden directory below the config file has to move them.

### Error messages that carry no file contents

A path that names the wrong file can leak that file today. A YAML file that is not a component
yields a validation error that prints its values. A syntax error prints the offending line.

Component loading changes in three ways:

| The referenced file | What the error reports |
|---|---|
| Is not valid YAML or text | The file name, line, and column, with no snippet and no parser detail |
| Has no component shape (no top-level `steps` and no lifecycle keys) | That the file is not a component, with no keys and no values |
| Has the shape but fails validation | The field location and message, with input values removed |

Some validator messages quote a value of their own. Those messages change to name the field alone.
The same rules apply to a `use.hook` component, too.

### Nested refs resolve beside their component

A path ref written in a component file resolves against the directory of that file, at every depth.
Config `hooks` follow the same rule.

A scenario file's own refs do not move. That includes refs in its inline `components:` map.

The resolver cache and the cycle check key on the resolved path instead of the written string. Two
files can each say `./inner.yaml` and mean different files.

Some nested refs rely on the scenario directory today. This rule changes their behavior. Bajutsu will not
try the old location. A silent second guess could load a different file. The load fails and
names the missing path.

### Callers

`run` and each device-free loader pass the config directory, so they expand a file alike. The
affected commands:

- `run`, `coverage`, and `impact`
- `audit` and `trace --explain`
- the lint target checks
- the web UI counterparts of these commands

`trace` gains a `--config` option. `audit` and `trace` read the config that `--config` names. The
default stays `bajutsu.config.yaml` in the working directory.

Without a readable config file, no config directory exists. A component file ref then fails to
load. The error names the missing config and asks for `--config`. A scenario with no component file
ref still loads.

A cloud batch already uploads the whole config directory and skips credential files. Shared
components travel with it. A server deployment that stores scenario text alone resolves no component
file today. This item does not change that deployment.

### Remaining risk

Any scenario can now call any component below the config file, across targets.
Say organizations share one config. Every component below it must be safe for each of them to
see. A
`use.hook` component can carry commands. A scenario can already declare such commands inline. The
worker command policy still judges each one.

None of this puts a model on the verdict path. The rules are plain path comparisons, they hold for
every app, and a rejected ref fails the load.

## Alternatives considered

- **Widen as far as `paths.scenarios` and stop**: rejected. This choice evens out the two kinds of
  run. But components beside the scenario directory stay out of reach.
- **Keep today's suite roots as a second admitting rule**: rejected. No working ref would break.
  But the boundary would still depend on how a run starts.
- **Fall back to a suite root when no config is readable**: rejected. `audit` would then draw a
  different boundary from `run`, with no notice to the user.
- **Use the whole checkout for a Git source**: rejected. A Git source and a local config would
  then draw different boundaries.
- **Declare extra component directories in the config**: rejected. An uploaded bundle or a Git repository
  supplies the config and the scenarios together. The author of a ref can write the declaration, too.
  The field adds no protection there.
- **Widen every ref, including `dataFile` and seeded photos**: rejected. One rule is simpler to explain. But
  a project text file could then become typed input. A binary file could land on a device.
- **Allow an extension list instead of refusing hidden paths**: rejected. Secrets often live in `.yaml` or
  `.json` files. The extension says little about sensitivity.
- **Search upward for a config file**: rejected. A planted file could then move the boundary without anyone
  choosing it.
- **Reach outside the config directory**: rejected. No current need calls for it. An uploaded or fetched suite
  could then point at any local file. Such a feature needs a grant from the operator.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Keep file contents out of component load errors, `use.hook` included.
- [x] Refuse hidden paths for component refs.
- [x] Resolve nested refs beside their component, and key the cache and cycle check on real paths.
- [x] Bound component refs by the config directory, and pass it from every caller.
- [x] Update `docs/scenarios.md`, `docs/dsl-grammar.md`, `docs/cli.md`, and the `docs/ja/` mirrors.

Log:

- [#2694](https://github.com/bajutsu-e2e/bajutsu/pull/2694) (2026-12-01): Landed all five units in one change. A validator that quotes a value keeps its own
  code. The load error replaces each input value with an ellipsis when it formats the message. The
  worker command policy still treats the suite root of the scenarios as their side.

## References

- `bajutsu/common/scenario/load_expanded.py` holds `contained_ref` and `ComponentResolver`.
- `bajutsu/common/scenario/expand.py` holds the recursive expansion and the cycle check.
- `bajutsu/run/cli.py` computes the suite root in `_ref_root`.
- [BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md), the
  containment rule that this item changes for components.
