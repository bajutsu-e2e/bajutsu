# Pull request rules

Read this before you open, update, or reply on a pull request in @@project.name@@.

## Before you open it

1. Rebase on `origin/@@project.default_branch@@` and run the gate, `@@commands.gate@@`. Both must
   pass.
2. Search the GitHub Issues for a match. Write `Closes #N` only when the PR resolves the issue,
   and `Refs #N` otherwise.
@@if pack:proposals@@
   Never close a proposal's tracking issue while the proposal stays open.
@@endif@@
3. Fill `.github/PULL_REQUEST_TEMPLATE.md`. Never write a free-form body.
@@ext opening@@

## Title and body

- Titles and bodies are in English, whatever language the session uses.
@@if pr.title_max@@
- Title: a conventional, imperative subject, `type(scope): summary`, at most @@pr.title_max@@
  characters. `type` is one of @@pr.types@@. CI checks it.
@@else@@
- Title: a conventional, imperative subject, `type(scope): summary`. `type` is one of
  @@pr.types@@. CI checks it.
@@endif@@
@@if pr.scope_optional@@
- Every type needs a scope except @@pr.scope_optional@@.
@@else@@
- Every type needs a scope.
@@endif@@
@@if pr.scopes@@
- The scope is one of @@pr.scopes@@; join several with a comma, `(a,b)`.
@@endif@@
@@if pr.title_pattern@@
- The title must contain a match for `@@pr.title_pattern@@`. CI checks it.
@@endif@@
@@if pr.id_example@@
- Prefix `[@@pr.id_example@@] ` when the PR implements a numbered item. CI requires the prefix
  when the branch name encodes the id (`@@branches.prefix@@<id>-<slug>`, lowercase is fine).
@@endif@@
@@if pack:proposals@@
- A PR that creates a proposal carries no id prefix: the id is allocated after the merge.
- Link a PR and its proposal both ways, in the same change.
@@endif@@
@@ext title@@
- Body: lead with `## Summary`, follow the template, and close with the gate's result.

## Who opens it, and in which state

| Work | Opened by | State |
|---|---|---|
@@if pack:proposals@@
| A proposal | the human; you only push | Ready for review |
@@if pr.all_ready@@
| Implementation (`implement-proposal`, `fix-issue`) | you, right after the gate passes | Ready for review |
@@else@@
| Implementation (`implement-proposal`, `fix-issue`) | you, right after the gate passes | Draft |
@@endif@@
@@else@@
@@if pr.all_ready@@
| Implementation (`fix-issue`) | you, right after the gate passes | Ready for review |
@@else@@
| Implementation (`fix-issue`) | you, right after the gate passes | Draft |
@@endif@@
@@endif@@
@@if pr.docs_only_ready@@
@@if pr.ready_reviewers@@
| Documentation or prose only | you, when asked | Ready for review, requesting @@pr.ready_reviewers@@ |
@@else@@
| Documentation or prose only | you, when asked | Ready for review |
@@endif@@
@@else@@
| Documentation or prose only | you, when asked | Draft |
@@endif@@
@@if pr.all_ready@@
| Anything else | the human, unless asked | Ready for review |
@@else@@
| Anything else | the human, unless asked | Draft |
@@endif@@

@@if pr.all_ready@@
Never open a draft unless the human asks for one. A draft the human asked for stays a draft: never
mark it ready, and never enable auto-merge on it.
@@if pr.ready_reviewers@@

@@if pr.auto_merge_types@@
Request @@pr.ready_reviewers@@ on every PR you open ready, when it opens. The exception is a PR
against `@@project.default_branch@@` whose title type is one of @@pr.auto_merge_types@@: the
auto-merge step requests them once CI is green.
@@else@@
Request @@pr.ready_reviewers@@ on every PR you open ready, when it opens.
@@endif@@

@@endif@@
@@if pr.auto_merge_types@@
Once CI is green and review is quiet, you enable auto-merge on an implementation PR that you opened
against `@@project.default_branch@@`, when its title type is one of @@pr.auto_merge_types@@. Follow
the auto-merge step of the `fix-issue` skill, however you followed the PR until then. The human
decides when any other PR merges.
@@else@@
The human decides when a PR merges.
@@endif@@
@@else@@
@@if pr.auto_merge_types@@
Never mark a Draft ready while a check is red or a review conversation is open. Once CI is
green and review is quiet, you mark ready an implementation PR that you opened against
`@@project.default_branch@@`, when its title type is one of @@pr.auto_merge_types@@. Then you enable
auto-merge. Follow the auto-merge step of the `fix-issue` skill, however you followed the PR until
then. The human decides when any other PR goes ready.
@@else@@
Never mark a Draft ready while a check is red or a review conversation is open. The human decides
when it goes ready.
@@endif@@
@@endif@@

## After you open it

@@ext monitoring@@
- Follow the PR with the `pr-followup` skill until CI is green and review is quiet.
- Hand a design-change comment or a judgment-call merge conflict to the human.

## Review comments

@@if review.fail_on_findings@@
- The AI review decides no merge, but the `ai review` job stays red while a finding thread is
  unresolved. Its first pass reads the whole diff; every later pass checks only what changed since
  the last one. A push requests the next pass, so never post `@claude review` for that. After you
  resolve the last finding thread, re-run the `ai review` job (`rerun-failed-jobs`) or push:
  resolving starts no run, and a `@claude review` comment reports on the default branch. A thread held for a human decision keeps the job red; never resolve
  it to clear the check alone. `@claude review full` requests the whole diff again; only the human
  posts it.
@@else@@
- The AI review is advisory. Its first pass reads the whole diff; every later pass checks only
  what changed since the last one. A push requests the next pass, so never post `@claude review`.
  `@claude review full` requests the whole diff again; only the human posts it.
@@endif@@
- Fix every finding, even one outside the PR's scope, or decline it and state why. Answer a
  `question` rather than fixing it.
- Ask the human before a large change or a design change, and leave that thread open.
- Reply to each comment with its grounds, then resolve the thread. Resolve only a thread you
  addressed, never one that awaits a human decision. Ask the human when unsure.
@@ext extra@@
