# Control flow, reuse, and variables

This page covers how a scenario reuses and repeats steps. The forms are `use` with `components`,
`group`, `if`, `forEach`, `while`, and `data` rows. It also covers `tags` and the `${...}` tokens.
Each is expanded in a fixed order. Key tables are in
[`../generated/scenario.md`](../generated/scenario.md) and
[`../generated/scenario-steps.md`](../generated/scenario-steps.md).

Source: `bajutsu/common/scenario/expand.py`, `bajutsu/common/scenario/interp.py`,
`bajutsu/common/scenario/load_expanded.py`, `bajutsu/common/scenario/models/steps/`,
`bajutsu/common/orchestrator/loop/_functions.py`, `bajutsu/common/orchestrator/substitution.py`

## `use` and `components`

A `use` step is a compile-time macro. Expansion replaces it with the component's steps before the
run, so the run loop never sees a `use`.

| Field | Meaning |
|---|---|
| `component` | A bare name from the file's `components:` map, or a path to a component file. |
| `with` | Maps each declared param to a string value. |
| `target` | The only modifier a `use` step takes. It is stamped on every step the component yields that omits its own. |

A ref is a path when it contains `/` or ends in `.yaml` or `.yml`. Any other ref is a bare name.

- **File-scoped components.** A `components:` map (name to `params` and `steps`) belongs to one
  scenario file in the `{description, scenarios, components}` form. The bare-list form has no place
  for it. A name is never visible to another file, and a key shaped like a path is refused.
- **Component files.** A file holds `params` and `steps` and nothing else. It resolves relative to the
  file that names it, and its real path must stay inside the config file's directory with no
  dot-prefixed part. A component file declares no `components:`, so a bare ref inside it fails.
- **Params.** `${params.<name>}` is substituted in the component's steps. A missing param, an
  unknown param, or a `${params.*}` token with no declared param fails at load.
- **Nesting.** A component may `use` another. A cycle fails, and so does a chain deeper than 25.
- **Placement.** `use` works in `steps`, `setup`, `cleanup` rules, `interrupts` recovery steps, and
  inside `if`, `forEach`, `while`, `web:`, and `app:` bodies.

A failure names the component, for example `component 'x' missing required params: ['email']`. A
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

`group: { name, steps }` names a run of steps. Expansion flattens it into the surrounding list and
tags each step so the report folds the run under the name. It adds no runtime behavior.

- `name` and `steps` must not be empty.
- A `group` sits only at the top level of `steps`, `setup`, a `cleanup` rule, or an `interrupts`
  entry. It fails inside another `group`, `if`, `forEach`, `while`, `web:`, or `app:`, whether
  written there or brought in by a `use`.
- A `group` with `target` stamps it on its steps. A `group` is refused in a target's `hooks` steps
  in the config.

## `if`

`if: { condition, then, else }` reads the screen once and runs one branch.

| Field | Meaning |
|---|---|
| `condition` | Any [assertion](assertions.md). It is one fresh read, with no wait. |
| `then` | Steps to run when the condition holds. |
| `else` | Optional steps to run otherwise. |

A condition that is false takes `else`, or does nothing when there is none. An ambiguous selector in
a value or label condition reads as false. An invalid CSS selector fails the step. A failing branch
step fails the `if` step.

## `forEach`

`forEach: { sel, as, steps }` runs `steps` once per element the selector matches.

- The match list is resolved once, before the first iteration. A body that re-renders the screen does
  not change which elements are visited.
- Each iteration sets `${vars.<as>}` to the element's `identifier`. The last value stays set after the
  loop.
- No match runs zero iterations and passes.
- A matched element with no identifier fails the step.
- The first failing body step ends the loop and fails the step.

```yaml
- forEach:
    sel: { idMatches: "list.item.*" }
    as: current
    steps:
      - tap: { id: "${vars.current}" }
```

## `while`

`while: { condition, maxIterations, steps }` repeats `steps` while the condition holds.

| Field | Constraint |
|---|---|
| `condition` | Any [assertion](assertions.md), read fresh before each run of the body. |
| `maxIterations` | Required, from 1 to 100. |
| `steps` | At least one step. |

- The condition is read once more after the last allowed run. If it still holds, the step fails with
  `while: condition ... still held after N runs (maxIterations: N)`.
- A condition that stops holding ends the loop and passes, including before the first run.
- The first failing body step ends the loop and fails the step.
- The report records the result of each condition read.

## `data` and `dataFile`

A scenario with `data` or `dataFile` expands into one scenario per row. Each row runs on its own
clean environment, as any scenario does.

| Key | Form |
|---|---|
| `data` | A list of maps from column name to string value. A non-string value fails validation. |
| `dataFile` | A CSV path with a header row. It resolves relative to the scenario file. |

- `data` and `dataFile` are mutually exclusive.
- A `dataFile` path must stay inside the suite root: the scenarios directory for a suite run, or the
  file's own directory for a single file.
- `${row.<column>}` is substituted anywhere in the scenario, including `expect`, `cleanup`, and
  `hooks`. A token naming no column stays as written.
- Each row instance is named `<name> [row N: col=value, ...]`, with N counting from 1. It is validated
  on its own.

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

`tags` is a list of strings on a scenario. `run --tag a,b` keeps scenarios carrying any listed tag.
`run --exclude c` drops scenarios carrying any listed tag, and wins over `--tag`. Selection keeps
order and never changes a scenario. A hook entry's `when.tags` uses the same rule
([config hooks](../config-hooks.md)).

## Variables and `${...}` tokens

A token is `${namespace.key}`. A string that is exactly one token takes the bound value. A string
holding a token among other text splices the value in. A token whose key is unbound stays as literal
text. It is not an error, so a typo in a name shows up as the token in the failing step.

| Namespace | Bound by | When |
|---|---|---|
| `params.<name>` | `use ... with`. | Load, in a component's steps. |
| `row.<column>` | A `data` or `dataFile` row. | Load. |
| `secrets.<NAME>` | The environment variable `NAME`, for each name in `evidence.secrets`. | Run, before each step. |
| `vars.<name>` | `extract`, `forEach`'s `as`, and the data steps below. | Run, before each step. |
| `hooks.<name>.<key>` | Values a hook command with that `name` wrote. | Run, before each step. |

- **`secrets`.** Only a name present in the environment is bound. The value is masked in evidence and
  the scenario file keeps the token. Declare names under `evidence.secrets` in the
  [config](../generated/config.md).
- **`extract`.** A step modifier: `extract: { <var>: { sel, prop } }` stores the matched element's
  `value`, `label`, or `identifier` (default `value`) as `vars.<var>` after the step succeeds. An
  ambiguous selector fails the step, and so does a null property. Control-flow steps and `group`
  take no `extract` or `capture`.
- **Data steps.** `http`, `websocket`, `parseJson`, `eval`, `generate`, `totp`, `otp`, and `email`
  each name the variable they write. See [steps-data.md](steps-data.md).
- **Scope.** One variable map spans every phase of a scenario and every target. A variable written in
  `setup` is readable in `steps`, `expect`, and `cleanup`. A new scenario starts with no `vars`.
- **Secret flow.** A value `eval` derives from a secret or a secret variable is masked too. A `var`
  assertion never quotes a variable derived from a secret.
- **Where a token works.** Step fields, `expect` entries, `interrupts` conditions, and `forEach` and
  `while` selectors. A `var` assertion, `eval`, `push`, `parseJson`, and the `until` of `http` and
  `websocket` substitute inside their own handler, so a failure message quotes no substituted value.

## Expansion order

Load time, once per scenario file:

1. Parse the file and check `schema` against the supported version.
2. Validate each scenario: one action per step, group nesting, target rules, one data source.
3. Expand the scenario's `hooks.use` components ([config hooks](../config-hooks.md)).
4. Expand `use` and `group` in `steps`, `setup`, `cleanup`, and `interrupts` steps, substituting
   `${params.*}`. Then recheck the target rules.
5. Expand `data` and `dataFile`, substituting `${row.*}` across the whole scenario.
6. Resolve seed-photo and fixture paths against the scenario file.

Run time, per scenario:

1. Bake `mocks` into the launch environment ([network.md](network.md)).
2. Fold the target config's `hooks.setup` and `hooks.cleanup` in ([phases.md](phases.md)).
3. Before each step runs, substitute `${secrets.*}`, `${vars.*}`, and `${hooks.*}` into a copy of it.
   The report keeps the token, never the value.
4. After `steps` finish, substitute the same namespaces into `expect` and evaluate it.

Because components expand before rows, a component body may use `${row.*}`. A `with` value may hold
a `${vars.*}` token, which resolves at run time.
