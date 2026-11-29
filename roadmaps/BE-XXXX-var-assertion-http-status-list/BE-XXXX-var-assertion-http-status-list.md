**English** · [日本語](BE-XXXX-var-assertion-http-status-list-ja.md)

# BE-XXXX — Assert on a variable's value and accept several statuses on the http step

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-var-assertion-http-status-list.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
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
list passes. A `4xx` that carries the wrong error code passes too. Negative tests depend on the body:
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
that appeared, or the actual value at a path.

Two checks show the change works. A failing `var` assertion's reason names the cause without a rerun. A
scenario that once guarded a body with `eval` now says so with a `var` assertion.

## Detailed design

### The `var` assertion kind

`var` becomes one more kind on the assertion model, beside `value` and `clipboard`. It reads a
variable that an earlier step wrote.
Any step that sets a variable can be the writer, such as `saveBody` or `parseJson`.
The kind needs no device, so it runs on every backend.

```yaml
- http: { url: "https://api.example.test/v1/items/${vars.id}", status: [200, 304], saveBody: item }
- assert:
    - var: { name: item, contains: ['"state":"ready"'], excludes: ['"error"'] }
    - var: { name: item, json: { path: owner.id, equals: "${vars.user_id}" } }
    - var: { name: title, matches: '^Report \d{4}-\d{2}$', normalize: nfkc }
```

A `var` entry needs a `name` and at least one condition. Every condition written must hold:

| Condition | Meaning |
|---|---|
| `contains` | A list of strings. Each one occurs in the value. |
| `excludes` | A list of strings. None occurs in the value. |
| `matches` | A regular expression that matches somewhere in the value. |
| `json` | A `path` plus one of `equals`, `exists`, `notExists`, or `matches`. |
| `normalize` | `none`, `casefold`, `nfkc`, or a list of them. Off unless written. |

The `json` condition parses the value as JavaScript Object Notation (JSON). The path grammar comes from
[BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md). It has object keys and zero-based
`[n]` indexes, as in `a.b[0].c`. The option `equals` takes a scalar. A string compares as written. A
number, a boolean, or `null` compares by its JSON text. A path that resolves to an object or an array
never matches `equals`, and the reason says so. The `matches` option inside `json` applies the
regular expression to the scalar's text.

`normalize` rewrites the value and each expected string the same way before the comparison. One
scenario can then absorb full-width and half-width forms, or letter case.
Under `json`, it applies to the scalar at the path and to `equals`. It never touches the text
before parsing, nor the path. The pattern of `matches`
stays as written.

The assertion does not pass in these cases, each with its own reason:

- A condition does not hold.
- The variable is unset. A typo in `name` must not pass `excludes` on an empty string.
- A `json` condition meets text that is not valid JSON.
- A `json` path does not resolve, unless the condition is `notExists`.

An argument may hold `${vars.*}` and `${secrets.*}` tokens. The runner substitutes them before it
evaluates. Like `eval` and `parseJson`, the generic substitution keeps a `var` entry as authored.
That holds on both substitution paths. One is `_interp_step`, for an `assert` step.
The other is `_interp_asserts`, for `expect` and for an `if` or `interrupts` condition. The evaluator substitutes its own tokens instead. No
validation error can then quote a substituted value. An unbound token ends the assertion and names the token, as the `eval`
step does.

The `var` kind joins the read-once kinds (`_READ_ONCE_KINDS`).
A variable changes through a step alone. A tree re-read can never fix a failing entry of that kind.
The assertion poll ends at once instead of idling to the wait floor.

### What the reason shows

The `reason` names each unmet condition and the value that broke it. The `detail` names the variable and the conditions checked:

```text
var item: contains '"state":"ready"' not found; value starts '{"state":"pending","owner":…'
var item: json owner.id expected '42', found '17'
```

When the variable is secret, the reason names the unmet condition and quotes no value. A variable is secret when the run has marked it so. The mark lives in the per-scenario
`secret_vars` set of [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations.md).
An `eval` or `parseJson` step marks what it writes when an input traces back to a secret.

The `eval` and `parseJson` steps go further and quote no value at all. Masking cannot cover this case. The mask replaces a whole registered value.
An excerpt or a path value is merely part of one.

A response body can hold a secret too. An authenticated call often returns a token or personal data.
The `http` step flags its `saveBody` variable as unquotable when its request used a secret.
That means a `${secrets.*}` token or a secret variable in the request. The Uniform Resource Locator
(URL), the headers, and the body all count. A `var` reason quotes no value from a flagged variable.
A flagged variable in a request counts as a secret too.
The flag then follows a login token into the next `http` call. The flag passes from one `http` step to another and to nothing else. A token pulled
out with `parseJson` carries no flag. A reason can still quote the body of a call that sends it. A later `http`
step that writes the same name without a secret clears the flag.

The flag stays apart from `secret_vars` on purpose. A `secret_vars` entry spreads to later steps.
A `parseJson` or `eval` step that reads one registers each value it writes as a secret. A short field
such as `1` or `true` would then mask every matching substring in later reports. The flag has no
such reach. It governs the `var` reason alone, and values pulled from the body keep their usual
treatment. Today `saveBody` sets no mark at all. No report has quoted a saved body before this item.

The excerpt has a fixed length cap and ends in an ellipsis when cut. The cap keeps a large response body out of `result.json` and the reports.

The evaluator receives the scenario's variables as a resolved value. They ride on the per-run
evaluation context, as `clipboard` does
([BE-0250](../BE-0250-assertions-package-eval-context/BE-0250-assertions-package-eval-context.md)).
No new parameter threads through the runner. The set of secret variable names rides on the same
context.

### A list of statuses on the `http` step

`status` takes one integer or a non-empty list of integers. The step passes when the response status
equals any listed value:

```yaml
- http: { method: POST, url: "${secrets.API}/users", body: "{...}", status: [200, 409] }
```

With `timeout` ([BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md)), the repeat ends
at the first response whose status is in the list. At the deadline the step reports the last status it
saw and the list it expected. An empty list is a scenario load error. So is a status outside 100 to 599, in a list or as a single
integer. A single integer in that range keeps its meaning. A scenario that newly stops loading
named a status no server returns, so it could never pass before.

### Why a separate kind

The existing kinds read a UI element, a page's traffic, or the device's pasteboard. Their names and
fields assume that source. Letting `value` read a variable would give one name two meanings. A new
`var` kind keeps the source of each kind plain from its key.

### Work breakdown

Each unit ends in a testable state, in this order:

1. The `VarMatch` model and the `var` key on the assertion.
   Also the load-time checks and the `_READ_ONCE_KINDS` entry.
2. The evaluator: variables on the evaluation context and token substitution.
   Also a `var` entry kept as authored on both substitution paths.
   Also each condition, `normalize`, and a reason that omits a secret variable's value.
   Also the cap on the excerpt's length.
3. The `status` list on the `http` step, with the `timeout` wait.
   Also the unquotable flag on a `saveBody` variable from a request that used a secret.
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
would reuse the condition vocabulary of this item. Decide it once the `http` step's exchange reaches
the evidence.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] `VarMatch` model, `var` key, load-time validation, and `_READ_ONCE_KINDS`
- [ ] Evaluator: variables, tokens, and conditions; a reason without secret values and the excerpt cap
- [ ] `status` list on the `http` step, the `timeout` wait, and the `saveBody` flag
- [ ] Documentation in both languages, with the `eval` migration example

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
