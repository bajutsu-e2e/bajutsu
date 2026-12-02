**English** · [日本語](BE-XXXX-config-only-bind-ja.md)

# BE-XXXX — Bind a config alone and supply its scenarios and binary later

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-config-only-bind.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Configuration sourcing |
| Related | [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md), [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload.md), [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md), [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md), [BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets a hosted `bajutsu serve` bind a configuration (config) alone. The config names the targets. The scenarios and the app binary may arrive later, each on its own schedule.

Today the server refuses a config alone, as [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md) specifies. A target may name a scenarios directory or an `appPath`. Composing that config fails with `400` unless the request carries each artifact the config names.

This item moves that refusal from binding time to run time. A bound config may be incomplete. A run against an incomplete tree is still refused before it starts.

## Motivation

A team often knows its config before it has anything else. An operator pins the config for an organization first. A CI job builds the binary later, on its own schedule. Authors push scenarios from their branches. BE-0268 describes the same split of ownership.

The bind step ignores that order. It demands the scenarios and a built binary together with the config.

The team's one way forward is a placeholder artifact. A placeholder makes the bound tree misstate what a run would do.

Two shipped items already handle the other legs. The incremental flow of [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload.md) re-uploads the changed legs alone.

A job-scoped override lets one run name its own binary and scenarios ([BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md)).

Both assume a complete composition already exists, so neither helps the first bind.

A reader might conclude that the aim is a server that merely stores evidence. That reading is wrong, because imported runs already work with nothing bound.

The route `POST /api/runs/import` never consults a binding ([BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md)). The Evidence tab opens without a config ([BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab.md)).

A viewer mode with a start-up flag would add a second kind of server and would solve nothing here.

Three observations show that the change arrived:

- `POST /api/compose` with a config sha alone returns `200` in place of `400`. The reply lists the legs still missing.
- The run controls in the Replay tab stay inactive, and each one names the missing leg.
- Composing the scenarios and the binary onto the same config activates the same controls. The server needs no restart.

The change keeps the prime directives. No model call enters the run path. A run on a half-built tree is still refused, so the refusal is deterministic. The mechanism reads the config alone, so it stays app-agnostic.

## Detailed design

Four units make up the work, and they do not overlap. They are the bind, the readiness report, the run gate, and the UI.

### 1. Bind a config without its other legs

`materialize_composition` accepts a config alone. Suppose a target names a scenarios directory and the caller supplies no scenarios artifact. The function records the leg as missing and leaves the directory uncreated. A binary and its `appPath` follow the same rule.

Today `_place_scenarios_and_binaries_and_check_coherence` raises `CompositionError` at those two points. Both raises become a record.

The path confinement check stays unchanged. The function `validate_bundle_config` protects the server whichever legs arrive.

A path that leaves the composed tree still fails the check. An artifact that lands in the wrong place is still an error. The absence of an artifact stops being one.

The composition id stays a digest of the triple, with an empty segment for each absent leg. Supplying a missing leg later yields a new composition. The earlier composition stays valid for its own runs.

### 2. Report what is missing

The reply of `POST /api/compose` and the body of `GET /api/compose/current` gain a `missing` list.

Each entry names a target and a leg, such as `{"target": "ios", "leg": "binary"}`.

A complete composition returns an empty list. The server computes the list from the config on each request. Because of that, the list cannot drift from the stored state.

### 3. Refuse a run against a missing leg

Four job kinds read the tree: `run`, `record`, `crawl`, and `triage`. Each checks the target's missing legs before dispatch. A leg passes when the bound composition holds it. A leg also passes when the request carries a job-scoped override for it ([BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md)).

Two more cases pass.

A single `run`, `record`, or `crawl` passes without a binary when its target declares `subject.build`. The worker then builds the app.

A fan-out never builds, so a missing binary still refuses it. The existing `_named_bundle_app_refusal` check already decides this through `allow_build`.

Each job kind checks the legs it reads. The `triage` kind reads scenarios alone, so a missing binary never refuses it.

The gate extends the existing `_named_bundle_app_refusal` check. It adds no second app check beside that one.

Any other missing leg gets a `400` that names it, such as "target `ios` needs a binary artifact". The job never reaches the queue.

The overrides already create an absent scenarios directory or an absent `appPath` (`place_overrides`).

This unit adds a test for both cases against a composition that holds a config alone.

Import and the Evidence tab read no scenarios and no binary, so the gate leaves them alone.

### 4. Show the state in the UI

The Compose & load panel accepts a submission with the config zone alone. After the bind, the panel shows each missing leg beside its drop zone.

The Replay, Record, and Crawl tabs switch their run controls off while a leg is missing. Each control carries the reason and a link back to the panel. The Evidence tab needs no change.

To finish the setup, the user reopens the panel and drops the missing artifacts. The incremental flow of [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload.md) already handles that step.

## Alternatives considered

**A viewer mode behind a start-up flag**

The flag would hide every run feature. The server would come in two kinds. Finishing the setup would mean a restart with a different flag. The chosen design derives the same effect from what the server holds.

**A lenient bind that lets the run fail inside the worker**

The error would surface late and far from its cause, after the job waited in the queue. A gate before dispatch keeps the error at the request. BE-0268 intended the same for an incoherent triple.

**Placeholder artifacts that satisfy the coherence check**

An empty scenarios zip and a stub binary would pass today's check. The bound tree would then claim a binary that cannot run. The provenance record would name a sha that stands for nothing. Recording the absence is more honest.

**A drop zone for run zips in the Evidence tab**

Today the script `scripts/upload_run.py` is the sole way to import a run. A browser drop zone would help. The zone concerns evidence intake and not the config bind, so a separate item should carry it.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Bind a config without its other legs.
- [ ] Report what is missing.
- [ ] Refuse a run against a missing leg, and pin override placement into an absent directory with a test.
- [ ] Show the state in the UI.
- [ ] Documentation: `docs/web-ui.md`, `docs/architecture.md`, and their `docs/ja/` mirrors.

## References

- [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md): the composition and the coherence check that this item relaxes at bind time.
- [BE-0325](../BE-0325-compose-incremental-artifact-upload/BE-0325-compose-incremental-artifact-upload.md): the flow that completes a partial composition.
- [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md): how a single run supplies a missing leg.
- [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md): the evidence intake that works with a partial composition.
- [BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab.md): a view of imported runs that has no run controls.
