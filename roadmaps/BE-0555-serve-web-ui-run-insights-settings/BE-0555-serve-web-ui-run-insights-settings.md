**English** · [日本語](BE-0555-serve-web-ui-run-insights-settings-ja.md)

# BE-0555 — Merge the Web UI's Run, Insights, and Settings screens

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0555](BE-0555-serve-web-ui-run-insights-settings.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0555") |
| Implementing PR | [#2745](https://github.com/bajutsu-e2e/bajutsu/pull/2745) |
| Topic | Authoring experience |
<!-- /BE-METADATA -->

## Introduction

This item reduces the `bajutsu serve` Web UI from eleven top tabs to five. The five are Evidence and Run, plus Author, Insights, and Trash. A settings entry in the header holds everything else. The Run screen takes a scenario and starts a run. A binary is optional, for targets that need one. The Insights screen merges the five analysis tabs. The Settings screen gathers the configuration that a user touches once in a while.

The item builds on the design system item and follows the evidence library item. Every screen here uses the shared components. The evidence library item covers the Evidence screen, so this item leaves it out.

## Motivation

The current navigation lists eleven peers. Three of them start work and watch it: Record, Replay, and Crawl. Five read the history and compute figures. They are Stats and Flaky, plus Usage, Coverage, and Comparison. The other three are Author, Trash, and Evidence. Open config, Settings, and the theme editor also sit in the header. An admin on a database-backed deployment also sees a twelfth tab, Orgs. A user cannot tell the daily screens from the rare ones.

Running a scenario also asks too much. The user must first open a config dialog. There the user binds a configuration and composes artifacts. After that, the Run form can name a scenario. The user actually has two inputs, the scenario and, where the target needs one, the binary. The form does not ask for them directly.

You can tell the item succeeded by three observations:

- The header shows five tabs and one settings entry.
- A user can start a run by dropping a scenario on the Run screen. A binary joins it where the target needs one. The config dialog stays closed.
- Each of the five analysis views loads from one Insights screen. Each standalone page, such as `/stats`, keeps working at its address.

## Detailed design

### Run

The Run screen has one form. Its inputs are:

| Input | Behavior |
|---|---|
| Scenario drop zone | A `.yaml` file or a `.zip` of a scenario tree, dropped on the form. |
| Scenario picker | A list of the bound config's scenarios, so scenarios saved in Author, local use with `--config demos/...`, and web targets keep working. |
| Binary | Optional. An admin drops a zipped `.app`, an `.ipa`, or an `.apk`. An editor names a binary that the org already stores. The field is hidden for a web target, where no binary applies. |
| Target and device | The target, device or simulators, and the headed option, as today. |
| Workers and fan-out | The workers count and **Fan out to workers**, as today. |

The form does not remember the previous binary. The config that decides where each file lands is still the one bound in Settings. Binding stays an admin action, so an admin must bind a config beforehand.

A run sends the dropped files through the job-scoped override of [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md). Editors already use that path, so a run never rebinds the config.

These behaviors stay as they are today. They are fan-out, Device Farm placement, and the workers count. They also include the simulator selection, per-job log streaming, and **Stop all**. The server routes each job to a worker that serves the target's platform. A modes control switches the form between Run, Record, and Crawl. That way, the three start from one screen. Progress and results open in the log pane. A finished run opens in the evidence library through an **Open in Evidence** link.

**Compose from artifacts** stays in Settings, under Config, because it binds a config. Each run's `manifest.json` keeps recording each input's sha256, as composed runs do today.

### Permission to run

The roles stay admin, editor, and viewer, and this item changes none of their gates. Admin and editor may run. Viewer may not. Uploading a binary or a scenario artifact stays at admin. [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md) keeps the per-job override at editor on separate grounds. An override chooses for one job and writes no shared record. An upload repoints what every future run in the org serves.

The Run form follows those gates. A user with the admin role drops a new binary on the form. A user with the editor role names a binary that the org already stores. The override takes its content hash. Scenarios need no new upload route. An editor can already send a zip archive to `POST /api/scenarios/upload`. An editor can also send one YAML file to `POST /api/scenario` as well.

Letting editors upload binaries would widen who can make a worker run arbitrary code. Workers are not scoped by org. A multi-org deployment would then run one org's bytes next to other tenants. That change needs its own trust and tenant-isolation argument, so a separate proposal owns it.

### Insights

Insights is one screen with five sections. They are Stats and Flaky, plus Coverage, Comparison, and Usage. A section switch replaces five tabs. Comparison shows whenever the bound config declares more than one target. A row in any section opens the evidence library already filtered to the runs behind it.

The standalone pages stay for sharing a link. They are `GET /stats`, `/flakiness`, `/usage`, and `/coverage`. The Insights screen and each page render from the same code, so there is no second implementation.

### Settings

Settings holds these entries:

| Entry | Content |
|---|---|
| Config | Open config from Git, an uploaded bundle, or the server file browser. Compose from artifacts. The view of the bound config. |
| AI | The provider, model, reasoning effort, and output language. |
| Secrets | The write-once fields for the secrets the bound config declares. |
| Server | The deployment mode, backends, directories, concurrency caps, and the running Bajutsu version. |
| Orgs | Org membership, for an admin on a database-backed deployment. |
| Theme | The theme picker and the theme editor, with save, upload, export, and import. |

Every entry keeps its current behavior. The version row already exists in the Server entry, so the item adds no new version display.

### Author and Trash

The Author and Trash screens move to the shared components and keep their features. Author gains one entry point: the evidence library can open a scenario at a failing step.

### Layout

All screens run on the existing tiling layout. The drag, swap, and persisted arrangement stay unchanged. A narrow window keeps the single-column stack.

### Prime directives

The item changes screens alone. It moves no role gate. It adds no Large Language Model (LLM) call to `run`. It leaves every verdict untouched. It adds no per-app setting. Record and Crawl keep using the configured AI provider, as today.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep eleven tabs and restyle them | The user still cannot tell daily screens from rare ones. |
| Retire the standalone Insights pages | Shared links to `/stats` and the others would break. |
| Make Run ask for a config on every run | The user would handle three inputs where two are the user's own files. |
| Let the viewer role run scenarios | Viewer exists to read, and a run starts code on a worker. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Run screen: scenario drop zone, and a picker over the bound config's scenarios. Add an optional binary drop zone, hidden for a web target.
- [x] Run screen: target and device, workers, and fan-out.
- [x] Record, Crawl, and Run in one form with a modes control, and the **Open in Evidence** link.
- [x] Send the dropped files through the [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md) override.
- [x] Keep recording each input's sha256 in each run's `manifest.json`.
- [x] Let an editor name a binary that the org already stores, and keep binary upload at admin.
- [x] Insights screen with five sections, sharing code with the standalone pages.
- [x] Settings screen with the six entries.
- [x] Author and Trash on the shared components, with the Author entry from the evidence library.
- [x] Reduce the header to five tabs and one settings entry.
- [x] Tests: `demos/serve-ui/` scenarios for each screen and the role gates.
- [x] Documentation: `docs/web-ui.md`, `docs/cli.md`, and their `docs/ja/` mirrors.

Log:

- [#2745](https://github.com/bajutsu-e2e/bajutsu/pull/2745) — landed every unit in one change. The header shows five tabs and a Settings button. Run groups Run, Record, and Crawl behind a modes control, takes a dropped scenario, and takes an optional binary that rides the [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md) override. Insights merges the five analysis views, and Settings holds the six entries (plus the Design reference). `GET /api/artifacts/binaries` joined the editor tier so an editor can name a stored binary. Three choices differ from the design text:

| Design text | What shipped |
|---|---|
| The five analysis tabs become sections of one screen whose rows open Evidence. | Stats, Flaky, and Comparison rows already opened Evidence and still do. Coverage and Usage aggregate over many runs and have no per-row run set. |
| The Author entry from the evidence library is new. | It already shipped with [BE-0554](../BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md) (**Open in Author**), so this change only keeps it working. |
| Author and Trash move to the shared components. | Trash's buttons use the shared button components. Author keeps its own markup, which the catalog does not cover yet. |

## References

- [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md): the artifact upload whose admin gate this item leaves unchanged.
- [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md): the job-scoped override that carries the dropped files.
- [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload.md): incremental artifact upload.
- [BE-0263](../BE-0263-serve-author-tiling-layout/BE-0263-serve-author-tiling-layout.md): the tiling layout every screen keeps.
- [BE-0195](../BE-0195-ai-usage-cost-dashboard/BE-0195-ai-usage-cost-dashboard.md): the usage summary that becomes a section of Insights.
- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md): the theme system whose editor moves into Settings.
- [`docs/web-ui.md`](../../docs/guides/web-ui.md): the current tabs of the web interface.
