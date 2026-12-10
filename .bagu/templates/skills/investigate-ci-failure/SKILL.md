---
name: investigate-ci-failure
model: sonnet
description: Classify a pull request's failing CI checks (a mechanical gate slip, a real code defect, a known infrastructure flake, or something unclassified) with the evidence behind each verdict. Investigates and reports; never fixes, pushes, or re-runs.
---

# Investigate a CI failure

Turn a red PR into a classified, evidenced report: for each failing check, what kind of failure it
is and what says so. The caller (usually `pr-followup`) decides what to do. Guessing from a log
alone misleads in both directions: a flake read as a regression sends a pointless fix through a
full CI cycle, and a regression waved off as "the usual flake" ships.

The catalog of confirmed patterns is the project-owned file `.bagu/ci/known-failures.md`. Read it
before classifying anything; when it is absent, every match below simply misses.

## What this skill does not do

- Change anything: no code edit, commit, push, or re-run. The one file it may write is
  `.bagu/ci/known-failures.md` (step 5), and it does not commit that edit.
- Decide whether the change is correct. Sorting recorded failures is not judging a run.

## Input

A PR number. Use `gh api` (REST) throughout.

## Steps

### 1. List the failing jobs

```bash
sha=$(gh api repos/{owner}/{repo}/pulls/<PR> --jq .head.sha)
gh api "repos/{owner}/{repo}/actions/runs?head_sha=$sha&per_page=50" --jq '.workflow_runs[] | select(.conclusion == "failure") | {id, name, path}'
gh api "repos/{owner}/{repo}/actions/runs/<run-id>/jobs?per_page=100" --jq '.jobs[] | select(.conclusion == "failure") | {id, name}'
```

Route each failing job: the job that runs the gate (`@@commands.gate@@`) to step 2; a lane listed
below to that lane's procedure; anything else to the log route, classified `code-defect` with its
failing step and log excerpt unless the catalog matches it.

@@ext extra-lanes@@

### 2. The gate job: mechanical, or a real defect

```bash
gh api repos/{owner}/{repo}/actions/jobs/<job-id>/logs > job.log
```

Find which gate step failed and match it against the catalog's `gate-mechanical` entries, each of
which carries one fix command.
@@if commands.format@@
A formatting check is mechanical by default: its fix is `@@commands.format@@`.
@@endif@@
A match is `gate-mechanical`, with the fix command copied verbatim; no match is `code-defect`, with
the failing step and the relevant log lines.

### 3. Match known infrastructure faults

For a job outside the gate, match the log, and any artifact the job uploads, against the catalog's
`known-flake` entries. List artifact names rather than guessing them:

```bash
gh api repos/{owner}/{repo}/actions/runs/<run-id>/artifacts --jq '.artifacts[] | {id, name}'
gh api repos/{owner}/{repo}/actions/artifacts/<artifact-id>/zip > artifact.zip
```

A match is `known-flake`, citing the log line or artifact path that confirmed it. No match goes to
step 4.

### 4. No match: ask the run history

Collect the same job's recent conclusions on the default branch:

```bash
gh api "repos/{owner}/{repo}/actions/workflows/<workflow-file>/runs?branch=@@project.default_branch@@&per_page=30" \
  --jq '.workflow_runs[] | {id, head_sha, conclusion}'
```

Then read the job's own conclusion in each run. When the job flips between pass and fail across
commits that do not touch what it tests, classify `known-flake` and say the verdict rests on history,
not a matched pattern. Otherwise, or when the history is too thin to tell, classify `unclassified`,
and say which: thin history is not evidence of stability.

### 5. Record a newly confirmed pattern

When step 4 confirmed a flake from history, append it to `.bagu/ci/known-failures.md` (create the
file with a one-line purpose heading when absent): the job, the symptom, where to confirm it, and
that history confirmed it. An entry earns its place by being observed, never by being plausible.
Report the edit and stop; the caller folds it into the commit it is already making.

### 6. Report

One entry per failing job:

| Field | Content |
|---|---|
| Check | The workflow and job name |
| Classification | `gate-mechanical`, `code-defect`, `known-flake`, or `unclassified` |
| Evidence | Log lines, an artifact path, or the run history |
| Recommended action | The fix command; the normal fix flow; one re-run; or a person, with what was ruled out |

Where a verdict rests on something not checked, say so: "the artifact held no capture" and "no
artifact was downloaded" lead to different next moves.

## Extension points

| Point | What belongs there |
|---|---|
| `extra-lanes` | This project's special CI lanes (device, end-to-end, signal-only jobs): how to recognize their jobs, which artifacts carry their diagnostics, and whether a red job blocks a merge. |
