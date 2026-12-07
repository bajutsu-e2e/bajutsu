**English** · [日本語](ja/web-ui.md)

# Web UI (the `serve` browser app)

> A task-oriented guide to the browser UI you get from `bajutsu serve`. The guide explains what each
> tab does and how to drive it. This page covers the screen, not the command line. For the launch
> flags, authentication, and hosting details, see the [CLI reference](cli.md#serve) and
> [self-hosting](self-hosting.md). CLI is short for Command Line Interface.
>
> Implementation: `bajutsu/serve/` (a stdlib server) with the markup in
> `bajutsu/templates/serve.html.j2`.

Related pages:

- [CLI reference](cli.md#serve)
- [scenarios](scenarios.md)
- [recording](recording.md)
- [reporting](reporting.md)
- [selectors](selectors.md)
- [configuration](configuration.md)
- [self-hosting](self-hosting.md)

---

## What the Web UI is, and when to use it

The Web UI is a **Tier-1 convenience** (see [the two tiers](glossary.md#the-two-tiers)). A browser
front-end sits over the same CLI commands you would run by hand. The Web UI is **not part of the CI
(continuous integration) gate**. The deterministic `run` verdict never depends on the Web UI.
Nothing here judges pass/fail. The UI covers the tasks below, all against one
active config. You do not switch between terminal commands to do them:

- **author** a scenario from a natural-language goal;
- **run** a scenario and read its report;
- **explore** an app and watch its screen map draw itself;
- **edit** a scenario against real screenshots;
- **survey** the run history.

Most of what the UI does maps onto a CLI command:

- `record`, `run`, and `crawl`;
- `stats` and `lint`.

The exception is the **Authoring** tab. Its Capture / Edit / Enrich flows help you build and edit
scenario files. Those helpers exist in `serve` alone, with no CLI twin. When a detail here needs the
full option list, the [CLI reference](cli.md) is the source of truth.

### Launch it

In a repository checkout, start the server with `make serve`, the one-step path.
[`scripts/serve.sh`](https://github.com/bajutsu-e2e/bajutsu/blob/main/scripts/serve.sh) provisions
the configured backend's on-demand dependencies. The script then runs the server.

On macOS, a target may need XCUITest. In that case, `make serve` also stages the bundled iOS
Simulator runner via `make runner-bundle`. That step builds with Xcode's `xcodebuild` and
`xcodegen`. The staging happens whenever the bundle is missing or stale. Without the bundle, iOS
runs end with `no available actuator`. Pass flags through `ARGS`:

```bash
make serve                                                        # the default port (8765)
make serve ARGS="--config demos/showcase/showcase.config.yaml --port 8766"   # the showcase app
```

The showcase app needs the showcase config, since the repository has no root
`bajutsu.config.yaml`.

The server does not drive a device for a run. The server queues each run for a `bajutsu worker`. The
worker leases the run and drives the device or browser. For that reason `make serve` starts one
worker beside the server. The worker runs on the same machine with the same token, and it stops when
the server stops. The worker advertises the platforms of the startup config's targets. A target of
another platform, bound later, needs its own worker; the no-worker notice says so. You can start the
server alone, for example to attach your own workers. To do that, set `SERVE_WORKER=0`:

```bash
SERVE_WORKER=0 make serve
```

A queued run says why it waits. The Run form's status line shows a notice that no worker is available.
`GET /api/jobs/<id>` carries the same text as `notice`. The notice clears once a worker that can
serve the run polls the server.

Triage, record, and crawl jobs go through the same worker. The server runs no job in its own process
(BE-0449). A deployment with a bucket must name a database for its queue, or the server refuses to
start. While a crawl runs, the Crawl mode draws its graph from the screen map that the worker relays.
A record that pauses for a person shows its request as before. The answer then travels back to the
worker.

Under the hood, `make serve` runs `python -m bajutsu serve`. That is the `bajutsu serve` command
that the [CLI reference](cli.md#serve) documents. If you installed Bajutsu outside a checkout, you
have no `make`. Run `bajutsu serve` (or `python -m bajutsu serve`) directly instead. Also install
the backend's dependencies yourself: the XCUITest runner (and Xcode) for an iOS target. A web
(Playwright) target does not need them. Start the worker yourself too, in a second terminal. Use
`bajutsu worker` for that; a web target needs `--platform web` on that worker.

Either way, the server does not open a browser for you. The server binds `127.0.0.1`. Once the
server runs, open the printed URL yourself. The default is `http://127.0.0.1:8765`, or the `--port`
you passed. These flags cover everyday use:

- `--port`, `--config`, and `--root`;
- `--runs` and `--baselines`;
- `--host`, `--token`, and `--max-concurrent-runs`;
- `--evidence-store`.

The complete option list is in the [CLI reference](cli.md#serve).

## The layout

The page has three parts. A top bar of two rows runs across the top. A sidebar on the left lists the
parts of the screen on view. The chosen screen fills the rest.

The first row of the top bar shows these items, from left to right:

- the name `bajutsu` and the running version;
- the bound config's name, and on a signed-in deployment the org you act as.

The second row is the global menu. Five screens sit side by side at its left, and the screen on view
carries a line under its name. **Settings**, **Admin**, and the appearance menu sit at its right end.
Below 640 pixels the menu shows icons. The five screens at its left are:

- **Evidence**, the library of past runs and crawls;
- **Run**, where a scenario runs, a recording starts, or a crawl starts;
- **Authoring**, where you edit one scenario;
- **Insights**, the dashboards over the run history;
- **Trash**, where deleted runs wait for their retention window to end.

The page opens on **Evidence** (see [Evidence](#evidence--the-library-of-past-runs-and-crawls)).
Reading results needs no bound config, and the first screen never asks for one. A tab that runs or
authors something asks for a config when you open it.

**Run** and **Insights** each group more than one view:

- **Run** lists its three modes in the sidebar while you have it open. The modes are
  **Run**, **Record**, and **Crawl**. See [the Run screen](#the-run-screen).
- **Insights** lists its five sections on the left and shows the chosen section on the right. See
  [Insights](#insights).

The **Trash** screen lists soft-deleted runs. They stay restorable within a retention window (see
[Trash](#trash--restore-or-permanently-delete-a-deleted-run)).

**Settings** is a full screen for what you touch once in a while. Examples are the config, the AI
provider, and the secrets. The **Open config** button lives there, not in the top bar. The **Admin**
item opens a second full screen. The Admin screen describes the running server and the interface
itself (see [Admin](#admin)). The server also exposes a Prometheus scrape endpoint at `/metrics`. That
endpoint is a different surface from these screens.

**Sidebar.** The sidebar lists the parts of the screen on view. Evidence lists **Runs** and
**Crawls**. Run lists its three modes. Every other screen has no parts to list, so it has no sidebar.
The sidebar stays open wherever it shows. Below 640 pixels it turns into a strip of items above the
screen.

Once you bind a config, its name appears in the top bar. The **View** button, in **Settings** under
**Config**, shows the exact config (see below).

On a deployment where you sign in with GitHub, a small badge sits beside the config name. The badge
names the **org** you now act as. The scope of every screen is that org:

- the targets you can run;
- the runs and evidence you see;
- the secrets.

Reading the badge at a glance matters, above all for an admin who administers more than one org.
Hovering over the badge shows the login too. A local or shared-token `serve` has no signed-in
identity and no tenants. The badge does not appear there.

If your GitHub memberships admit you to more than one org, the badge is a dropdown instead. Pick
another org and the page reloads acting as that org. The page then shows that tenant's runs,
evidence, and secrets. You get the role that tenant grants you. That role may differ from the one
you held in the previous org.

The choice sticks: your next sign-in lands you in the org you picked. The server does not re-decide
for you. The choice stops sticking if that org stops admitting you. In that case alone, the next
sign-in moves you to the best remaining match. An admin who belongs to one of the deployment's admin
Teams can act as any org the deployment has. That includes an org created after the admin signed in.
A switch does not move work already done. A run keeps the org it started under, and so do its
evidence and its audit entries.

Each screen is a full screen of its own. Switching screens never discards the work of another
screen.

Some forms change with the backend:

| Backend | Controls you see |
|---|---|
| iOS Simulator (XCUITest) | A **Device** picker, a **Simulators** multi-select, and an **erase device first** option. |
| Web target (Playwright / Chromium) | A **show browser (headed)** option in place of those. |

The rest of each screen is the same across backends. The
[Evidence](#evidence--the-library-of-past-runs-and-crawls) screen lists past runs and past crawls in
one place.

**Appearance.** The appearance menu at the right of the top bar offers **System**, **Light**, and
**Dark**. **System** is the default and follows your operating system's preference as it changes.
**Light** and **Dark** fix the look whatever the system prefers. The browser's local storage keeps
your choice. A script in the page applies it before the first paint, so a reload never flashes the
other mode. The embedded report and the [Design entry](#the-design-entry) follow the same choice.

The look is flat. Surfaces use a neutral gray palette. A 1-pixel border separates them, and nothing
casts a shadow. Links, the selected sidebar item, and the focus ring take the blue accent. The one
primary action of a screen takes a green fill. Run, Record, and Save are such actions. The design
tokens in `serve.tokens.css` define every value. Tests keep each text and fill pair at a contrast
ratio of at least 4.5 to 1 in both modes. The decorative run-group legend chips are the exception.

The UI's **motion** comes from the same tokens. The `--motion-*` tokens set the duration, easing,
and animation of three transitions:

- a view switch;
- a modal open/close;
- a tiler pane reconstruction.

All motion collapses to instant under the operating system's **reduce motion** accessibility
preference. The UI thus never animates against a user's wishes. A run also drives the browser with
that preference forced on. Animation thus never affects a deterministic `run`.

**Panel management (desktop).** On a desktop-width window, these screens tile their panels:

- Evidence and Authoring;
- the three modes of Run: Run, Record, and Crawl.

The **Insights** sections are single-column pages and do not tile. Neither do the **Settings** and
**Admin** screens.

- Drag the divider between two panels to redistribute that pair's widths. The other panels keep
  their share.
- Drag a panel's **⠿** grip onto another panel. Drop on the center to swap the two. Drop on an edge
  to split beside the target.

Each view's layout persists in the browser's local storage. Record's run-result pane joins this
tiling when a run starts. The pane leaves the tiling when you dismiss it.

**Narrow window.** Below phone width, the tiling gives way to a single-column stack. Each view gains
a small switcher that brings one pane to full width at a time. Examples of a pane are the form, the
log, and the report. You lose no feature; the arrangement alone changes.

**When Claude is unreachable.** The Record and Crawl modes need an AI provider (see [Settings](#settings)).
Claude may be unreachable for lack of a key or a signed-in CLI. While that lasts, those two modes
read as unavailable and their start buttons grey out. An inline banner names what is missing. The
banner has an **Open Settings** shortcut. The state flips live as soon as you configure a provider.
These other screens work without any AI setup:

- Evidence, Authoring, and the Run mode of Run;
- every section of Insights.

## Choosing the active config

Every tab runs against one **active config**. Open **Settings**, choose **Config**, and click
**Open config** to bind it. The dialog offers three sources:

- **From a Git repository.** Enter a spec in the form
  `github:owner/repo@ref:path/to/bajutsu.config.yaml` and click **Load**. The `ref` is a branch,
  tag, or commit SHA (default: the repository's default branch). SHA is short for Secure Hash
  Algorithm. The server fetches the whole subtree. The config's scenarios and built app thus come
  with the config.
- **Upload a bundle (.zip).** Click **Choose a .zip…** (or drop a file on the box). This source
  brings your own suite to a hosted server with no file-system access. The zip is a working local
  checkout with these parts:
  - a `bajutsu.config.yaml`;
  - its `paths.scenarios` tree;
  - the built app binary that the config's `subject.path` names.

  The zip carries no secrets; `${secrets.*}` resolve from the server's environment.
- **or browse the server.** A file browser, confined to the server's `--root`, for picking a local
  `.yml`/`.yaml` config. A hosted deployment hides this source, since a remote user has no
  file-system relationship to the server machine.

The [CLI reference](cli.md#serve) documents the full behavior of each source:

- the content-addressed Git cache;
- the bundle's sandboxing and zip-slip hardening;
- the `--root` confinement.

The server binds one config at a time, and opening another config replaces the bound one.

### Binding a config before its scenarios and binary

**Compose & load** ([BE-0552](../roadmaps/BE-0552-config-only-bind/BE-0552-config-only-bind.md))
accepts a config alone. Drop the config into its zone and press **Compose & load**. The scenarios
and the app binary can follow later, each on its own schedule. A config can name a part that no
artifact fills yet. After the bind, the panel shows `missing for target <name>` beside that part's
zone.

The server refuses a job that reads a missing part, and a half-built tree never runs:

- The **Run**, **Generate** (Record mode), and **Start** (Crawl mode) buttons stay inactive. Each states the
  reason with an **Open Compose & load** link. One reason reads `target 'ios' needs a binary
  artifact`.
- A direct `POST /api/run` answers `400` with the same message and queues no job. The `record`,
  `crawl`, `run-set`, and `triage` routes answer the same way.
- Each kind of job checks the parts it reads and no others. Triage reads the scenarios, and record
  and crawl read the binary.
- A single run, record, or crawl needs no binary on a target that declares `subject.build`. The
  worker builds the app there. A fan-out never builds, and it still needs a binary.
- A job-scoped override (`binaryArtifact`, `scenariosArtifact`) supplies its own part for that one
  run.

A part also counts as filled once its directory holds a scenario. Record can write a scenario into a
bind that holds a config alone. Run then runs that scenario with no scenarios artifact.

Open the panel again and drop the missing artifacts. The controls become active as soon as the
compose succeeds, with no restart. The **Evidence** tab needs no bound parts at all.

### Confirming what is bound

Click **View**, in **Settings** under **Config**, to see the exact config the tabs run from. The dialog opens
on a **Structured** view. That view is a collapsible key/value tree. Each nested object and list is
a toggle you expand where you need it. A **Raw** toggle switches to the verbatim YAML (comments and
all).

Above both views, the dialog shows the config's path. A config may come from a Git repository. The dialog
then also shows where the server materialized it from:

- the repository;
- the `ref` you asked for;
- the resolved commit SHA.

This provenance line matters for a Git source. The active path of such a source is opaque. The path
is a content-addressed cache location (`…/gitsrc/<host>/<owner>/<repo>/<sha>/…`). The path alone
does not say which commit you bound; the provenance line does.

The dialog shows the config verbatim. `${secrets.*}` placeholders appear as written, and the dialog
never resolves them. They resolve from the server's environment at run time. The view thus adds no
disclosure beyond the file itself. The view is not a redactor, though. The view shows a secret
written **in plain text** into a local or uploaded config as-is. Keeping secrets in `${secrets.*}`
refs rather than in the file is what keeps them out of this view. In a hosted deployment, admins
alone may call the endpoint.

### Telling two configs' runs apart

A `serve` process binds one config at a time. You may restart the server against a second config.
Both configs' runs then land in one history, interleaved. The [label](glossary.md#label) keeps the
runs apart
([BE-0404](../roadmaps/BE-0404-collapse-project-layer/BE-0404-collapse-project-layer.md)).

Every run records a short string naming the config it ran. The string comes from the config's own
name. A local file gives its file stem. A config fetched from Git gives its repository and in-repo
path. By default, these views show that label's runs:

- the Evidence tab's run list;
- the [Stats](#stats--the-run-history-dashboard) dashboard.

Choose **all labels** to see the whole history again. A deployment may hold runs that predate the
label, with no run carrying it. Its views then open unfiltered rather than on an empty page.

An operator who wants a different partition sets a label per run. Use `bajutsu run --label <value>`
on the command line or a `label` field in the `POST /api/run` body. Bajutsu treats the label as
opaque. Bajutsu never parses the label and never matches it against config. Bajutsu also never
consults the label when deciding what you may run. Bajutsu refuses a value longer than 120
characters rather than shortening it unannounced. You learn about the limit up front instead of
finding a truncated label in the history.

### Managing orgs

An **org** is a tenant of a hosted deployment. Its membership decides two matters:

- which GitHub logins, GitHub organizations, and GitHub Teams may sign in as it;
- which Team among them may write.

The server admits the Team that may write too. That Team needs no second entry to be able to sign
in. A deployment that runs against a database keeps that membership there, not in the config file.
The **Orgs** entry of **Admin** is where an admin edits the membership (BE-0375). The entry
appears for an admin on such a deployment and nowhere else. On any other deployment the server
declines to list orgs, which keeps the entry hidden.

Each row shows these items:

- an org's slug;
- the count of members, GitHub organizations, and GitHub Teams it holds;
- its editor Team;
- the org's display name, when that differs from the slug the row already leads with.

The Orgs entry offers three actions:

- **Create** takes a slug and an optional display name. The new org starts with no members at all.
  Nobody can sign in as it until you fill in its membership. The page says so inline, so that an
  empty tenant does not read as a bug. The server refuses the slug `default`. A sign-in matching no
  org lands there, including every admin admitted by the admin-Team bypass. A real tenant there
  would thus take the namespace an admin recovers through. The `default` row still appears in the
  list. The list marks that row as the fallback and greys out both its controls. An admin who
  arrived that way is sitting in it.
- **Membership** opens a form that replaces all four fields at once. The form comes prefilled from
  what the server holds right now. A change takes effect on each member's next sign-in.
- **Delete** retires an org. Retiring signs out everyone signed in as that org at the same moment.
  Nobody keeps acting as the org on a Cookie issued beforehand. Retiring keeps the org's runs and
  audit history, and it keeps the slug reserved. The confirmation states all three consequences. A
  reader would otherwise discover none of them until afterwards.

The config file's `orgs:` block still decides which targets an org owns. An org created here owns
none until an entry there names some.

### Comparing targets

Once the bound config declares more than one [target](glossary.md#target-app-device), the
**Comparison** section appears in **Insights**. The section opens a
comparison across every target at once. The comparison writes nothing. The section answers a question
that a single [Stats](#stats--the-run-history-dashboard) dashboard cannot. One example is "the
Android target passes while the iOS target does not". Each target is one row, showing:

- its run count;
- its latest pass-rate;
- its flaky-rate (the share of its scenarios classified flaky over the window);
- the median (p50) and 95th-percentile (p95) per-run duration;
- a pass-rate trend sparkline.

Click a column header to rank by pass-rate, flaky-rate, or duration. The first click surfaces the
worst offender (lowest pass-rate, highest flaky-rate or duration). A second click flips the order. A
target with no runs yet charts as a blank row rather than a misleading zero.

Clicking a row opens that target's run history, newest first. The history is a drill-down across
every label, with no editing. The comparison ranks a config's targets rather than one partition of
them. The keyboard reaches the history too. Each row's target name is a button, so tab to the name
and press Enter or Space. The view writes nothing at all. Like the other dashboards, the view
re-presents verdicts that `run` already decided. The view never gates anything.

## Settings

The **Settings** item at the right end of the global menu opens the Settings screen. The screen holds the choices you
make about your own work. Settings is a full screen, not a dialog over the current screen.

The screen lists its entries on the left and shows the chosen entry's detail on the
right. On a narrow window, 640 pixels wide or less, the list and the detail stack. The detail then
carries a **Back to list** control. The Settings screen opens on **Config**.

Choosing another tab leaves the screen. The browser's back button returns to the view you came
from. The address names the screen and the entry, as in `?tab=settings&section=ai`. A link or a reload thus opens that screen on that entry.

The screen lists these entries, in this order:

| Entry | What it holds |
|---|---|
| **Config** | **Open config**, **View**, and **Compose from artifacts** (see [Choosing the active config](#choosing-the-active-config)). |
| **AI** | The provider, model, reasoning effort, and output language. |
| **Secrets** | A write-once field per secret that the bound config declares. |
| **Debug** | **Show UI outlines**, which draws a line around every element so the layout's nesting is visible. |

The AI and Secrets entries write nothing to disk. Those settings live in the running server's memory and reset
when `serve` restarts. For values that survive a restart, set `ANTHROPIC_API_KEY` / `AWS_*` before
launching. Use your shell or a `.env`.

**AI provider** picks the backend that authoring (Record and Crawl) uses. The choices mention an
Application Programming Interface (API) and Amazon Web Services (AWS). One choice also uses Single
Sign On (SSO).

- **Anthropic API**: the pay-per-token API, authenticated by the Claude API key set below.
- **Amazon Bedrock**: Claude through AWS, authenticated by your standard AWS credentials. This
  provider adds **AWS region** and **Bedrock model id** fields. A Bedrock id carries a provider
  prefix (for example `global.anthropic.…`). The bare Anthropic id has none.
- **Anthropic CLI (ant)**: Claude on your Pro/Max/Console seat. Access goes through the official
  Anthropic CLI's OAuth/SSO sign-in. You need no API key, and every path keeps full vision. Install
  the CLI in the environment that launched `serve`. A **Sign in with SSO** button then starts the
  browser sign-in for you. The button does the same as running `ant auth login` in that terminal.
  The button opens the browser on the machine running `serve`, so it works with a local
  `make serve`. On a hosted deployment, the server refuses the request (403). The operator signs the
  server machine in out of band.
- **Claude Code CLI (claude)**: Claude on your Claude Code Pro/Max/Console subscription. `serve`
  reaches Claude by shelling out to the `claude` CLI. You need no API key. Sign in once on the
  machine running `serve`. Use `claude setup-token` (or an interactive `claude` login). This
  provider ignores any `ANTHROPIC_API_KEY` in the environment. Billing thus stays on the
  subscription.

The picker starts on a placeholder. The picker has **no default provider**, and **Save** refuses
until you pick one explicitly. Each provider has its own fields:

- the API key;
- the Bedrock region and model id;
- the CLI sign-in.

Those fields appear once you select that provider.

Three overrides apply across providers:

- **Model** substitutes a specific model id for the default. Bedrock keeps its own prefixed id
  field.
- **Reasoning effort** trades speed against depth for the authoring agents. The Claude Code CLI
  provider alone honors it. The Anthropic API and `ant` adapters have no such knob and ignore it.
- **Output language**
  ([BE-0188](../roadmaps/BE-0188-configurable-ai-output-language/BE-0188-configurable-ai-output-language.md))
  fixes the language the AI writes its generated prose in. That prose covers `record`'s `from:`
  provenance and `crawl`'s streamed reasoning. Its default *auto* keeps today's behavior (record
  follows the goal, crawl stays English). The setting never affects the deterministic `run` verdict.
  The setting is also separate from a target's device locale (`runsOn.ios.locale`).

**Claude API key** (shown when you select the Anthropic API provider) is **write-once**. Enter a key
and **Save**. The page then shows the key masked and never displays it again. To change the key, set
a new one; **Clear** removes it. The key powers the Anthropic API provider (Bedrock uses AWS
credentials instead). The AI paths alone need the key: **Record** and **Crawl**. **Run** does not
need it. Since
[BE-0402](../roadmaps/BE-0402-run-alert-guard-drop-vision-fallback/BE-0402-run-alert-guard-drop-vision-fallback.md),
the Run alert guard is the native path alone (BE-0315). That path clears the common prompts with
no key and consults none.

**Scenario secrets**
([BE-0274](../roadmaps/BE-0274-serve-scenario-secrets/BE-0274-serve-scenario-secrets.md)) lists the
secrets that the *bound config* declares. These are the environment-variable names under the
config's `evidence.secrets` list. A scenario references them as `${secrets.X}`. For details, see
[Secrets](configuration.md#secrets-evidencesecrets) and
[BE-0032](../roadmaps/BE-0032-secret-variables/BE-0032-secret-variables.md). The panel shows one
**write-once** field per declared name. As with the API key, the field masks the value and never
displays it again. You can thus provision a scenario's credentials from the Web UI. You do not have
to `export` them or hand-edit a `.env` before launching `serve`.

A value set here materializes under its own declared name. A spawned **Run** / **Record** /
**Crawl** inherits it, so `${secrets.X}` resolves in the run. The panel always shows. When the bound
config declares no secrets, an empty-state message in the panel explains the feature. The panel
refreshes when you switch to a config with a different `evidence.secrets` list. You can set the
names that the config itself declares, never an arbitrary environment variable. Setting a secret is
an **admin** action on a role-gated deployment.

## Admin

The **Admin** item at the right end of the global menu opens the Admin screen. The screen describes the running server
and the interface itself. Every role sees the button. An action that changes something keeps its
own role gate.

The Admin screen works like the [Settings](#settings) screen, and choosing a tab of the global
menu leaves it. The screen lists its entries on the left and shows the chosen entry on the right. The address
names the entry, as in `?tab=admin&section=design` for the Design entry. The screen lists up to four
entries, in this order:

| Entry | What it holds |
|---|---|
| **Server** | The running server's configuration and version, with no input. |
| **Design** | The reference page of the design system. |
| **Orgs** | Org membership, for an admin on a database-backed deployment alone (see [Managing orgs](#managing-orgs)). |
| **Workers** | The live workers, for an admin on a database-backed deployment alone (see [The Workers entry](#the-workers-entry)). |

### The Server entry

**Server** is an entry, with no input, reporting the running server's configuration
([BE-0318](../roadmaps/BE-0318-serve-server-settings-tab/BE-0318-serve-server-settings-tab.md)). The
entry shows:

- the deployment mode (local or hosted);
- the bound config and its source;
- the backends this build can run;
- the runs and baselines directories;
- the trash retention window;
- the concurrency caps;
- the running version.

The most telling row is the **iOS test runner**
([BE-0292](../roadmaps/BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md)). The row
states:

- whether this build ships the bundled XCUITest Simulator runner;
- when it does, the Xcode and Simulator software development kit versions of the runner build;
- whether the bound config overrides the runner with an explicit `driver.runner.testRunner`.

That is the one fact that decides whether an iOS Simulator run can start at all.

A hosted deployment withholds the server machine's paths. Those are the config path and the runs and
baselines directories. Every other row shows either way. The entry takes no input. The entry
reports what the launch command and environment already resolved. The entry never writes anything
back.

### The Design entry

The **Design** entry is the reference page of the Web UI's design system
([BE-0553](../roadmaps/BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md)).
It needs no bound config, and it writes nothing. The page has two parts.

The first part lists the design tokens. A token is a Cascading Style Sheets (CSS) custom property
that `serve.tokens.css` defines. The page reads the list from `GET /api/design-tokens`. The page shows these tokens:

- the palette and the status pairs;
- the type, spacing, and shape scales;
- the layout measure;
- the motion tokens.

Each sample takes the value of the active appearance mode. Switching between **Light** and
**Dark** in the appearance menu thus restyles the page.

The second part is the **component catalog**. The catalog covers seven groups:

- actions, status, and navigation;
- data, input, and layout;
- overlay.

Each component appears once for each appearance mode, dark and light. Each cell draws every state
the component has:

- normal, hover, and focus;
- inactive and error;
- any state that suits one component alone, such as selected or checked.

A caption under each component names the tokens it reads.

Components are plain template functions in `serve.components.mjs`. A function returns a string of
Hyper Text Markup Language (HTML). The `.bj-*` rules in `serve.components.css` style that string. Those rules take every
value from a token rather than a literal. A test fails on any hex value, corner size, or font
size written as a literal in the CSS layers. The same token names also drive the embedded report. A
second test keeps the standalone report's own palette equal to the token values.

### The Workers entry

**Workers** lists every worker that the server knows, one row per worker (BE-0558). A worker is
listed while its last poll is newer than the lease timeout. The server routes queued jobs by the
same rule. The entry appears for an admin on a database-backed deployment and nowhere else, because
a worker belongs to no org and its capabilities name the machine that runs it.

Each row summarizes one worker:

| Column | Content |
|---|---|
| **Worker** | The worker id, with its host operating system. |
| **Runs on** | The platforms, then the device kinds and connected devices. |
| **Jobs** | The ids of the jobs that the worker holds, or "idle". |
| **Last seen** | The age of the last poll or heartbeat, such as "4 s ago". |

Select a row, or its **Details** button, to open the worker in a panel at the right edge. The panel
sorts every token that the worker advertises:

- **Runs on**, **Machine**, and **Execution** name each axis, such as the platforms it drives, the
  platforms it can build, and the config sources whose commands it may run.
- **Step capabilities** and **Target settings** are tables with one row per name and one column per
  route. A mark says that the worker serves that name on that route.
- **Other** holds any axis the page does not know yet, and **All tokens** lists the raw strings.

The list is fetched when the entry opens and again on the refresh button. The page does not poll, so
it shows the time of the fetch beside the button. With no live worker, the page says that no worker
polled within the lease timeout. Queued jobs wait until a worker starts.

A job stays queued for one of three reasons, and this table tells them apart: no worker runs, no
worker advertises a capability that the job requires, or every worker is busy.

### How screens are built

Every screen follows the same component method, and the catalog above is its runtime. The method
has four layers:

- **Tokens.** `serve.tokens.css` defines every palette value, type size, space, and corner size.
- **Components.** `serve.components.mjs` holds one pure render function per component.
- **Events.** Each screen root carries one delegated listener.
- **Styles.** Three CSS layers style the markup the components return.

A render function takes plain data and returns an HTML string. A screen imports the entry it
needs through `component(id)` or the `COMPONENTS` map. A screen never copies catalog markup into
a template of its own. The Design tab draws the same render functions. The catalog cannot drift
from the screens that users see.

An interactive element names its action in a `data-action` attribute. The one delegated listener
on the screen root dispatches on that name. The modules record the exceptions that keep their
own per-element listeners. The exceptions are drag and resize, and the server-sent event
hookups. They also cover the file-upload zones, and listeners on `document` or `window`. The
last one is the report bar and triage panel. The Replay and Evidence screens share that panel.

The shell inlines the style layers in one fixed order. `serve.tokens.css` comes first, and
`serve.base.css` follows it. `serve.components.css` holds the `.bj-*` component rules.
`serve.views.css` holds the per-view rules. No view rule restyles a `.bj-*` component.

The modules form an acyclic graph in three tiers. `serve.pure.mjs` sits at the bottom, and it
imports nothing. The pure layer holds `esc` and the other data helpers. It touches no
Document Object Model (DOM) and runs no fetch. `serve.components.mjs` sits above it, and the
components import the pure layer alone. `serve.core.mjs` is the one small shared module. It
holds the fetch wrapper and the cross-screen state. `serve.theme.mjs` holds appearance and
motion. `serve.settings.mjs` holds the Settings and Admin sections. Screen modules sit at the
top, and imports point downward. A node test renders every catalog component with no DOM or
fetch shim. The layering makes the shim-free rendering possible.

The report surfaces follow the same method. `report.js` uses the app modules' style, and it
delegates its listeners on its root. The report page and the serve embed each inline
`report.js` as a classic script. Module syntax stays out of the file. The standalone report
pages share `_report_base.css`. The design tokens generate that base, and each page adds the
rules it alone needs.

### Content width

A screen lists entries on the left and shows one on the right. It draws the chosen entry's
content in one of two widths. Every panel in the right column carries one of them:

- **Narrow** (`bj-content-narrow`) holds the panel to a readable measure. The panel does not
  stretch across the window. The cap is the `--measure-narrow` token. Every Settings and Admin
  entry is narrow, whatever it holds. Those screens took their size from a modal. A table that
  Admin gains later stays narrow too.
- **Full** (`bj-content-full`) has no cap and uses the whole column. Every Insights section is
  full. The target comparison is the reference case.

The variant follows the screen. It does not follow the kind of content in the panel.

The **Layout** group of the component catalog draws both widths side by side.

## The Run screen

**What it does**
([BE-0555](../roadmaps/BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md)).
The **Run** screen holds one form that starts work. The sidebar lists its three modes under **Run**,
and picking one switches the form:

| Mode | What it starts | Section |
|---|---|---|
| **Run** | A deterministic run of a scenario. The mode was called Replay before. | [Replay](#replay--run-a-scenario-and-read-its-report) |
| **Record** | An AI recording from a goal. | [Record](#record--author-a-scenario-from-a-goal) |
| **Crawl** | An AI crawl that maps the app's screens. | [Crawl](#crawl--explore-the-app-and-map-its-screens-live) |

The forms keep their fields. This section covers the two inputs a run needs: the scenario and the
binary.

**The scenario.** Drop a `.yaml` file, or a `.zip` of a scenario tree, on the scenario drop zone. The
server writes the files into the open target's scope and selects the scenario to run.

Two routes that already existed take the upload. `POST /api/scenario` takes one YAML file, and
`POST /api/scenarios/upload` takes a zip. A scenario of the same name is overwritten in place, and
the status line says so.

The **Scenario** picker lists the scenarios of the bound config. A scenario you saved in
[Authoring](#authoring--capture-edit-and-enrich-one-scenario) stays one click away.

**The binary.** The **Binary** field is optional. A web target needs no binary, so the form hides
the field there. What you can do in the field depends on your role:

| Role | What the field offers |
|---|---|
| admin | Drop a zipped `.app`, an `.ipa`, or an `.apk`. The upload goes to `POST /api/artifacts/binary`, which stays admin-only. |
| editor | Pick a binary that the org already stores. The list comes from `GET /api/artifacts/binaries`. |

The editor-tier route `GET /api/artifacts/binaries` lists each stored binary. An entry carries a
digest, a size, and a time. The list holds 200 entries at most. Where the server keeps binaries in a local cache, the list runs newest first. An object store lists them in digest order.

The run names the chosen binary through the job-scoped override `binaryArtifact`. The override
rides on `POST /api/run`
([BE-0431](../roadmaps/BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md)).
The override rebinds nothing, and the org's bound config keeps its binding. The form forgets the
chosen binary when a run starts.

The override needs a job queue with workers. A server without a queue answers `400` and says why. A
fan-out run ignores the binary.

**Who may do what.** Admin and editor may run. Viewer may not. Uploading a binary stays an admin
action. An upload changes what every later run in the org serves.

**After a run.** A finished run shows an **Open in Evidence** button. The button opens the run in
the [evidence library](#evidence--the-library-of-past-runs-and-crawls).

**Compose from artifacts** stays in **Settings** under **Config**. Composing binds a config (see
[Choosing the active config](#choosing-the-active-config)).

## Record — author a scenario from a goal

**What it does.** Explores toward a natural-language goal with AI. Writes the resulting scenario,
turn by turn. The mode is the `record` command in the browser.

**How to use it.**

1. Type what you want in **Goal (natural language)**. One example is "increment the counter twice
   and check it reads 2".
2. Pick a **Target**. On iOS, also pick a **Device** (use the refresh button beside it to re-list
   simulators). On web, you can tick **show browser (headed)**. A visible Chromium window then
   authors in slow motion instead of the default headless browser.
3. Optionally set **Save as**, the file name for the scenario. A blank name defaults to
   `generated.yaml`. If the name already exists, Bajutsu appends the run's date-time. Nothing gets
   overwritten.
4. Choose the iOS options. **erase device first** wipes the simulator so the app starts from
   onboarding. **disable alert-dismiss** turns off the vision alert guard for this authoring run.
5. Click **Generate scenario** (**Stop** aborts). The agent's turn-by-turn progress streams into the
   log.

**What happens.** When authoring finishes, the YAML appears in the **Generated scenario** panel.
Edit it there if you like, then click **Save**. The button stays greyed out until you have something
to save. The mode writes the scenario under the target's scenarios directory. The scenario then
appears in the **Scenario** picker of the Run mode, ready to run. [Recording](recording.md)
explains how the authoring loop and the alert guard work.

**Run it in place.** The **▶ Run** button sits beside Save. The button runs the panel's current
content without switching modes. The button also stays greyed out until YAML exists. That content is
either the newly authored scenario or YAML you pasted or edited by hand. A run-result pane opens
with the live log and the finished report. **Stop** cancels the run, and a close button dismisses
the pane. The verdict is the deterministic runner's, the same as in the Run mode.

**Readiness (doctor).** A **Readiness** panel with a **Check** button sits in the form. The panel is
the `doctor` command in the browser, shared by the Record and Run modes. The panel reports two
halves:

- the runnability checks:
  - whether each required tool is present;
  - whether a Simulator has booted;
  - whether the web target's page is reachable;
- once the environment can run, the current screen's convention score. The score is a **Ready** /
  **Partial** / **Blocked** grade with the stable-id coverage and a what-to-fix list (unnamed
  controls, off-namespace ids, duplicates).

The panel probes the machine's environment. The panel changes nothing, uses no AI, and never gates a
run.

## Replay — run a scenario and read its report

**What it does.** Runs a scenario deterministically and embeds its report. The **Run** mode of the
Run tab, once named Replay, is the `run` command in the browser. The [Evidence](#evidence--the-library-of-past-runs-and-crawls) tab lists
past runs for reading.

**Run.**

1. Pick a **Scenario** and a **Target**.
2. On iOS, pick the **Simulators** to run on. The form boots shut-down simulators first. Pick two or
   more to run scenarios in parallel across them, and **Workers** tracks the count.
   **erase device first** and **disable alert-dismiss** apply as in Record. On web, tick
   **show browser (headed)** to watch the run in a visible Chromium window.
3. Click **Run** (**Stop** cancels). The output streams live in the log. On completion, the run's
   `report.html` embeds beside the log. Before a run, you also have the same **Readiness** panel as
   on Record (see above). One click answers whether your environment is ready and your app is
   addressable. The answer is advisory.

**Cancelling a run does not discard it.** **Stop** asks the runner to finish on its own terms. The
runner marks every scenario it did not complete as not passing, with the reason `cancelled`. The
runner then writes the report that an ordinary non-passing run writes. The cancelled attempt appears
in the Evidence library like any other non-passing run. There, two cases stay distinguishable:

- "this scenario was never run";
- "someone started this scenario, then cancelled it".

You may cancel a run before its first scenario starts (while a Simulator boots or the app builds).
Such a run still stops outright and leaves no report. The run has reached no verdict yet to
preserve. **Stop** in the Record and Crawl modes behaves as before for the same reason. Neither mode
reaches a verdict of its own.

**Fan out to workers.** The checkbox turns the Run form into a fan-out
([BE-0465](../roadmaps/BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md)).
A fan-out queues one job per chosen scenario. The server routes each job by its target's platform
(BE-0484). Any worker serving that platform can take the job, whether local or in a device cloud.
The form names no placement. The checkbox works for every target, a web target included.
**Apply & re-run** from triage unchecks the checkbox, so a re-run goes back to one run.

With **Fan out to workers** checked, the form dispatches a fan-out instead of one run:

1. Pick scenarios in the multi-select, or check **All scenarios**. Either way, the form sends every
   chosen name explicitly. Someone may save a file between the listing and the dispatch. That save
   cannot move a row onto the wrong scenario.
2. Note which fields disappear, because a fan-out ignores them:
   - the device picker and **Workers**;
   - **erase device first**, **show browser (headed)**, and **disable alert-dismiss**;
   - **Readiness**;
   - the single scenario's select, View, and grade.
3. Click **Run**, which posts to `POST /api/run-set`. The route needs the editor role, like a single
   **Run**. A refusal shows in the status line: 400 for a bad request and 403 for a missing role. A
   full queue never refuses a fan-out, since its jobs wait for a free slot at lease time.

A **run-set panel** then lists one row per dispatched job, in request order. Each row polls its job
about every two seconds. The polling lasts until the job finishes, ends unsuccessfully, or errors. A
row shows its state and a **report** link once the run exists. A row also shows the notice when no
worker can take the job. A row ends as unknown when the server no longer tracks the job (after a
restart). **Stop all** still sends the row's cancel.

Expanding a row streams that job's log. One log streams at a time, so a large fan-out never holds a
stream per row. **Stop all** cancels every unfinished row.

Under the log panel, a **Generate code** bar exports the selected scenario as a native test. The bar
uses the same codegen as the [Authoring](#authoring--capture-edit-and-enrich-one-scenario) tab. The bar
thus sits where you have run a scenario.

Inside the embedded report, a visual check has an **Approve** button. The button promotes that run's
captured screenshot into the visual baseline. The `approve` CLI command makes the same promotion.
The next run then compares against the new baseline. This behavior is the review step of the run →
review → approve → re-run loop. [Reporting](reporting.md) shows what each report section contains.

**Triage a non-passing run.** A run may not pass. A **Triage** button then appears in the bar of its
newly finished report. The Evidence library offers the same button for a stored run in review mode.
The button is the `triage` command in the browser. You can thus ask why a run did not pass without
dropping to a terminal. Click it, then **Diagnose**. Triage reads the context that the run stored
about what broke. Triage reports a root-cause summary, the implicated step, and suggestions. The
default is the deterministic rule-based agent. Tick **Claude** to diagnose with the Claude
investigator instead. The checkbox works once you configure an AI provider (see
[Settings](#settings)).

Triage can sometimes propose a mechanical fix:

- rename a selector id;
- disambiguate a match;
- raise a timeout.

Triage then shows the fix as a **diff** against the selected scenario source:

- **Apply fix** writes the patch back through the same validated save path that the Authoring tab uses.
- **Apply & re-run** writes the patch and at once re-runs the scenario to confirm the fix.

Triage writes the fix on that explicit click and at no other time. Nothing gets edited
automatically. The run's pass/fail verdict comes from the deterministic run, and AI never
recomputes it. In the Run mode, Triage previews and applies against the form's scenario and
target. From the Evidence library, Triage uses the run's own scenario and target instead.
Both **Triage** and its fix need the editor role.

## Evidence — the library of past runs and crawls

**What it does**
([BE-0554](../roadmaps/BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md)).
The Evidence tab is the screen the Web UI opens on. The tab has three panes:

- the list of every stored run and crawl, on the left;
- the report of the run you pick, in the middle;
- an action pane for the selected step, on the right.

The report holds the run's evidence: screenshots, video, logs, and network captures. The tab carries
no control that starts a run. A reviewer who reads results thus passes through no target picker. The
tab began as a view of past runs that offered no way to change them
([BE-0545](../roadmaps/BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab.md)). The tab now also
holds the history lists that the Run and Crawl modes used to carry.

Everything on the screen comes from stored run data. The tab involves no device and no AI, and it
decides no verdict.

**The run list.** Runs appear newest first. Each row shows these items:

| Item | What it shows |
|---|---|
| Thumbnail | The last screenshot of the step that did not pass, else the first screenshot |
| Dot, run id, platform | The verdict, the run, and the backend that drove it |
| Counts and scenario names | Passed scenarios against the total |
| Failing step | The scenario, step, action, and reason of the first step that did not pass |
| Badges | `video`, `network`, `log`, and `crash`, for the evidence the run holds |
| Time | When the run started, read from its run id |

A run recorded before a fact existed shows no thumbnail or badge for that fact, never a wrong one.
A device condition can leave a run with no matching device
([configuration](configuration.md#device-conditions-runson)). The counts then add those records as
`N n/a`.

**Search and filters.** The search box matches these fields:

- the run id, label, target, and platform;
- the scenario names;
- the action and reason of the step that did not pass.

The filters take one row beside the search box. The **Filters** button opens a popover of options.
The count on the button is the number of filters that are on. A click outside the popover or the Escape
key closes it. **Clear filters** in the popover turns them all off. Verdict, Time, and Platform
offer one choice each, and choosing the one that is on clears it. Evidence is a set of checkboxes.

| Group | Options |
|---|---|
| Verdict | `Failed`, `Passed` |
| Evidence | `Video`, `Network`, `Log`, `Crash`; a run must hold every ticked kind |
| Time | `Last 24 hours`, `Last 7 days`, `Last 30 days` |
| Platform | One option per backend among the listed runs |

The list also follows the header's [label](glossary.md#label) selector. An empty list says
`no runs yet`. A list that the filters empty says so. A list that the tab could not read says that
instead.

**The report.** Clicking a row opens the run's `report.html` in the middle pane. The report keeps
these parts:

- its Steps table and video playback;
- its element-tree viewer and visual comparison.

The embedded copy drops the header facts that the row already shows. The copy takes its palette from
the Web UI's design tokens and follows its appearance mode. The bar above the report holds **download .zip**, **open full report**, and
**Copy link**. Clicking a step row inside the report selects that step. The action pane and the
address bar then follow the selection.

**The action pane.** The pane shows the run's facts, then the selected step. Before you select a
step, a run that did not pass shows its first failing step. The pane offers these actions:

- **Go to the failing step**: scroll the report to that step and mark it.
- **Copy link**: copy a URL to the run or the selected step.
- **Open in Authoring**: load the scenario in the Authoring tab's Edit mode at that step. The editor reads
  this run's evidence.
- **Download .zip**: download the run's archive.

**Review mode.** The **Review mode** toggle adds the two actions that change stored state:

- **Triage** in the action pane, on a run that did not pass. It works as in
  [Replay](#replay--run-a-scenario-and-read-its-report), with the run's own scenario and target.
- **Approve as baseline** on the report's visual checks.

The toggle appears for the editor role alone. The server enforces that role on both actions. Review
mode resets each time the page loads.

**Compare two runs.** Tick two runs in the list, then click **Compare**. The button turns on when
both runs carry the same scenario content fingerprint. A run of an edited scenario would line its
steps up against different steps. The middle pane then shows a table with one row per step. The
table aligns the steps by position and shows these items:

- each run's outcome, action, and duration;
- the duration difference, the later run minus the earlier one;
- a mark on each row where the outcomes differ.

The header names the first differing step. Below the table, both reports open side by side. Each
report scrolls to that step. Two runs can share more than one scenario. A picker then chooses the
scenario to compare. The comparison shows recorded facts. It does not say which run is right. **Back
to the report** in the action pane leaves the comparison. The
[Flaky](#flaky--the-ranked-flaky-scenario-surface) section links to a comparison too.

**Past crawls.** The **Crawls** switch above the list shows past crawls instead of runs. A crawl
writes no `manifest.json`. The list reads the `screenmap.json` that every crawl streams instead.
Each row shows the run id and its screen, transition, and `crash` counts. Picking a row draws the
stored screen map in the middle pane. The map shows the screens and the transitions. The pane also
links to the crawl's `crashes/` and `flows/` scenario files. The action pane then offers two
actions:

- **Open in Crawl**: reopen the map in the Crawl mode as an interactive graph that changes nothing.
- **Continue exploring**: continue the crawl live. The action appears when the crawl stopped with
  screens left to explore.

The [Crawl](#crawl--explore-the-app-and-map-its-screens-live) section covers both actions.

**Delete.** A row's trash button moves a run or crawl to the
[Trash](#trash--restore-or-permanently-delete-a-deleted-run)
([BE-0239](../roadmaps/BE-0239-deletable-runs-serve/BE-0239-deletable-runs-serve.md)). To move a
batch, tick the rows or **select all**, then use **Delete selected**. The move takes the report,
screenshots, video, and network capture along. A deleted run stays restorable there for the
retention window. Deleting is an editor-level action.

**Links into the list.** A [Stats](#stats--the-run-history-dashboard) drilldown and a run-set link
narrow the list to their runs. A line above the list names the filter. Its **clear** link returns to
the whole library.

### Share a run, scenario, or step by URL

A Uniform Resource Locator (URL) can name one run. The URL may also narrow down to one scenario or
one step
([BE-0544](../roadmaps/BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md)). A
recipient who can sign in to the server opens it and lands on that spot. The URL grants no access by
itself.

```
/?tab=evidence&run=<runId>&scenario=<sid>&step=<phase>-<n>&compare=<runId>&org=<slug>
```

| Parameter | Required | Meaning |
|---|---|---|
| `tab=evidence` | Yes | Opens the Evidence tab. |
| `run` | Yes | The run id. |
| `scenario` | No | The scenario's evidence directory inside the run. A multi-engine run adds the engine, as `<engine>/<sid>`. A run split by `runsOn` conditions adds its `run-NN` directory. |
| `step` | No | The step table (`setup`, `main`, or `cleanup`) and the step's recorded index there. Needs `scenario`. |
| `compare` | No | A second run id. The page opens the comparison of `run` and this run. |
| `org` | No | The organization that holds the run, on a deployment with organizations. |

**Make a URL.** Picking a run in the tab writes its URL into the address bar. Selecting a step in
the report narrows that URL to the step, and comparing two runs adds `compare`. **Copy link** in the
report bar copies the run's URL. In the tab's report, the link button on a scenario or a step row
copies the narrower URL. A step that did not run has no button. The Run mode's report bar has
**Copy link** too, and that URL opens the Evidence tab. A browser offers the clipboard in two cases
alone. One is Hyper Text Transfer Protocol Secure (HTTPS), and the other is `localhost`. Elsewhere,
a dialog shows the URL for you to copy.

**Follow a URL.** The report opens even when the label selector hides the run from the list. With
`scenario`, the report expands that scenario and scrolls to it. With `step`, it also opens the Steps
tab and any folded group, then outlines the row. The report may be unable to name the spot. The run
still opens then, and a notice says that the spot is not available. That happens with a stored
report from an older version that `serve` cannot render again. With `compare`, the page opens the
comparison of the two runs instead. A `scenario` then picks the scenario to compare.

**Organizations.** When `org` names another organization you belong to, the page asks before it
switches. When you do not belong to it, the page says `Run not found.` A deleted run gets the same
message. A URL thus does not reveal whether a run exists.

**A local server.** A `serve` bound to the loopback address yields URLs that open on that machine
alone.

## Crawl — explore the app and map its screens live

**What it does.** Explores the app breadth-first. Draws the reachable screens as the crawl discovers
them. The drawing includes the transitions between them. The mode is the `crawl` command in
the browser. Crawl is a **discovery tool, never a pass/fail gate**. The exploration engine is
deterministic: screen identity, transitions, and `crashes`. The AI provider chosen in **Settings**
proposes *what to try*.

**How to use it.**

1. Pick a **Target** and set **Workers**. Workers are parallel browser processes or, on iOS,
   simulators sharing one screen map. On iOS, also pick the **Simulators** to crawl on.
2. Set the budget: **Max screens** (default 50) and **Max steps** (default 200). The crawl stops at
   the first limit reached.
3. Choose the platform options. iOS has **erase device first** and **disable alert-dismiss**; web
   has **show browser (headed)**.
4. Click **Start crawl** (**Stop** aborts). Progress reports into the status line and the
   **Console**.

**What you get** (three views beside the form):

- **Screen map**: the graph of discovered screens and transitions, drawn live as the crawl advances.
  Zoom with the **−** / reset / **+** controls. Some screens are the same UI in a different
  transient state (an empty versus a filled form). Those collapse into one node that you can expand
  in place.
- **Exploration plan**: the plan tree of still-untried operations per screen, with a progress bar.
  **show pruned** toggles the operations that the crawl pruned as duplicate global controls (a tab
  or nav bar explored once). Pruned operations appear struck through, and clicking one resumes it.
- **Console**: the crawl's progress log.

Clicking a screen in the map opens a **screenshot lightbox**. The lightbox shows the enlarged
screen. Use **‹** / **›** to step to a transition into or out of that screen. Hotspots mark the spot
of each transition.

**Past crawls.** The [Evidence](#evidence--the-library-of-past-runs-and-crawls) tab lists past
crawls under its **Crawls** switch. Deleting
a crawl happens there too. **Open in Crawl** in that tab's action pane reopens a crawl's screen map
here, **read-only**. The map is the same interactive graph, drawn from the stored map with no
re-crawl. A **past crawl** badge keeps you from mistaking the map for a live run. The live form stays
greyed out while the map shows. Beside the map, you get direct links to the run's scenario files:

- `crashes/*.yaml` (a replayable `crash`);
- `flows/*.yaml` (a reachable screen).

Each link opens the raw YAML, ready to run with `bajutsu run`. Click the badge's **✕** to leave the
past crawl and return to the live crawl form.

**Continue a past crawl**
([BE-0181](../roadmaps/BE-0181-crawl-continuation/BE-0181-crawl-continuation.md)). An open past run
may have stopped on a budget with screens still left to explore. In that case, a
**▸ continue exploring** button appears on the map header. The Evidence tab's **Continue exploring**
action does the same. Either way, the crawl leaves the past map and continues that run live. The
continuation re-explores the run's whole remaining frontier.
The frontier is every screen with untried operations. The results append to the same map. The
continuation uses the current **Max screens** / **Max steps**. You can thus raise the budget in the
same step. The continuation also uses the **Workers** / picked simulators to run in parallel.

You can also tap a struck-through **pruned** operation while a past run is open. The tap likewise
resumes exploring that one branch alone. Both are deliberate actions. A past map changes
nothing until you ask to explore. Nothing thus drives a past map by accident.

The [CLI reference](cli.md#crawl) covers these topics:

- the screen map;
- the fingerprint that identifies a screen;
- the web-versus-iOS differences.

## Trash — restore or permanently delete a deleted run

**What it does**
([BE-0239](../roadmaps/BE-0239-deletable-runs-serve/BE-0239-deletable-runs-serve.md)). Lists the
runs moved to the trash, each with its deletion time. A delete from the Evidence tab moves a run or
a crawl there. Regular runs and crawl runs share one trash. A soft delete is not destructive: the
run leaves the Evidence list but its bytes stay. **Restore** thus returns the run, intact, to that
list.

**The retention window.** A run may outstay the retention window in the trash. The trash then
permanently removes it. The window comes from `BAJUTSU_RUN_RETENTION_DAYS`. The default is 30 days.
Set the variable to `0` to keep trash until someone deletes it by hand. The purge is lazy. The purge
happens on the next history or trash read, not on a background timer. Nothing runs when the server
is idle. The header states the window in effect.

**Delete forever.** Each trashed run also has a **Delete forever** action. The action skips the
window and erases the run's bytes at once. Because the action is irreversible, a hosted deployment
reserves it for **admin** users. A local, single-user `serve` has no roles, so the action is always
available there. The action asks for a distinct, emphatic confirmation.

The server writes every delete, restore, and permanent purge to the audit log. The server also emits
an `oplog` event (`run.soft_deleted` / `run.restored` / `run.purged`). An operator can thus trace
who removed which run and when.

## Authoring — capture, edit, and enrich one scenario

**What it does.** Works on one open scenario in three modes. The **Capture** / **Edit** / **Enrich**
buttons choose the mode. Switching mode never reloads the scenario or drops unsaved YAML edits.

**Capture**: build a scenario by clicking a live screenshot.

1. Pick a **Target** and click **Start capture** to begin a live capture.
2. Set **Action mode** to **tap** or **type** (for **type**, fill in **Text to type**). Then click
   on the screenshot to record each action.
3. Click **Finish & save** to write the captured flow.

**Edit**: fix a step against a screenshot, from a past run or the live screen.

1. Choose a **Scenario** and click **Load**. The **Run** picker lists that scenario's own past runs
   and no others. A chosen run's steps thus line up with the scenario instead of mismatching without
   notice. Pick a **Run** to step through its captured screenshots.
2. If no prior run exists, click **`Start live session`**. The button boots the target so that you
   can pick against its current screen. Edit needs no run. **`Stop session`** ends the live
   connection without saving.
3. Step through with **← Prev** / **Next →**. The label shows the loaded step.
4. Click on the screenshot to re-target the loaded step, then **Apply** the change to the YAML.

A run-backed screenshot shows the moment after the step acted. A click resolves against the tree of
that same moment ([reporting](reporting.md#reporthtml)). A step that navigates thus shows the screen
it reached, not the screen it targets. Re-target such a step against the live screen (step 2)
instead.

**Enrich**: add suggested assertions.

1. Load a scenario, then click **Enrich**.
2. The **Proposed assertions** panel lists suggestions. **Accept** folds them into the YAML, and
   **Dismiss** discards them.

**The YAML editor** (shared by all three modes) validates as you type. A debounced check runs the
same `bajutsu lint` rules. The check shows line-anchored diagnostics in two ways:

- a gutter marker on each offending line;
- a clickable problems list.

Click a finding to jump to its line. The scenario JSON Schema also drives lightweight key completion
(Ctrl/⌘+Space). The schema drives hover descriptions too. This validation is deterministic and
AI-free. Click **Save** to write the scenario. [Scenarios](scenarios.md) describes the grammar these
checks enforce. [selectors](selectors.md) describes how Bajutsu grades selectors.

**The determinism audit badge** grades the same live YAML for stability, alongside the lint check. A
grade badge sits in the editor header. The badge reads **Stable** / **Moderate** / **Fragile**, with
the ratio of `id`-based selectors. A findings list below the editor names each determinism risk:

- a selector below the stability ladder;
- a `wait` with no concrete condition;
- a raw-coordinate gesture.

The badge is the [`audit`](cli.md) command's static score in the browser. The score changes nothing,
uses no device and no AI, stays purely informational, and never gates. The Run mode shows the
same badge for the scenario you have selected. The stability signal is thus visible both where you
write a scenario and where you run it.

**Generate code**: export the loaded scenario as a native test, without leaving the browser. Load a
scenario, then click **Generate code**. The result opens in a viewer, with no editing, where you can
**Copy** or **Download** it. The viewer derives the filename from the scenario and destination.
Examples are `LoginUITests.swift` and `login.spec.ts`. The destination follows the target's backend:

| Backend | Destination |
|---|---|
| iOS | **XCUITest** |
| Web | **Playwright** |

The UI thus offers the one format that the target supports. This is the [`codegen`](codegen.md)
command surfaced in the UI. The command is a structural mapping from the scenario to the target
framework's idiom. It runs no device, no AI, and computes no verdict. Its known limits are
`codegen`'s own.

## Insights

**What it does**
([BE-0555](../roadmaps/BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md)).
The **Insights** tab is one screen over the run history. The screen lists its sections on the left
and shows the chosen section on the right. On a narrow window, 640 pixels wide or less, the list and
the section stack. The section then carries a **Back to list** control. The screen lists these
sections:

| Section | What it shows |
|---|---|
| **Stats** | The run-history dashboard. |
| **Flaky** | The scenarios ranked by verdict flips. |
| **Coverage** | The E2E coverage map for a target. |
| **Comparison** | The targets side by side, shown when the bound config declares several targets. |
| **Usage** | The AI token-usage and cost dashboard. |

Every section reports and advises. None decides a verdict. The sections are single-column pages
and do not tile.

A row in Stats, Flaky, or Comparison opens the
[evidence library](#evidence--the-library-of-past-runs-and-crawls) filtered to its runs.

The standalone pages keep working, so a shared link still opens. They are `GET /stats`,
`/flakiness`, `/usage`, and `/coverage`. A page and its section render from the same code. The sections below
describe each one.

## Stats — the run-history dashboard

**What it does.** Renders the summary run-stats dashboard across the server's run history. The section
is the `stats` command in the browser. The section is **read-only and advisory, not a verdict**. The
dashboard shows these items, summed up from each run's stored `manifest.json`:

- pass-rate over time;
- the slowest and flakiest scenarios;
- hotspots where runs do not pass;
- run volume.

Every scenario row names the content fingerprint behind its series. Editing a scenario between runs
starts a second series, which reads as its own row, not a repeat.

The dashboard sums a window of the newest runs. The Evidence tab's run list always covers that
window. With a database, the dashboard and the run list read the same window. Without one, the run
list carries no cap, so the dashboard's window sits inside the list. Either way, a drilldown opens a
list that agrees with the row behind it.

**How to use it.** Open the section to load the dashboard. Use the refresh button to recompute the
dashboard over the current run history. The section involves no device, AI, or run.

## Flaky — the ranked flaky-scenario surface

**What it does.** Ranks the server's run history by verdict flips. The measure is how much each
scenario's verdict flips at a constant content fingerprint. The section is the `flakiness` command in
the browser. The section is **read-only and advisory, not a verdict**. The section sorts scenarios
flaky-first by verdict flip rate. Each row shows these items:

- the pass/fail counts;
- the scenario's class (`flaky` / `deterministic` / `unproven`, reused from the determinism audit);
- links to the evidence of the representative passing and failing runs;
- a **compare** link that opens those two runs side by side in the
  [Evidence](#evidence--the-library-of-past-runs-and-crawls) tab.

A wired-up database lets the section group runs from each row's provenance stamp (org-scoped).
Otherwise, the section builds the same records from each run's stored `manifest.json`.

**How to use it.** Open the section to load the ranking. Use the refresh button to recompute the ranking
over the current run history. The section cannot group a run with no scenario fingerprint or no recorded
verdict. The section reports such a run as skipped. The section involves no device, AI, or run.

**Diagnosing a flaky scenario.** Start from a flaky scenario that this panel names. The AI cross-run
*fix proposal* then reads that scenario's passing and failing runs together. The proposal explains
the delta. The proposal is a CLI feature, `bajutsu triage --flaky` (see the
[CLI reference](cli.md#cross-run-flaky-triage---flaky)). The design keeps the proposal in the CLI
alone. This panel is the deterministic ranking (no AI). The cross-run proposal needs an AI provider
and stays a reviewable diff that a human applies.

## Usage — the AI token-usage and cost dashboard

**What it does.** Renders the AI usage and cost dashboard over the attributed usage ledger. The AI
paths record that ledger (record, crawl, triage, the alert locator). Like Stats, the dashboard is
**read-only and advisory, never a verdict or a gate**. The dashboard shows:

- headline totals (tokens and dollars for the time range);
- breakdowns by provider, model, command, and scenario;
- a provider/model comparison (cost per call and per scenario);
- a daily cost trend.

Every figure is a deterministic sum over the ledger, and the dashboard consults no model. A
subscription provider or an unknown model records tokens without a per-token price. The dashboard
shows those calls as unpriced (a "—") rather than a fabricated `$0.00`.

**How to use it.** Open the section to load the dashboard. Use the refresh button to recompute the
dashboard over the current ledger. The dashboard resolves the ledger from the target-merged `ai`
block, as the AI paths do. A `targets.<name>.ai.usageLedger` overrides the team-wide
`defaults.ai.usageLedger`. The dashboard covers the `serve` process as a whole rather than a single
target. The dashboard thus reads and sums every ledger that the config's targets name.

The ledger may hold no usage yet: the AI paths never ran, or persistence is off. The section
then shows an empty state that explains how to enable recording. The ledger defaults to
`runs/usage.jsonl`; `ai.usageLedger` moves it, and an empty string turns it off. The section involves no
device, AI, or run.

## Coverage — the E2E coverage map

**What it does.** Renders the E2E coverage map for a target. The section is the `coverage` command in
the browser. The command compares the suite's stable-id references with the app's declared
`subject.idNamespaces`. The map shows:

- per-namespace coverage;
- the gap list (declared namespaces that no scenario touches);
- off-namespace ids.

The run may bind a selector later. One example is a `${vars.*}` placeholder carrying a `totp` or
`email` step's output. Such a selector names no element. The map thus leaves the placeholder out
instead of counting its text as an id.

Selecting one or more past runs folds in the run-evidence dimensions:

- endpoints observed versus asserted. The dimension compares the union of those runs' `network.json`
  with the suite's network assertions;
- observed ids versus declared namespaces: from each run's `elements.json`.

Selecting a crawl alongside those runs adds the screens-visited dimension. The crawl records the
screens it discovered in its `screenmap.json`. The dimension counts the
discovered screens that the selected runs actually reached.

A dimension with nothing to measure says so rather than drawing a full bar. A target declaring no
namespaces has an empty denominator. Drawing that as complete coverage would tell the reader the
opposite of the truth. Like Stats, the whole view is **read-only and advisory, never a verdict or a
gate**. Every figure is a deterministic count, and the view consults no model.

**How to use it.** Pick a target and press **Compute** to render the map. The run picker offers runs
of that target's own scenarios and no others. A run of another target's scenarios carries evidence
that the map cannot place. Selecting runs adds the run-evidence dimensions. Selecting a crawl
alongside them adds the screens-visited dimension. The crawl list is **not** scoped that way,
because a crawl records no target to scope on. Pick one of the same app's crawls; a crawl of another
app measures as every screen unvisited. The section involves no device, AI, or run.

**Opening it directly.** `GET /coverage?target=<name>` renders the same map as a standalone page.
You can link or bookmark a coverage map the way `/stats`, `/flakiness`, and `/usage` already allow.
Add `&runs=<id>,<id>` for the run-evidence dimensions. Add `&crawl=<id>` for the screens-visited
dimension.

## Security and hosting

By default, `make serve` binds `127.0.0.1` with no authentication. That setup is safe on the
loopback interface alone. To expose the server beyond your own machine, you need a token
(`--token`). The token turns on authentication and Cross Site Request Forgery (CSRF) protection.
Binding a non-loopback `--host` requires a token. The [CLI reference](cli.md#serve) and
[self-hosting](self-hosting.md) cover these topics:

- team hosting on a single Mac (`--emit-launchagent`);
- the full hosted control plane (a bucket and a database);
- `--max-concurrent-runs` and `--evidence-store`.

**Signing in.** On an authenticated server, the first unauthorized response starts the sign-in. With
GitHub OAuth set up, the server sends the browser through it. Otherwise, a token prompt appears.
Enter the shared token, and a sign-in Cookie keeps you signed in from then on. On an open (local)
server, neither ever appears. A sign-in keeps your destination, such as a [shared
URL](#share-a-run-scenario-or-step-by-url). The GitHub sign-in lands on `/`. There the page restores
the query string it stored in the browser before leaving.

---

Screenshots of each screen are a planned follow-up; this guide stays text-based for now.
