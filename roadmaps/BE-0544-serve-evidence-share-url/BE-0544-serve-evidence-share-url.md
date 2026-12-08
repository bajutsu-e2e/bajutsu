**English** · [日本語](BE-0544-serve-evidence-share-url-ja.md)

# BE-0544 — Share a run, scenario, or step in serve by URL

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0544](BE-0544-serve-evidence-share-url.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0544") |
| Implementing PR | [#2693](https://github.com/bajutsu-e2e/bajutsu/pull/2693) |
| Topic | Hosting the web UI |
<!-- /BE-METADATA -->

## Introduction

This item lets a user of `bajutsu serve` share evidence by a Uniform Resource Locator (URL). A URL
names a run, and may narrow down to one scenario or one step. A recipient who can sign in to the
server opens the URL and lands on that spot.

The URL opens in the Evidence tab, a list of past runs for reading with their reports. A separate
proposal, *An Evidence tab in serve for browsing past runs*, adds that tab. This item depends on it.

The item adds no anonymous access. A person who cannot sign in sees no evidence.

## Motivation

Today a user who wants a colleague to look at one step has no address to send. The web interface
keeps no address per run. A direct link to `/runs/<runId>/report.html` opens the report, but not a
spot inside it. The sender writes the run id, the scenario name, and the step number in a message.
The recipient then searches the history and the report by hand.

Signing in also loses the destination. After the GitHub sign-in, `serve` sends the browser to `/`.
The address the recipient followed disappears at that point.

One observation proves the change. A recipient opens a copied URL while signed out and signs in.
The named step then shows without any search.

## Detailed design

### The URL

```
/?tab=evidence&run=<runId>&scenario=<sid>&step=<phase>-<n>&org=<slug>
```

| Parameter | Required | Meaning |
|---|---|---|
| `tab=evidence` | yes | Open the Evidence tab. |
| `run` | yes | The run id. |
| `scenario` | no | The evidence directory inside the run: `<sid>`, or `<engine>/<sid>` in a multi-engine run. |
| `step` | no | The step table (`setup`, `main`, `cleanup`) and the step's recorded `index` there. Needs `scenario`. |
| `org` | no | The organization that holds the run, on a deployment with organizations. |

A stored run keeps its recorded indexes. A URL stays valid even when a later template draws the report
differently. A row for a step that did not run has no recorded index and gets no link.

### Making and following a URL

The Evidence tab writes the selected run into the address bar. The report bar gains a **Copy link**
button for the run. Each scenario and each step row in the tab's report gains one too. The History
sub-tab of the Replay tab shows the run button, and its URL opens the Evidence tab.

Following a URL opens the run's report. With `scenario`, the report expands that scenario and scrolls
to it. With `step`, the report also opens the Steps tab and any folded group, then marks the row. The
run opens even when the label filter would hide it from the list.

### Report anchors

The report template gains `data` attributes that name each scenario and each step row. The web
interface adds the copy buttons into its inline copy of the report. A report opened as a file looks as it does today.

A local `serve` renders the report on view, so older runs gain the attributes too. The server backend
serves the `report.html` written at run time. A run written before this change has no attributes
there. In that case the page opens the run and says that the named spot is not available.

### Signing in

The page shell at `/` loads without a credential. The first request that returns 401 starts the sign-in. Before leaving for GitHub, the page stores its query string in `sessionStorage`. After the
sign-in lands on `/`, the page restores the stored query once and removes it. The shared-token
prompt reloads the same address, so it needs no change.

The page restores a query string alone, never an address or a path. The server takes no new redirect
parameter, so the change adds no open redirect.

### Organizations and permissions

Access rules stay as they are. A run is visible to members of its organization.

- When `org` names another organization the recipient belongs to, the page asks before switching.
- When the recipient does not belong to it, the page says that the run was not found.
- A deleted run gets the same message.

The two cases share one message, so a URL does not reveal whether a run exists.

### Posting a share URL

`scripts/post_run_url.py` posts a run's URL to a pull request, an issue, or a release. The script refuses any query string today, because a query string can carry a credential. The script will accept
the five parameters above and no other. The `run` value must equal the posted run's id.
Today the script also requires `/runs/<runId>/` in the path. It will accept the path `/` as well, when
`tab=evidence` is present and `run` matches. Each value may use the characters of ids and slugs. The `scenario` value may also hold one `/`.

The allowlist covers `--url` alone. `--archive-url` keeps refusing every query string. An object-store
archive URL carries its signature there. The script also has no run id to check that URL against.

### What stays out

- A link that works without signing in.
- A link to one screenshot or to a time in a video.
- A change to the URL that the run import returns.

A local `serve` bound to the loopback address yields URLs that open on that machine alone. The
documentation says so.

### Prime directives

The URL changes what a screen shows. The change adds no Large Language Model (LLM) call. It does not touch `run`, the verdict, or per-app settings.

## Alternatives considered

| Alternative | Why not |
|---|---|
| A public link with an unguessable token | The recipients can sign in. A public link would need expiry, revocation, audit, and leak review. |
| A fragment, such as `#run=…` | A server never sees a fragment, but the page would then use two address styles beside `?tab=history`. |
| A path such as `/evidence/<runId>` | The server would need new routes in both backends for what the page can read from the query. |
| A `next` parameter on the sign-in route | The server would redirect to a value from the request, which needs a guard against open redirects. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Scenario and step attributes in the report template.
- [x] Following a URL: run, scenario, step, and the unavailable-spot notice.
- [x] Making a URL: the address bar and the **Copy link** buttons.
- [x] Keeping the destination across the GitHub sign-in.
- [x] Organization switching and the not-found message.
- [x] The query allowlist in `scripts/post_run_url.py`.
- [x] Tests: URL parsing, report attributes, the script's allowlist, and the `serve` UI scenarios.
- [x] Documentation: `docs/web-ui.md`, `docs/reporting.md`, and their `docs/ja/` mirrors.

Log:

- 2026-12-01: [#2693](https://github.com/bajutsu-e2e/bajutsu/pull/2693) shipped every unit. Two points differ from the design above.
  - The server backend also renders a report on view. The notice for a missing spot thus appears
    where that backend falls back to the stored file.
  - A run split by `runsOn` conditions nests its evidence under `run-NN`. The `scenario` value
    carries that directory too.

## References

- [BE-0508](../BE-0508-post-run-url-comment/BE-0508-post-run-url-comment.md): the script that posts a run's URL.
- [BE-0395](../BE-0395-serve-active-org-selection/BE-0395-serve-active-org-selection.md): choosing the active organization.
- [BE-0068](../BE-0068-regenerable-reports/BE-0068-regenerable-reports.md): rendering a report on view.
- [`docs/self-hosting.md`](../../docs/guides/self-hosting/server.md): sign-in and organizations.
