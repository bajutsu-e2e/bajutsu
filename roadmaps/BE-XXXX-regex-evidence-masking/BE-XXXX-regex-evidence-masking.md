**English** · [日本語](BE-XXXX-regex-evidence-masking-ja.md)

# BE-XXXX — Mask evidence with user-defined regular expressions

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-regex-evidence-masking.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Security hardening |
| Related | [BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables.md), [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md), [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md), [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md), [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md), [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md), [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md) |
<!-- /BE-METADATA -->

## Introduction

Bajutsu masks a secret in evidence when it knows the secret's name, its value, or its credential shape. It
cannot mask personal data, whose identity is its shape: an email address, a phone number, a member
number. This item adds a `redact.patterns` list. Each entry is a named regular expression and a literal
replacement. The run-directory sink applies every entry to the text it writes, and the run's manifest
records how many times each entry fired, never what it matched.

The rules use RE2 semantics, which match in linear time. A rule therefore cannot make a run's duration
unpredictable, and the rules stay deterministic and out of the verdict path.

## Motivation

Staging data often holds names, email addresses, and phone numbers that resemble real ones. Those values
land in plaintext in several artifacts: the bodies in `network.json`, the labels in `elements.json`, the
`reason` of a failed step, and the hook logs. Evidence also leaves the CI machine. It goes to an
evidence store ([BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md)), into a pull
request comment ([BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md)),
and into an exported `.zip`. An organization whose policy forbids unmasked personal data outside its
network has no way today to satisfy that policy for evidence.

Every mechanism that exists keys on something known in advance. `redact.fields` names a JSON key, so it
misses an address inside a free-text chat message or an error string. `${secrets.*}`
([BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables.md)) masks a value the run was told
about. The credential-shape backstop ([BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md))
masks a fixed vocabulary of tokens. None of the three can express "anything shaped like an email
address". Processing the evidence after export does not help either, because the run directory, the
store, and the pull request comment already hold the plaintext by then.

**What a reader can check after it ships.** Run a scenario against a config that declares an email rule.
Searching the run directory for a known address then finds nothing in `network.json`,
`elements.json`, `report.html`, or the hook logs. The search excludes `scenario.yaml` and opaque media
(screenshots, video). `manifest.json` reports how many times the email rule
fired, and the number is greater than zero.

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

- `name` identifies the rule in errors and in the manifest. Names are unique within the merged list.
- `regex` is an RE2 expression. The pass splits every input on `\n` and matches each line, so no rule
  spans lines.
- `replace` is a literal. It defaults to `[masked:<name>]`. It never expands group references, because a
  template could write the matched text back out.
- `patterns` merges by name across config layers. A target entry replaces the `defaults` entry of the
  same name. Only that same-name replace is borrowed from `_merge_interrupts`. Its behavior of
  clearing the list on an empty override is not. The other `redact` lists are plain string unions
  (`_UNION_LISTS` in `bajutsu/common/config/schema/_merge.py`), so `patterns` is not simply added
  there. They are also protected by `_NO_NULL`, so a target can add but never wipe. An empty or null
  `patterns` in a target does not clear inherited rules, and `("evidence", "redact", "patterns")`
  joins `_NO_NULL`.
- The run-level artifacts use a cross-target union, `_union_redact` ([BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md), in
  `bajutsu/common/runner/pipeline.py`). When two targets declare the same name with different regexes, the run fails before any device work and
  names both targets.
- A scenario-level `patterns` is out of scope. Scenario `redact` reaches no `Redactor` today, so the
  merge covers config only.
- A rule is opt-in. Bajutsu ships no default pattern. A default email rule would rewrite an address that a
  debugging session needs, and a locale-specific phone rule would be wrong elsewhere. The cookbook
  carries ready-to-copy recipes instead.

### Load-time validation and linear time

The config loader compiles each rule and fails the load, naming the rule, on an invalid expression. It
also rejects a construct RE2 cannot match in linear time: a backreference or a lookaround. Python's
`re` module has no matching timeout, so a pattern such as `(a+)+$` could stall the sink on an adversarial
string. Compiling with RE2 closes that case at load time instead of during a run. An empty-matching
expression is rejected too, because it would insert the replacement between every character. That
check only catches a pattern that matches "". Substitution also skips any zero-length match at
runtime, such as one from `\b`, and that skip is the actual guarantee.

The dependency is a decision to confirm in unit 1: a `google-re2` wheel must exist for each platform CI
and the supported developer machines use. The alternative is recorded below.

### Where a rule applies

A rule runs inside the run-directory sink ([BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md)),
so no writer that already holds the run's redactor needs to opt in. The run-artifact writer for
`scenario.yaml`, `manifest.json`, `junit.xml`, `report.html`, and `ctrf.json` is built as
`RunArtifactWriter(run_dir, Redactor(None, values=secret_values))` in
`bajutsu/common/runner/pipeline.py`. The fallback in `write_report` (`bajutsu/common/report/html.py`)
is `Redactor(None)`. `result_redactor` in `pipeline.py` writes `<sid>/result.json`, which carries step
`reason` and `detail`. Those sites must receive the rules, as unit 3 says. The sink's three paths each
get the pass in the place that keeps the artifact valid.

`report.html` and `junit.xml` reach the sink today through `write_text`, already rendered. Their pass
therefore runs on the render inputs (results, definitions, sources) before `html_report` and
`junit_xml` render them. The free-text pattern pass skips these two names, as it skips `scenario.yaml`.

- **Structured artifacts** (`network.json`, `elements.json`, `appTrace.json`, the screen map, the
  variable record, and the `report.html` and `junit.xml` render inputs). The rule runs over each string leaf before
  serialization or templating. A regex never sees the surrounding quotes, braces, or markup, so a rule
  cannot break the document. Jinja escapes `replace`, so no rule can match into markup or inline
  script. Header values, bodies, element labels, element values, and step `reason` and `detail`
  fields are all string leaves. `appTrace.json` is a JSON document that the free-text path scrubs
  today, and unit 3 routes it through this path.
- **Free-text artifacts** (the hook logs, the device log). The rule runs over the text at the same point
  the credential-shape backstop runs. No run-directory writer streams per line today. The hook logs are
  copied whole with `write_text`, and the device log is scrubbed whole through `reserve` and
  `scrub_reserved`. The pass therefore splits the input on `\n` and matches each line, the same as for
  string leaves. RE2 `\s` and negated classes would otherwise match a newline.
- **Opaque bytes** (screenshots, video). No rule applies. The limit is stated rather than implied, as in
  [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md).
  Selector masking ([BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions.md))
  covers pixels.

The `scenario.yaml` snapshot is exempt. It records the author's own checked-in input, and a replacement
inside it would make the snapshot stop replaying what ran. The exemption is a named residue below.

### The count, never the value

A run builds many `Redactor` instances: the run's own, one per lease, the hook writer, the report
writer, the per-scenario file sink, and the `with_values` clones. A single run-scoped counter object,
guarded by a lock, is created once per run and passed into every `Redactor` the run constructs. The
shallow copy in `with_values` shares it. The counter holds one count per rule.

`manifest.json` gains a `redactionRules` object mapping each rule name to its count. Today
`write_report` writes `manifest.json` first, then `report.html`, `junit.xml`, and `ctrf.json`. The
manifest is now written last, after `report.html`, `junit.xml`, and `ctrf.json`. Its body is redacted
first, and `redactionRules` is then inserted from the final counts. The count therefore covers every
artifact, including the manifest itself.
The manifest never records a matched string, an offset, or the artifact that held it. A rule that fires
zero times appears with `0`, which lets a reader tell "the rule ran and found nothing" from "the rule was
never loaded". A non-zero count in a run that was expected to be clean is also the signal to check
whether a rule is too broad or whether unexpected data reached the evidence.

### Encoded forms

A rule matches the text as written in the artifact, after JSON decoding. It does not try the URL-encoded,
HTML-encoded, or base64 form of a match, unlike a `${secrets.*}` value
([BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md)).
A secret has one known value, so the encodings can be enumerated. A regex has unbounded matches, so
decoding every string, matching, and re-encoding the replacement cannot be done without changing bytes
the rule never touched. An address such as `a%40example.com` in a request URL therefore survives.
The cookbook recipe for a URL-borne email names that residue and shows a second rule written against
the percent-encoded form.

### What this does not guarantee

- **Pixels.** A screenshot or video still shows whatever the screen shows.
- **A shape nobody wrote a rule for.** A rule that omits a format passes that format.
- **Encoded matches.** See above.
- **The scenario snapshot.** A literal in the author's own scenario source stays in `scenario.yaml`.
- **Over-masking.** A broad rule hides text a debugging session needs. The manifest count is the signal
  that a rule fires more often than intended.

### Prime directives preserved

1. **No LLM on the verdict path.** A rule is a regular expression with no model call. It affects what is
   written to evidence, never a step's or a run's pass/fail result.
2. **Determinism first.** RE2 matches in time linear in the input, so a rule adds no wait, retry, or
   unbounded cost.
3. **App-agnostic.** The rules live in config. No driver or runner code names an email address or a
   country's phone format.

### Work breakdown (`MECE`)

1. **Rule model and load-time validation.** Add `RedactPattern` and `Redact.patterns`, the RE2
   dependency (after confirming a wheel for each supported platform), duplicate-name and
   empty-match rejection, and the keyed merge. The merge makes a target entry replace the `defaults`
   entry of the same name. Only that replace is borrowed from `_merge_interrupts`, not its
   empty-clears behavior. `patterns` stays out of `_UNION_LISTS`, and
   `("evidence", "redact", "patterns")` joins `_NO_NULL`, so an empty or null `patterns` in a target
   does not clear inherited rules. `_union_redact` fails the run before any device work, naming both targets, when it meets one name
   with different regexes. Scenario-level `patterns` stays out of scope.
2. **The pattern pass in the `Redactor`.** Add the string-leaf and free-text entry points, the
   split-on-`\n` per-line matching, the skip of zero-length matches, and the run-scoped, lock-guarded
   counter object that every `Redactor` shares, including `with_values` clones.
3. **Wire the sink and the manifest.** Apply the pass at the sink's structured and text paths, exempt the
   snapshot, apply the pass to the `report.html` and `junit.xml` render inputs before rendering, and
   keep the free-text pattern pass off their rendered output, and route `appTrace.json` through the structured path. Each run-artifact `Redactor(None, …)`
   construction site takes a `Redact` holding only the run's union `patterns`, not `fields`, `labels`,
   or `headers`. The full `_union_redact(...)` config would mask the entries' own schema keys
   ([BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md); see the
   `result_redactor` comment in `pipeline.py`). The sites are the `pipeline.py` `write_report` path,
   the `report/html.py` default, and `result_redactor`, which writes `<sid>/result.json`. Create the
   shared counter once per run and pass it to every `Redactor`. Write `manifest.json` last, after
   `report.html`, `junit.xml`, and `ctrf.json`. Redact its body first, then insert `redactionRules`
   from the final counts.
4. **The end-to-end proof.** Add a test that seeds one address into every artifact the run directory
   holds, excluding `scenario.yaml` and opaque media (screenshots, video), and searches the run
   directory. Revert the pass and confirm the test fails, so the test does not pass on a
   run that never masked.
5. **Documentation.** Update `docs/evidence.md`, `docs/configuration.md`, the cookbook recipes, and their
   `docs/ja/` mirrors, plus `docs/architecture.md`'s module list.

## Alternatives considered

- **List the JSON keys in `redact.fields`.** It does not reach free text or data whose keys the author
  does not control.
- **Declare each value in `${secrets.*}`.** It works for a value known before the run and cannot cover a
  value the app generates.
- **Post-process the evidence after export.** The run directory, the evidence store, and the pull
  request comment already hold the plaintext, so the exposure the item removes remains.
- **Python's `re` with a restricted syntax or a timeout.** `re` has no timeout, and a syntax allowlist
  built on its private parser would break across Python versions. RE2 gives the guarantee directly. The
  cost is one native dependency, which unit 1 confirms.
- **Built-in email and phone rules, on by default.** The rules would over-mask for some teams and
  under-mask in other locales. Recipes in the cookbook give the benefit without the surprise.
- **Mask the scenario snapshot too.** It would stop the snapshot from replaying what ran.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Rule model and load-time validation
- [ ] The pattern pass in the `Redactor`
- [ ] Wire the sink and the manifest
- [ ] The end-to-end proof
- [ ] Documentation

## References

- [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md): the run-directory sink and the credential-shape backstop this item extends.
- [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md): encode-aware masking of a known secret value.
- [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md): default header masking, the precedent for an explicit opt-out.
- [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions.md): selector-based masking for pixels.
- [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md) and [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md): the routes by which evidence leaves the CI machine.
