**English** · [日本語](BE-0598-signal-failure-auto-investigation-ja.md)

# BE-0598 — Investigate a failing signal job automatically and draft its fix

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0598](BE-0598-signal-failure-auto-investigation.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0598%22) |
| Topic | CI / build infrastructure |
| Related | [BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review.md), [BE-0222](../BE-0222-daily-doc-freshness-pr/BE-0222-daily-doc-freshness-pr.md), [BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign.md), [BE-0580](../BE-0580-ci-capacity-auto-rerun/BE-0580-ci-capacity-auto-rerun.md) |
<!-- /BE-METADATA -->

## Introduction

The signal jobs are the on-device CI jobs that never block a merge.
When one fails on `main` overnight, a script files a GitHub Issue that names the job.
A person then reads the logs to learn why.

This item automates that reading, and later the repair, in three layers:

- A script sorts the red jobs that need no judgment, such as a job that GitHub never started.
- Claude Code investigates the remaining red jobs and reports a verdict with evidence on the Issue.
- When the verdict is a code defect, Claude Code drafts a fix as a Draft pull request.

CI still decides whether a job passes. A person still decides whether a fix merges.

## Motivation

[BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign.md) moved these
jobs to a nightly run and added the Issue. The Issue lists job names, a run link, and a commit range.
It does not say what went wrong.

We read every nightly run on `main` from 2026-12-08 to 2026-12-15. Nine of the 16 runs were not green:

| Cause | Runs | Lane | Issue filed |
|---|---|---|---|
| GitHub never started a macOS job, for lack of runners | 5 | iOS | None |
| Maven Central answered 429 (too many requests) | 2 | Android | #2880, #3113 |
| The job timed out while it created the emulator | 1 | Android | #2926 |
| A person cancelled the run | 1 | Android | None |

The table shows two gaps.

**The iOS lane went quiet.** GitHub reports a job that it never started as `abandoned` in the `needs`
data. [`scripts/ci_signal_issue.py`](../../scripts/ci_signal_issue.py) counts two results as red:

- `failure`
- `cancelled`

The script ignored `abandoned`, and all five iOS runs filed nothing. On two of those nights the
`build` job never started, and no iOS signal job ran at all.

Two views of one job disagree. Run 49660102391 on 2026-12-15 lost four jobs to capacity. The jobs
API records them as `cancelled`, with no runner and no step. The reporting job logged its
`toJSON(needs)`, which gives the same four as `"result": "abandoned"`. The script then printed
`unchanged`. The run itself concluded `failure`, so the `!cancelled()` guard did not stop the
reporting job. The other capacity scripts read the jobs API, so they speak of `cancelled`.

**We found no product defect behind the nine runs**. Suppose that an agent had answered each Issue
with a code change. It would have found nothing to fix. Automation begins with the cause. The repair
comes second, and waits for evidence that the verdicts are right.

After this item ships, a reader can check one thing. Each red job in an open signal Issue carries a
comment. The comment gives a class and the evidence behind it. Nobody has to ask for the comment.

## Detailed design

The signal jobs, their verdicts, and the required checks stay as they are. The model runs after a run
has finished, in a separate workflow, so prime directive 1 holds.

Every red job gets one of four classes. The last three come from an existing skill,
[`investigate-ci-failure`](../../.apm/skills/investigate-ci-failure/SKILL.md):

| Class | Meaning | Assigned by |
|---|---|---|
| `not-run` | GitHub never started the job, so it says nothing about the code | Script |
| `known-flake` | A known infrastructure fault stopped the job | Script or model |
| `code-defect` | A change in this repository explains the red job | Model |
| `unclassified` | The evidence does not settle the cause | Script or model |

### Unit 1 — Report and re-run a job that never started

`ci_signal_issue.py` counts `abandoned` as a job that did not pass. The Issue lists such jobs on a line
of their own, "Never started". A later run where every job succeeds closes
the Issue, as today.

[BE-0580](../BE-0580-ci-capacity-auto-rerun/BE-0580-ci-capacity-auto-rerun.md) already re-runs such a
job for the iOS gate. We add `iOS E2E signals (Simulator)` to the workflows it watches. Its
filter on `workflow_run.conclusion == 'failure'` needs no change. All five recorded runs concluded
`failure`, not `cancelled`.

One of its rules needs a second form. The script re-runs nothing when the run's commit is no longer the
head of its branch. `main` moves during the day, so that rule would skip most nightly runs. For a
signal run on `main`, the script asks whether the run is the newest one of its workflow on `main`.
The rule for pull requests does not change, and neither does the cap of five attempts.

The script re-runs one job each time a run completes. A night with four such jobs needs four re-runs.
That chain needs the end of a re-run to start the workflow again. `ci_capacity_rerun.py` records
that as unconfirmed when `GITHUB_TOKEN` made the re-run. Unit 1 checks this.
Without that start, a night gets one re-run. The other jobs wait for the next nightly run.

### Unit 2 — Sort the red jobs that need no model

We add a workflow, `signal-investigate.yml`. Its trigger is `workflow_run`, on the completion of
either signal workflow. It continues when three facts hold:

- The run's branch is `main`.
- A schedule or a dispatch started the run.
- A job in the run ended in `failure`, hit its time limit, or found no runner.

The third fact needs more than the run's conclusion. A run whose job hit the time limit can end as
`cancelled`, and so does a run that a person cancelled. The annotations on
the jobs tell the two apart. They also mark a job that was still queued when the person cancelled.

Its first job runs a new script, `scripts/signal_triage.py`, which calls no model. For each red job, the
script reads the job record, the annotations, and the log of the failing step:

- A job with no runner and the "not acquired by Runner" annotation is `not-run`.
- A step that stopped because a package registry answered 429 is `known-flake`. A 429 that a later
  retry recovered from does not count.
- Every other job goes to unit 3.

The script holds its log patterns in one table. A new row needs a log recorded from a real run as
its test fixture.

The script comments on the lane's open Issue. Each comment carries a hidden marker with the run, the
job name, and the job's start time. The script skips a job whose marker exists, so a re-run attempt
does not repeat a comment. When the lane has no open Issue, the script writes to the run summary and
opens nothing.

### Unit 3 — Investigate the remaining red jobs

The job split comes from [`refresh.yml`](../../.github/workflows/refresh.yml), the workflow of
[BE-0222](../BE-0222-daily-doc-freshness-pr/BE-0222-daily-doc-freshness-pr.md). The job that runs the
model holds no write token, and the job that writes runs no model.

1. **Collect.** The script from unit 2 saves the evidence as files. The evidence has three parts:
   - the failing step's log
   - the job's diagnostics artifact
   - the commits since the last green nightly run
2. **Investigate.** Claude Code runs with a token that can read and not write. Its tools are `Read`, `Grep`, and `Glob`,
   plus the commands `git log` and `git show`. A new tracked contract holds its instructions, in
   `.github/signal-investigate-prompt.md`. The `investigate-ci-failure` procedure expects a pull request.
   The contract adapts that procedure to a run on `main`. It also names the catalog of
   [known failures](../../.bagu/ci/known-failures.md) as the first thing to read.
3. **Report.** A script checks the answer and posts the comment.

The model answers in a fixed data format with four fields:

- the class
- a short explanation
- the quoted evidence lines
- the suspect commit, when the model found one

The report script trusts no field. The script changes the class to
`unclassified` in either of these cases:

- A quoted line does not occur in the collected files.
- The class is `code-defect` and the suspect commit is missing or outside the collected range.

Logs can carry text from outside the repository, such as a dependency's output. The contract tells the
model to treat them as data. Three limits hold even when the model
does not obey:

- The model's job has no token that can write to the repository.
- The model's tools reach the checkout and the collected files, and nothing else on the machine.
- The report script treats the answer as untrusted text.

The last limit matters for two reasons. The model's job holds the provider credential, and the Issue
is public.
The script compares quotations with the collect job's own copy of the evidence. It refuses an answer
that contains a string shaped like a credential. It also neutralizes `@` mentions.

The workflow uses the provider selection and the `claude-review` environment of
[BE-0203](../BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review.md). Without a provider, unit 3
does nothing and the run stays green, while units 1 and 2 keep working. A turn limit and a job timeout
bound the cost of one investigation.

### Unit 4 — Draft a fix for a code defect

Unit 4 begins when the verdicts have earned trust. Two conditions must hold:

- Unit 3 has reported at least one `code-defect` that a person confirmed.
- A person has checked the last ten verdicts from unit 3 and found no wrong `code-defect`.

Setting the repository variable `SIGNAL_FIX_ENABLED` to `true` then turns the unit on. Deleting the
variable turns it off without a commit. We review the unit three months after unit 3 ships.
Without a confirmed `code-defect` by then, we close unit 4 without code.

A `code-defect` verdict starts `refresh.yml` with a new contract, `.github/signal-fix-prompt.md`.
The reusable workflow gains four inputs:

- the name of the evidence artifact
- a list of denied paths
- the labels for the pull request
- the Issue number

Its prompt and its pull request text assume a refresh of existing pages. Both become inputs too.

Three jobs share the work:

| Job | Does | Holds |
|---|---|---|
| `author` | Runs the model and saves the patch | The provider credential |
| `check` | Applies the patch and runs `make check` | Only a read token |
| `publish` | Opens the Draft pull request | The automation App's token |

The check job is new. Today `refresh.yml` runs `make check` inside `author`, and that step moves
into the check job. The gate runs the code that the model wrote. So it must not run beside the
provider credential. The check job's result replaces the `check-result` of `author` in the pull
request body. The check job applies the patch to its own checkout. `publish` still applies the patch
again, with the trusted scripts it copied before the apply. The App's token matters for
CI. A pull request opened with `GITHUB_TOKEN` starts no CI.

| Paths | Rule | Reason |
|---|---|---|
| `bajutsu/`, `BajutsuKit/`, `BajutsuAndroid/`, `BajutsuAndroidUIAutomatorServer/` | Allowed | Product code |
| `demos/`, `tests/`, `docs/` | Allowed | Demo apps, unit tests, and documentation |
| `demos/**/scenarios*/**` | Denied | Scenarios and baselines decide the signal jobs |
| `demos/**/Makefile`, `demos/**/*.config.yaml`, `tests/*conformance*` | Denied | These files also decide the signal jobs |
| Gradle build files, package manifests, and lock files | Denied | A person owns the dependencies |
| `**/AGENTS.md` | Denied | A person owns the agent rules |
| Everything else | Denied | A person owns CI and the gate |

A denied row wins over an allowed one. The script must also list each new file by itself. By default,
`git status` shows a new directory as one entry, which hides a denied path inside it.

The pull request carries two labels. The label `e2e-signals` runs the signal jobs on the fix.
A Linux job cannot prove an iOS fix, so these jobs supply the proof. The label `no-automerge` keeps the approval with a person. The body refers
to the Issue with `Refs`. A green nightly run closes the Issue, so the body never says `Closes`.

Each lane has one rolling branch, so a lane never has two drafts open. While a draft is open, a new
verdict adds a comment to the Issue and starts no second fix.

### Unit 5 — Document the response

[`docs/contributing/gate-and-ci.md`](../../docs/contributing/gate-and-ci.md) gains a row for the new
workflow, the four classes, and the switch. Its "How to respond" steps start from the class.
Units 1 to 4 each update the sentences that their own change makes false.

### How the tests prove it

The tests call no model. They replay recorded data from the runs in the motivation table:

- The five iOS runs produce `not-run`, and each produces an Issue.
- The two Maven Central runs produce `known-flake`.
- The emulator timeout goes to unit 3.
- The run that a person cancelled produces no comment.
- A step that recovers from a 429 and then stops on another error goes to unit 3.
- An answer with an invented quotation becomes `unclassified`.
- A patch that touches a scenario loses that edit before the pull request opens.
- The same rule removes a scenario from a new directory.

Another test pins the workflow file. The job that runs the model receives no App token. Its one
write permission is `id-token: write`, which Amazon Bedrock sign-in needs. The check job holds a
read token and nothing else.

### Glossary

[`docs/reference/glossary-tooling.md`](../../docs/reference/glossary-tooling.md) gains one term.
**Signal verdict**: the class and evidence that the investigation attaches to a red signal job.

## Alternatives considered

| Alternative | Why we do not choose it |
|---|---|
| Fix every signal Issue as soon as it opens | Nothing in the sample had a defect to fix. The agent would change sound code to answer an outage. |
| Start from the `issues` event | An Issue that `GITHUB_TOKEN` creates starts no workflow. The signal script creates its Issues that way. |
| Accept any GitHub Issue | The repository is public, so anyone could write instructions for the agent. A signal run on `main` carries code that passed the required checks. |
| Ask the model about every red job | A script can identify a never-started job with certainty and at no cost. |
| Run the agent on a person's Mac | It could reproduce an iOS problem. It would depend on one machine being awake and would expose that person's credentials. |
| Let the fix merge on its own | The approval lane for `feat` and `fix` rests on the required checks. Signal jobs are not among them. |
| Keep the manual reading | On five nights iOS coverage was incomplete or absent, and no Issue opened. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Unit 1 — Report and re-run a job that never started
- [ ] Unit 2 — Sort the red jobs that need no model
- [ ] Unit 3 — Investigate the remaining red jobs
- [ ] Unit 4 — Draft a fix for a code defect
- [ ] Unit 5 — Document the response

Log:

- 2026-12-16: proposed, after reading the 16 nightly signal runs of the preceding eight days.

## References

- [`ios-e2e-signals.yml`](../../.github/workflows/ios-e2e-signals.yml) and
  [`android-e2e-signals.yml`](../../.github/workflows/android-e2e-signals.yml): the signal jobs
- [`scripts/ci_capacity_rerun.py`](../../scripts/ci_capacity_rerun.py): the re-run that unit 1 extends
- [`scripts/refresh_pr.py`](../../scripts/refresh_pr.py): the publisher that unit 4 extends
