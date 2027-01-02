# Web UI

Launch the browser app that runs scenarios, shows their reports, and authors new scenarios. The UI queues every job for a [worker](self-hosting/workers.md). It never judges a run itself. The verdict comes from the runner on the worker.

## Prerequisites

- A checkout with `make setup` done.
- Linux or macOS. On Windows, launch it inside WSL2 ([Windows](../start/windows.md)).
- A config file that declares at least one target. See [concepts](../concepts.md) for how targets carry per-app differences.
- Backend tools for the platform you drive: the iOS Simulator needs macOS. See [platform support](../reference/platform-support.md).

## Launch it

1. Run `make serve`. Pass flags through `ARGS`:

   ```sh
   make serve ARGS="--config demos/showcase/showcase.config.yaml --port 8766"
   ```

2. Open `http://127.0.0.1:8765`. The default port is 8765 and the default address is `127.0.0.1` ([`serve.py`](../../bajutsu/serve/cli/serve.py)).

`make serve` runs [`scripts/serve.sh`](../../scripts/serve.sh). The script installs the dependencies the bound config's backends need. Then it starts `bajutsu serve` and one local `bajutsu worker` beside it. The worker stops when the server stops. Set `SERVE_WORKER=0` to start the server alone and attach workers of your own.

| Flag | Meaning |
|---|---|
| `--config` | Config to bind at startup: a local path, or a Git spec. Omit it to open one from the UI. |
| `--root` | Directory the UI's file browser may explore. Default: the current directory. |
| `--scenarios`, `--baselines` | Override the scenarios directory and the visual baselines directory. |
| `--runs` | Runs root the reports are read from. Default: `runs`. |
| `--host`, `--port` | Bind address. A non-loopback address requires a token of 16 characters or more ([`serve.py`](../../bajutsu/serve/cli/serve.py)). |
| `--token` | Shared token for every request. Also read from `BAJUTSU_SERVE_TOKEN`. |
| `--max-concurrent-runs` | Cap on concurrent jobs. Default: 4. A job over the cap waits as `queued` until a slot frees ([`dispatch.py`](../../bajutsu/serve/operations/dispatch.py)). |

The full flag list is in the CLI reference, section [bajutsu serve](../reference/generated/cli.md#bajutsu-serve). To run one machine for a team, see [single-machine hosting](self-hosting/single-machine.md).

## How a config is bound

The bound config decides where a run finds its scenarios, binary, and secrets. Binding needs the admin role when the server has users ([`authz.py`](../../bajutsu/serve/authz.py)). [`bajutsu/serve/uploads/`](../../bajutsu/serve/uploads/) receives uploads.

| Source | How |
|---|---|
| Startup | `--config <path>` or a Git spec such as `github:<owner>/<repo>[@<ref>][:<path>]`. |
| File browser | Settings, Config. Limited to `--root`, and absent on a hosted server. |
| Git | Settings, Config. The server fetches the repository at a pinned commit. |
| Upload | A `.zip` holding the config, its scenarios, and the built binary. |
| Artifacts | The config, scenarios, and binary uploaded one at a time. Each part is stored by its sha256, so an unchanged part is not sent again. |

[`sessions/`](../../bajutsu/serve/sessions/) tracks each browser. A bind made in the UI belongs to the signed-in browser that made it. A browser with no bind of its own inherits what its organization last bound.

## Tabs

The tab views live in [`bajutsu/templates/`](../../bajutsu/templates/), and each tab calls a handler in [`bajutsu/serve/operations/`](../../bajutsu/serve/operations/). The CLI equivalents are in the [CLI reference](../reference/generated/cli.md).

| Tab | Purpose | CLI equivalent |
|---|---|---|
| Evidence, Runs | List stored runs with each run's executor and trust mark ([marks](../reference/outputs.md#executor)). Open a report, filter, compare two runs, delete. | `bajutsu report`, `bajutsu trace`, `bajutsu export` |
| Evidence, Collections | Group runs, scenarios, and steps into a named collection. Read its latest outcomes, share it, download it. Adding and editing need the editor role. | `bajutsu export --collection` |
| Evidence, Crawls | List stored crawl maps. | `bajutsu crawl` output |
| Evidence, review mode | Triage a run that did not pass. Approve screenshots as visual baselines. Editor role. | `bajutsu triage`, `bajutsu approve` |
| Run, Replay | Run scenarios and stream the log. Fan-out sends each scenario as its own job. | `bajutsu run` |
| Run, Record | Author a scenario from a goal. The AI may pause to ask you. | `bajutsu record` |
| Run, Crawl | Explore the app and draw the screen graph live. | `bajutsu crawl` |
| Authoring, Capture | Tap the live screen to append steps. | none |
| Authoring, Edit | Pick a selector from the screen. Live lint and code generation. | `bajutsu lint`, `bajutsu codegen` |
| Authoring, Enrich | Propose assertions for a scenario. Uses AI. You accept or turn down each. | none |
| Insights, Stats | Pass rate and duration trend over stored runs. | `bajutsu stats` |
| Insights, Flaky | Scenarios ranked by verdict flips. | `bajutsu flakiness` |
| Insights, Coverage | Which declared id namespaces the scenarios touch. | `bajutsu coverage` |
| Insights, Comparison | Targets side by side. Shown when the config has more than one target. | none |
| Insights, Usage | AI token usage and cost. | none |
| Trash | Restore or permanently delete a deleted run. | none |
| Account | Your login, your org, your role, and Sign out. | none |
| Settings | Config binding, AI provider, scenario secrets, layout outlines. | none |
| Admin | Server, Design, Orgs, and Workers sections. Admin role. | none |

One crawl job writes into a run at a time. Until that job finishes, `POST /api/crawl` answers 409 to a continue or a resume of the run.

Authoring drops the open file when you change the target or the config. **Save** writes to the target that the file came from. The page asks before these actions discard unsaved YAML edits:

- a target change
- a page reload
- **Load**
- **Open in Authoring**
- **Finish**
- an organization switch

After a config change, you can decline and keep the text to copy. The page does not save that text.

Triage shows a proposed fix as a diff. **Apply fix** and **Apply & re-run** write it. A fix that would weaken or break the scenario shows its warnings and has no apply button. The panel decides this in [`serve.pure.mjs`](../../bajutsu/templates/serve.pure.mjs). [`triage --apply --write`](../reference/cli.md#triage) follows the same rule.

Reloading the tab during a run, record, crawl, or run set brings back its log and Stop.

A job whose result names an error ends its panel's log with an `error:` line.

A log follows its newest line while you are at its bottom, and stays put once you scroll up.

A hidden browser tab pauses the lists and job statuses the page re-reads on a timer. The page reads them again when you return to the tab.

Admin sections:

| Section | Shows |
|---|---|
| Server | How the running server is configured, read-only. Machine paths are withheld on a hosted server. |
| Design | Every design token and the component catalog. |
| Orgs | Organizations and members. Present only when the server has a database. See [the server guide](self-hosting/server.md). |
| Workers | Connected workers and the jobs they hold. Present only when the server has a queue. See [workers](self-hosting/workers.md). |

## Cancel semantics

Cancel needs the editor role and acts on a job in any state ([`cancel_job`](../../bajutsu/serve/operations/reads.py), [`authz.py`](../../bajutsu/serve/authz.py)).

| Job state | What cancel does |
|---|---|
| Queued | Marks it cancelled. No worker ever leases it. |
| Leased | Flags it. The worker sees the flag within a few seconds on a log post, stops the run, and posts a cancelled result. |
| Finished | Changes nothing. The reply reports the final status. |

A cancelled run gets a grace window ([`cancellation.py`](../../bajutsu/common/cancellation.py)) to write its manifest and report. After it, the worker stops the run forcibly. The window is 90 seconds by default. Set `BAJUTSU_CANCEL_GRACE` (seconds) in the worker's environment to change it. A leased job stays `leased` until the worker reports.

## Run-set fan-out

The Fan-out toggle in Replay posts the chosen scenarios to `POST /api/run-set`. The server writes one job per scenario as a group, all or nothing. Any worker serving the target's platform may lease a job ([`dispatch.py`](../../bajutsu/serve/operations/dispatch.py)).

- One unknown scenario name makes the server refuse the whole request and dispatches nothing.
- **Stop all** cancels every unfinished job of the group.
- The group conclusion ([`group_conclusion`](../../bajutsu/serve/server/db/_shared.py)) is `pending` while any job has not finished. After all jobs finish, `failure` means an uncancelled job ended with a nonzero exit code. Else `cancelled` means somebody cancelled a job, else `success`.
- `failFast: true` in the request stops the remaining jobs after the first job that does not pass.
- A `groupKey` makes a retried request idempotent. The same key with a different request answers 409.
- `notify` names a sink from `--group-notify-config` ([`group_notify/`](../../bajutsu/serve/group_notify/)). See [server operations](self-hosting/operations.md).

## Evidence collections

The Collections list sits above the run list in the Evidence library. It stays folded until you open it, so the run list keeps its place. It opens by itself with a collection. Its filter box matches a slug or a title. Choosing a collection narrows the run list to its members' runs, like a run-set link. The collection's own page opens in the middle pane. Its share and export actions sit on the right.

1. Tick runs in the list and choose **Add to collection**. With a run open, the action pane adds the run, its selected scenario, or its selected step. Pick a collection or name a new one. Leave **Include reruns** on to bring in each added run's reruns.
2. Read the page. A run and its reruns form one chain. Each row is one scenario cell. It shows the latest outcome, the run it came from, the failing step, and the earlier outcomes. A chain header counts the cells that pass in their latest run.
3. Check the badge. `mismatch` means two members recorded different app or scenario hashes. Its panel lists each hash and the members that carry it. Grouping and export still work. The page shows the server's `consistency` field and computes nothing.
4. Share it. **Copy link** copies the collection address. **Download .zip** returns every member's evidence. The pane also shows the matching `bajutsu export --collection` command.

A member in the Trash or deleted shows as `missing`. The run's return from the Trash clears the mark. Trashing a run that a collection holds names the collections in the confirmation. Every role reads collections. The editor role alone sees the controls that edit or protect a collection. The server checks the role on each call. The collection API and archive are in [Group runs into a collection](evidence.md#group-runs-into-a-collection).

A lock badge marks a held run in the run, crawl, Trash, and collection lists. The action pane's **Hold** button asks for a reason, and an admin sees **Release**. **Protect** on a collection holds every member's run and turns off **Remove member** and **Delete collection**. In the Trash, a held run shows its reason, and **Delete forever** is inactive. The delete confirmation says that a held run stays in the Trash. The routes and roles are in [trash and holds](self-hosting/operations.md#trash-and-holds).

## Share by URL

The address bar always holds a link that reopens the same view ([`serve.share.mjs`](../../bajutsu/templates/serve.share.mjs)). Choosing a tab or a run adds a history entry. The browser's Back button then returns to what was on view. Rows that open something are buttons, so Tab and Enter reach them. A dialog keeps focus until it closes.

| Link | Opens |
|---|---|
| `?tab=evidence&run=<id>` | A run's report. Add `&scenario=<name>` and `&step=<n>` for one step, and `&compare=<id>` for a second run. |
| `?tab=evidence&collection=<slug>` | A collection's page. A member's address may carry `&collection=<slug>`, which adds a link back to the collection. |
| `?tab=history&group=<id>` | A run-set group. |
| `?tab=run&section=crawl` | A view. Also `insights`, `authoring`, and `trash`. |
| `?tab=settings&section=ai` | A Settings or Admin section. |

A link carries the sharer's organization as `org=<slug>`. The UI asks a viewer who belongs to that organization to switch to it. A sign-in round trip keeps the link.

## Account

The Account tab reads `GET /api/account` ([`account.py`](../../bajutsu/serve/operations/account.py)) and shows three rows.

| Row | Shows |
|---|---|
| Login | The GitHub login. A shared-token sign-in has none, and a note says so. |
| Org | The org your requests act as. Switch it from the header. |
| Role | viewer, editor, or admin. A caller the server does not gate by role gets a note that no role limits it. |

The server gates a GitHub login by role on a deployment with a database. Every other caller has no role limit. A deployment without a database still refuses the org and worker admin routes.

Sign out ends your sign-in on the server and shows a signed-out screen with a Sign in button. The browser does not sign you back in on its own. The browser's old credential opens no route. A server with no authentication has nothing to end, so the button is absent. Cancelling a token prompt shows the same screen. The page then stops calling the server until you choose Sign in.

## Settings

| Section | Holds |
|---|---|
| Config | The bound config and its source. |
| AI | The AI provider, model, effort, and the write-once API key or token. Only the AI paths need them. |
| Secrets | A masked, write-once field for each `${secrets.X}` the bound config's scenarios declare. |
| Debug | Layout outlines, a browser-side aid. |

The server stores secrets encrypted per organization ([`secrets/`](../../bajutsu/serve/secrets/)) and masks them in logs. Setting a key, a token, or a secret needs the admin role.

A stored value the server's current secrets key cannot decrypt still shows as set. Its masked preview reads `unreadable with the current key; enter it again` ([`secret_store.py`](../../bajutsu/serve/secrets/secret_store.py)). A run proceeds without that value until an admin enters it again. The server refuses an AI triage that needs the API key. The key is `BAJUTSU_SECRETS_KEY` ([server](self-hosting/server.md)). A local start keeps its own key in its state directory instead.

## References

- [`bajutsu/templates/serve.collections.mjs`](../../bajutsu/templates/serve.collections.mjs)
- [`bajutsu/serve/`](../../bajutsu/serve/)
- [`bajutsu/templates/`](../../bajutsu/templates/)
- [`scripts/serve.sh`](../../scripts/serve.sh)
- [`bajutsu/serve/cli/serve.py`](../../bajutsu/serve/cli/serve.py)
- [`bajutsu/serve/operations/dispatch.py`](../../bajutsu/serve/operations/dispatch.py)
