# E2E lane selection

Reference for which E2E jobs run on a change. [Gate and CI](gate-and-ci.md) lists the workflows
and the required checks.

Each lane's `changes` job runs [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py). `E2E_LANE` selects `ios`, `android`, or
`web`, and `E2E_TIER` selects `gate` or `signals`. The script diffs the PR against its merge base
and writes `relevant=true|false`.

- The shared run and codegen surface under `bajutsu/` triggers every lane.
  Periphery paths no lane exercises trigger none. A path in neither list triggers all lanes.
- `bajutsu run` goes through part of `bajutsu/serve/`: the job wrapper, job state, and logging.
  That part triggers every lane too. The rest of the package triggers the web lane alone.
- The Playwright generator triggers the web lane, the UI Automator generator the Android lane, and
  `record` both of them.
- Each lane also triggers on changes to its own files:
  - driver and environment
  - app and scenarios
  - workflow
- A Markdown file outside `bajutsu/` triggers no lane, even in a folder a lane claims.
  Markdown under `bajutsu/` is package data, so the rules above still apply to it.
- A manual dispatch has no base commit and always counts as relevant.
- The signal tier runs every signal job on a schedule or a dispatch, or with the `e2e-signals` label.
  Without those, it runs the signal jobs whose own scenarios the PR touched.
- The iOS gate runs in tiers, to spare hosted macOS runners:

| Tier | When | Jobs |
|---|---|---|
| `full` | A PR that reaches the iOS-specific surface, or any merge queue entry | `build`, `run`, `codegen`, `bundled-runner`, `conformance`, `fault-injection` |
| `core` | A PR whose iOS-relevant changes are all shared code | `build`, `run` |
| `post-merge` | A push to `main` that is relevant to iOS | All but `run` |

- On a PR or queue entry, a scenario edit still skips the jobs that do not run that scenario.
- The iOS-specific surface is the lane's own files plus the iOS modules and harnesses that
  `_IOS_SPECIFIC_SHARED` lists in the script.
- A post-merge run diffs from the last green one.
- A post-merge run with an error opens its own Issue, labelled `e2e-signal-failure`. The response
  bullets below cover it. Dispatch `ios-e2e.yml`, not the signal workflow, to check a fix.
- The Issue closes when every job of a later post-merge run passes. A revert with no other iOS change
  leaves it open until such a run.
- Add the `e2e-signals` label to run all signal jobs before merge. Use it when a change reaches
  network capture, secret masking, or abnormal-exit detection.
- A nightly signal run with an error opens one Issue per platform labelled `e2e-signal-failure`.
- Treat an open one like a red `main`. Find the change in the listed commits, then fix or revert it.
- Record flakiness on the Issue with evidence. Confirm a fix by dispatching the signal workflow on
  `main`. Never close the Issue by hand.

## References

- [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py)
- [Gate and CI](gate-and-ci.md)
