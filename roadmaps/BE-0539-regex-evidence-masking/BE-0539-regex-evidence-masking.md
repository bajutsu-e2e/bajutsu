**English** · [日本語](BE-0539-regex-evidence-masking-ja.md)

# BE-0539 — Mask evidence with user-defined regular expressions

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0539](BE-0539-regex-evidence-masking.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0539") |
| Implementing PR | [#2702](https://github.com/bajutsu-e2e/bajutsu/pull/2702) |
| Topic | Security hardening |
| Related | [BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables.md), [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md), [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md), [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md), [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md), [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md), [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md) |
<!-- /BE-METADATA -->

## Introduction

Bajutsu masks a secret in evidence when it knows the secret's name, value, or credential shape. It
cannot mask personal data, whose identity is its shape. An email address, a phone number, and a
member number are examples. This item adds a `redact.patterns` list. Each entry holds a name, a
regular expression, and a literal replacement. The run-directory sink applies every entry to the text
it writes. The run's manifest records how often each entry matched, never what it matched.

The rules use RE2 semantics, which match in linear time. A rule cannot make a run's duration
unpredictable. The rules stay deterministic and out of the verdict path.

## Motivation

Staging data often holds names, email addresses, and phone numbers that resemble real ones. Those
values land in plaintext in these artifacts:

- the bodies in `network.json`
- the labels in `elements.json`
- the `reason` of a step that did not pass
- the logs of the `hooks` commands

Evidence also leaves the machine that runs continuous integration (CI). It goes to an evidence store
([BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md)). It goes into a pull request
comment ([BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md)). It
also goes into an exported `.zip`. Some organizations forbid unmasked personal data outside their
network. Such an organization has no way today to meet that policy for evidence.

Every existing mechanism keys on something known in advance. None can express "anything shaped like
an email address".

| Mechanism | What it keys on | What it misses |
|---|---|---|
| `redact.fields` | A JSON key name | An address inside a chat message or an error string |
| `${secrets.*}` ([BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables.md)) | A value the run knows | Any value the run never received |
| Credential-shape backstop ([BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md)) | A fixed set of token shapes | Every other shape |

Processing the evidence after export does not help either. By then, the run directory, the store, and
the pull request comment already hold the plaintext.

**What a reader can check after it ships.** Run a scenario against a config that declares an email
rule. Then search the run directory for a known address. The search finds nothing in these files:

- `network.json` and `elements.json`
- `report.html`
- the `hooks` logs

The search excludes `scenario.yaml` and opaque media (screenshots, video). The other limits under
*What this does not guarantee* apply too. `manifest.json` reports how
often the email rule matched, and that number is greater than zero.

## Detailed design

### The rule

```yaml
evidence:
  redact:
    patterns:
      - name: email
        regex: '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
        replace: '[masked:email]'
      - name: phone
        regex: '0\d{1,4}-\d{1,4}-\d{3,4}'
```

Each entry has three keys:

- `name` identifies the rule in errors and in the manifest. Names are unique within the merged list.
- `regex` is an RE2 expression. The pass splits every input on `\n` and matches each line. No rule
  spans lines.
- `replace` is a literal. It defaults to `[masked:<name>]`. It never expands group references,
  because a template could write the matched text back out.

`patterns` merges by name across config layers. A target entry can reuse a `defaults` name. It must
then carry the same `regex` and `replace`, and the merge keeps one copy.

A different definition stops the load with an error that names the rule. A target can then add a
rule. It can never weaken a team-wide one, which matches the other `redact` lists.

The other `redact` lists are plain string unions. They appear in `_UNION_LISTS` in
`bajutsu/common/config/schema/_merge.py`. Adding `patterns` to `_UNION_LISTS` would not give the
keyed merge.

`_NO_NULL` also protects the other lists, so a target can add but never wipe. `patterns` gets the
same protection:

- An empty `patterns` in a target leaves the inherited rules in place.
- A null `patterns` stops the load, because `("evidence", "redact", "patterns")` joins `_NO_NULL`.
  The merge raises an error on that path instead of falling back to the inherited rules.

Run-level artifacts use a union across targets, `_union_redact`. It lives in
`bajutsu/common/runner/pipeline.py`
([BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md)).
Two targets might declare one name with a different `regex` or `replace`. The run then stops before any device
work and names both targets.

`FileSink` writes per-lease evidence, such as `elements.json` and the device log. It uses the
lease's own target config. A rule that one target declares does not reach another target's lease.

A scenario-level `patterns` is out of scope. Scenario `redact` reaches no `Redactor` today, so the
merge covers config alone. `Scenario.redact` shares the `Redact` model. The new field would pass
validation there and mask nothing. The scenario loader refuses `redact.patterns` with an error that
names the file.

A rule is opt-in. Bajutsu ships no default pattern. A default email rule would rewrite an address
that debugging needs. A locale-specific phone rule would be wrong elsewhere. The cookbook carries
ready-to-copy recipes instead.

### Load-time validation and linear time

The config loader compiles each rule. On a malformed expression, the load stops with an error that
names the rule.

The loader also refuses constructs that RE2 cannot match in linear time. Backreferences and
lookarounds are such constructs. Python's `re` module has no matching timeout. A pattern such as
`(a+)+$` could stall the sink on an adversarial string. Compiling with RE2 closes that case at load
time instead of during a run.

The loader refuses an expression that matches the empty string. Such a rule would insert the
replacement between every character. The load-time check catches a pattern that matches "". It cannot
see a zero-length match that depends on position, such as one from `\b`. Substitution skips any
zero-length match at runtime, and that skip is the actual guarantee.

Unit 1 confirms the new dependency. A `google-re2` wheel must exist for each platform that CI and
supported developer machines use. *Alternatives considered* records the other option.

### Where a rule applies

A rule runs inside the run-directory sink
([BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md)). A writer
that already holds the run's redactor needs no opt-in. Two construction sites in `pipeline.py` hold
no rules today:

| Site | What it builds today | What it writes |
|---|---|---|
| `bajutsu/common/runner/pipeline.py` | `RunArtifactWriter(run_dir, Redactor(None, values=secret_values))` | The run-level artifacts |
| `result_redactor` in `pipeline.py` | A `Redactor` without the rules | `<sid>/result.json`, with step `reason` and `detail` |

The run-level artifacts include `manifest.json`, `junit.xml`, and `report.html`. They also include
`scenario.yaml` and `ctrf.json`. Unit 3 passes the rules to both sites. Each of the sink's paths
applies the pass where the artifact stays valid.

The `write_report` fallback in `bajutsu/common/report/html.py` also builds `Redactor(None)`. The
offline re-render (`rebake`) reaches it, and that path holds no config. The re-render reads the
stored manifest, whose string leaves the pass already masked. It also reads `scenario.yaml`, which
the pass never touches. *What this does not guarantee* names that limit.

`report.html` and `junit.xml` reach the sink today through `write_text`, already rendered. Their pass
runs on every render input, before `html_report` and `junit_xml` render it:

- the results, definitions, sources, and source file names
- `description` and `source_name`
- the strings of each not-applicable record, including its `reason`
- the notices, `hooks` phases, and per-target build lines from the run's provenance

The free-text pattern pass skips these two files, as it skips `scenario.yaml`. It also skips the
crawl's repro files, `crashes/*.yaml` and `flows/*.yaml`. They reach the sink through `write_text`
as well. A masked typed value or label would stop a repro from replaying the crawl.

The crawl's `screenmap.html` gets the same treatment as `report.html`. Its pass runs on the render
inputs and skips each screen fingerprint. A masked fingerprint would break the page's link to
`screens/<fingerprint>.png`.

**Structured artifacts.** These are the following:

- `network.json`, `elements.json`, and `appTrace.json`
- the screen map and the variable record
- the render inputs of `report.html` and `junit.xml`

The rule runs over each string leaf before serialization or templating. A regex never sees the
quotes, braces, or markup around a leaf, so a rule cannot break the artifact. A leaf can hold a
document of its own, such as a JSON request body. A rule that spans that body's quotes can leave
the body unparseable. The cookbook recipes exclude `"`, `&`, and `=` for that reason. Jinja escapes `replace`.
A rule cannot match into markup or inline script. Header values, bodies, element labels, and element
values are string leaves. So are the `reason` and `detail` fields of a step.

The pattern pass runs last on each input. The secret-value pass and the credential-shape backstop
run on that input first. A rule that rewrites part of a token first breaks the token's shape. The
backstop then misses that token, and its other characters reach the artifact. On a string leaf, the
backstop runs on the leaf itself. The sink's own backstop sees the serialized text too late.

The pass skips the strings that Bajutsu reads back to find, join, or replay a run:

- every JSON key
- the run id, step ids, and artifact names and paths
- device names, target names, hashes, and coordinates
- statuses, kinds, and timestamps
- versions and build numbers
- run-history labels and visual baseline names
- crawl screen fingerprints and element traits
- scenario names, which a re-render and the `serve` history match by value

A unit test checks that a `serve` import, `approve`, and `flakiness` still read a masked run.

`mask_derived_text` already keeps its own pass off artifact paths and device names. Without the
skip, a member-number rule such as `\b\d{8}\b` would rewrite the run id. A run id such as
`20261201-093000` starts with eight digits. A `serve` import of that run then fails, because the
manifest names a different run.

`redact_exchange` and `redact_elements` scrub a fixed set of fields today. The pass reaches every
string leaf of an exchange and an element instead. It skips an element's `identifier` and `traits`. The pass
also reaches an exchange's `path`, which neither function scrubs now. `bajutsu coverage` reads each
`identifier` in `elements.json` and rebuilds screen fingerprints from them. A masked one
would make a visited screen miss the crawl's map.

`appTrace.json` is a JSON document that the free-text path scrubs today. Unit 3 routes it through the
structured path. An external recorder writes the file into a path that the sink reserved. The sink
needs a structured counterpart to `scrub_reserved`, which reads the file back and parses it. A file
that does not parse goes to the free-text path rather than shipping unmasked. The sink drops a file
that it cannot read, as `scrub_reserved` does today.

`crawl --continue` and `--resume-src` replay the actions in a crawl's screen map. The pass skips each
action's `target`, `label`, `value`, and `fields` in that map. A masked selector would not resolve on
the device. `_replay_value` re-derives a stand-in value for the `[REDACTED]` placeholder and no other. The
pass still reaches the map's other string leaves, except the screen fingerprints. The existing `redact` rules keep applying to
the skipped fields as they do today.

**Free-text artifacts.** These are the `hooks` logs and the device log. The rule runs over the text
where the credential-shape backstop runs. No run-directory writer streams line by line today. The
sink copies each `hooks` log whole with `write_text`. It scrubs the device log whole through
`reserve` and `scrub_reserved`. The pass splits that input on `\n` and matches each line, as for
string leaves. Otherwise RE2 `\s` and negated classes would match a newline.

Under `serve`, the worker also writes `console.log` into the run directory. It holds what the run
printed, including step `reason` text. Its writer holds no rules today. The run applies the pass to
the app text it prints, before it formats each line. It never applies the pass to a whole line.
`serve` reads the run id from the final `PASS` or `FAIL` line, through `_RUN_ID_RE`. The
`bajutsu_run` Model Context Protocol (MCP) tool reads the manifest path from that line. A rule such as `\b\d{8}\b` would
otherwise rewrite the run id inside it.

Two more consumers read a failing scenario's `failure` text outside the run directory. The
run-completion webhook posts it for each scenario that did not pass
([BE-0099](../BE-0099-webhook-run-notifications/BE-0099-webhook-run-notifications.md)). Inside
a CI job, `github_actions.emit` appends it to the job summary file. The run applies the pass to that
text before `notify.emit` and `github_actions.emit` read it.

**Opaque bytes.** No rule applies to screenshots or video. This item states that limit, as
[BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md)
does. Selector masking covers pixels
([BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions.md)).

The `scenario.yaml` snapshot is exempt. It records the author's own checked-in input. A replacement
inside it would stop the snapshot from replaying what ran. *What this does not guarantee* lists this
exemption.

### The AI authoring paths

The rules live on `Redact`, so every `Redactor(eff.redact)` picks them up. The AI paths build one
through `_ai_redactor` in `bajutsu/cli/_shared.py`. The rules mask the text that goes to the model.
They never change the text of an authored step.

A selector on a masked label could not resolve on the device. For that reason the AI paths ignore
`replace`. They number the placeholders instead, one per distinct value. The form is
`[masked:email#1]` for the first address.

Bajutsu keeps a table from each placeholder to its value in memory. Before it runs or writes a step
from the model, it puts the real value back. The table never reaches evidence or the model.

`_text` in `bajutsu/crawl/repro.py` and the capture path in `bajutsu/record/capture.py` write step
text. Neither applies the pattern pass. An authored scenario holds real values, as one that a person
writes does. Matches on these paths do not enter the manifest count.

### The count, never the value

One run builds separate `Redactor` instances:

- the run's own, and one per lease
- the `hooks` writer and the report writer
- the per-scenario file sink
- the `with_values` clones

Each run creates one counter object, guarded by a lock. `bajutsu/run/cli.py` creates it before the
`hooks` setup in that file builds its writer. That file then hands the counter to every site that
builds a `Redactor` for the run. `device_pool` is one such site, since it builds each lease's
`FileSink`. Each dispatch path is another. The single-engine path enters
`run_and_report`. So does `_fail_before_scenarios`, which reports a run whose `beforeRun` did not pass.
The other two paths enter `run_matrix_and_report` and `report_run_matrix`. The shallow
copy in `with_values` shares the counter. The counter holds one count per rule.

`manifest.json` gains a `redactionRules` object that maps each rule name to its count. Today
`write_report` writes `manifest.json` first, then `report.html`, `junit.xml`, and `ctrf.json`. That
first write stays. A run whose rendering raises an error still leaves a manifest behind.

The first write already carries `redactionRules` with the counts so far. Such a manifest still lists
every loaded rule. After the other three files, the sink rewrites the manifest with the final counts.
The rewrite reuses the already redacted body, so no match counts twice.
Both writes insert `redactionRules` after the body passes through the redactor. No rule can rewrite
a count. The count covers every artifact that the run's sink writes, including the manifest
itself. It leaves out matches in printed output.

The manifest never records a matched string, an offset, or the artifact that held it. A rule with no
match appears with `0`. A reader can then tell "the rule ran and found nothing" from "the run never
loaded the rule". A run might expect no personal data yet show a non-zero count. The reader should
then check for a rule that is too broad, or for unexpected data in the evidence.

### Encoded forms

A rule matches the text as the artifact holds it, after JSON decoding. It does not try the encoded
forms of a match: percent-encoding, HTML escaping, or base64. A `${secrets.*}` value differs
([BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md)). A
secret has one known value, so Bajutsu can list its encodings.

A regex has unbounded matches. Handling them would mean decoding every string and encoding it
again. Those steps would change bytes that no rule touched. An address such as `a%40example.com` in a request Uniform
Resource Locator (URL) survives. The cookbook recipe for an email inside a URL names this residue. It
also shows a second rule written against the percent-encoded form.

### What this does not guarantee

- **Pixels.** A screenshot or video still shows whatever the screen shows.
- **A shape without a rule.** A format that no rule covers passes through.
- **Encoded matches.** See *Encoded forms*.
- **The scenario snapshot.** A literal in the author's own scenario source stays in `scenario.yaml`. An offline
  re-render copies that literal into the new `report.html`.
- **Authored scenarios and model images.** An authored step keeps its real value. A screenshot that
  goes to the model carries no mask.
- **Triage suggestions.** `triage` reads evidence that the pass already masked. Its suggestion can
  carry a placeholder that no table resolves.
- **Crawl actions.** A screen-map action keeps its real `target`, `label`, `value`, and `fields`.
  The crawl's `crashes/*.yaml` and `flows/*.yaml` keep the real values too.
- **Element identifiers.** An `identifier` keeps its real value, because `coverage` reads it back.
- **Bajutsu's own strings.** The strings that the pass skips keep their real values. An address
  inside a scenario name stays, for example.
- **Endpoint coverage.** `bajutsu coverage --runs` reads the stored `network.json`. It matches
  each `request` matcher against that file. A matcher that names a masked part reads as unobserved.
- **Over-masking.** A broad rule hides text that debugging needs. The manifest count signals a rule
  that matches more often than intended.

### Prime directives preserved

| Directive | How this item keeps it |
|---|---|
| No Large Language Model (LLM) on the verdict path | A rule is a regular expression with no model call. It changes the written evidence, never the pass/fail result of a step or a run. |
| Determinism first | RE2 matches in time linear in the input. A rule adds no wait, retry, or unbounded cost. |
| App-agnostic | The rules live in config. No driver or runner code names an email address or a country's phone format. |

### Work breakdown (`MECE`)

1. **Rule model and load-time validation.**
   - Add `RedactPattern` and `Redact.patterns`.
   - Add the RE2 dependency after confirming a wheel for each supported platform.
   - Refuse duplicate names and empty matches.
   - Add the keyed merge. Identical entries of one name collapse into one. A different `regex` or
     `replace` under a `defaults` name stops the load and names the rule. Test that case.
   - Keep `patterns` out of `_UNION_LISTS`. Add `("evidence", "redact", "patterns")` to `_NO_NULL`.
     An empty `patterns` in a target then keeps the inherited rules. A null one stops the load.
   - In `_union_redact`, check each name for a different `regex` or `replace`. On a conflict, stop
     the run before any device work. Name both targets.
   - Refuse `redact.patterns` in a scenario at load. `Scenario.redact` shares the `Redact` model.
2. **The pattern pass in the `Redactor`.**
   - Add the entry points for string leaves and free text.
   - Split on `\n`, match line by line, and skip zero-length matches.
   - Add the counter object with its lock. Every `Redactor` shares it, including `with_values`
     clones.
   - Count `patterns` in `Redactor.active`. Today `redact_structure` returns its input unchanged
     when `active` is false. A config with rules and no secret value would then mask nothing.
   - Run the pass over every string leaf of an exchange and an element. Include `path`. Skip an
     element's `identifier`, and test that `coverage --crawl` still matches a visited screen.
   - Run the pass after the secret-value pass and the credential-shape backstop on the same input.
   - Skip the strings that Bajutsu reads back, as *Where a rule applies* lists them. Test that a
     `serve` import, `approve`, and `flakiness` still read the run.
3. **Wire the sink and the manifest.**
   - Apply the pass at the sink's structured and text paths. Exempt the snapshot and the crawl's
     repro files.
   - Apply the pass to every render input that *Where a rule applies* lists, `screenmap.html`
     included. Keep the free-text
     pattern pass off the rendered output.
   - Route `appTrace.json` through the structured path. Add the read-back counterpart to
     `scrub_reserved`, with its free-text fallback.
   - Give both construction sites in `pipeline.py` a `Redact` that holds the run's union `patterns`
     alone. Leave out `fields`, `labels`, and `headers`. The full `_union_redact(...)` config would
     mask the entries' own schema keys
     ([BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md)). The
     `result_redactor` comment in `pipeline.py` explains why.
   - Create the shared counter once per run in `bajutsu/run/cli.py`, before the `hooks` writer. Pass it
     to every `Redactor`, including that writer and `FileSink`.
   - Apply the pass to the app text in the run's printed output, never to a whole line. Test that
     `serve` still reads the run id from the verdict line.
   - Apply the pass to each result's `failure` text before the webhook and the CI job summary read
     it.
   - Keep the first write of `manifest.json`, with `redactionRules` from the counts so far. Rewrite
     the manifest after `report.html`, `junit.xml`, and `ctrf.json` with the final counts. Redact the
     body before inserting `redactionRules`.
   - On the AI paths, number the placeholders and restore real values in the steps from the model.
     Keep the pattern pass off the step text that `record` and the crawl repro write. Test both.
   - Skip the screen map's action `target`, `label`, `value`, and `fields`. Test a `--continue`
     replay.
4. **The end-to-end proof.**
   - Add a test that seeds one address into every artifact in the run directory.
   - Exclude `scenario.yaml` and opaque media (screenshots, video).
   - Search the run directory for the address.
   - Revert the pass and confirm that the test does not pass. The test must never pass on a run
     without masking.
5. **Documentation.** Update `docs/evidence.md`, `docs/configuration.md`, and the cookbook recipes.
   Update their `docs/ja/` mirrors and the module list in `docs/architecture.md`.

## Alternatives considered

| Alternative | Why not |
|---|---|
| List the JSON keys in `redact.fields` | It cannot reach free text, or data whose keys the author does not control. |
| Declare each value in `${secrets.*}` | It works for a value known before the run. It cannot cover a value that the app generates. |
| Process the evidence after export | The run directory, the store, and the pull request comment already hold the plaintext. |
| Python's `re` with a restricted syntax or a timeout | `re` has no timeout. A syntax allowlist on its private parser would break across Python versions. RE2 gives the guarantee for one native dependency, which unit 1 confirms. |
| Built-in email and phone rules, on by default | The rules would mask too much for some teams and too little in other locales. Cookbook recipes give the benefit without the surprise. |
| Mask the scenario snapshot too | The snapshot would stop replaying what ran. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design*, one box per unit of work. The log records what changed and when, oldest first.
> Each log entry links its pull requests.

- [x] Rule model and load-time validation
- [x] The pattern pass in the `Redactor`
- [x] Wire the sink and the manifest
- [x] The end-to-end proof
- [x] Documentation

Log:

- [#2702](https://github.com/bajutsu-e2e/bajutsu/pull/2702), 2026-12-01: All five units landed. `redact.patterns` loads with RE2 checks and runs at the sink.
  Its counts reach `manifest.json`, at `schemaVersion` 23. Three points differ from the design above.
  The crawl's screen map also keeps its operation descriptions and keys. `--continue` matches on
  them. The manifest keeps `sourceName`, which the webhook reads back. The load refuses an empty
  `replace`, since a screen fingerprint reads whether a field holds a value.

## References

| Item | Relation to this item |
|---|---|
| [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md) | The run-directory sink and the credential-shape backstop that this item extends |
| [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md) | Encode-aware masking of a known secret value |
| [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md) | Default header masking, the precedent for an explicit opt-out |
| [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions.md) | Selector-based masking for pixels |
| [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md) | One route by which evidence leaves the CI machine |
| [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md) | Another such route |
