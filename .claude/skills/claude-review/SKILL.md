---
name: claude-review
model: opus
description: Judge a working diff or pull request against this repo's CI review contract (.github/claude-review-prompt.md) — the same judgment the "Claude review" GitHub Actions workflow applies. Classifies findings; never edits files.
---

# Claude review (local)

Mirror the "Claude review" GitHub Actions workflow's judgment ([BE-0203](../../../roadmaps/BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review.md)) on demand, against any
diff — a pre-push working diff, or an already-open pull request — so the same contract audits a
change before it ever reaches CI, or again on a live PR between the pushes the workflow reviews
([BE-0347](../../../roadmaps/BE-0347-bounded-ci-review-cycle/BE-0347-bounded-ci-review-cycle.md)). This skill only **judges**; it never edits a file. Whatever invokes it — a
human, or another skill's own self-review step — decides what to do with its findings: apply them,
escalate them, or note them as a deliberate trade-off.

This packages the same judge-only review/plan pass [`ideation`](../../../.apm/skills/ideation/SKILL.md) step 5
describes inline as its canonical procedure — the two restate the same passes, taxonomy, and
dedup rule independently, so keep them in sync if either changes.

## When to use this directly

Invoke it yourself when you want the CI reviewer's exact read on a change without waiting for a push
and a bot round-trip: mid-session, on a working diff nobody has committed yet, or against an open PR
when you want a fresh contract pass right now rather than pushing and waiting.

## Inputs

- **The diff.** Either:
  - a **working diff** — uncommitted or unpushed local changes. Stage anything untracked first
    (`git add -N <paths>` — an untracked file is invisible to a bare `git diff`, and `-N` records
    the path without staging its content, so this judge-only pass never changes what a later commit
    would pick up), then diff against the
    branch point: `git diff $(git merge-base HEAD origin/main) -- <paths>`. Scope `<paths>` to
    whatever's actually in play — the whole tree by default, narrower when the caller's own remit is
    narrower.
  - a **pull request** — `gh pr diff <PR>` for the full current diff.
- **Whether a live PR exists.** A pull request carries discussion and a history of findings this
  pass must not repeat; a pre-push working diff carries neither.

## Steps

### 1. Read the contract

Read [`.github/claude-review-prompt.md`](../../../.github/claude-review-prompt.md) in full — the same
file the CI job reads. It is the source of truth for every rule below: the severity floor (functional
impact only — no nitpicks, no praise), the prime-directive lenses, the design/security/semantic/test
lenses, and the two prose-quality lenses with their own stricter floor. Read it fresh each time
rather than from memory, since it changes independently of this skill.

### 2. Read the existing discussion (live PR only)

Skip this step for a pre-push working diff — there is no discussion yet.

For a live PR, read `gh pr view <PR> --comments` for the conversation, and the inline review
comments already posted (`gh api --paginate repos/{owner}/{repo}/pulls/<PR>/comments`) so you know
what is already on the thread — `--paginate` matters once a PR has accumulated more than a page of
prior comments. Hold yourself to the contract's own dedup rule: never restate a point a
human, GitHub's native reviewer, or an earlier pass already made; treat a thread a human already
resolved as settled; and still raise a genuinely new problem anywhere in the diff, even on code an
earlier pass overlooked, within the scope of the current pass.

### 3. Review cold, within the pass's scope

On a full pass, apply every lens in the contract to the entire diff named in the Inputs section
above (a verification pass narrows to what the contract states) — the prime directives,
design/architecture, security, the silent-failures/type-design/test-coverage lenses, the semantic
bug classes, test quality, and the two prose lenses. The prose lenses' own scope is the contract's,
not a path filter: the Japanese lens covers any Japanese the diff adds or edits, including Japanese
in a code comment, and the English lens covers `docs/*.md` and roadmap `BE-NNNN-<slug>.md` prose.
Read every changed file in full before finishing; a shallow first pass that leaves the rest for
"next time" leaves them unreviewed, because the verification pass skips unchanged lines.

When another skill's self-review step spawns this pass, it runs as a fresh Agent-tool subagent with
no memory of the calling conversation, and the caller may override the model for that call. Give
that subagent **only** the contract text and the
diff — not the calling skill's authoring conversation. The CI reviewer runs cold, with no memory of
why a line was written; a subagent that inherited that context would not reproduce its judgment.

### 4. Classify every finding that clears the severity floor

This pass **never edits a file** — it classifies. Every finding that clears the contract's severity
floor comes back as one of:

- a **fix instruction** — the file, the exact location, and the exact change to make;
- an **escalation** — a finding that calls for a genuine design change, which is the caller's (or the
  user's) call, never this pass's own;
- **noted and left as-is** — a false positive, or a deliberate trade-off the diff or its PR
  description already explains, recorded with its rationale so a later round doesn't re-raise it.

### 5. Report or post, depending on the target

- **Working diff, no live PR:** return the classified findings as structured text to whoever
  invoked this skill (another skill's implement pass, or the user directly). Nothing gets posted
  anywhere.
- **Live PR:** post inline comments with `gh api` directly — an interactive session has no
  `mcp__github_inline_comment` tool, which exists only inside the claude-code-action environment the
  CI workflow runs in. Post every new fix instruction, escalation, and question as an inline PR
  review comment — never a top-level summary (a fresh summary on every run leaves stale,
  contradictory overviews across a PR's several passes). Follow the contract's exact format: prefix
  every comment `🤖 **Claude Code** — `, then a [Conventional Comments](https://conventionalcomments.org/) label
  (`issue` / `suggestion` / `question`) and the `(non-blocking)` decoration — every finding carries
  it, prose-lens findings included — and attach a GitHub `suggestion` block wherever the fix is
  mechanical enough to express as replacement lines.
  Post via `gh api repos/{owner}/{repo}/pulls/<PR>/comments` with `-f path=…`, `-F line=…`,
  `-f side=RIGHT`, `-f commit_id=…`, `-f body=…` — `line` goes through `-F`, which serializes it as
  a JSON number; `-f` would send `"42"` and the endpoint rejects the call with a 422. Fetch
  `commit_id` from the PR's current head first
  (`gh api repos/{owner}/{repo}/pulls/<PR> --jq .head.sha`), since a stale or unrelated SHA gets
  rejected or anchors the comment to the wrong diff context. When nothing clears the floor, post
  nothing — silence is a complete review.

## One full pass, then verification passes

This skill runs the contract's passes, so its scope matches CI's. The first run on a change is the
full pass. Each run after fixes is a verification pass.

- **Working diff:** the caller stages the reviewed state before fixing, and hands the verification
  pass `git diff -- <paths>` plus the dismissed findings with their rationale.
- **Live PR:** the status comment, which opens with `<!-- bajutsu-claude-review:passes count=N
  sha=X`, shows what CI has covered, and `running=` marks a review in progress. With `count` of 1 or
  more, run a verification pass over the changes since `sha`.

## What this skill does NOT do

- Edit any file. Applying a fix instruction is the caller's job (its own implement pass), never
  this one's.
- Decide whether a PR merges. This is advisory review only (prime directive 1) — the deterministic
  `check` / E2E gates are the only merge arbiters.
- Post a top-level summary comment on a live PR.
- Re-post a finding already on a PR's thread, or reopen a thread a human already resolved.
