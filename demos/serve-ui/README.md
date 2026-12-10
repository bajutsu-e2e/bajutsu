# Dogfooding the serve Web UI with the Playwright backend

This demo has Bajutsu test **its own** `serve` Web UI. The app under test is the serve single-page
app, driven by the **Playwright** backend ([BE-0041](../../roadmaps/BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md)).
Like [demos/web](../web), it needs **no Mac and no Simulator** and runs on Linux inside the same
toolchain as `make check`. The demo is a deterministic regression net for the Web UI: pass/fail
comes from machine assertions alone, never an LLM.

## What's here

| Path | Purpose |
|---|---|
| `dogfood.config.yaml` | `targets.webui` with `platform: web` + `subject.url` (the running serve) + `hooks.beforeRun` / `hooks.afterRun` (no `subject.id`) |
| `inner.config.yaml` | the config the inner serve loads: the web demo's `web` target, plus `zz-fanout-android`, an Android target that exists only to be fanned out ([BE-0465](../../roadmaps/BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md)) |
| `fanout/scenarios/` | the two placeholder scenarios `zz-fanout-android` dispatches; they are never run |
| `web-scenarios/` | a gitignored copy of `demos/web/scenarios` that `make web-scenarios` refreshes before each run; a fan-out zips this directory, and a `../web/scenarios` path cannot travel in it |
| `fanout/placeholder.apk` | a stand-in for the app `zz-fanout-android` names; dispatch refuses a missing app file, so it has to exist |
| `scenarios/shell-navigation.yaml` | the sidebar (Evidence / Run / Authoring / Insights / Trash) swaps the visible screen |
| `scenarios/appearance.yaml` | the appearance menu follows the OS preference and switches between Light and Dark |
| `scenarios/sidebar.yaml` | the sidebar defaults by screen, nests the Run modes, and keeps the toggle's choice |
| `scenarios/crawl-form.yaml` | the Crawl form holds the bound target and the default exploration budget |
| `scenarios/crawl-history.yaml` | a past crawl in the evidence library shows its screen map and, with a remaining frontier, offers "Continue exploring"; opened in the Crawl tab it is read-only (past-crawl badge) — driven off the committed `fixtures/crawl-runs` run |
| `scenarios/design.yaml` | the Admin → Design entry lists every token group (colors, status, type, spacing, shape, motion) of the design-token contract |
| `scenarios/modals.yaml` | the config sources sit inline on Settings; the AI provider needs an explicit choice (no default — Save is rejected until one is picked) |
| `scenarios/config-sources.yaml` | the Config section offers all three binding sources — the file browser (listing `--root`), a Git spec, and a bundle upload |
| `scenarios/replay-contract.yaml` | a bound config reaches the Replay pickers (config → `/api/targets` → `/api/scenarios`) |
| `scenarios/replay-tools.yaml` | the selected scenario gets its determinism grade ([BE-0145](../../roadmaps/BE-0145-serve-audit/BE-0145-serve-audit.md)), codegen exports it as a Playwright test ([BE-0137](../../roadmaps/BE-0137-serve-codegen/BE-0137-serve-codegen.md)), and the readiness panel ([BE-0148](../../roadmaps/BE-0148-serve-doctor/BE-0148-serve-doctor.md)) is offered |
| `scenarios/record-form.yaml` | Record's Save stays disabled until a scenario exists; the goal field takes input |
| `scenarios/author-modes.yaml` | the Author Capture / Edit / Enrich mode switcher shows each mode's controls |
| `scenarios/author-editor.yaml` | Edit-mode Load fills the YAML editor and grades it; invalid YAML surfaces the inline problems panel ([BE-0138](../../roadmaps/BE-0138-serve-lint/BE-0138-serve-lint.md)) |
| `scenarios/evidence.yaml` | the evidence library the Web UI opens on ([BE-0554](../../roadmaps/BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md)): a failed run's row names its failing step, its report opens read-only beside an action pane, only review mode offers Triage, a filter narrows the list, two runs of one scenario compare step by step, and a share URL opens a run or a comparison |
| `scenarios/stats.yaml` | the Stats view loads the run dashboard ([BE-0102](../../roadmaps/BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md)) |
| `scenarios/coverage.yaml` | Compute renders the target's coverage map ([BE-0146](../../roadmaps/BE-0146-serve-coverage/BE-0146-serve-coverage.md)) |
| `scenarios/replay-fan-out.yaml` | Replay's fan-out toggle hides the fields a run-set ignores; an Android target fans its scenarios out to the run-set panel, whose Stop all cancels every row ([BE-0465](../../roadmaps/BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md), [BE-0484](../../roadmaps/BE-0484-job-group-lease/BE-0484-job-group-lease.md)) |
| `scenarios/platform-ui.yaml` | each panel shows only the selected target's platform controls — a web target shows the headed toggle instead of the iOS device UI (simulators, workers, erase) |
| `scenarios/panel-resize.yaml` | dragging one tiling divider redistributes only its pair, never a third panel |
| `Makefile` | `web-deps` / `serve-ui` / `e2e` |

## Run it

```bash
make -C demos/serve-ui e2e
```

The command installs the web backend (`uv sync --extra web` + `playwright install chromium`) and
launches `bajutsu serve`. That serve is bound to `inner.config.yaml`, which reuses the
[web demo](../web)'s target so the Web UI's dropdowns have a real app and scenario to show. The
command then drives the Web UI through the Playwright backend with the Tier-A scenarios and tears
serve down. It starts serve directly rather than through `make serve`, because the dogfood is
web-only and involves no XCUITest runner companion or iOS actuator.

To poke the Web UI by hand, run `make -C demos/serve-ui serve-ui` and open <http://127.0.0.1:8799/>.

CI gates every PR that touches the serve UI on this demo. The `dogfood (serve UI)` job in
[`.github/workflows/web-e2e.yml`](../../.github/workflows/web-e2e.yml) runs
`make -C demos/serve-ui e2e` on Linux ([BE-0189](../../roadmaps/BE-0189-serve-ui-dogfood-ci-gate/BE-0189-serve-ui-dogfood-ci-gate.md)).

## How it maps to the core

The Web UI's controls carry `data-testid` attributes, the web equivalent of an iOS
accessibilityIdentifier, namespaced by view (`nav.*`, `view.*`, `record.*`, `replay.*`, `crawl.*`,
`author.*`, `stats.*`, `coverage.*`, `settings.*`, `config.*`, `upload.*`). A scenario's
`{ id: nav.replay }` selector resolves through the **same**
`resolve_unique` / `find_all` determinism core as every other backend.

The scenarios assert only what the deterministic core can check without an LLM or a device:

- which `<main>` view and which sheet are present (the SPA toggles them via the `hidden` attribute,
  so the Playwright backend sees the active one and not the others),
- whether a button is `enabled` / `disabled`,
- the `value` a field or picker holds.

That limit keeps this dogfood firmly in **Tier 2**. The AI-driven Record and Crawl *runs*, which need
a model and a device, are out of scope here by the same rule that keeps the LLM out of the run/CI
gate.

Two states are asserted indirectly, by design. Report-like panes (Stats, Coverage, run reports)
render into a **shadow root**, which the element query does not pierce. Their scenarios
assert that the light-DOM placeholder (`stats.empty` / `coverage.empty`) *leaves* the tree, which is
exactly "the render path ran". Record's Generate button is gated on Claude reachability ([BE-0101](../../roadmaps/BE-0101-ai-free-zero-config/BE-0101-ai-free-zero-config.md)),
which is host state, so the scenarios assert its presence and never its enabled state.

## Feature coverage map

The feature list is [docs/guides/web-ui.md](../../docs/guides/web-ui.md), which documents every user-facing behavior
of the serve Web UI. The table below maps each behavior to its dogfood scenario. Features the
dogfood cannot exercise are listed with the reason, so none is silently uncovered: the server side of
every one has deterministic pytest coverage in `tests/` (the `make check` gate), and the AI-driven
flows are excluded from any deterministic gate **by design** (prime directive 1).

| Web-UI feature (docs/guides/web-ui.md) | Scenario |
|---|---|
| The sidebar switches the screens | `shell-navigation.yaml` |
| Appearance menu (OS-following default, switch and return) | `appearance.yaml` |
| Sidebar (lists the parts of Evidence and Run, absent elsewhere) | `sidebar.yaml` |
| Panel resize stays local to the dragged pair | `panel-resize.yaml` |
| Config sources offered: file browser (lists `--root`), Git spec, upload zone | `config-sources.yaml` |
| Settings: no default provider, Save refused, provider blocks hidden until a choice, model/effort overrides offered | `modals.yaml` |
| Record form: Save and ▶ Run disabled until YAML exists, goal takes input | `record-form.yaml` |
| Readiness (doctor) panel offered on Record and Replay | `replay-tools.yaml` |
| Replay pickers filled from the bound config | `replay-contract.yaml` |
| Evidence library: failing-step rows, read-only report and action pane, review mode, filters, comparison, share URLs | `evidence.yaml` |
| Determinism-audit badge on the selected scenario | `replay-tools.yaml` |
| Codegen export (Playwright emit offered, spec + filename, close) | `replay-tools.yaml` |
| Platform-aware controls (web hides iOS device UI, shows headed) | `platform-ui.yaml` |
| Replay fan-out toggle: the fields a fan-out ignores hidden | `replay-fan-out.yaml` |
| Run-set panel: one row per dispatched scenario, Stop all cancels each | `replay-fan-out.yaml` |
| Crawl form: bound target, default budget (1 / 50 / 200), Start offered | `crawl-form.yaml` |
| Past crawls: the library draws a stored map; opened in Crawl it is read-only (past-crawl badge) and the plan tree renders it | `crawl-history.yaml` |
| Crawl continue exploring: a past run with a remaining frontier offers the continue control | `crawl-history.yaml` |
| Author modes show each mode's controls | `author-modes.yaml` |
| Author Edit: Load fills + grades the YAML; inline lint flags invalid YAML | `author-editor.yaml` |
| Stats dashboard renders | `stats.yaml` |
| Coverage map computes and renders | `coverage.yaml` |

**Not exercised by the dogfood, and why:**

- **AI-driven flows.** Record's Generate, Crawl's Start, its **continue exploring** and pruned
  **resume** (both launch a crawl), Enrich's proposals, and Triage with Claude. Every deterministic
  net excludes them by design, because an LLM must never sit on a gate's verdict path.
  `crawl-history.yaml` asserts the continue control is *offered* and never clicks it.
- **Flows inside a stored run.** The embedded report's content, visual Approve, starting Triage
  (even rule-based), and Coverage's run fold-in. The report renders into a shadow root the element
  query does not pierce, and Approve or Triage would change the committed fixtures. Pytest covers
  the operations behind these flows. The evidence library and the past crawls are asserted
  deterministically, because they read the committed `fixtures/crawl-runs` runs rather than host
  state.
- **Run execution round-trips.** Replay's Run and Record's in-place ▶ Run start a nested
  `bajutsu run` (a browser inside the browser test). [BE-0058](../../roadmaps/BE-0058-dogfood-web-ui/BE-0058-dogfood-web-ui.md) deferred them.
- **Native `<select>` option switching.** The coordinate-tapping web backend cannot open a native
  dropdown, so anything behind "pick a provider / change the target" (API-key save, Bedrock
  fields, provider-specific flows) asserts only the pre-choice state. The one exception is
  `replay-fan-out.yaml`, which sets Replay's target with the `selectOption` step. Its fan-out never
  runs, because no live worker serves its Android jobs and Stop all cancels them.
- **Native browser chrome.** The upload file chooser, codegen's clipboard Copy and Download, and
  the token-login `prompt()` dialog are not in the page's DOM.
- **Host-dependent state.** The Generate/Start enabled state and the gate banner (Claude
  reachability) depend on the host, and so do doctor's check *results* (they probe the host's
  tools). The scenarios assert presence and never outcomes.
- **Environment-shaped layout.** The narrow-tier stacked layout (the driver has no viewport
  control) and the drag-to-move panel grips (multi-stage pointer choreography). `panel-resize.yaml`
  guards the tiling *math*.
- **Binding a different config, saving keys, signing in.** These actions mutate the shared server
  state under every other scenario, so the dogfood only opens and closes those dialogs. Pytest
  covers the mutations.

## Scope (current)

The web backend taps by coordinate, so it cannot operate a native `<select>` dropdown. These
scenarios assert the **state the page loads** (which needs no dropdown interaction) rather
than switching options. The one exception is `replay-fan-out.yaml`, which switches options
with the `selectOption` step. The dogfood roadmap item tracks the remaining `<select>` flows and
the AI round-trips as future work.
