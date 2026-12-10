**English** · [日本語](BE-0534-http-step-body-wait-ja.md)

# BE-0534 — Wait on the http step's response body and fail fast on a terminal state

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0534](BE-0534-http-step-body-wait.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0534") |
| Implementing PR | [#2742](https://github.com/bajutsu-e2e/bajutsu/pull/2742) |
| Topic | Scenario authoring features |
| Related | [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md), [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md), [BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests.md), [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md) |
<!-- /BE-METADATA -->

## Introduction

The `http` step can wait for a status ([BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md)).
This item lets the wait read the response body and stop at once on a terminal error state. It also
gives the step its own repeat interval and a per-request time limit. A scenario can then wait for an
asynchronous job and report which condition stopped the wait.

## Motivation

A service often starts work and answers later. The start call returns 202 with a job id. A status
call then returns 200 on every poll. A single field in the body changes from `running` to `done`.
The status wait of [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) cannot see that change, because the status never moves.

The step has three limits:

- **No body condition.** The step cannot wait for `state` to become `done`.
- **No early exit.** Even a wait on the body would keep polling a job that reached `failed` until
  `timeout` runs out. The run wastes minutes of continuous integration (CI) time, and the report
  names the deadline alone, never the job state.
- **Fixed timing.** The step repeats once a second, which can hit a rate limit. One request may take
  at most 30 seconds. An Application Programming Interface (API) can need longer, as with a report
  or a model call. The step cannot call such an API, even without `timeout`.

We can tell the change arrived in three ways. A scenario that waits for `state: done` passes. A job
that reaches `failed` stops the step within one interval. The report then names the last status and
the condition that held. An API that answers in 90 seconds succeeds once the scenario sets a longer
`requestTimeout`.

## Detailed design

### The new fields

```yaml
- http:
    url: "${secrets.API}/jobs/${vars.job_id}"
    status: 200
    until:  { json: { path: state, equals: done } }
    failOn: { json: { path: state, in: [failed, cancelled] } }
    timeout: 600          # the whole wait, in seconds (BE-0515)
    interval: 10          # seconds between attempts
    requestTimeout: 120   # seconds one request may take
    saveBody: job
```

| Field | Meaning | Default | Range |
|---|---|---|---|
| `until` | A body condition that must hold for success | none | see below |
| `failOn` | A body condition that stops the step at once | none | see below |
| `interval` | Pause between attempts, in seconds | 1 | 0.5 to 60 |
| `requestTimeout` | Time one request may take, in seconds | 30 | 1 to 300 |

A value outside a range is a scenario load error.

### The condition

`until` and `failOn` take the same shape. A condition holds one key, and one key alone:

| Key | Holds when |
|---|---|
| `bodyMatches` | The regular expression finds a match in the body text |
| `json` | The value at `path` satisfies one operator: `equals`, `in`, or `matches` |

The `json` key reads the body as JavaScript Object Notation (JSON). Its `path` follows the grammar of
the `parseJson` step ([BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md)). The
grammar covers object keys and zero-based `[n]` indexes. A substituted value fills one segment of a
`path` and cannot carry `.`, `[`, or `]`, as in `parseJson`.

The step compares the text of the value, in the form `parseJson` would store. A string keeps its
text. Any other value becomes compact JSON text, so the number 3 matches `equals: 3` in a scenario.
The `in` operator takes a list of such texts. A scalar operand in the scenario becomes text the same way. This covers a number and the
literals `true`, `false`, and `null`. So `equals: true` matches the JSON value true. The
`matches` operator searches the text with a regular expression.

A malformed `path` is a scenario load error. The `parseJson` step checks the same grammar when it
runs. This item checks it at load. The load check reads each `${...}` token as one segment,
so `items[${vars.i}]` still loads. A regular expression that does not compile is a load error too.
Both checks keep a typo from turning off `failOn` unnoticed. The compile check skips a pattern that holds
a `${...}` token. The step compiles that pattern after substitution. A body that is not JSON means a
`json` condition does not hold. A well-formed path that does not resolve in the body means the
same. A gateway that answers 502 with an HTML page during a deploy leads to the next attempt. A
`json` condition never stops the step on such a page.

A `bodyMatches` condition reads whatever text arrives. A pattern as loose as `failed` can match a
gateway's error page and stop the step. A `failOn` that uses `bodyMatches` needs a pattern that the
service's own body alone can match.

A condition reads a body of at most 1,048,576 characters, the input cap of `parseJson`. A longer
body counts as a miss for both conditions. The wait goes to the next attempt, as for a body that is
not JSON. The deadline report names the cap when the last body exceeded it. The cap covers `bodyMatches`
too, so it limits the text each attempt matches. A step with neither `until` nor `failOn` has no such
cap.

Operands accept `${vars.*}` and `${secrets.*}`, like other step fields. Substitution needs one rule
of its own. The runner rebuilds each step from its substituted fields and validates the result
again. A condition check at that point would quote the substituted value in its error, a secret
included. For that reason the runner keeps the authored condition, as it does for `parseJson`. The
step substitutes and checks the condition itself, as `parseJson` does. A token with no bound value
stops the step. A malformed substituted `path` or regular expression stops it too. The message names
the token or the field, and quotes no value.

The step escapes each value it substitutes into a `bodyMatches` or `matches` pattern. The value then
matches as literal text. A value that came from a response thus cannot change what the pattern
matches. A scenario cannot pass a pattern through a variable.

### Order of checks on each response

| Order | Check | Result |
|---|---|---|
| 1 | `failOn` holds | The step stops at once, whatever the status is. |
| 2 | The success condition holds | `saveBody` stores this body and the step ends. |
| 3 | Neither | The step pauses for `interval` and tries again. |

The success condition has two parts. The status equals `status` when the step sets `status`. The
body satisfies `until` when the step sets `until`. In check 3, the pause shrinks to the time left
when that time is shorter than `interval`.

The rules for the fields follow:

- `timeout` requires `status` or `until`. This replaces the [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) rule that `timeout` without
  `status` is a load error. Work unit 1 thus rewrites that check in `http_request.py`. Work unit 5
  corrects the old rule where `docs/scenarios.md`, `docs/dsl-grammar.md`, and their `docs/ja/`
  mirrors state it.
- `until`, `failOn`, and `interval` require `timeout`.
- The repeat needs the `GET` or `HEAD` method, since another method can create data twice.
- `until` and `failOn` need the `GET` method, since a `HEAD` response carries no body to read.
- `requestTimeout` has no such rule and applies to every method.
- A child of a `parallel` step
  ([BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests.md)) that sets
  `requestTimeout` is a load error. The 30-second limit that [BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests.md) states for each child thus
  stays. Whichever item lands second adds this check, and reuses the daemon-thread send of the first.

### Time limits

Inside a wait, each request gets the smaller of `requestTimeout` and the time left. A request that
uses its whole share leads to the next attempt, as in [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md). A request that errors sooner stops the
step. Outside a wait, a request that exceeds `requestTimeout` stops the step and names the limit.

Each request runs on a worker thread, and the step waits for the result in short slices. The step
thus enforces `requestTimeout` as a limit on the whole request. Today's 30-second limit, by
contrast, applies to each socket operation alone. A server that sends its answer in small pieces can thus
hold one request far longer.

Each slice checks for cancellation
([BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md)). The pause between
attempts takes `interval` in the same slices, like the `sleep` step. A cancelled run leaves the step
within one slice, even with a request in flight. The run can then write its report in time. [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md)
gives a cancelled run a grace window, 90 seconds by default. Today a step without `timeout` gets no
cancel source. We pass the clock and the cancel source from the run loop to every `http` step. A
single request then obeys cancellation too.

The step does not wait for a request it leaves. The worker is a daemon thread, and its socket timeout
is the share of time the request got. The worker reads the body in pieces and closes the connection
once that share has passed. The step discards the result. A server may still finish the work a `POST`
asked for.

A wait holds one request at a time. The next attempt starts after the thread of the last one ends.
Meanwhile the step keeps checking the deadline and cancellation. A step thus leaves at most one thread
behind.

An API that needs more than five minutes for one response should start a job instead. The scenario
then polls the job.

### The stop report

A wait that stops names the cause:

| Cause | The report holds |
|---|---|
| `failOn` held | The attempt number, the last status, and the `failOn` condition as authored |
| The deadline passed | The last status, the attempt count, and why the last body missed `until` |

The reasons for a missed `until` are these:

- The body was not JSON.
- The body lacked the path.
- The path held another value.
- The `bodyMatches` pattern found no match.
- The body exceeded the cap.

The report quotes no response body.
[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md) records the
exchange of each `http` step in `network.json` and shows it on the step's row. That item keeps the
body out of the step's reason text. A reason travels through more writers than an exchange does.
This item follows that decision. A reader opens the exchange to see the job state. The attempt count
is the `attempts` field of [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md), so both items share one counter. The report thus needs [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md)
first.

### Prime directives

| Directive | How the design keeps it |
|---|---|
| No model on the verdict path | Conditions use a regular expression, a path read, and an equality or membership test |
| Determinism | Every wait ends on a condition, a terminal state, or the required `timeout` |
| App-agnostic | The scenario names the address, the path, and the values, and the runner stays unchanged |

### Work breakdown

| # | Work | Main files | Done when | Depends on |
|---|---|---|---|---|
| 1 | Add the condition model, the four fields, and their load checks | `http_request.py`, `substitution.py`, and the path parser moved from `handlers/parse_json.py` into `bajutsu/common/scenario/` | A scenario that breaks a rule or a range stops loading, one with `until` and `timeout` but no `status` loads, and `parseJson` and `http` share one path parser | none |
| 2 | Evaluate conditions, `interval`, and `requestTimeout` in the wait | `handlers/http.py`, `loop/_functions.py` | Tests with a stub server and a fake clock cover each rule, the body cap, escaping, the `parallel` child check, and the total request limit, and a cancel during a request or a pause ends the step at once, with or without `timeout` | 1 |
| 3 | Build the stop report | `handlers/http.py` | A test shows that the report names the condition as authored and quotes no body | 2, [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md) |
| 4 | Check the schema output and the code generators | `bajutsu/codegen/` | `bajutsu schema` lists the fields, and each generator treats them like `timeout` | 1 |
| 5 | Update the documents in both languages | `docs/scenarios.md`, `docs/dsl-grammar.md`, `docs/architecture.md`, and the `docs/ja/` mirrors | The three pages describe the fields, ranges, and cancellation behavior | 3 |

## Alternatives considered

| Alternative | Why we did not take it |
|---|---|
| Wait in a script that runs before the scenario | The condition and the result live outside the scenario, so the report cannot show them. |
| Put `http` and `sleep` steps side by side | A fixed pause breaks the determinism rule, and `sleep` stops at 30 seconds. |
| Put the wait in an assertion | A wait and a check have different jobs. [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) already made the wait part of the step. |
| Stop on a status list as well | The need behind this item is a body condition. A later item can add statuses to `failOn`. |
| Exponential backoff for `interval` | A fixed interval covers the stated need. We can add a backoff once a service shows the cost. |
| Repeat `POST` requests | A repeated `POST` can create data twice, so the rule from [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) stays. |
| Wait for the request in flight on cancel | A 300-second request outlasts the grace window, so the run ends with no report. |
| Cap `requestTimeout` inside the grace window | The cap would fall near 60 seconds, so an API that answers in 90 seconds stays out of reach. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Condition model, fields, and load checks
- [x] Body conditions, `interval`, and `requestTimeout` in the wait
- [x] Stop report
- [x] Schema output and code generators
- [x] Documents in both languages

Log:

- [#2742](https://github.com/bajutsu-e2e/bajutsu/pull/2742), 2026-12-03: Added `until`, `failOn`, `interval`, and `requestTimeout` to the `http` step with their load checks, the body conditions and the whole-request limit on a daemon-thread send that obeys cancellation, the stop report, and the documents in both languages. The JSON path parser was already shared ([BE-0541](../BE-0541-var-assertion-http-status-list/BE-0541-var-assertion-http-status-list.md)), and every generator already renders an `http` step as an unsupported-step comment, so units 1 and 4 only reused and pinned them.

## References

| Item | Why it matters here |
|---|---|
| [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md) | The origin of the `http` step |
| [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) | The status wait this item extends |
| [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md) | The path grammar and the stored text of a value |
| [BE-0451](../BE-0451-explicit-sleep-step/BE-0451-explicit-sleep-step.md) | The capped fixed pause this item avoids |
| [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md) | The cancellation the wait obeys |
| [BE-0522](../BE-0522-parallel-http-requests/BE-0522-parallel-http-requests.md) | The `parallel` step whose children take no `requestTimeout` |
| [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md) | The record of the response body this report relies on |
