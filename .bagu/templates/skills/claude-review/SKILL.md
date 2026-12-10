---
name: claude-review
model: opus
description: Judge a working diff or an open PR against this repository's review contract, the same judgment the AI review workflow applies in CI. Classifies findings; never edits files.
---

# Claude review (local)

Apply the review contract CI applies, on demand, to any diff: a pre-push working diff, or an open
PR between the pushes the workflow reviews. This skill only judges; it never edits a file. Whoever
invokes it (a human, or the *self-review* procedure) decides what to do with the findings. It is
advisory: only the gate and CI decide whether a change merges.

## Inputs

- **The diff**, one of:
  - a working diff: mark untracked files with `git add -N <paths>` (this records the path without
    staging content), then `git diff $(git merge-base HEAD origin/@@project.default_branch@@) -- <paths>`;
  - a PR: `gh api repos/{owner}/{repo}/pulls/<PR> -H 'Accept: application/vnd.github.diff'`.
- **Whether a live PR exists.** A PR carries discussion and earlier findings this pass must not
  repeat.

## Steps

### 1. Read the contract

Read, fresh each time rather than from memory:

- every file under `.github/bagu/review/`: the generated contract core and its lenses, the same
  files the CI review reads;
- `.bagu/invariants.md` and `.bagu/review/lenses.md`, when present: the project's own invariants
  and extra lenses.

The contract is the source of truth for the severity floor (functional impact only, no nitpicks, no
praise), the lenses, and the comment format.

### 2. Read the existing discussion (live PR only)

Read the conversation and the inline comments already posted:

```bash
gh api --paginate repos/{owner}/{repo}/issues/<PR>/comments
gh api --paginate repos/{owner}/{repo}/pulls/<PR>/comments
```

Never restate a point a human or an earlier pass already made, and treat a thread a human resolved
as settled. Still raise a genuinely new problem anywhere in the pass's scope.

### 3. Review cold

A full pass applies every lens to the whole diff; a verification pass narrows to what the contract
says. Read every changed file in full: a verification pass skips unchanged lines, so a shallow first
pass leaves them unreviewed. When another skill spawns this review in a subagent, that subagent gets
only the contract and the diff, never the authoring conversation, because the CI reviewer runs cold.

### 4. Classify every finding above the floor

- a **fix instruction**: the file, the location, and the exact change;
- an **escalation**: a finding that needs a design change, which is the caller's or the user's call;
- **noted and left as-is**: a false positive or a deliberate trade-off the diff already explains,
  with its rationale, so a later pass does not raise it again.

### 5. Report or post

- **Working diff:** return the classified findings as structured text. Post nothing.
- **Live PR:** post each new finding as an inline review comment in the contract's exact format,
  with a `suggestion` block where the fix is mechanical. Never post a top-level summary.

  ```bash
  sha=$(gh api repos/{owner}/{repo}/pulls/<PR> --jq .head.sha)
  gh api repos/{owner}/{repo}/pulls/<PR>/comments -f commit_id="$sha" -f path='<file>' \
    -F line=<line> -f side=RIGHT -f body='<comment>'
  ```

  `-F line` sends a JSON number; `-f` would send a string and the endpoint rejects it. When nothing
  clears the floor, post nothing: silence is a complete review.

## One full pass, then verification passes

The first run on a change is a full pass; each run after fixes is a verification pass. For a
working diff, the caller stages the reviewed state and hands over `git diff -- <paths>` plus the
dismissed findings. For a live PR, the review workflow's status comment (it starts with
`<!-- @@review.ledger_namespace@@:`) records the passes run and the head they covered; run a
verification pass over the changes since that head.

## What this skill does not do

- Edit any file.
- Decide whether a change merges.
- Post a top-level summary, re-post a finding already on the thread, or reopen a thread a human
  resolved.

## Extension points

None. Project-specific review rules belong in `.bagu/invariants.md` and `.bagu/review/lenses.md`.
