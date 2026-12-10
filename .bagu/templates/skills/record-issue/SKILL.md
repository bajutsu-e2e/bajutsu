---
name: record-issue
model: sonnet
description: File a minor bug or a small, bounded improvement as a GitHub Issue. Classify the finding, search for a duplicate, draft from the issue templates, and create it only after explicit approval.
---

# Record a finding as a GitHub Issue

Turn a minor bug or a small, bounded improvement, noticed while working on something else, into a
GitHub Issue. This skill files an issue and nothing more: it never fixes the finding, opens a
branch, or touches code. The steps are the same whether a person invokes it or another skill calls
it as a sub-step; a caller may not skip any step, least of all the confirmation.

## Inputs

- **The finding**, plus whatever context exists: a file and line, a reproducing command, the
  environment.
- **Whether a human is in the turn.** A calling skill states it, because this skill cannot observe
  it. An absent statement means a human is present.
- Or a **resumed invocation**: an approved draft (title, body, label) from an earlier unattended
  run. It enters at step 5, because the human approved that exact draft. Refuse a resumed
  invocation that arrives marked unattended, and return the draft as pending again.

All GitHub calls use `gh api` (REST).

## Steps

### 1. Classify the finding

Does it need a design, a discussion of trade-offs, or changes across several modules? Then it is
not minor: file nothing, and
@@if pack:proposals@@
point the invoker at `propose`, or at `propose-and-build` when the design is already settled.
@@else@@
tell the invoker it needs a design discussion first.
@@endif@@
@@ext escalate@@
Unattended, return it as a pending draft marked as needing a design, not an issue.

Otherwise it is a **bug** (something behaves other than intended) or an **enhancement** (a small,
bounded improvement). The kind decides the template and the label.

### 2. Search for a duplicate

```bash
repo=$(gh api repos/{owner}/{repo} --jq .full_name)
@@if pack:proposals@@
gh api -X GET search/issues -f q="repo:$repo is:issue -label:@@proposals.tracking_label@@ <keywords>" \
@@else@@
gh api -X GET search/issues -f q="repo:$repo is:issue <keywords>" \
@@endif@@
  --jq '.items[] | {number, title, state, labels: [.labels[].name]}'
```

Show the invoker every candidate with its number, title, state, and labels.
@@if pack:proposals@@
The search skips issues labeled `@@proposals.tracking_label@@`: they are bot-owned, and a comment
there lands nowhere. Check the proposals directly instead, in two passes, and run both every time:
first `proposal-find` with the finding's keywords (it answers with ids, titles, and statuses), then
`git grep -il '<keyword>' -- @@proposals.dir@@/` for coverage inside a design body, since a small
finding is usually covered in a design's details rather than its title. A hit on one proposal in the
first pass says nothing about another proposal's body. Narrow a
keyword that floods, but never past the finding's own wording; when no faithful keyword
discriminates, report the search as inconclusive with the keywords tried and their hit counts.
Cover every status, deferred and rejected included: a decision against an idea is the last thing to
re-file.
@@endif@@
@@ext duplicate-sources@@

The invoker makes each choice:

@@if pack:proposals@@
- **A proposal hit:** show it and ask whether to stop or proceed anyway.
@@endif@@
- **An open issue that looks the same:** ask whether to comment on it instead, or proceed.
- **A closed match:** never route onto it. File a new issue that links it as prior context.

A search cannot prove absence: a miss is no licence to skip judgment.

### 3. Draft

Read the issue form under `.github/ISSUE_TEMPLATE/` that matches the kind (the bug form or the
feature form) and write a Markdown body whose sections mirror its fields: each `textarea` becomes a
section under its label; a required `dropdown` becomes a line carrying one of its options verbatim;
a required `checkboxes` block becomes a statement of what you actually verified, never a pre-ticked
box. A confirmation that asks for the filer's own judgment (that the idea fits the project's
principles, say) is the invoker's to give, not yours. Without a template, use the sections
*Summary*, *Evidence*, and *Where it was noticed*.

The label is `@@issues.bug_label@@` for a bug and `@@issues.enhancement_label@@` for an enhancement.
For a comment on an existing issue, draft only the comment body, and add the label only when the
issue carries neither of the two.

### 4. Confirm before posting

Show the invoker everything about to be posted (title, body, label; or comment and any label) and
**wait for explicit approval**. Publishing reaches the whole team, so this runs every time, and no
calling skill may waive it.

### 5. Create and report

Write the approved body to a fresh temporary file (`mktemp`), so a stale body is never filed, then:

```bash
gh api repos/{owner}/{repo}/issues -f title='<title>' -F body=@<file> -f 'labels[]=<label>' --jq .html_url
```

Or, for a comment:

```bash
gh api repos/{owner}/{repo}/issues/<N>/comments -F body=@<file> --jq .html_url
gh api repos/{owner}/{repo}/issues/<N>/labels -f 'labels[]=<label>'   # only when approved
```

Report the URL; as a sub-step, report it into the caller's output.

## When no human is in the turn

File nothing and stall nothing. Finish the draft for a **new issue**, carry every candidate step 2
found beside it (an inconclusive search contributes its keywords and hit counts instead), and
return it in the caller's **pending-draft** field. A pending draft is not an
escalation and never stops a loop. When the human approves it later, resume at step 5 against the
draft they saw. A finding step 1 marked as needing a design is not resumable here; approving it
starts design work instead.

## What this skill does not do

- Fix the finding, open a branch, or touch code.
- File or comment without explicit approval.
- Decide a design question.
- Comment on a closed issue, or relabel an issue that already carries a kind label.
@@if pack:proposals@@
- Comment on a `@@proposals.tracking_label@@` issue, or create a proposal.
@@endif@@

## Extension points

| Point | What belongs there |
|---|---|
| `escalate` | Where a finding that needs a design goes in this project, as a sentence that follows the default. Mostly for a project without the `proposals` pack. |
| `duplicate-sources` | Other places to search for a duplicate before drafting, each with its command: a design log kept outside the `proposals` pack, a known-issues page, another tracker. |
