#### This repository's lanes

- **The gate job** is the `check` job of `ci.yml`.
- **`devicefarm.yml` and `ai-smoke.yml`** run on `workflow_dispatch` only, so neither is ever a
  pull request's failing check.
- **The on-device lanes.** Each has a gate workflow (`ios-e2e.yml`, `android-e2e.yml`) and a signal
  workflow (`ios-e2e-signals.yml`, `android-e2e-signals.yml`). A red signal job never blocks a merge,
  so say which workflow the job came from
  ([BE-0561](../../../roadmaps/BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign.md)).
  Their failures rarely show in the log: the diagnostics that explain them
  ([BE-0361](../../../roadmaps/BE-0361-ios-ci-simulator-diagnostics/BE-0361-ios-ci-simulator-diagnostics.md),
  [BE-0367](../../../roadmaps/BE-0367-android-ci-emulator-diagnostics/BE-0367-android-ci-emulator-diagnostics.md))
  are uploaded under `runs/diagnostics/` inside the failing job's own artifact, so step 3 downloads
  that artifact rather than reading the log. The catalog lists the layers and what each shows.
- **Artifact names follow no single pattern; list them.** The Android lane is nearly uniform
  (`android-e2e-<job>-run`, except `conformance-older-api`, which uploads one
  `android-e2e-conformance-run-api<level>` per level). On iOS, the jobs that upload through the
  `bajutsu-e2e` composite action pass a bare name: `run` uploads as `run`, `actuation` as
  `actuation-run`, `golden` as `ios-golden-run`, and `bundled-runner` as two names of its own. Only
  `conformance`, `fault-injection`, `visual`, and `network` match `ios-e2e-<job>-run`.
- **A `visual` or `golden` job** is a non-gating signal: its red means re-record or investigate the
  upstream, never re-run. Report it as `unclassified` and say the job is a signal.
- **A probe whose deadline was cut off** in a stall capture's `probe.txt` is not a probe that found
  nothing; say so in the evidence.
- **`web-e2e.yml`** uploads no `runs/` artifact: read its log, where a Playwright traceback is
  `code-defect` unless the catalog matches it.
- **Run history for an on-device job (step 4).** Keep the runs of `main` and of the merge queue,
  whose `headBranch` is `gh-readonly-queue/main/pr-<N>-<sha>`, so a bare `main` filter drops much of
  the clean history. Download the same job's artifact from up to twenty of those runs into one
  directory, resolving each run's artifact name as above, and hand it to the
  `investigate-scenario-flakiness` skill without `use_ai`. It reports `flaky` for a run-level verdict that flips at a constant content fingerprint:
  that supports `known-flake` (say it rests on history), not a claim that one named scenario is
  flaky. `unproven` means the history was too thin, so the job is `unclassified`.
