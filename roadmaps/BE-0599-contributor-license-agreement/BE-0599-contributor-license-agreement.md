**English** · [日本語](BE-0599-contributor-license-agreement-ja.md)

# BE-0599 — Contributor License Agreement (CLA) for external contributions

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0599](BE-0599-contributor-license-agreement.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **In progress** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0599%22) |
| Implementing PR | [#3300](https://github.com/bajutsu-e2e/bajutsu/pull/3300) |
| Topic | Contributor workflow |
<!-- /BE-METADATA -->

## Introduction

Bajutsu has no record that an outside contributor may license the code they submit. We propose a
Contributor License Agreement (CLA). Every outside author signs it once, before the first merge.
A required status check named `CLA` enforces the signature. A signed-contributors file in the
repository records it.

The agreement gives the licensor a copyright license and a patent license. Both carry the right to
sublicense. The licensor is the copyright holder named in `NOTICE`, Akira Matsuda. Contributors keep
their own copyright. The CLA grants a license and never assigns copyright.

## Motivation

The repository uses Apache-2.0. Section 5 of that license treats a contribution as licensed under
the same terms. Section 3 adds a patent license from each contributor.

Three gaps remain.
First, the license holds no statement that the contributor owns the code. It holds none about an
employer's waiver either.
Second, no signed record ties a contribution to a named person.
Third, the conditions of Apache-2.0 still bind any change of terms.
Section 4 is one example.
A CLA can grant the licensor wider rights.
A person with legal standing confirms how far that holds.

These gaps matter more as outside contributions arrive. The history already holds commits from an
author other than the licensor and the bots. A first-time contributor's pull request is open at the
time of writing. Each merged contribution without a signed agreement is a right the project cannot
later prove.

The observable outcome is this. After the proposal ships, an unsigned author's pull request shows a
failing `CLA` check. The check names the signing comment. The check turns green once the author
posts that comment, with no new commit. The signed-contributors file then lists the author. The
branch ruleset blocks the merge until the check passes.

## Detailed design

The design has five units. Units 1 and 2 cover the agreement and its enforcement. Unit 3 exempts
the repository's own bots and agents. Unit 4 tells contributors what to do. Unit 5 covers pull
requests and authors that predate the check.

### Unit 1: the agreement text

- **File.** A `CLA.md` at the repository root holds the text.
- **Version.** A version is a commit of that file. Each signature records the version it signed.
- **Shape.** An individual agreement, modeled on the Apache Individual CLA and Google's CLA.
- **Grant.** The contributor grants a perpetual copyright license and patent license. Both carry
  the right to sublicense.
- **Representation.** The contributor states that the work is theirs to submit. An employer's
  written waiver also satisfies this statement.
- **Licensor.** Akira Matsuda, as named in `NOTICE`. A name change in `NOTICE` calls for a new
  version of the agreement.
- **Not legal advice.** We draft the structure alone. A person with legal standing reviews the
  final wording before the check goes live. No text comes from another project without a license
  check.
- **Corporate agreements.** Out of scope for the first version. A contributor whose employer owns
  their work asks the licensor for a separate agreement. The licensor handles it by hand.

### Unit 2: signature check

- **Mechanism.** One workflow runs on `pull_request_target` and on `issue_comment`. It calls
  `scripts/cla_check.py`, a standard-library script with a table-driven test. We first planned the
  `contributor-assistant/github-action` action. Its source shows that it reads each commit's
  author and never the pull request author. A pull request whose commits all carry an allowlisted
  author name then needs no signature. The script closes that gap.
- **No checkout.** The workflow never checks out the pull request's code. The existing
  [`auto-approve.yml`](../../.github/workflows/auto-approve.yml) follows the same rule under
  [BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix.md).
- **Signing.** An unsigned author sees a bot comment with a link to the agreement text. The author
  replies with the phrase the comment names. The script records the commenter and re-runs the
  pull request's last check. The check turns green.
- **Storage.** Signatures live in a JSON file on a dedicated branch.
  Each entry holds the GitHub handle and the account id. It also holds the signing time, the
  agreement version, and the comment link. The version is a `Version:` line in `CLA.md` that a
  person changes when the terms change. The check counts only signatures of the current version,
  so a new text asks everyone to sign again, and a typo fix does not. Whoever signs the draft
  signs again once the reviewed text carries its own version.
  The author's GitHub profile already shows the first two.
- **Enforcement.** The workflow does nothing, and still passes, until a person sets the
  repository variable `CLA_ENABLED` to `true`. The person sets it once the agreement text is
  reviewed. The check name `CLA` then joins the required checks of the default-branch ruleset.
  The `cla-signatures` branch is excluded from that ruleset's required status checks, because the
  workflow commits to it. `.bagu/config.toml` holds no such setting. A person makes these changes
  in the repository settings, outside this repository's files. A merge queue entry passes at once.
- **Workflow safety.** The workflow pins actions by commit hash, as the existing workflows do. Two
  jobs split the token scopes: `CLA` reads contents, and `CLA signature` alone writes contents. The workflow trips the `dangerous-triggers` rule of
  `make lint-zizmor` by design, as `auto-approve.yml` does. `.github/zizmor.yml` lists it there
  with a reason.
- **Ownership.** `CODEOWNERS` assigns `.github/` to `@bajutsu-e2e/steering-committee`. The
  committee reviews the workflow.

### Unit 3: exemptions for bots and agents

- **Who must sign.** GitHub authenticates the pull request author and the commenter. A commit
  author is a value the author supplies. So the check requires the pull request
  author, unless that author is exempt. A commit author with a GitHub account adds one more
  signer. A commit author with no account fails the check until the author links the email.
- **Bot exemption.** A pull request from one of four bot accounts passes. The job still runs and
  reports a passing `CLA` status. It never skips: a skipped job reports nothing, which leaves the
  required check pending and blocks the automatic merge lane of
  [BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix.md).
  - `dependabot[bot]`
  - `bajutsu-approver-bot[bot]`
  - `bajutsu-automation-bot[bot]`
  - `github-actions[bot]`
- **Agent runs.** A commit authored as `Claude` adds no signer. It never removes the pull request
  author, so a forged author name cannot skip a signature.
  An agent run reaches the default branch through a maintainer's pull request, or through one the
  automation bot opens. In the first case that maintainer signs for the run's work. Unit 5 covers
  the bot's runs.
- **Committee members.** The licensor needs no signature. A pull request from a member of
  `@bajutsu-e2e/steering-committee` passes. `GITHUB_TOKEN` cannot read team membership, so the
  script holds the members' handles: `0x0c`, `paihu`, and `hirosassa`. Removing a departing
  member's handle belongs to the same change that removes them from the committee.
  Every other maintainer signs like any author.
- **Trade-off.** A skipped member grants the licensor no CLA rights over their work.
  The committee decides whether to cover that work another way.

### Unit 4: contributor documentation

- **`CONTRIBUTING.md`.** One short section links the agreement and the signing step.
- **`docs/contributing/`.** A new page states the current behavior. It says what the check does
  and how to sign. It says how to fix a check that stays red. It says how a corporate contributor
  asks for a separate agreement. The page links to the agreement and does not restate it.
- **Pull-request rules.** [`.github/AGENTS.md`](../../.github/AGENTS.md) gains one line. An agent
  never signs for a person and never posts the signing phrase.

### Unit 5: transition

- **Open pull requests.** An outside pull request from before the check fails on its next
  event. The author signs once, and no commit changes. The author posts the phrase again, and the
  script re-runs the last check. A pull request with no run to re-run needs a push or a reopen.
- **Past contributors.** We audit `git shortlog` for authors besides the licensor.
  The bots stay out of the audit. For the `Claude` author, the audit records the maintainer who
  pushed each run and asks that maintainer to sign, unless the committee exemption covers them.
  We ask each remaining author to sign retroactively. When an author declines, we consider
  replacing their contributions.
- **Runs the automation bot pushed.** No maintainer signs for a run that the bot pushes, because
  no maintainer opened that pull request. We ask for no signature here. The bot's runs update
  status fields and prose to match the current state, and a maintainer reviews and merges each
  one. If the licensor later needs a broader grant over that work, we revert and rewrite it.

### Glossary

The terms below are new. The implementation pull request adds them to the glossary page named in
the last column. It does so in the same commit as the behavior.

| Term | Definition | Category page |
|---|---|---|
| Contributor license agreement (CLA) | The agreement text that an author signs before the first merge. | `docs/reference/glossary-tooling.md` |
| Signed-contributors file | The JSON file that records each signer and version. | Same page |

No existing glossary entry changes meaning.

## Alternatives considered

| Option | Why not |
|---|---|
| Developer Certificate of Origin (DCO) alone | It certifies origin per commit but grants no wider license. Open pull requests also need amended commits. |
| CLA and DCO together | The contributor pays both costs. The DCO adds nothing the CLA lacks. |
| Hosted CLA Assistant | A third party stores the signatures and holds an OAuth grant on the organization. The in-repository script keeps both inside the repository. |
| Linux Foundation EasyCLA | It requires a Linux Foundation project. Bajutsu is not one. |
| No agreement | Apache-2.0 stays the sole grant, with no signed statement of authority. |

The DCO is lighter. It checks each commit for a `Signed-off-by` trailer. We chose the CLA for the
wider rights it can grant the licensor and for the explicit statement of authority.

Apache-2.0's default suffices for distribution. It lacks the three items named in the motivation.
The choice depends on whether the licensor wants them.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Unit 1: the agreement text (`CLA.md`), reviewed by a person with legal standing
  - A draft marked as not in force is in `CLA.md`. The legal review is still to do.
- [x] Unit 2: the signature check workflow
  - [ ] A person sets `CLA_ENABLED`, adds `CLA` to the required checks, and excludes `cla-signatures` from them
- [x] Unit 3: exemptions for bots and agents
- [x] Unit 4: contributor documentation
- [ ] Unit 5: transition for open pull requests and past contributors
  - The audit found one external author. The committee exemption covers 136 of the 139 pull
    requests with a `Claude` commit, and the bot exemption covers the other three. Those three need no
    signature, as Unit 5 states. A person asks the author to sign once the
    reviewed text has a version.

**Log**

- 2026-12-23: [#3300](https://github.com/bajutsu-e2e/bajutsu/pull/3300) landed units 2 to 4 with a draft of Unit 1. The check is a script, not the
  action. The action reads the commit authors and skips the pull request author.
- 2026-12-26: The Unit 5 audit of `main` found one external author. Their one commit merged
  through [#3194](https://github.com/bajutsu-e2e/bajutsu/pull/3194). Every open pull request has
  an exempt author. Of the 139 pull requests that carry a `Claude`-authored commit, 136 came from
  a committee member, so the committee exemption covers them. The other three came from the
  automation bot (#3144, #3200, and #3328), which the bot exemption covers, and `0x0c` merged
  each one. No maintainer signs for those runs, and we ask for no signature, as Unit 5 states.
  The request for a retroactive signature waits for the legal review, so nobody signs a draft.

## References

- [`NOTICE`](../../NOTICE): the copyright holder.
- [`LICENSE`](../../LICENSE): Apache-2.0, section 5 (submission of contributions).
- [`CONTRIBUTING.md`](../../CONTRIBUTING.md): the page that gains the signing step.
- [BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix.md): the `pull_request_target` precedent and the `CODEOWNERS` paths.
- [BE-0123](../BE-0123-composite-action-input-indirection/BE-0123-composite-action-input-indirection.md): the workflow-input rule the new workflow follows.
