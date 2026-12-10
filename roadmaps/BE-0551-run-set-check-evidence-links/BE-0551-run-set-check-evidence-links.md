**English** · [日本語](BE-0551-run-set-check-evidence-links-ja.md)

# BE-0551 — Link each scenario's evidence and the run-set list from the GitHub check

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0551](BE-0551-run-set-check-evidence-links.md) |
| Author | [@paihu](https://github.com/paihu) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0551") |
| Implementing PR | [#2715](https://github.com/bajutsu-e2e/bajutsu/pull/2715) |
| Topic | Integration with external services |
| Related | [BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check.md), [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md), [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown.md) |
<!-- /BE-METADATA -->

## Introduction

This item links the GitHub check run of a `run-set` group to the evidence in `serve`. Each scenario in the check's table links to its own run in the Evidence tab. Passing scenarios get a link too. The check also links to one page that lists every run of the group.

An operator turns the links on by giving `serve` its public address. The address goes in the `BAJUTSU_PUBLIC_URL` environment variable. Without that variable, the check keeps its current form.

## Motivation

[BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check.md) lets `serve` publish a `run-set` group as one GitHub check run on a pull request. The check's table names each scenario that did not pass. Each row gives the outcome and the first line of the reason.

A reviewer who wants more than that line has to leave the pull request. The reviewer opens `serve` and searches the history by scenario name and time. A passing scenario shows up in the check as a count alone. The reviewer cannot reach its evidence from the check at all.

`serve` already has an address for each piece of evidence. The share Uniform Resource Locator (URL) of [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md) opens one run. It lands on the Evidence tab. A deep link from [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown.md) filters the History tab to a set of run ids. The check lacks the base of those addresses. The delivery loop that writes the check works apart from any request. `serve` has no setting for its own public address. The OAuth sign-in setting `BAJUTSU_OAUTH_GITHUB_REDIRECT_URI` contains the address. A deployment without sign-in leaves that setting unset, though.

The observable difference has two parts:

- Each row of the check's table carries a link that opens that scenario's run in the Evidence tab. Passing rows carry one too.
- The check's **Details** link opens the History tab filtered to the runs of the group.

## Detailed design

### The public address

`serve` reads its public address from `BAJUTSU_PUBLIC_URL`, such as `https://bajutsu.example.com`. The address follows four rules:

- The address is absolute, uses `http` or `https`, and names a server.
- It names an origin alone, with no path other than `/`. `serve` does not run under a path prefix, since its web UI calls absolute paths such as `/api/runs`.
- It carries no query and no fragment.
- `serve` drops a trailing slash.

`serve` checks the address at startup when the sink file defines a `github-check` sink. An address that breaks the rules stops `serve` with exit code 2, as a malformed sink file does. With the variable unset, the check carries no links. Its output then matches what [BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check.md) writes.

### The snapshot

The `completed` snapshot of [BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check.md) holds one row per scenario that did not pass. This item adds a row for each passing scenario too. A passing row has the outcome `passed` and no reason.

Every row also gains the run id of its job, when the job produced a run. A job may end with no run. A user may cancel it, `failFast` may skip it, or its worker may go away.

The snapshot keeps its `total` and `passed` counts. Today the check's title counts the rows. It changes to count `total` minus `passed`, so a passing row never counts against the group. An all-pass group still renders its table, so the passing links appear. A snapshot stored before this change lists no passing row, so its title stays the same.

### The check output

With a public address set, the check's summary opens with a link to the run-set list. The table gains an **Evidence** column. Each row with a run id links to its run:

```text
<public address>/?tab=evidence&run=<run id>&org=<group's org>
```

The link carries the group's org. A signed-in member of more than one org then gets the offer to switch to that org. The link leaves out the scenario parameter of the share link. Each run of a group holds one scenario, so the run alone names the scenario.

The table lists the scenarios that did not pass first, in the order [BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check.md) uses. The passing scenarios follow. GitHub caps the summary at 65,535 characters. A row with a link takes about 200 characters, so a group of about 300 scenarios fits whole.

A larger group hits the cap. The existing cut drops rows from the bottom, so passing rows go first. The last row counts the rows left out and links to the run-set list. A reviewer can reach every run, whatever the size of the group.

Without a public address, the table keeps the form [BE-0500](../BE-0500-run-set-github-check/BE-0500-run-set-github-check.md) writes. It has no Evidence column, no passing rows, and no list link.

### The Details link

GitHub shows the `details_url` field of a check run as the check's **Details** link. With a public address set, every check-run call sets `details_url` to the run-set list. That covers the calls that create, take over, and update the run.

The **Details** link thus works from the moment the check appears as queued. A takeover by a later group points the link at the new group.

### The run-set list

The run-set list is the History tab filtered to the runs of one group:

```text
<public address>/?tab=history&group=<group id>
```

The page reads the group with `GET /api/run-set/<group id>`. That endpoint already scopes the read to the orgs of the caller. The page then filters the history to the run ids of the group's jobs. The filter reuses the [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown.md) mechanism, and **clear** drops it as it does today.

The group id goes into a request path. The page checks it first against the character set that the share link checks for a run id. A group read that does not succeed shows an error in the list. A broken link thus never looks like a group with no runs.

By default, the History tab reads the runs of the label partition the viewer selected. A run-set may run under another label. A group link sets the history filter. While it does, the page reads every label (the `*` partition) instead. A group run under another label still shows. The label is not a limit.

The History tab lists the latest 200 runs of the active org. The run-set list thus has two limits:

- A group whose runs fell out of that window shows fewer rows than it has runs.
- A member whose active org differs from the group's org sees no rows until switching org.

The [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown.md) deep link already has both limits. This item does not widen the history read.

### Why the address is configured, not read from a request

A request to `serve` carries a `Host` header. `serve` could store the `Host` of the `POST /api/run-set` request with the group. The configured address wins for three reasons:

| Concern | What goes wrong with the request's `Host` |
|---|---|
| Scheme | A proxy that ends Transport Layer Security (TLS) forwards plain `http` |
| Reach | A CI runner in a private network may call `serve` by an internal name |
| Trust | A wildcard bind turns off the `Host` allowlist |

`serve` reads no `X-Forwarded-Proto` header, so `serve` cannot tell `https` from `http`. A reviewer outside the private network cannot open an internal name.

The trust row matters most. Today every value from a caller reaches the check as an inert code span. A link built from the caller's `Host` would change that. Any caller that may register a group could place a clickable address of its choice in the check. GitHub shows that check under the App's name.

### Prime directives

- **No model on the verdict.** The links change neither the group's conclusion nor any row's outcome. No language model writes or reads the check.
- **Determinism.** The snapshot and the output still come from job statuses, exit codes, and manifests. The delivery loop builds both after the verdict.
- **App-agnostic.** The public address is operator configuration of `serve`. The runner, the drivers, and the worker do not change.

### Documentation

`docs/self-hosting.md` covers the GitHub check run in one section. That section gains the variable, the links, and the run-set list. Both languages change.

## Alternatives considered

- Read the address from the registering request. The table above gives the three reasons against it.
- Derive the address from `BAJUTSU_OAUTH_GITHUB_REDIRECT_URI`. A deployment with a token alone has no such variable. Its path names the OAuth callback, not the app.
- Put the address on the sink. A `serveUrl` field on each `github-check` sink would limit the setting to this feature. The address belongs to `serve`, not to one destination. Two sinks would also repeat it.
- List the run ids in the run-set link. The [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown.md) form `?tab=history&runs=…` needs no change to the page. That link grows by about 30 characters per run, though. For a group of 500 scenarios, the link reaches about 15 KB. Some proxies refuse a link that long. The group id keeps the link short at any size.
- Link the failing scenarios alone. That form fits any group under the summary cap. It still hides the passing evidence that reviewers want to reach. Cutting passing rows first gives the same result for a large group. It keeps the passing rows for a small one.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] `BAJUTSU_PUBLIC_URL` and its check at startup
- [x] Passing rows and run ids in the `completed` snapshot
- [x] The Evidence column, the list link, and the cut that drops passing rows first
- [x] `details_url` on every check-run call
- [x] The `?tab=history&group=` link in the web UI
- [x] Documentation in both languages

Log:

- 2026-12-02 — [#2715](https://github.com/bajutsu-e2e/bajutsu/pull/2715) proposed the item and landed all six units. `BAJUTSU_PUBLIC_URL` turns the links on, and `serve` refuses a value that is not an origin. The snapshot lists every scenario with its run id. The check links each run. Its summary and its `details_url` link the run-set list. At the summary cap, passing rows drop first. The History tab reads `?tab=history&group=` across every label.

## References

- [BE-0500 — Publish a run-set group as a GitHub check run](../BE-0500-run-set-github-check/BE-0500-run-set-github-check.md) — the check run and its output.
- [BE-0544 — Share a run, scenario, or step in serve by URL](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md) — the Evidence tab's address for one run.
- [BE-0241 — Drill down from the Stats dashboard to the runs behind it](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown.md) — the History filter.
- [GitHub documentation: check runs](https://docs.github.com/en/rest/checks/runs) — `details_url` and the output limits.
