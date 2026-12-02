**English** · [日本語](BE-XXXX-serve-web-ui-run-insights-settings-ja.md)

# BE-XXXX — Merge the Web UI's Run, Insights, and Settings screens

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-serve-web-ui-run-insights-settings.md) |
| Author | [@handle](https://github.com/handle) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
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
| Binary | Optional. A zipped `.app`, an `.ipa`, or an `.apk`, dropped on the form. The field is hidden for a web target, where no binary applies. |
| Target and device | The target, device or simulators, and the headed option, as today. |
| Workers and fan-out | The workers count and **Fan out to workers**, as today. |

The form does not remember the previous binary. The config that decides where each file lands is still the one bound in Settings. Binding stays an admin action, so an admin must bind a config beforehand.

A run sends the dropped files through the job-scoped override of [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md). Editors already use that path, so a run never rebinds the config.

These behaviors stay as they are today. They are fan-out, Device Farm placement, and the workers count. They also include the simulator selection, per-job log streaming, and **Stop all**. The server routes each job to a worker that serves the target's platform. A modes control switches the form between Run, Record, and Crawl. That way, the three start from one screen. Progress and results open in the log pane. A finished run opens in the evidence library through an **Open in Evidence** link.

**Compose from artifacts** stays in Settings, under Config, because it binds a config. Each run's `manifest.json` keeps recording each input's sha256, as composed runs do today.

### Permission to run

The roles stay admin, editor, and viewer. Admin and editor may run and upload. Viewer may not. Today, uploading a binary needs admin and running needs editor. The item lowers the role that binary and scenario upload requires from admin to editor. Running already requires that role. An editor who may run a scenario may then bring its binary.

The routes affected are `POST /api/artifacts/binary` and `POST /api/artifacts/scenarios`. `authz.py` keeps them at admin today. They bring in content the deployment does not own. They also decide its build trust (BE-0121). `docs/cli.md` says arbitrary-binary upload is available on an authenticated single-Mac serve alone. This item lowers the two routes to editor and gives the trust reasoning here. Every route that binds a config stays at admin. Those are `POST /api/compose` and `POST /api/artifacts/config`, among others.

An uploaded binary is arbitrary code that a worker runs. Four bounds stay in place:

| Bound | What it does |
|---|---|
| Sandbox | The uploaded tree lands in a confined sandbox. |
| Archive limits | Zip-slip and zip-bomb limits cap the archive size and path. |
| Build rule | A `subject.build` command never runs on the machine that runs serve. |
| Path fields | Path fields in an uploaded config stay confined to that config. |

A scenario override takes a `.zip`. A single dropped `.yaml` goes through `POST /api/scenario`, an editor route today. Uploading also stays behind authentication. The item still widens who can cause a worker to run arbitrary code, from admins to every editor. The item defines no setting that keeps these routes at admin. A deployment that does not want the wider set has no switch to keep upload at admin. That is an open risk, and the design review of the implementing PR must settle it.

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

The item changes screens and one permission tier. It adds no Large Language Model (LLM) call to `run`. It leaves every verdict untouched. It adds no per-app setting. Record and Crawl keep using the configured AI provider, as today.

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

- [ ] Run screen: scenario drop zone, and a picker over the bound config's scenarios. Add an optional binary drop zone, hidden for a web target.
- [ ] Run screen: target and device, workers, and fan-out.
- [ ] Record, Crawl, and Run in one form with a modes control, and the **Open in Evidence** link.
- [ ] Send the dropped files through the BE-0431 override.
- [ ] Keep recording each input's sha256 in each run's `manifest.json`.
- [ ] Lower upload's required role to editor, the role running requires. Cover `POST /api/artifacts/binary` and `POST /api/artifacts/scenarios`. Keep `POST /api/compose` and `POST /api/artifacts/config` at admin.
- [ ] Write the trust reasoning and the bounds that stay. Settle the open risk of more uploaders in the design review of the implementing PR.
- [ ] Insights screen with five sections, sharing code with the standalone pages.
- [ ] Settings screen with the six entries.
- [ ] Author and Trash on the shared components, with the Author entry from the evidence library.
- [ ] Reduce the header to five tabs and one settings entry.
- [ ] Tests: `demos/serve-ui/` scenarios for each screen and the permission change.
- [ ] Documentation: `docs/web-ui.md`, `docs/cli.md`, and their `docs/ja/` mirrors.

## References

- [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md): the artifact upload whose binary and scenario legs this item opens to editors.
- [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md): the job-scoped override that carries the dropped files.
- [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload.md): incremental artifact upload.
- [BE-0263](../BE-0263-serve-author-tiling-layout/BE-0263-serve-author-tiling-layout.md): the tiling layout every screen keeps.
- [BE-0195](../BE-0195-ai-usage-cost-dashboard/BE-0195-ai-usage-cost-dashboard.md): the usage summary that becomes a section of Insights.
- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md): the theme system whose editor moves into Settings.
- [`docs/web-ui.md`](../../docs/web-ui.md): the current tabs of the web interface.
