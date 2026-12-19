# Pull requests

Guide to opening, following, and answering a pull request. Write the title and body in English,
whatever language the agent uses. The canonical body form is
[`.github/PULL_REQUEST_TEMPLATE.md`](../../.github/PULL_REQUEST_TEMPLATE.md). The agent-facing
short form is [`.github/AGENTS.md`](../../.github/AGENTS.md).

## Before you open it

1. Rebase on `origin/main` and run `make check`. Both must pass.
2. Run `make lint-pr` for the advisory title, subject, and test checks ([`lint_pr.py`](../../scripts/lint_pr.py)).
3. Search the GitHub Issues for a match. Write `Closes #N` when the PR resolves the Issue. For
   roadmap work, that means it also moves the item to `Implemented`. Otherwise write `Refs #N`.
   Never close a `roadmap-tracking` Issue while its item stays open.
4. Fill the template; never write a free-form body.

## Title

Form: `[BE-NNNN] type(scope): summary`.

| Part | Rule |
|---|---|
| `type` | `feat`, `fix`, `chore`, `ci`, `refactor`, `test`, `perf`, or `docs` ([`_SUBJECT_RE`](../../scripts/lint_pr.py)) |
| `(scope)` | Lower-case words, digits, `,`, `_`, `-` (the title check also accepts `.` and `/`). Required for every type except `docs` |
| summary | Imperative, one line, no trailing full stop |
| `[BE-NNNN] ` | Present only when the branch name carries `be-NNNN`, as in `claude/be-NNNN-<slug>` (the PR implements a numbered item, [`be_id_from_ref`](../../scripts/lint_pr.py)) |

- A PR that creates a roadmap item has no prefix: CI allocates its id after merge ([`proposal-id.yml`](../../.github/workflows/proposal-id.yml)).
- [`pr-title.yml`](../../.github/workflows/pr-title.yml) runs the kit's [`pr_lint.py`](../../.bagu/lib/pr_lint.py) `--title-only` on open, edit, reopen, and push. The `[pr]` settings in [`.bagu/config.toml`](../../.bagu/config.toml) hold its rules.
- It fails a title that is not a scoped conventional subject.
- It fails a missing or mismatched `[BE-NNNN]` prefix on a `be-NNNN` branch. The branch names the id.

## Body

Fill the sections that apply ([template](../../.github/PULL_REQUEST_TEMPLATE.md)). Delete the rest. Keep the depth proportional to the diff. Write
present-tense prose about what the change is, not how you got there.

| Section | Use |
|---|---|
| `## Summary` | Required. What the PR does and why. For one slice of a roadmap item, name the slice and the status change |
| `## What changed` | One bullet per file or component: path in bold, then what it does and why. Mark new files `(new)` |
| `## Scope` | What the PR leaves out, and what later slices still owe |
| `## Prime-directive compliance` | Keep only the lines the change bears on. A docs-only PR replaces the block with one sentence |
| `## Verification` | Required in some form. Paste the `make check` result with the numbers it printed. Say what the gate cannot exercise |
| `## Notes`, `## Files`, `## BE ID allocation` | Optional caveats; the last two for a roadmap proposal PR only |

- Link a PR and its roadmap item both ways ([roadmap items](roadmap-items.md)).

## Who opens it, and in which state

The agent-facing form of this table is in [`.github/AGENTS.md`](../../.github/AGENTS.md).

| Work | Opened by | State |
|---|---|---|
| Roadmap proposal (`propose`, proposal phase of `propose-and-build`) | The human; the agent only pushes | Ready for review |
| Implementation (`implement-proposal`, `fix-issue`) | The agent, right after the gate passes | Ready for review |
| Documentation or prose only | The agent, when asked | Ready for review, with `--reviewer bajutsu-e2e/steering-committee` |
| Anything else | The human, unless asked | Ready for review |

- Never open a draft unless the human asks for one.
  The `pr.all_ready` setting in [`.bagu/config.toml`](../../.bagu/config.toml) states this rule.
- A draft the human asked for stays a draft. The agent never marks it ready and never enables
  auto-merge on it.
- Request `bajutsu-e2e/steering-committee` when a pull request opens. One exception: a pull request
  against `main` whose title type is not `ci` or `docs`. The auto-merge step requests the review once CI is green.
- The agent enables auto-merge on its own pull request whose title type is not `ci` or `docs`.
  It first waits until CI is green and review is quiet.
  On an eligible pull request, the App arms auto-merge when it approves, which comes before then. Auto-merge still waits for the required approval.
- Auto-merge needs `main` as the base, because the approval rule covers no other.
  A stacked pull request waits until its base becomes `main`.
- For every other pull request, the human decides when it merges.
- Merge needs the required checks green ([gate and CI](gate-and-ci.md#required-checks)).

## The automatic approval lane

The [approver App](../reference/glossary-tooling.md) approves a pull request that meets every
condition below. [`auto-approve.yml`](../../.github/workflows/auto-approve.yml) applies them as a
fixed rule and runs no model. The required checks and resolved threads still decide the merge.

1. The pull request is open, not a draft, and targets `main`.
2. The branch lives in this repository, not in a fork.
3. The author is an owner, a member, or a collaborator.
4. The title has a scope, and its type is not `ci` or `docs`. Those two always wait for a person.
5. No `no-automerge` label is present. Add that label to keep a pull request for a human.
   No `accept-coverage-drop` label is present either. That label lets a lowered coverage floor
   pass the gate ([the coverage ratchet](gate-and-ci.md#the-coverage-ratchet)).
6. The repository variable `AUTO_APPROVE_ENABLED` is `true`.

- The App turns on auto-merge as it approves, pinned to the same head. Auto-merge still waits for the required checks and resolved threads. When the App withdraws its approval for the `no-automerge` label, it turns auto-merge off too. For any other reason, auto-merge stays on and waits for a person's approval.
- Each push gets a new approval, pinned to the head the run judged. The App then hides its earlier approvals as outdated. This collapses them and does not withdraw them.
- The App withdraws its approval when a condition stops holding, such as after a retitle to `docs`.
- A pull request that touches a path in [`CODEOWNERS`](../../.github/CODEOWNERS) needs a
  steering-committee approval. The App does not approve it while GitHub requests that review.
  It also withdraws an approval it gave earlier.
  The file lists the workflows, the agent rules, the gate's files, and `uv.lock`.
  It leaves out `coverage-floors.json`, because the gate fails a lowered floor.
- The App keeps one comment on the pull request. It says that the pull request is eligible, or
  why a person still has to approve. The approval itself carries no text. Where the reason is a
  `CODEOWNERS` path, the comment lists the changed files that need the steering-committee review,
  up to 30 of them. When the answer or the files change, the App replaces that comment with a new one, so it shows as the latest. It deletes
  the comment while the lane does not apply: on a draft, on another base, or with the lane switched off.
- Clearing `AUTO_APPROVE_ENABLED` stops new approvals at once.
- An approval already given stays until the next event on its pull request. Add the label to withdraw it.

The [gate page](gate-and-ci.md#approval-settings) lists the repository settings that limit the lane.

## After you open it

- **Claude Code desktop app:** call `mcp__ccd_pr__get_status`. Bind with `mcp__ccd_pr__bind_pr`
  if needed. Then call `mcp__ccd_pr__set_monitor` with `auto_fix: true` and
  `address_comments: true`. Do not also run a `/loop`.
- **Elsewhere:** follow the PR with a paced `/loop` that delegates to the [`pr-followup`](../../.apm/skills/pr-followup/SKILL.md) skill.
- Hand a design-change comment or a judgment-call conflict to the human.

## Review comments

The PR owner, human or agent, answers each comment individually. A single summary reply is not
enough.

1. Fix the finding, even outside the PR's scope. Decline a wrong finding, and say why. Ask the
   human before a large change or a design change. A finding that nobody raised in review becomes an Issue ([`record-issue`](../../.apm/skills/record-issue/SKILL.md) skill).
2. Reply on that thread with the grounds. Cite the commit or file and line that resolves it, or
   the reason it does not apply. A bare "done" is not a reply.
3. Resolve the thread once its question has an answer.
4. When unsure, ask the human driving you (or the reviewer) and leave the thread open.

### The automated reviewer

The AI review workflow checks same-repository branches against the review contract. The
[agent kit](agent-kit.md#the-review-contract) page lists the parts of that contract. The
review turns the `ai review` job red while a finding thread stays open
(`review.fail_on_findings`). Fix or decline each finding and resolve its thread.
Then re-run the `ai review` job from the pull request's checks tab, or push.
Resolving a thread starts no run.
A `@claude review` comment cannot help.
Its run reports on the default branch, not on the head commit.

A deterministic thread count decides, never the model's verdict. A thread held for a human
decision keeps the job red until that decision lands. Never resolve one to clear the check alone.
Branch protection decides whether a red job blocks the merge.

| Pass | Reads | Posts |
|---|---|---|
| First | The full diff | Findings from every lens |
| Later | Changes since the previous pass | Functional defects only |

The pass logic lives in the kit's [`review_ledger.py`](../../.bagu/lib/review_ledger.py). A
Claude Code subscription token runs the review when the `claude-review` Environment holds one.
Amazon Bedrock runs it otherwise ([agent kit](agent-kit.md#the-review-contract)).

- Fix every finding, a real defect or not. Answer a `question` rather than fixing it. Decline a
  wrong finding, with a reason. Ask the human before a large change or a design change.
- A comment starting a line with `@claude review full` forces another full pass ([`_FULL_REQUEST`](../../.bagu/lib/review_ledger.py)). The human posts it, never an agent.
- `@claude review` requests a pass. The [workflow](../../.github/workflows/claude-review.yml) honors it for owners, members, and
  collaborators.
- A request waits for a running review and a later push drops it. Check that the `ai review`
  job was not `skipped`; silence is not a clean review.

## Model and effort

Right-sizing is advisory and never touches the gate. Each skill sets its default `model:` in its
[`.apm/skills/<name>/SKILL.md`](../../.apm/skills/) frontmatter.

| Tier | Model | Effort | Work |
|---|---|---|---|
| Heavy | `opus` | high | `implement-proposal`, `fix-issue`, `propose-and-build`, refactors, design, debugging a failing gate |
| Medium | `sonnet` | moderate | `propose`, `pr-followup`, `record-issue`, prose writing and review |
| Light | `haiku` | low | `proposal-find`, `git-sync`, `cleanup`, status flips, link fixes, mechanical renames |

## References

- [`scripts/lint_pr.py`](../../scripts/lint_pr.py)
- [`.github/workflows/pr-title.yml`](../../.github/workflows/pr-title.yml)
- [`.github/workflows/claude-review.yml`](../../.github/workflows/claude-review.yml)
- [`.github/workflows/auto-approve.yml`](../../.github/workflows/auto-approve.yml)
- [`.github/CODEOWNERS`](../../.github/CODEOWNERS)
- [`.bagu/lib/review_ledger.py`](../../.bagu/lib/review_ledger.py)
- [`.bagu/lib/pr_lint.py`](../../.bagu/lib/pr_lint.py)
- [`.github/PULL_REQUEST_TEMPLATE.md`](../../.github/PULL_REQUEST_TEMPLATE.md)
- [`.github/AGENTS.md`](../../.github/AGENTS.md)
- [`.apm/skills/`](../../.apm/skills/)
