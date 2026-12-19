---
name: bagu-setup
description: Finish or change this repository's bagu setup — GitHub labels, branch protection, the review secret, the optional GitHub Apps, and upgrades. Use after `sync.py init`, when turning on a pack or an App, or when asked to upgrade bagu.
---

# Set up and maintain bagu

Walk the repository from "bagu files generated" to "the whole loop works", one checked step at a
time. This skill changes GitHub settings only after the person approves each change, and it never
handles a secret value: the person enters secrets in GitHub's own forms.

## Inputs

What the person wants: finish the first setup, turn on a pack or an App, or upgrade. Read
`.bagu/config.toml` first; every name below comes from it.

## 1. Check the local install

1. Run `@@bagu.python@@ @@bagu.kit_dir@@/sync.py doctor` and `@@bagu.python@@ @@bagu.kit_dir@@/sync.py check`. Fix what they report
   before going on: a failing `check` means a generated file was edited or `sync` was not run.
2. Confirm `commands.gate` (`@@commands.gate@@`) runs and passes on the default branch.

## 2. GitHub settings

Show the person each command and run it only after approval. Use `gh api` (REST).

1. Labels: `@@issues.bug_label@@`, `@@issues.enhancement_label@@`
@@if pack:proposals@@
   , and `@@proposals.tracking_label@@`
@@endif@@
   — create the missing ones with `gh api repos/@@project.repo@@/labels -f name=<label>`.
2. Branch protection: the default branch `@@project.default_branch@@` requires a pull request and
   the `bagu` check. If the person prefers to do it in the browser, give them the settings path
   (Settings → Rules → Rulesets) instead.
@@if review.provider==anthropic@@
3. The AI review needs the secret `ANTHROPIC_API_KEY` (or `CLAUDE_CODE_OAUTH_TOKEN`). Tell the
   person where to add it (Settings → Secrets and variables → Actions). Never ask for the value in
   chat.
@@else@@
3. The AI review runs on Amazon Bedrock. It needs the secret `@@review.bedrock_role_secret@@` (an
   IAM role ARN whose trust policy accepts this repository's GitHub OIDC token and allows invoking
   Bedrock models) and the variable `@@review.bedrock_model_var@@` (a Bedrock model or
   inference-profile id); `@@review.bedrock_region_var@@` optionally sets the region.
@@if review.provider==auto@@
   The secret `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` works instead and wins when set.
@@endif@@
   Tell the person where to add them (Settings → Secrets and variables → Actions). Never ask for a
   value in chat.
@@endif@@

Check: open a throwaway pull request or the install pull request and confirm the `bagu` workflow
runs green.

## 3. Optional: GitHub Apps

Do this only when the person asks for what an App adds (`docs/github-app.md` in the bagu
repository explains both Apps).

1. Explain the choice: the id bot assigns proposal ids at merge and bypasses branch protection
   for that one workflow; the automation bot opens scheduled pull requests and never bypasses.
@@if app.shared@@
   This configuration uses one App for both roles (the prefixes are equal), so the App that opens
   pull requests can also bypass branch protection. Say so, and point at the trade-off in bagu's
   `docs/github-app.md`.
@@endif@@
@@if app.environment@@
2. The person creates the App in the browser with the permissions from bagu's
   `manifests/<app>.json`, installs it on this repository only, and stores its Client ID as the
   variable `<prefix>_CLIENT_ID` and its private key as the secret `<prefix>_PRIVATE_KEY` in the environment
   `@@app.environment@@`, limited to the default branch (prefixes: `@@app.id_bot_secret_prefix@@`,
   `@@app.automation_bot_secret_prefix@@`).
@@else@@
2. The person creates the App in the browser with the permissions from bagu's
   `manifests/<app>.json`, installs it on this repository only, and stores its Client ID as the
   repository variable `<prefix>_CLIENT_ID` and its private key as the repository secret
   `<prefix>_PRIVATE_KEY` (prefixes:
   `@@app.id_bot_secret_prefix@@`, `@@app.automation_bot_secret_prefix@@`). Every workflow in the
   repository can read a repository secret; an environment limited to the default branch narrows
   that (`app.environment`).
@@endif@@
3. For the id bot only: add it to the default branch ruleset's bypass list.
4. Set `app.id_bot = true` (or `app.automation_bot = true`) in `.bagu/config.toml`, run
   `@@bagu.python@@ @@bagu.kit_dir@@/sync.py sync`, and open a pull request.
@@if pack:proposals@@
5. After it merges, run the `proposal-id` workflow once by hand (`gh api -X POST
   repos/@@project.repo@@/actions/workflows/@@workflows.proposal_id@@/dispatches -f ref=@@project.default_branch@@`)
   to number the proposals that merged with the placeholder id `@@proposals.id_placeholder@@`.
@@endif@@

## 4. Upgrade

1. Read the target release's changelog entry, including **Migrate** notes.
2. On a topic branch: `@@bagu.python@@ @@bagu.kit_dir@@/sync.py upgrade --to <tag>`, then `check` and the gate.
3. Open a pull request whose body summarizes the changed skills and workflows: reviewers must read
   those diffs, because agents and CI will follow them.

## 5. First loop

Confirm the loop end to end on something small: `record-issue` files a finding, `fix-issue`
ships it, and `pr-followup` takes the pull request to green. Check that the branch starts with
`@@branches.prefix@@`, the title is conventional, and the gate that ran is `@@commands.gate@@`.

## What this skill does not do

- Read, paste, or store a secret value.
- Change a GitHub setting without the person's approval.
- Edit a generated file. Settings go in `.bagu/config.toml`; extra steps go in `.bagu/ext/`.
