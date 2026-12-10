**Review your own diff against the review contract before the gate.** The gate proves the change
is green; it does not judge design, simplicity, or logic. Run the same review CI runs, locally, as
two roles that never share a context: a judge that classifies findings and never edits, and an
implementer that applies them and never re-judges.

1. **Prepare the diff.** Mark new files with `git add -N <paths>` (a bare `git diff` omits untracked
   files), then diff against the branch point, not the tip of the default branch:
   `git diff $(git merge-base HEAD origin/@@project.default_branch@@) -- <paths>`.
2. **Judge.** Spawn a fresh subagent on `@@models.reviewer@@` that has not seen this conversation,
   and have it run the `claude-review` skill on that diff. Give it only the diff, plus any known
   pending item (for example a PR number not yet written) so it does not flag it. It returns fix
   instructions, escalations, and findings noted as false positives or deliberate trade-offs.
3. **Apply.** Spawn a second fresh subagent to apply the fix instructions verbatim: on
   `@@models.doc_fixer@@` when every fix stays in documentation, on `@@models.code_fixer@@` when one
   touches code. The separate cold spawn, not the model, keeps the judge from patching its own
   finding.
4. **Verify.** Stage the reviewed state, then run verification passes over the fixes alone
   (`git diff -- <paths>`), handing over the dismissed findings with their rationale, until one
   returns nothing to fix.

A finding that calls for a design change goes to the user, never into the diff. Do not open or push
for review while a real finding stands. Where the host has no subagent tool, keep the two roles as
separate steps of your own (judge and write the findings down, then fix) and say in your report
that the review ran without a cold reviewer.
