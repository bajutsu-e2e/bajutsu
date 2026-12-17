# Set up automatic approval and merge in another repository

This guide sets up a GitHub repository where a bot approves eligible pull requests. GitHub's auto-merge then lands them. You start without either part and follow the steps in order. You end with a pull request that merges without a person's approval.

## What you get

A pull request moves through three parts:

1. A workflow applies a fixed rule to the pull request. It runs no model and checks out no code.
2. A GitHub App, here called the approver App, posts the approval that the branch rules require.
3. Auto-merge waits for the approval, the required checks, and resolved threads. It then merges.

The required checks decide whether a change is good. Weak checks make this setup unsafe. A person still handles these cases:

- a pull request that the rule does not cover, such as a `docs` change
- a change to a path that `CODEOWNERS` assigns to a team
- a pull request that carries the opt-out label
- a pull request that carries a label which lets a red check pass
- an open review thread or a check that did not pass

The App does not turn on auto-merge. The author, or an agent that acts for the author, turns it on for each pull request.

When a person still has to approve, the App says why in one comment. It edits that comment as the reason changes, and deletes it when no reason applies. Each push gets a new approval, and the App then folds its older ones as outdated. [Pull requests](pull-requests.md#the-automatic-approval-lane) describes the result in Bajutsu.

## Prerequisites

- An organization owns the repository, which gives you teams as code owners.
- You are an organization owner with admin rights on the repository.
- Checks run in GitHub Actions on every pull request.
- A team exists for the paths that people must approve. One member must not be the usual author, because authors cannot approve their own pull requests.
- Pull request titles start with a type and a scope, such as `fix(parser): …`. The rule reads the title.
- You have the `gh` command, signed in with those rights.

The commands use these variables. Replace the values first:

```bash
ORG=my-org
R=my-org/my-repo
TEAM=maintainers
SLUG=my-approver-bot
```

## Set it up

Work in this order. Where a step gives a check, confirm it before the next step. The switch in step 11 comes last, so nothing gets approved while a guard is missing.

### 1. Create the approver App

1. Open the organization's **Settings**, then **Developer settings**, then **GitHub Apps**. Click **New GitHub App**.
2. Enter a name and any homepage URL. Clear **Active** under the webhook settings.
3. Set the repository permissions from the table below. Select **Only on this account**, and create the App.
4. Generate a private key, and keep the downloaded file out of every repository.
5. Install the App on this one repository.

| Permission | Level | Why |
|---|---|---|
| Pull requests | Read and write | Posts and withdraws the approval |
| Contents | Read and write | The approval does not count without it, as [the gate page](gate-and-ci.md#approval-settings) records |
| Metadata | Read | GitHub adds it to every App |

Check the result. `SLUG` is the name in the App's URL, and can differ from the name you expected:

```bash
gh api "orgs/$ORG/installations" \
  --jq ".installations[] | select(.app_slug == \"$SLUG\") | .permissions"
```

Expected output: `{"contents":"write","metadata":"read","pull_requests":"write"}`.

A permission you change later needs one more step. An owner accepts it on the organization's installation page.

With the Contents permission, a leaked key can push to a branch that no rule protects. Step 2 guards the key.

### 2. Store the key in an environment for `main` alone

A pull request's own workflow can read a repository secret. An environment that admits `main` alone refuses that run.

```bash
echo '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' |
  gh api -X PUT "repos/$R/environments/auto-approve" --input -
gh api -X POST "repos/$R/environments/auto-approve/deployment-branch-policies" \
  -f name=main -f type=branch
gh api -X POST "repos/$R/environments/auto-approve/variables" \
  -f name=APPROVER_CLIENT_ID -f value="$(gh api "apps/$SLUG" --jq .client_id)"
gh secret set APPROVER_PRIVATE_KEY --env auto-approve --repo "$R" < path/to/key.pem
```

Delete the key file afterwards. Check the names:

```bash
gh api "repos/$R/environments/auto-approve/deployment-branch-policies" --jq '.branch_policies[].name'
gh api "repos/$R/environments/auto-approve/secrets" --jq '.secrets[].name'
gh api "repos/$R/environments/auto-approve/variables" --jq '.variables[].name'
```

Expected output: `main`, `APPROVER_PRIVATE_KEY`, and `APPROVER_CLIENT_ID`.

### 3. Assign the paths that people must approve

Give the team write access. [GitHub requires it](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners) even when each member can already write:

```bash
gh api -X PUT "orgs/$ORG/teams/$TEAM/repos/$R" -f permission=push
```

Then merge a `.github/CODEOWNERS` file. Cover everything that can weaken a check:

```text
/.github/      @my-org/maintainers
/Makefile      @my-org/maintainers
/scripts/      @my-org/maintainers
```

Own every script that a check runs, wherever it sits. Otherwise a `fix` can rewrite the check that judges it. Add your lint and coverage settings, lock files, and agent instructions. Bajutsu's [`CODEOWNERS`](../../.github/CODEOWNERS) is a full example. Check the file on `main`:

```bash
gh api "repos/$R/codeowners/errors" --jq '.errors | length'   # expect 0
```

### 4. List the bots that push to `main`

Steps 5 and 6 refuse a direct push to `main`. Skip this step when no bot pushes there. Otherwise read each bot's App ID with `gh api "apps/BOT_SLUG" --jq .id`. Write one entry per bot:

```json
{"actor_id": BOT_APP_ID, "actor_type": "Integration", "bypass_mode": "always"}
```

Put these entries in the `bypass_actors` list of both rulesets below. Never add the approver App to that list.

### 5. Require a review on `main`

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Require review", "target": "branch", "enforcement": "active",
 "bypass_actors": [],
 "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
 "rules": [{"type": "pull_request", "parameters": {
   "required_approving_review_count": 1,
   "require_last_push_approval": true,
   "require_code_owner_review": true,
   "required_review_thread_resolution": true,
   "dismiss_stale_reviews_on_push": false}}]}
JSON
```

- `require_last_push_approval` stops a merge on an approval from before the latest push. The workflow approves again after each push.
- `require_code_owner_review` makes `CODEOWNERS` block a merge. An App cannot be a code owner, so its approval never satisfies this rule.

Check that the ruleset is active:

```bash
gh api "repos/$R/rulesets" --jq '.[] | [.name, .enforcement] | @tsv'
```

### 6. Require the checks

A required check must report on every pull request. When a path filter can skip a workflow, filter inside its jobs. Let a final job always report. Replace the name below with your own job names. The `integration_id` of GitHub Actions is `15368`:

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Require checks", "target": "branch", "enforcement": "active",
 "bypass_actors": [],
 "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
 "rules": [{"type": "required_status_checks", "parameters": {
   "strict_required_status_checks_policy": false,
   "required_status_checks": [{"context": "test", "integration_id": 15368}]}}]}
JSON
```

Choose the value of `strict_required_status_checks_policy` on purpose:

- **`false`:** a pull request can merge without a test against the latest `main`. Two pull requests that pass apart can then break `main` together. Run your checks on pushes to `main` too, so the break shows up at once. Bajutsu uses this value.
- **`true`:** this closes that gap. Someone must then [bring each open branch up to date](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets) after every merge, and its checks run again.

A [merge queue](auto-approve-merge-queue.md) closes the gap without those updates. Add it after this guide works.

### 7. Allow auto-merge

Run `gh api -X PATCH "repos/$R" -F allow_auto_merge=true --jq .allow_auto_merge`. Expected output: `true`.

### 8. Allow the workflow's event

The workflow uses `pull_request_target`, which runs the file from `main`. For public repositories, GitHub [blocks that event by default](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target#default-policy-for-pull_request_target). Allow it for this one file:

```bash
gh api -X POST "repos/$R/actions/policies" -H 'X-GitHub-Api-Version: 2026-03-10' --input - <<'JSON'
{"name": "Allow pull_request_target for auto-approve only", "enforcement": "active",
 "conditions": {"workflow_path": {"include": [".github/workflows/auto-approve.yml"], "exclude": []}},
 "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": ["pull_request_target"]}}]}
JSON
```

### 9. Create the opt-out label

```bash
gh api -X POST "repos/$R/labels" -f name=no-automerge -f color=B60205 \
  -f description='Keep this pull request for a human: no automatic approval'
```

### 10. Add the workflow

Copy [`auto-approve.yml`](../../.github/workflows/auto-approve.yml) to the same path in your repository, and change these values:

| Value | Change it to |
|---|---|
| `APPROVER_SLUG` | Your App's slug, without `[bot]` |
| The title pattern in `test("^…")` | Your own rule. Drop the optional `BE` number prefix, which is specific to Bajutsu |
| `.base.ref == "main"`, in two places | Your default branch, if it has another name |
| `NOTE_MARKER` | A marker with your project's name. The App finds its own comment by it |
| `who="a steering-committee"` | The team that owns your `CODEOWNERS` paths |
| `no-automerge` | Your opt-out label, if you picked another name in step 9 |
| The `accept-coverage-drop` condition | Remove it, unless a label lets a check pass in your repository. Then name that label, so a person approves each use |
| Comments that cite a Bajutsu proposal | Remove them |

- Never add a checkout step to this file. It runs with access to the key.
- Keep the token step's `client-id` input. It reads the variable from step 2.
- [`test_auto_approve_workflow.py`](../../tests/test_auto_approve_workflow.py) tests the rule with `pytest`, PyYAML, `bash`, and `jq`. Adapt it with the same values, and drop its `CODEOWNERS` tests or rewrite them for your paths.

Merge the workflow to `main`, with the team's approval. A copy on another branch has no effect. The workflow then runs on each pull request and approves nothing, because the switch is off.

### 11. Switch it on

Run `gh variable set AUTO_APPROVE_ENABLED --body true --repo "$R"`.

## Check the result

Use a real, small fix that touches no `CODEOWNERS` path. Do not approve or merge it by hand. An administrator's manual merge can skip the approval. A test that ends that way proves nothing.

1. Open a pull request with an eligible title, such as `fix(parser): reject an empty name`. Mark it ready for review.
2. Wait for the run of the auto-approve workflow. The approver App's approval appears on the latest commit.
3. Confirm that GitHub counts it: `gh pr view NUMBER --json reviewDecision` prints `APPROVED`.
4. Turn on auto-merge: `gh pr merge NUMBER --auto --merge`. Use `--squash` or `--rebase` when the repository allows no merge commit.
5. Wait for the checks. Confirm that the pull request merges.

Then test two refusals:

1. Add the `no-automerge` label to an approved pull request. The App withdraws its approval, and its comment names the label.
2. Change a `CODEOWNERS` path in an eligible pull request. The App approves, and its comment asks for the team. `reviewDecision` stays `REVIEW_REQUIRED`.

For an unexpected result, see [the problem guide](auto-approve-problems.md).

## Turn on auto-merge for each pull request

The setup approves, and auto-merge merges. Choose who turns auto-merge on:

- **The author** runs the command from step 4 of the check above, at any time. Auto-merge waits for the approval and the checks.
- **An agent** turns it on for the pull requests it opened, once the checks pass and review is quiet. Give it the rule in writing. Bajutsu's [`fix-issue`](../../.apm/skills/fix-issue/SKILL.md) skill holds such a rule. It reads the live pull request and marks it ready. It refuses a head whose checks it did not read.

Neither merges directly. A direct merge can bypass the rules that auto-merge waits for.
