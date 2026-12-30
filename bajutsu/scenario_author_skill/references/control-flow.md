# Control flow, reuse, and variables

This page covers how a scenario reuses and repeats steps. The forms are `use` with `components`,
`group`, `if`, and `forEach`. The rest are `while` and `data` rows. It also covers `tags` and the
`${...}` tokens. bajutsu expands each in a fixed order. Key tables are in
[`../generated/scenario.md`](../generated/scenario.md) and
[`../generated/scenario-steps.md`](../generated/scenario-steps.md).

## `use` and `components`

A `use` step is a compile-time macro ([`use.py`](../../../bajutsu/common/scenario/models/steps/use.py), [`expand.py`](../../../bajutsu/common/scenario/expand.py)). Expansion replaces it with the component's steps before the
run, so the run loop never sees a `use`.

| Field | Meaning |
|---|---|
| `component` | A bare name from the file's `components:` map, or a path to a component file. |
| `with` | Maps each declared param to a string value. |
| `target` | The only modifier a `use` step takes. It is stamped on every step the component yields that omits its own. |

A ref is a path when it contains `/` or ends in `.yaml` or `.yml`. Any other ref is a bare name.

- **File-scoped components.** A `components:` map belongs to one scenario file in the
  `{description, scenarios, components}` form. It maps a name to `params` and `steps`. The bare-list
  form has no place for it. No other file sees a name. The loader refuses a key shaped like a path.
- **Component files.** ([`component_file.py`](../../../bajutsu/common/scenario/component_file.py)) A file holds `params` and `steps` and nothing else. Its path resolves against the
  file that names it. Its real path must stay inside the config file's directory with no
  dot-prefixed part. A component file declares no `components:`, so a bare ref inside it fails.
- **Params.** The loader ([`interp.py`](../../../bajutsu/common/scenario/interp.py)) substitutes `${params.<name>}` in the component's steps. A missing param, an
  unknown param, or a `${params.*}` token with no declared param fails at load.
- **Nesting.** A component may `use` another ([`expand.py`](../../../bajutsu/common/scenario/expand.py)). A cycle fails, and so does a chain deeper than 25.
- **Placement.** `use` works in `steps`, `setup`, `cleanup` rules, and `interrupts` recovery steps.
  It also works inside `if`, `forEach`, and `while` bodies. It works inside `web:` and `app:` bodies too.

An error names the component, for example `component 'x' missing required params: ['email']`. A
loader never repeats the contents of a component file in an error.

```yaml
components:
  sign-in:
    params: [email, password]
    steps:
      - type: { text: "${params.email}", into: { id: auth.email } }
      - type: { text: "${params.password}", into: { id: auth.password } }
scenarios:
  - name: signed-in user reaches home
    steps:
      - use: { component: sign-in, with: { email: a@b.com, password: "${secrets.WEB_PASSWORD}" } }
```

## `group`

`group: { name, steps }` ([`group.py`](../../../bajutsu/common/scenario/models/steps/group.py)) names a run of steps. Expansion flattens it into the surrounding list.
It tags each step so the report folds the run under the name. It adds no runtime behavior.

- `name` and `steps` must not be empty.
- A `group` sits at the top level of `steps`, `setup`, a `cleanup` rule, or an `interrupts`
  entry. It fails inside another `group`, an `if`, or a `forEach`. It also fails inside a `while`,
  `web:`, or `app:` body. A `use` that brings one in fails too.
- A `group` with `target` stamps it on its steps. The loader refuses a `group` in a target's `hooks`
  steps in the config.

## `if`

[`if: { condition, then, else }`](../../../bajutsu/common/scenario/models/steps/if_.py) reads the screen once and runs one branch.

| Field | Meaning |
|---|---|
| `condition` | Any [assertion](assertions.md). It is one fresh read, with no wait. |
| `then` | Steps to run when the condition holds. |
| `else` | Optional steps to run otherwise. |

A condition that is false takes `else`, or does nothing when there is none. An ambiguous selector in
a value or label condition reads as false. A failing branch step fails the `if` step.

A condition bajutsu cannot read fails the step instead of taking `else`. That covers a malformed
CSS selector and a [device-group](multi-target.md) member whose app is not in front.

## `forEach`

[`forEach: { sel, as, steps }`](../../../bajutsu/common/scenario/models/steps/for_each.py) runs `steps` once per element the selector matches.

- bajutsu resolves the match list once, before the first iteration. A body that re-renders the screen
  does not change which elements it visits.
- Each iteration sets `${vars.<as>}` to the element's `identifier`. The last value stays set after the
  loop.
- No match runs zero iterations and passes.
- A matched element with no identifier fails the step.
- A match list bajutsu cannot read fails the step, for the same two reasons as an
  [`if`](#if) condition.
- The first failing body step ends the loop and fails the step.

```yaml
- forEach:
    sel: { idMatches: "list.item.*" }
    as: current
    steps:
      - tap: { id: "${vars.current}" }
```

## `while`

[`while: { condition, maxIterations, steps }`](../../../bajutsu/common/scenario/models/steps/while_.py) repeats `steps` while the condition holds.

| Field | Constraint |
|---|---|
| `condition` | Any [assertion](assertions.md), read fresh before each run of the body. |
| `maxIterations` | Required, from 1 to 100. |
| `steps` | At least one step. |

- bajutsu reads the condition once more after the last allowed run. If it still holds, the step fails with
  `while: condition ... still held after N runs (maxIterations: N)`.
- A condition that stops holding ends the loop and passes, including before the first run.
- A condition bajutsu cannot read fails the step, as in [`if`](#if).
- The first failing body step ends the loop and fails the step.
- The report records the result of each condition read.

## `data` and `dataFile`

A scenario with `data` or `dataFile` expands into one scenario per row ([`expand.py`](../../../bajutsu/common/scenario/expand.py)). Each row runs on its own
clean environment, as any scenario does. A `dataFile` is a CSV file.

| Key | Form |
|---|---|
| `data` | A list of maps from column name to string value. A non-string value fails validation. |
| `dataFile` | A CSV path with a header row, resolved against the scenario file. A row whose field count differs from the header's fails when the rows expand. |

- `data` and `dataFile` are mutually exclusive.
- A `data` list with no rows fails to load. A `dataFile` with a header row and no data rows fails when
  the rows expand. A `bajutsu lint` without `--config` never reads the file, so it does not report
  that. Either scenario would otherwise expand to nothing and drop out of the run.
- A `dataFile` path must stay inside the suite root ([`load_expanded.py`](../../../bajutsu/common/scenario/load_expanded.py)). That is the scenarios directory for a suite run, or the
  file's own directory for a single file.
- bajutsu substitutes `${row.<column>}` anywhere in the scenario, including `expect`, `cleanup`, and
  `hooks`. A token naming a column the row lacks fails when the rows expand. So does a `${row.*}`
  token in a scenario that sets neither `data` nor `dataFile`. Neither check reads `description` or
  `from`.
- Each row instance is `<name> [row N: col=value, ...]`. N counts from 1. Each instance gets its
  own validation.

```yaml
- name: tapping an item marks only it done
  data:
    - { n: "1", other: "2" }
    - { n: "2", other: "1" }
  steps:
    - tap: { id: "list.item.${row.n}" }
  expect:
    - value: { sel: { id: "list.state.${row.n}" }, equals: done }
    - value: { sel: { id: "list.state.${row.other}" }, equals: pending }
```

## `tags`

`tags` is a list of strings on a scenario. [`run --tag a,b`](../../../bajutsu/common/scenario/tags.py) keeps scenarios carrying any listed tag.
`run --exclude c` drops scenarios carrying any listed tag, and wins over `--tag`. Selection keeps
order and never changes a scenario. A `hooks` entry's `when.tags` uses the same rule
([config hooks](../config-hooks.md)).

## Variables and `${...}` tokens

A token is `${namespace.key}` ([`interp.py`](../../../bajutsu/common/scenario/interp.py), [`substitution.py`](../../../bajutsu/common/orchestrator/substitution.py)). A string holding a single token and nothing else takes the bound value. A string
holding a token among other text splices the value in. An unbound `row` token fails at load, and so
does an unbound `params` token in a component's steps. An unbound token of a run-time namespace
(`secrets`, `vars`, `hooks`) fails its step or `expect` block. The reason names
the token. An `interrupts` condition holding one never matches.
A warning names a variable of such a condition that the scenario never bound.
Any other `${...}` text stays literal, with these exceptions. A `navigate` or `openUrl` URL refuses
any token left unsubstituted. So do a `var` assertion, `eval`, `parseJson`, and the wait conditions
of `http` and `websocket`.

| Namespace | Bound by | When |
|---|---|---|
| `params.<name>` | `use ... with`. | Load, in a component's steps. |
| `row.<column>` | A `data` or `dataFile` row. | Load. |
| `secrets.<NAME>` | The environment variable `NAME`, for each name in `evidence.secrets`. | Run, before each step. |
| `vars.<name>` | `extract`, `forEach`'s `as`, and the data steps below. | Run, before each step. |
| `hooks.<name>.<key>` | Values a `hooks` command with that `name` wrote. | Run, before each step. |

- **`secrets`.** bajutsu binds a name present in the environment, and no other. It masks the value in evidence,
  and the scenario file keeps the token. Declare names under `evidence.secrets` in the
  [config](../generated/config.md).
- **`extract`.** A step modifier ([`extract.py`](../../../bajutsu/common/scenario/models/steps/extract.py)). `extract: { <var>: { sel, prop } }` stores the matched element's
  `value`, `label`, or `identifier` as `vars.<var>` after the step succeeds. The default is `value`. An
  ambiguous selector fails the step, and so does a null property. Control-flow steps and `group`
  take no `extract` or `capture`.
- **Data steps.** `http`, `websocket`, `parseJson`, and `eval` name the variable they write.
  `generate`, `totp`, `otp`, and `email` do too. See [steps-data.md](steps-data.md).
- **Scope.** One variable map spans every phase of a scenario and every target. A variable written in
  `setup` is readable in `steps`, `expect`, and `cleanup`. A new scenario starts with no `vars`.
- **Secret flow.** bajutsu masks a value `eval` derives from a secret or a secret variable too. A `var`
  assertion never quotes a variable derived from a secret.
- **Where a token works.** Step fields, `expect` entries, `interrupts` conditions, and `forEach` and
  `while` selectors. A `var` assertion, `eval`, `push`, `parseJson`, and the `until` of `http` and
  `websocket` substitute inside their own handler, so an error message quotes no substituted value.

## Expansion order

Load time, once per scenario file ([`load_expanded.py`](../../../bajutsu/common/scenario/load_expanded.py), [`expand.py`](../../../bajutsu/common/scenario/expand.py)):

1. Parse the file and check `schema` against the supported version.
2. Check each scenario: one action per step, group nesting, target rules, one data source.
3. Expand the scenario's `hooks.use` components ([config hooks](../config-hooks.md)).
4. Expand `use` and `group` in `steps`, `setup`, `cleanup`, and `interrupts` steps. This substitutes
   `${params.*}`. Then recheck the target rules.
5. Expand `data` and `dataFile`, substituting `${row.*}` across the whole scenario.
6. Resolve seed-photo and fixture paths against the scenario file.

Run time, per scenario ([`substitution.py`](../../../bajutsu/common/orchestrator/substitution.py)):

1. Bake `mocks` into the launch environment ([network.md](network.md)).
2. Fold the target config's `hooks.setup` and `hooks.cleanup` in ([phases.md](phases.md)).
3. Before each step runs, substitute `${secrets.*}`, `${vars.*}`, and `${hooks.*}` into a copy of it.
   The report keeps the token, never the value.
4. After `steps` finish, substitute the same namespaces into `expect` and run it.

Because components expand before rows, a component body may use `${row.*}`. A `with` value may hold
a `${vars.*}` token, which resolves at run time.

## References

- [`bajutsu/common/scenario/expand.py`](../../../bajutsu/common/scenario/expand.py)
- [`bajutsu/common/scenario/interp.py`](../../../bajutsu/common/scenario/interp.py)
- [`bajutsu/common/scenario/load_expanded.py`](../../../bajutsu/common/scenario/load_expanded.py)
- [`bajutsu/common/scenario/models/steps/`](../../../bajutsu/common/scenario/models/steps)
- [`bajutsu/common/orchestrator/loop/_functions.py`](../../../bajutsu/common/orchestrator/loop/_functions.py)
- [`bajutsu/common/orchestrator/substitution.py`](../../../bajutsu/common/orchestrator/substitution.py)
