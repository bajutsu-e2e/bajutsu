---
name: fix-issue
model: opus
description: Ship a plain GitHub issue (a small bug, papercut, or scoped improvement that needs no design decision) end to end, including tests, self-review, the gate, a PR, and follow-up.
---

# Fix a GitHub issue

Take one plain GitHub issue from its number to shipped, green code. You are the implementer; the
gate (`@@commands.gate@@`) is the judge, never an LLM. The issue body is your spec. Converse in the
user's language; write code, commits, and PR text in English.

## Steps

### 1. Resolve the issue

Accept `#123`, `123`, or the issue URL, and normalize it to the bare number `<N>` (an unstripped
`#` turns the rest of a shell line into a comment). Read it:

```bash
gh api repos/{owner}/{repo}/issues/<N> --jq '{number, title, state, assignees: [.assignees[].login], labels: [.labels[].name], body}'
```

Then explain it to the user: the number and title, the problem in your own words, and its state
(open or closed, assigned or free). Every run starts with this overview.

### 2. Claim it

@@include procedures/claim.md@@

### 3. Judge whether the fix fits this skill

This skill ships fixes that need no design decision. Hold the fix against a short bar:

- **one clear cause**, not a cluster of related symptoms;
- **a localized change**, within a few files of one concern;
- **no new surface**: no user-facing behavior or setting beyond what the issue specifies;
- **no tension** with the project's principles in `AGENTS.md`. Re-read them before you touch code:
  a fix that brushes one is an escalation, never something to work around quietly.

When it misses the bar, stop and hand the work back:

- Tell the user which part of the bar the fix misses, and why.
@@if pack:proposals@@
- Point at `propose` when the design still needs shaping, or at `propose-and-build` when it is
  settled enough to write and build in one PR.
@@else@@
- Say the issue needs a design before anyone builds it.
@@endif@@
@@ext escalate@@
- Release the claim, so an escalated issue does not stay marked as in flight.

This valve stays open through planning and self-review: escalate whenever the fix's true shape
shows, including when the self-review finds that the fix needs a design change.

### 4. Set up the workspace

Name the topic `fix-issue-<N>-<slug>`.
@@if pack:proposals@@
Keep anything shaped like a proposal id out of it: the PR title check reads an id from the branch
name and would then demand a matching title prefix this fix has no id to supply.
@@endif@@

@@include procedures/worktree.md@@

### 5. Ground yourself

@@include procedures/ground.md@@

### 6. Plan and confirm

@@include procedures/plan-confirm.md@@

### 7. Implement

Build to the plan in the codebase's grain: match the surrounding style, write comments that explain
why rather than what, and cover the changed behavior in a fast test. When you change documented
behavior, rewrite the sentence that states it in the same change; search the docs for the
behavior's own vocabulary (the flag, the field, the error text) to find every page that now says
something false.
@@if languages.has_mirrors@@
When a page you change has a translated mirror (`<name>@@languages.mirror_suffix@@.md`), update the
mirror in the same change.
@@endif@@
@@if pack:proposals@@
The fix carries no proposal: touch no file under `@@proposals.dir@@/` and change no status.
@@endif@@

### 8. Self-review

@@include procedures/self-review.md@@

### 9. Verify

@@include procedures/gate.md@@

@@ext verify-extra@@

### 10. Open the PR

@@include procedures/open-pr.md@@

The body carries `Closes #<N>`, so merging the PR closes the issue.
@@if pr.docs_only_ready@@
A fix that touches only documentation opens Ready for review, as the procedure says; any other fix
opens as a draft.
@@endif@@

@@ext pr@@

### 11. Follow up

@@include procedures/followup-loop.md@@

## If you stop early

Steps 1, 3, and 6 can end a run without code; that is an outcome, not a failure. Leave the worktree
and branch so the user can resume, release the claim when you hand the issue back, and report the
question you need answered with the shape you would propose.

## Extension points

| Point | What belongs there |
|---|---|
| `escalate` | Bullets for where a fix that needs a design goes in this project, such as its design-document process. Mostly for a project without the `proposals` pack; with it, the skill already names `propose` and `propose-and-build`. |
| `verify-extra` | Verification beyond the gate that this project needs for some changes, such as an on-device or end-to-end run, and when to run it. |
| `pr` | Additions to the PR step: reviewers to request, or a kind of change (for example documentation only) the project opens ready for review instead of as a draft. |
