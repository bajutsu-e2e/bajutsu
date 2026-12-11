## Development style (bagu)

This repository follows the bagu development style. The rules below are generated from
`.bagu/config.toml`; project-specific rules live outside this block.

- **Work on a topic branch in its own worktree.** Branch names start with `@@branches.prefix@@`.
  Never edit the default branch (`@@project.default_branch@@`) directly.
@@if commands.setup@@
- **Bootstrap a fresh worktree** with `@@commands.setup@@`.
@@endif@@
- **The gate is `@@commands.gate@@`.** Run it before you call a change done and before every
  push. Never push red, and never use `git push --no-verify`.
- **Behavior changes come with a test change.**
- **One topic per branch, small changes.** Record an out-of-scope finding with the
  `record-issue` skill instead of fixing it in passing.
- **Commit subjects are conventional:** `type(scope): summary`, with `type` one of
  @@pr.types@@.
@@if pack:proposals@@
- **Features that need a design start as a proposal** under `@@proposals.dir@@/`, written with the
  `propose` skill and the placeholder id `@@proposals.id_placeholder@@`. The real id is allocated
  when the proposal merges. Read `@@proposals.dir@@/AGENTS.md` before you touch a proposal.
@@endif@@
- **AI writes and investigates; it never decides pass or fail.** The gate and CI decide.

### Skills

| When you are about to | Use |
|---|---|
| Ship a plain issue (bug or small improvement) | `fix-issue` |
@@if pack:proposals@@
| Turn an idea into a proposal | `propose` |
| Implement a numbered proposal end to end | `implement-proposal` |
| Write a small proposal and build it in one PR | `propose-and-build` |
| Find proposals by status, topic, or keyword | `proposal-find` |
@@endif@@
| Pick the next task | `task-select` |
| Follow up a PR until CI is green and review is quiet | `pr-followup` |
| Classify a failing CI check | `investigate-ci-failure` |
| Review a diff against the review contract | `claude-review` |
| File a finding as an issue | `record-issue` |
| Write or revise documentation | `document-writing` |
@@ext extra@@
