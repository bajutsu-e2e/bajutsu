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

## Title and body

- Titles and bodies are in English, whatever language the session uses.
- Title: a conventional, imperative subject, `type(scope): summary`, at most @@pr.title_max@@
  characters. `type` is one of @@pr.types@@; only `docs` may omit the scope. CI checks it.
@@if pack:proposals@@
- Prefix `[@@proposals.id_example@@] ` when the PR implements a numbered proposal. CI requires the
  prefix when the branch name encodes the id (`@@branches.prefix@@<id>-<slug>`, lowercase is
  fine). A PR that creates a proposal carries no prefix: the id is allocated after the merge.
- Link a PR and its proposal both ways, in the same change.
@@endif@@
- Body: lead with `## Summary`, follow the template, and close with the gate's result.

## Who opens it, and in which state

| Work | Opened by | State |
|---|---|---|
@@if pack:proposals@@
| A proposal | the human; you only push | Ready for review |
| Implementation (`implement-proposal`, `fix-issue`) | you, right after the gate passes | Draft |
@@else@@
| Implementation (`fix-issue`) | you, right after the gate passes | Draft |
@@endif@@
| Documentation or prose only | you, when asked | Ready for review |
| Anything else | the human, unless asked | Draft |

Never mark a Draft ready while a check is red or a review conversation is open. The human decides
when it goes ready.

## After you open it

- Follow the PR with the `pr-followup` skill until CI is green and review is quiet.
- Hand a design-change comment or a judgment-call merge conflict to the human.

## Review comments

- The AI review is advisory. Its first pass reads the whole diff; every later pass checks only
  what changed since the last one. Comment `@claude review full` to request the whole diff again.
- Fix every finding, even one outside the PR's scope, or decline it and state why. Answer a
  `question` rather than fixing it.
- Ask the human before a large change or a design change, and leave that thread open.
- Reply to each comment with its grounds, then resolve the thread. Resolve only a thread you
  addressed, never one that awaits a human decision. Ask the human when unsure.
