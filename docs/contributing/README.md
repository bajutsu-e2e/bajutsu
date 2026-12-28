# Contributing: from idea to merged change

Guide to the contribution path and the agent skills that cover each step. Every step names the
page that owns its rules. The prime directives in [`AGENTS.md`](../../AGENTS.md) bind every step.

## The path

1. **Set up an isolated worktree** on a topic branch and run `make setup`. See
   [git workflow](git-workflow.md).
2. **Decide the shape of the work.** A plain bug or small improvement is a GitHub Issue. A feature
   that needs a design is a roadmap item. See [roadmap items](roadmap-items.md).
3. **Propose** a roadmap item with the `BE-XXXX` placeholder, when the work needs one. See
   [roadmap items](roadmap-items.md).
4. **Implement** the change, with a test for every behavior change. See
   [gate and CI](gate-and-ci.md) and [writing](writing.md).
5. **Update docs** in the same commit as the behavior. See [`docs/AGENTS.md`](../AGENTS.md).
6. **Run the gate:** `make check`. Rebase on `origin/main` first. See [gate and CI](gate-and-ci.md).
7. **Open the pull request** with a scoped title and the template body. See
   [pull requests](pull-requests.md).
8. **Answer review and CI** until every check is green and no thread is open. See
   [pull requests](pull-requests.md) and [gate and CI](gate-and-ci.md).
9. **Merge** once an approval is in and the required checks are green. See
   [required checks](gate-and-ci.md#required-checks) and
   [approval settings](gate-and-ci.md#approval-settings).

## Agent skills

Skills live in `.apm/skills/<name>/SKILL.md`. `make skills` generates the deployed copies under
`.claude/skills/`. The bagu kit generates some of the sources; [agent kit](agent-kit.md) lists which
ones and how to change them.

| Skill | Step it covers |
|---|---|
| `git-sync` | 1, 6: fetch, rebase on `origin/main`, prepare a topic worktree |
| `cloud-fit`, `local-fit` | 1: decide whether the work runs in the cloud or locally |
| `task-select` | 2: rank candidate Issues and roadmap items |
| `proposal-find` | 2: find roadmap items by status, keyword, topic, or id |
| `record-issue` | 2: file a bounded finding as a GitHub Issue |
| `propose` | 3: author a roadmap proposal and stop |
| `implement-proposal` | 4 to 7: implement a numbered roadmap item end to end |
| `propose-and-build` | 3 to 7: author a small item and build it in one PR |
| `fix-issue` | 4 to 7: ship a plain GitHub Issue end to end |
| `document-writing`, `english-document-writing`, `japanese-document-writing` | 5: prose mechanics |
| `be-progress-tracker` | 4: per-item status Artifact, called by the three skills above |
| `claude-review` | 6: judge a working diff against the CI review contract |
| `pr-followup` | 8: fix CI errors, address review, reply, resolve threads |
| `investigate-ci-failure` | 8: classify a failing check |
| `investigate-scenario-flakiness` | Rank scenarios by cross-run flakiness |
| `cleanup` | After merge: remove stale worktrees and merged branches |
| `bagu-setup` | Finish or change the bagu kit's setup: labels, the review secret, an upgrade |

Rules for editing a skill are in [`.apm/AGENTS.md`](../../.apm/AGENTS.md). After a source edit run
`make skills` and commit both trees plus `apm.lock.yaml`. `make lint-skills` fails on drift, and
`make lint-bagu` fails on a hand-edited generated source.

## Pages

| Page | Covers |
|---|---|
| [Agent kit](agent-kit.md) | The skills, hooks, and review contract the bagu kit generates, and how to change them. |
| [Git workflow](git-workflow.md) | A worktree per agent, a topic per branch, rebasing, and secret handling. |
| [Roadmap items](roadmap-items.md) | The file layout, placeholders, and lifecycle of a roadmap item. |
| [Contributor license agreement](cla.md) | The `CLA` check: who signs, how, and how to fix a failing check. |
| [Writing](writing.md) | The rules for inline comments, docstrings, and commit text. |
| [Gate and CI](gate-and-ci.md) | The local gate `make check`, the coverage ratchet, and the GitHub Actions checks. |
| [E2E lane selection](e2e-lane-selection.md) | Which changes run each end-to-end lane, and how to handle a signal Issue. |
| [Pull requests](pull-requests.md) | Opening, following, and answering a pull request. |
| [Releasing the Android libraries](releasing-android-libraries.md) | Publishing BajutsuAndroid and IdentifierTool to Maven Central, and the one-time setup. |
| [Automatic approval setup](auto-approve-setup.md) | Setting up the approver App, the rules, and auto-merge in another repository. |
| [自動承認の導入（日本語版）](auto-approve-setup-ja.md) | 上の導入ガイドの日本語版。 |
| [Automatic approval merge queue](auto-approve-merge-queue.md) | Adding a merge queue to that setup. |
| [自動承認のマージキュー（日本語版）](auto-approve-merge-queue-ja.md) | 上のマージキューのガイドの日本語版。 |
| [Automatic approval problems](auto-approve-problems.md) | Stopping that setup, and each known symptom with its fix. |
