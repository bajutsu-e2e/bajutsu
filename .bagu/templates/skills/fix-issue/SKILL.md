---
name: fix-issue
model: opus
description: Ship a plain GitHub issue (a small bug, papercut, or scoped improvement that needs no design decision) end to end, including tests, self-review, the gate, a draft PR, and follow-up.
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
- **no tension** with the project's principles in `AGENTS.md`.

When it misses the bar, stop: tell the user which part it misses and why,
@@if pack:proposals@@
point at `propose` (the design needs shaping) or `propose-and-build` (the design is settled),
@@else@@
say the issue needs a design discussion before anyone builds it,
@@endif@@
and release the claim. This valve stays open through planning and self-review: escalate whenever
the fix's true shape shows.

### 4. Set up the workspace

Name the topic `fix-issue-<N>-<slug>`.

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

### 8. Self-review

@@include procedures/self-review.md@@

### 9. Verify

@@include procedures/gate.md@@

@@ext verify-extra@@

### 10. Open the PR

@@include procedures/open-pr.md@@

The body carries `Closes #<N>`, so merging the PR closes the issue.

### 11. Follow up

@@include procedures/followup-loop.md@@

## If you stop early

Steps 1, 3, and 6 can end a run without code; that is an outcome, not a failure. Leave the worktree
and branch so the user can resume, release the claim when you hand the issue back, and report the
question you need answered with the shape you would propose.

## Extension points

| Point | What belongs there |
|---|---|
| `verify-extra` | Verification beyond the gate that this project needs for some changes, such as an on-device or end-to-end run, and when to run it. |
