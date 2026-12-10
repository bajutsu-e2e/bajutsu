**English** · [日本語](BE-0532-web-app-version-provenance-ja.md)

# BE-0532 — Record the deployed app version a web run exercised

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0532](BE-0532-web-app-version-provenance.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0532") |
| Implementing PR | [#2781](https://github.com/bajutsu-e2e/bajutsu/pull/2781) |
| Topic | Verification & coverage |
<!-- /BE-METADATA -->

## Introduction

A web run's `manifest.json` records which scenario ran and which tool ran it. It does not record which deployed build of the site the run tested. [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md) stamped the app binary of a mobile target. It left web targets out. A web target names a Uniform Resource Locator (URL), so it has no binary to hash.

We propose an optional `subject.version` block on a web target. The block names where the deployed version comes from. One source is a small JSON document that the site serves. The other is a value that a `beforeRun` entry wrote. The runner reads the version once per run. It records the version as `provenance.targets.<name>.app.version`. A read that cannot finish leaves a visible gap with a reason. It never changes a verdict.

## Motivation

A web regression suite typically runs against a deployed environment such as staging. When a scenario does not pass, the first question is which build of the site it ran on. The run's evidence cannot answer today. The `provenance` stamp holds no app facts for a web target. The reviewer asks the deploy channel, and the answer may be stale by then.

The same gap blurs the view across runs. `bajutsu flakiness` groups runs by `scenarioHash`. Suppose a scenario passes before a deploy and does not pass after it. The scenario looks flaky, although the site regressed. A version recorded beside each run lets a reader tell a flaky test from a regression. An audit asks for the same evidence.

The values already exist. A deployed site often serves its version at a path such as `/version.json`. A `beforeRun` entry can read the same value by any means the team prefers. [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md) lets such an entry hand values to a scenario as `${hooks.<name>.<key>}`. No route carries a value into the evidence.

After this change, a reader can check the outcome in four ways.

- A site serves `{"version": "2026.11.3"}`. The manifest of a web run against it holds `provenance.targets.web.app.version` as `2026.11.3`.
- `report.html` shows the version in the header line of the target. `ctrf.json` carries it in `environment`.
- The serve run history lists the runs of one version.
- With the endpoint down, the run keeps the verdict it would have had. The manifest holds `version: null`, and `unavailable.version` names the reason.

## Detailed design

### Configuration

A web target gains an optional `subject.version` block, beside `subject.url`. The block has two forms, chosen by `from`. The first form reads a URL.

```yaml
targets:
  web:
    platform: web
    subject:
      url: https://app.example.test/
      version:
        from: url
        url: https://app.example.test/version.json
        jsonPath: version        # a dotted path into the JSON body
        commitPath: commit       # optional
```

The second form reads the output of a `beforeRun` entry.

```yaml
      version:
        from: hook
        hook: env                # the name of a hooks.beforeRun entry of this target
        key: app_version         # a key that the entry writes to $BAJUTSU_OUTPUT
        commitKey: app_commit    # optional
```

[BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename.md) renamed the target's `app` configuration group to `subject`, so the block sits under `subject`. Config loading refuses four mistakes before any device work.

- A `subject.version` block on a platform other than `web`.
- A `from: hook` block whose `hook` names no `beforeRun` entry of the same target. The run already refuses a `${hooks.*}` token that can never resolve. This check follows the same rule.
- A `from: url` block whose `url` differs from `subject.url` in protocol, server name, or port.
- A `from: hook` block that names an entry with `mask: true`. A masked value must not enter the stamp. The stamp is plain metadata. Writers copy it into `manifest.json`, `ctrf.json`, `report.html`, and the serve record.

### Reading the version

The runner reads the value once per run. It reads after the target's `beforeRun` entries finish. An entry may start the server that answers. The read comes before the first scenario lease.

For `from: url`, the runner sends one `GET` request. The whole read, redirects included, has a 10-second timeout. It sends no credentials. It follows at most five redirects, all inside the same origin. It reads at most 64 KiB of the body and parses the body as JSON. Any parse error, an excessive nesting depth included, records `version-body-unparsable`. It takes the value at `jsonPath`, and the value at `commitPath` when given. A value must be a string or a number. For a number, the runner keeps the digits as the body wrote them, so `1.10` stays `1.10`. The runner stores the text with surrounding spaces removed. A value left empty counts as missing and records `json-path-missing`. It makes no retry and waits for nothing. The read adds at most six requests to the run.

For `from: hook`, the runner takes the value from the named `beforeRun` entry's output. The entry already wrote it to `$BAJUTSU_OUTPUT`, the sole source. The runner removes surrounding spaces here too. A value left empty counts as missing and records `hook-output-missing`.

Neither read involves a Large Language Model (LLM). The value is metadata and enters no verdict.

### What the stamp records

The runner adds an `app` group to the web target's entry under `provenance.targets`. It adds an `appSource` group when the config names a commit. [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md) omits a group for a target that configures nothing to read. This item keeps that rule. A web target without `subject.version` still has neither group.

| Key | Content |
|---|---|
| `app.version` | The text read from the site or the `beforeRun` entry |
| `appSource.commit` | The deployed commit, when `commitPath` or `commitKey` names a key |

A value the runner could not read follows [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md). The key stays in the stamp with `null`. The sibling `unavailable` mapping names a reason from a fixed set. A raw error message never enters the stamp, because it can carry a server name or a token. The commit reuses the [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md) key for an app's build commit. A reader then finds that fact under one key on every platform. The group has no `uncommitted` key, since a deployed site has no working tree to compare. The `app` group likewise carries `version` alone. It has no `hash`, `hashKind`, or `buildNumber` key, since a deployed site serves no binary to hash. Their absence is an omission rather than a gap, so no writer prints a reason for them.

This item adds five codes. Each reason applies to the key that the runner could not read. A body with a readable `jsonPath` and nothing at `commitPath` still records the version.

| Code | Meaning |
|---|---|
| `version-fetch-failed` | The request did not connect, timed out, left the origin, or exceeded the redirect limit |
| `version-http-error` | The response status was not 2xx |
| `version-body-unparsable` | The body was too large, was not JSON, or held a value that is neither a string nor a number |
| `json-path-missing` | The JSON body holds nothing, or empty text, at a configured path |
| `hook-output-missing` | The named entry wrote no value, or an empty one, for the configured key |

Readers treat a run without these keys as an older run, as they do for [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md). The manifest `schemaVersion` rises by one, following that item.

### Why the version URL shares the origin of the site

A request from the runner to a configured URL is not new. The [`http` step](../../docs/reference/scenario/README.md) already sends requests from the runner. The browser already visits `subject.url`.

The same-origin rule guarantees that `from: url` adds no reach that the run does not already have. The browser already loads the origin of `subject.url`. The run already records that content as evidence. A version fetched from the same origin exposes nothing new.

A team that serves its version elsewhere uses `from: hook` instead. For that form, the worker's command policy ([BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md)) already decides whether the command runs.

Guarding runner-side requests from an uploaded config is a separate concern. That covers the `http` step too. This item does not take it on.

### Where the stamp surfaces

[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md) already shows one line per target in the `report.html` header. It shows a gap as an `unavailable` entry. The line of a web target gains the version and, when configured, the commit. The line omits the hash and the uncommitted marker. A web target configures neither. The current fallback would print "unknown" for each, as if a read had not finished. A version gap reads "unknown" with its reason. `ctrf.json` carries both values in `environment` the same way.

Today `_run_provenance` mirrors three scalars of the stamp onto the serve job record. They are `scenarioHash`, `toolVersion`, and `gitRevision`. A database migration adds a child table with one row per web target, keyed by job and target name. The run history list can filter on this table. A run can have more than one web target. The filter matches when any target's version equals the value. A reader can then list the runs of one deployed build.

### Out of scope

- **Grouping by version.** `bajutsu flakiness` and `stats` keep grouping by `scenarioHash`. Splitting a group by `app.version` is the follow-up that [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md) names for `app.hash`. This item records the field and leaves the grouping alone.
- **A response header as a source.** A deployed site sometimes sends its version in a header. A `from: header` form can follow later without changing the stamp.
- **A version read from the page.** A scenario step could read a version from the page. That fact belongs to one scenario, so this item does not stamp it.

### Work breakdown

1. Add the `subject.version` block to the target schema. Add the four load-time checks and a schema test.
2. Add the reader for both forms. It returns a value or a code from the fixed set.
3. Compute each web target's version once per run, after its `beforeRun` entries. Merge it into the [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md) identity and raise `schemaVersion`.
4. Show the version in `ctrf.json`, `report.html`, and the serve record. Add the history filter and the new serve record child table with its database migration.
5. Document the keys in `docs/` and `docs/ja/`. Update `DESIGN.md` and `docs/architecture.md` where they describe `provenance`.

Each unit carries its own unit tests. The reader test serves a small JSON document from a local test server. It checks the value and the optional commit. It also checks each of the five codes, one setup per code. The setups are a closed port and a 500 response. They also include a body that is not JSON, a missing path, and an entry that wrote no key. A body `{"version": 1.10}` records `"1.10"`. A body over 64 KiB records `version-body-unparsable`. So does an object at `jsonPath`. A body nested deeper than the parser allows records the same code, and the run keeps its verdict. An empty value records the missing code of its form.
A schema test loads a `from: hook` block with a masked entry and expects a refusal.

A redirect test checks that a redirect off the origin records `version-fetch-failed`. A redirect loop records the same code. A gap test points a target at an endpoint that is down. It checks that the verdict equals the verdict of the same run without `subject.version`.

## Alternatives considered

### Put the version in the run `label`

The `label` is free text, so statistics and filters cannot rely on its shape. A structured key under `provenance` lets a reader compare and filter without parsing prose.

### Write the version into a `notify` message

A notification reaches the channel but leaves no trace in the run's own record. A later reader of `manifest.json` or the history still cannot tell which build ran.

### Allow `beforeRun` entries alone, with no URL fetch

An entry keeps the runner off the network and needs no origin rule. It also makes every team write the same small script to read `/version.json`. The same-origin rule turns the common case into a short config block. The runner stays on a site it already visits. The `beforeRun` form stays for every case that the rule excludes.

### Allow any URL for `from: url`

A cross-origin fetch would serve a version hosted elsewhere. It would also give `subject.version` a reach beyond the site under test. The `beforeRun` form already covers the cross-origin case.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Add the `subject.version` block and its load-time checks
- [x] Add the reader for the `url` and `hook` forms
- [x] Stamp each web target once per run and raise `schemaVersion`
- [x] Show the version in `ctrf.json`, `report.html`, and the serve history
- [x] Update the bilingual docs, `DESIGN.md`, and `docs/architecture.md`

Log:

- 2026-12-06 — [#2781](https://github.com/bajutsu-e2e/bajutsu/pull/2781): all five units landed together. These points go beyond the design above.
  - The platform check needed no validator of its own: the iOS and Android `subject` models already
    refuse an unknown key, so `subject.version` on either fails at load, and a test pins that.
  - A URL carrying credentials is refused at load, since the read sends none.
  - The runner passes the `beforeRun` outputs to the identity read. An entry a `hooks` component
    brought is looked up under its target's scope first ([BE-0512](../BE-0512-reusable-hook-components/BE-0512-reusable-hook-components.md)).
  - The history filter is the `appVersion` query parameter of `GET /api/runs`, with no control in
    the UI. The database path asks the child table; the artifact-store path reads `appVersions` from
    the run summary.
  - `DESIGN.md` does not describe the build identity, so it needed no change.

## References

- [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md): added the app facts to the `provenance` stamp and left web targets out of scope.
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md): defined the `beforeRun` entries and the outputs that the `hook` form reads.
- [BE-0392](../BE-0392-scenario-before-after-hooks/BE-0392-scenario-before-after-hooks.md): introduced the scenario-level command phases.
- [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md): decides whether a worker runs a config's commands.
- [BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename.md): renamed the `app` group to `subject`.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): introduced the `provenance` stamp.
