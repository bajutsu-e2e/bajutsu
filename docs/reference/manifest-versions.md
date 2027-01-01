# Manifest schema versions

Which fields of `manifest.json` each `schemaVersion` carries. The table also says how a reader treats a run of a lower version. The fields themselves are on [outputs](outputs.md).

A field in the table is present from its version up. A reader skips a field it does not know. Adding a field raises [`SCHEMA_VERSION`](../../bajutsu/common/report/manifest.py) and adds a row here.

| Version | Fields | A run of a lower version reads as |
|---|---|---|
| 3 | `provenance`: scenario hash, tool version, Git revision | Unstamped |
| 4 | `matrix`, the engine by scenario grid | No grid |
| 5 | `actuations` on a step, `expect_actuations` on a scenario | No actuation row |
| 6 | `started_at` and `startedAt` as epoch seconds, with the anchor `video_anchor_s` | Video-relative offsets, anchor `0.0` |
| 7 | `substitution` on an actuation | No substitution |
| 8 | `generated` on a step | No generated value |
| 9 | `depicts` on an artifact | The reader's fallback screenshot pairing ([`step_view`](../../bajutsu/common/evidence/core/_functions.py)) |
| 10 | `target`, `label` | The run names neither, so it drops out of a per-target comparison and matches every label filter |
| 11 | `target` on a step, `target_devices` on a scenario | Single target |
| 12 | `system_alert` on a step | No tapped button |
| 13 | `at` on an actuation | The report switches rows at the step's `started_at` |
| 14 | `coordinates`, `run_coordinates`, `notApplicable` | Each scenario ran once |
| 15 | `runMatrix` | No grid |
| 16 | `warnings` on a step | No warnings |
| 17 | `ignored_settings` on a scenario | None ignored |
| 18 | `channel_degraded`, `channel_notes` on a scenario | Healthy read channel |
| 19 | `provenance.targets.<name>`, `provenance.toolSource` | Unrecorded build and source |
| 20 | `device_notes` on a scenario | Nothing observed |
| 21 | `parallel_exchanges` on a `parallel` step | None |
| 22 | `key`, `count` on a `press` actuation | Absent |
| 23 | `redactionRules` | No rule configured |
| 24 | `evidence_prefix` on a scenario | No matrix subtree |
| 25 | `app.version` and `appSource.commit` for a web target with `subject.version` | Unrecorded |
| 26 | `injected_contexts` on a scenario | Nothing injected |
| 27 | `delivery` on an actuation, `unconfirmed` on an alert record | Unchecked |
| 28 | `while_runs`, `while_checks` on a `while` step | None |
| 29 | `rerunOf`, `notFound` | Not a rerun |
| 30 | `webcam_anchor_s`, `webcam_anchor_approximate` on a scenario | No webcam clip |
| 31 | `provenance.executor`, `provenance.originalExecutor` | Unknown executor |
| 32 | `provenance.chain` | No chain |
| 33 | `provenance.unboundSecrets` | Cannot say |
| 34 | `before_screenshot` on a step, `copied_from` on an artifact | Unknown |
| 35 | `declared_index` on the scenario's own steps | Unknown |
| 36 | `shared` on an artifact | Not shared |
| 37 | `aborted` | The run did not abort |
| 38 | `expect_warnings` on a scenario | Nothing recorded |

## References

- [`bajutsu/common/report/manifest.py`](../../bajutsu/common/report/manifest.py)
- [`bajutsu/common/evidence/core/_functions.py`](../../bajutsu/common/evidence/core/_functions.py)
