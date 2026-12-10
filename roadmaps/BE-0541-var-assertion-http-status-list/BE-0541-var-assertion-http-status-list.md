**English** · [日本語](BE-0541-var-assertion-http-status-list-ja.md)

# BE-0541 — Assert on a variable's value and accept several statuses on the http step

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0541](BE-0541-var-assertion-http-status-list.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0541") |
| Implementing PR | [#2711](https://github.com/bajutsu-e2e/bajutsu/pull/2711) |
| Topic | Verification & coverage |
| Related | [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md), [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md), [BE-0440](../BE-0440-http-step-field-extraction/BE-0440-http-step-field-extraction.md), [BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers.md), [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations.md), [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md), [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md) |
<!-- /BE-METADATA -->

## Introduction

A scenario can call a web service with the `http` step and keep the response body in a variable. No
assertion can judge that value today. This item adds a `var` assertion kind. It checks a variable's
text with `contains`, `excludes`, `matches`, and a `json` path comparison. It also lets the `http`
step's `status` name a list of acceptable codes.

## Motivation

Today the status code alone judges a web service call. A call that returns `200` with an empty
body passes. A `4xx` that carries the wrong error code passes too. Negative tests depend on the body:
the error code, the fixed message, the field that must be absent. A scenario cannot compare a value from `extract` with a service value either.

The workaround stores the body with `saveBody` and runs an `eval` step. Its `regex` operation stops the
scenario when nothing matches
([BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations.md)). This route
has three costs:

- A "does not contain" check needs a negative lookahead.
- An `eval` error never quotes an argument or a value, by design. The report does not say what was
  missing.
- A check reads as a value transformation, which hides the intent of the scenario.

A precondition step has a related gap. A call that creates a resource may answer `200` or
`409` (already exists). Both mean the precondition holds. The `status` field takes one integer.

After this change, a `var` assertion that does not pass reports the unmet condition in its `reason`.
The `reason` also carries the value the assertion saw. That means the missing word, the forbidden word
that appeared, or the actual value at a path. A secret or flagged variable is the exception, described
under *What the reason shows*.

Two checks show the change works. A failing `var` assertion's reason names the cause without a rerun. A
scenario that once guarded a body with `eval` now says so with a `var` assertion.

## Detailed design

### The `var` assertion kind

`var` becomes one more kind on the assertion model, beside `value` and `clipboard`. It reads a
variable that an earlier step wrote.
Any step that sets a variable can be the writer, such as `saveBody` or `parseJson`.
The kind needs no device, so it runs on every backend.

```yaml
- http: { url: "https://api.example.test/v1/items/${vars.id}", status: 200, saveBody: item }
- assert:
    - var: { name: item, contains: ['"state":"ready"'], excludes: ['"error"'] }
    - var: { name: item, json: { path: owner.id, equals: "${vars.user_id}" } }
    - var: { name: title, matches: '^Report \d{4}-\d{2}$', normalize: nfkc }
```

A `var` entry needs a `name` and at least one of the conditions below. Every condition written must
hold:

| Condition | Meaning |
|---|---|
| `contains` | A list of strings. Each one occurs in the value. |
| `excludes` | A list of strings. None occurs in the value. |
| `matches` | A regular expression that matches somewhere in the value. |
| `json` | A `path` plus one of `equals`, `exists`, `notExists`, or `matches`. |

`normalize` is an option on the comparison, not a condition. An entry with `normalize` and no
condition is a scenario load error. A `var` entry never passes while checking nothing.
An empty `contains` or `excludes` list is a load error too. So is a `json` condition that has no operator
or more than one of its four operators. The operators `exists` and `notExists` take `true` alone.
An empty string inside `contains` or `excludes` is a load error. So is an empty `matches` pattern,
at the top level or inside `json`. At run time, an argument in one of those places can substitute
to an empty string. The assertion then does not pass, and the reason names the argument's tokens.
An `equals` value may be empty.
The `name` is a literal variable name and takes no token. A `name` that holds a `${...}` token is a
load error.

| Option | Meaning |
|---|---|
| `normalize` | `none`, `casefold`, `nfkc`, or a list of `nfkc` and `casefold`. A list applies `nfkc` first, then `casefold`. An empty list, or a list that holds `none`, is a load error. Off unless written. |

The `json` condition parses the value as JavaScript Object Notation (JSON). The path grammar comes from
[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md). It has object keys and zero-based
`[n]` indexes, as in `a.b[0].c`. The option `equals` takes a scalar. A string compares as written. A
number, a boolean, or `null` compares by its JSON text.
A YAML number or boolean in `equals` reads by its JSON text too.
So `equals: true` and `equals: "true"` are the same check, and `equals: "null"` matches a JSON `null`.
A YAML `null` in `equals` is a load error. A number reads as `parseJson` stores it.
A body's `1.50` thus reads `1.5`.
The comparison ignores type. A JSON `"42"` and a JSON `42` both equal `"42"`.
A path that resolves to an object or an array never matches `equals` or `matches`.
The reason says so. The `matches` option inside `json` applies the regular expression to the
scalar's text.

The `var` kind follows the path grammar of `parseJson`. The `json` condition performs the same
lookup as a `parseJson` step, inline. The path grammar and its input cap move to
`bajutsu/common/scenario/`.
[BE-0534](../BE-0534-http-step-body-wait/BE-0534-http-step-body-wait.md) also plans to move the
parser there. Whichever item lands first moves it. The `parseJson` step, the `eval` step, and the
assertions package then read from that place. No import becomes circular. One path and one cap read
the same everywhere.
The `request` kind keeps the nested maps of
[BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers.md). The two
grammars coexist, one per kind, and neither replaces the other. A key that holds a dot cannot appear
in a `var` path, the same limit `parseJson` has.

`normalize` rewrites the value and each expected string the same way before the comparison. One
scenario can then absorb full-width and half-width forms, or letter case.
Under `json`, it applies to the scalar at the path and to `equals`. It never touches the text
before parsing, nor the path. The authored text of a `matches` pattern stays as written.
A `casefold` run beside a pattern that requires an uppercase letter can never match.
Put the case-insensitive flag `(?i)` at the start of the pattern instead.

The assertion does not pass in these cases, each with its own reason:

- A condition does not hold.
- The variable is unset. A typo in `name` must not pass `excludes` on an empty string.
- A `json` condition meets text that is not valid JSON.
- The variable's text is over the input cap of `parseJson` (`MAX_CHARS`), for any condition.
  The `eval` and `parseJson` steps already share this cap.
- A `json` path does not resolve, unless the condition is `notExists`.
- A `json` path is empty or malformed after token substitution. So is a path where a substituted
  value supplies other than one segment. This holds for every operator,
  `notExists` included: such a path is a typo, not an absent key.
- An argument holds a token with no binding.
- An argument of `contains`, `excludes`, or `matches` substitutes to an empty string.
- A `matches` pattern is not a valid regular expression after token substitution.

An argument may hold `${vars.*}` and `${secrets.*}` tokens. Like `eval` and `parseJson`, the generic
substitution keeps a `var` entry as authored. That holds on both substitution paths. One is
`_interp_step`, for an `assert` step. The other is `_interp_asserts`, for `expect` and for an `if` or
`interrupts` condition.

Neither path can reuse the `_AUTHORED_ACTIONS` table. That table restores an action when its keys
equal one fixed set. The keys of a `var` entry vary with the conditions written. The restore
instead applies to the `var` key of an assertion, wherever an assertion sits. A key named `var`
outside an assertion keeps its current treatment. The `_interp_asserts` path has
no restore step today and gains one.

The evaluator substitutes the tokens itself. No validation error can then
quote a substituted value. An unbound token makes the assertion fail.
Like the `eval` step's error, the reason names the token.

Two arguments need more care than a plain splice. In a `matches` pattern, at the top level or inside
`json`, the evaluator escapes each substituted value. The value then matches as literal text, as in
`contains` and `excludes`. A value such as `1.50` cannot act as a wildcard, and a value of `.*`
cannot match everything. Under `normalize`, the evaluator rewrites
the substituted value first and escapes it afterwards. A `json` path follows the rule of `parseJson`. Each substituted
value there must supply one path segment and no more. The `parseJson` helpers raise one error type for three cases. The first is a malformed path.
The second is a substituted value that breaks this rule. The third is a path that does not resolve.
The evaluator must tell them apart. Then `notExists` passes on the third case alone.

The `var` kind joins the read-once kinds (`_READ_ONCE_KINDS`).
A variable changes through a step alone. A tree re-read can never fix a failing entry of that kind.
The assertion poll ends at once instead of idling to the wait floor.

### What the reason shows

The `reason` names each unmet condition and the value that broke it. The `detail` names the variable and the conditions checked:

```text
var item: contains "\"state\":\"ready\"" not found; value starts "{\"state\":\"pending\",\"owner\":…
var item: json owner.id expected "42", found "17"
```

When the variable is secret, the reason names the unmet condition and quotes no value. A variable is secret when the run has marked it so. The mark lives in the per-scenario
`secret_vars` set of [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations.md).
An `eval` or `parseJson` step marks what it writes when an input traces back to a secret.

The `eval` and `parseJson` steps go further and quote no value at all. Masking cannot cover a `var`
reason. The mask replaces a whole registered value, and an excerpt or a path value is merely part of
one. The reason leaves a secret variable's value out instead of masking it.

A response body can hold a secret too. An authenticated call often returns a token or personal data.
The `http` step flags its `saveBody` variable as unquotable when its request used a secret.
That means a `${secrets.*}` token, a secret variable, or an already flagged variable in the request. The Uniform Resource Locator
(URL), the headers, and the body all count. A `var` reason quotes no value from a flagged variable.
The same holds for an argument.
A token may name a secret, a secret variable, or a flagged variable. The reason and the `detail`
then show the token as authored.
They show `${vars.login_token}`, never its value.

The flag also follows the value. An `eval` or `parseJson` step that reads a flagged variable flags
every variable it writes. Every input counts, one that goes through `count` included. Suppose a login
response carries the flag, and `parseJson` pulls a token out of it. The token carries the flag.
The `http` call that sends the token then flags its own saved body.

Three more steps write values that can grant access, so they always flag what they write. An `email`
step flags the variable it extracts from a message. A `totp` or `otp` step flags the variable that
holds its code. The flag needs no secret input there. A request that sends such a value flags its own
saved body, as above.

A later `http`, `eval`, or `parseJson` step that writes the same name clears the flag. The step must
complete, and none of its inputs may be secret or flagged. Any other writer leaves the flag in place.

The flag has a cost. A value pulled from an authenticated response, such as a user identifier, is not
quoted either. Its failing reason names the unmet condition alone. The same holds for a code from a message. This
item accepts that cost.

The flag set lives beside `secret_vars` in the `DerivedSecrets` of the scenario, never run-wide. Its
key is a bare variable name. Parallel workers run more than one scenario at a time. A run-wide set
would thus mix the flags of same-named variables from different scenarios.

The flag stays apart from `secret_vars` on purpose. A `secret_vars` entry masks. A `parseJson` or
`eval` step that reads one registers each value it writes as a secret. A short field such as `1` or
`true` would then mask every matching substring in later reports. The flag spreads through the same
two steps, yet it masks nothing. It governs the `var` reason and `detail` alone. Masking of values
pulled from the body stays as today. Today `saveBody` sets no mark at all. No report has quoted a saved
body before this item.

The excerpt reuses the cut of the assertions package, `_shown` and its `_SHOWN_CHARS`
([BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers.md)). One cap
and one quoting form then serve every kind. The cap keeps a large response body out of `result.json` and the reports.

Each evaluation site fills the evaluation context from the live bindings when it evaluates. The sites
are the `assert` step, `expect`, `_run_if`, and the interrupt guard. At `expect`, the fill reaches the
context of each per-target group. A group that names another target evaluates against that
target's own context
([BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md)). The `clipboard` field already
works this way, with a per-block replace
([BE-0250](../BE-0250-assertions-package-eval-context/BE-0250-assertions-package-eval-context.md)).
A single snapshot taken at the start of the run would miss a `saveBody` written later. The bindings
hold both the `vars.*` and the `secrets.*` namespaces, and a `var` argument may name either. This
item is the first to put secret values on the context of the assertions package. The set of secret
variable names and the set of flagged variables ride on the same context.

`_run_if` and the interrupt guard build a bare context today. Both change, or a `var` condition there
would always read an unset variable.

### A list of statuses on the `http` step

`status` takes one integer or a non-empty list of integers. The step passes when the response status
equals any listed value:

```yaml
- http: { method: POST, url: "${secrets.API}/users", body: "{...}", status: [200, 409] }
```

With `timeout` ([BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md)), the repeat ends
at the first response whose status is in the list. At the deadline the step reports the last status it
saw and the list it expected. The wait still takes `GET` or `HEAD` alone, since repeating another
method can create data twice. The `POST` above gains the list and no wait.
An empty list is a scenario load error. So is a status outside 100 to 599, in a list or as a single
integer. A single integer in that range keeps its meaning. One kind of scenario newly stops loading.
It names a status outside the range HTTP defines. A nonstandard server can return a code from 600 to
999, so such a scenario could pass before. This item accepts that break. A status outside the
standard range is a typo more often than a deliberate match.

### Other proposals on the `http` step

Three approved items change the same step. This item composes with them as follows:

| Item | How the two compose |
|---|---|
| [BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests.md) | A `parallel` child writes `saveBody` after any status. The flag rule applies to that write too. |
| [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md) | It masks the whole body of a request that used a secret. The flag covers the excerpts that masking misses. |
| [BE-0534](../BE-0534-http-step-body-wait/BE-0534-http-step-body-wait.md) | Its success check on `status` reads a list as membership. Its `until` and `failOn` stay body conditions. |

### Why a separate kind

The existing kinds read a UI element, a page's traffic, or the device's pasteboard. Their names and
fields assume that source. Letting `value` read a variable would give one name two meanings. A new
`var` kind keeps the source of each kind plain from its key.

### Work breakdown

Each unit ends in a testable state, in this order:

1. The `VarMatch` model and the `var` key on the assertion.
   Also the load-time checks and the `_READ_ONCE_KINDS` entry.
   Also a `var` entry in `_EVALUATORS` that fails closed until unit 2 fills it in. The kind list
   comes from the model, and one test holds `_EVALUATORS` equal to that list.
2. The evaluator: variables on the evaluation context and token substitution.
   Also a `var` entry kept as authored on both substitution paths.
   Also the four evaluation sites that fill the context from the live bindings.
   At `expect`, the fill covers each per-target group.
   Also each condition, `normalize`, and a reason that omits a secret variable's value.
   Also the cap on the excerpt's length, and the run-time check for an empty substituted argument.
   Also the escaping in `matches`, and the run-time checks for a bad pattern or path.
   Also the unquotable flag on a `saveBody` variable from a request that used a secret.
   Also the flag's carry-over through `eval` and `parseJson`, and the input cap.
   Also the flag on each variable that an `email`, `totp`, or `otp` step writes.
   Also the move of the path grammar and the cap into `bajutsu/common/scenario/`.
   No unit then ends in a state where a reason quotes the body of a request that used a secret.
3. The `status` list on the `http` step, with the `timeout` wait.
   Also the 100 to 599 range check on both forms.
4. Documentation in both languages, with the `eval` workaround rewritten as a `var` assertion.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep the `eval` `regex` workaround | "Does not contain" needs a lookahead, and the report names no value. |
| Use `responseSchema` with `const` or `pattern` | It reads a page's traffic, and a substring check becomes long. |
| Use the error of `parseJson` on a missing path | It shows that a value exists, never what it holds. |
| Extend `value` to read variables | One kind would carry two sources, and its UI wording would mislead. |
| Add response conditions to `request` here | An `http` step's exchange never reaches the evidence `request` reads. |

The last row marks one open boundary. The `request` kind could gain `responseBodyContains` and
`responseJson` for a page's own traffic. The response body is already captured there. That follow-up
would reuse the condition names of this item. Its JSON paths would use the nested maps of [BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers.md).
Decide it once the `http` step's exchange reaches
the evidence.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] `VarMatch` model, `var` key, load-time validation, and `_READ_ONCE_KINDS`
- [x] Evaluator with conditions and tokens; safe reasons with the excerpt cap and the unquotable flag
- [x] `status` list on the `http` step, the `timeout` wait, and the range check
- [x] Documentation in both languages, with the `eval` migration example

Log:

- [#2711](https://github.com/bajutsu-e2e/bajutsu/pull/2711): Added the `var` assertion kind with its evaluator, the unquotable flag, and the shared `json_path` module, and let `http.status` take a list. One choice goes beyond the design: a `var` reason also drops the value excerpt whenever an argument names a secret or flagged token, since an excerpt cut through such a value would escape masking.

## References

| Item | What this item reuses |
|---|---|
| [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md) | The `http` step whose `status` gains a list |
| [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md) | The `request` and `responseSchema` kinds beside this one |
| [BE-0440](../BE-0440-http-step-field-extraction/BE-0440-http-step-field-extraction.md) | The path grammar that `parseJson` keeps |
| [BE-0463](../BE-0463-network-expect-dict-matchers/BE-0463-network-expect-dict-matchers.md) | Key and value matching for network assertions |
| [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations.md) | The `eval` workaround and its secret masking |
| [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) | The `timeout` wait that the status list joins |
| [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md) | The JSON path grammar |
