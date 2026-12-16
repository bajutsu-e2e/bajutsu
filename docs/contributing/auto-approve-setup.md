# Set up automatic approval and merge in another repository

This guide sets up a GitHub repository where a bot approves eligible pull requests. A merge queue then lands them. You start with neither part, and end with a test pull request.

## What you get

A pull request moves through four parts:

1. A workflow applies a fixed rule to the pull request. It runs no model and checks out no code.
2. A GitHub App, here called the approver App, posts the approval that the branch rules require.
3. Auto-merge waits for the approval and the required checks. It then adds the pull request to the queue.
4. The merge queue runs the checks again on the merged result, then merges.

The required checks decide whether a change is good. Weak checks make this setup unsafe. A person still handles these cases:

- a pull request that the rule does not cover, such as a `docs` change
- a change to a path that `CODEOWNERS` assigns to a team
- a pull request that carries the opt-out label
- an open review thread or a check that did not pass

The App does not turn on auto-merge. The author, or an agent that acts for the author, turns it on for each pull request.

## Prerequisites

- An organization owns the repository. The [merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue) needs a public repository, or a private one on GitHub Enterprise Cloud.
- You are an organization owner with admin rights on the repository.
- Checks run in GitHub Actions on every pull request.
- A team exists for the paths that people must approve. One member must not be the usual author, because authors cannot approve their own pull requests.
- You have the `gh` command, signed in with those rights.

The commands use these variables. Replace the values first:

```bash
ORG=my-org
R=my-org/my-repo
TEAM=maintainers
SLUG=my-approver-bot
```

This guide leaves two points unverified. The ruleset commands in steps 5 to 7 mirror Bajutsu's live rulesets. Nobody ran them as written. Each part ran on its own there. No pull request has a record of a full pass without a manual step.

## Set it up

Work in this order. The switch in step 11 comes last, so nothing gets approved while a guard is missing.

### 1. Create the approver App

1. Open the organization's **Settings**, then **Developer settings**, then **GitHub Apps**. Click **New GitHub App**.
2. Enter a name and any homepage URL. Clear **Active** under the webhook settings.
3. Set the repository permissions from the table below.
4. Select **Only on this account**, and create the App.
5. Generate a private key, and keep the downloaded file out of every repository.
6. Install the App on this one repository.

| Permission | Level | Why |
|---|---|---|
| Pull requests | Read and write | Posts and withdraws the approval |
| Contents | Read and write | GitHub does not count an approval from an App that cannot push |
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
/scripts/      @my-org/maintainers
/Makefile      @my-org/maintainers
```

Add your lint and coverage settings, lock files, and agent instructions. Bajutsu's [`CODEOWNERS`](../../.github/CODEOWNERS) is a full example. Check the file on `main`:

```bash
gh api "repos/$R/codeowners/errors" --jq '.errors | length'
```

Expected output: `0`.

### 4. Run the required checks in the merge queue

The queue tests a temporary branch, and starts your workflows with the `merge_group` event. Add a `merge_group:` line under `on:` in every workflow that reports a required check. Merge the change.

A required check must report on every pull request. When a path filter can skip a workflow, filter inside its jobs and let a final job always report.

### 5. Require a review on `main`

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Require review", "target": "branch", "enforcement": "active",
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
- Never add the approver App to a ruleset's bypass list.

### 6. Require the checks

Replace the names with your own job names. The `integration_id` of GitHub Actions is `15368`:

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Require checks", "target": "branch", "enforcement": "active",
 "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
 "rules": [{"type": "required_status_checks", "parameters": {
   "strict_required_status_checks_policy": false,
   "required_status_checks": [{"context": "test", "integration_id": 15368}]}}]}
JSON
```

If this rule, or an older one, targets every branch (`~ALL`), exclude the queue's temporary branches. Otherwise GitHub refuses to create them, because no check has run on them yet. Put this value in the `exclude` list: `refs/heads/gh-readonly-queue/**/*`. Then check which rules reach such a branch:

```bash
gh api "repos/$R/rules/branches/gh-readonly-queue%2Fmain%2Fpr-1-x" --jq '.[].type'
```

The output must not contain `required_status_checks`.

### 7. Turn on auto-merge and the merge queue

```bash
gh api -X PATCH "repos/$R" -F allow_auto_merge=true --jq .allow_auto_merge
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Use merge queue", "target": "branch", "enforcement": "active",
 "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
 "rules": [{"type": "merge_queue", "parameters": {
   "merge_method": "MERGE", "grouping_strategy": "ALLGREEN",
   "min_entries_to_merge": 1, "min_entries_to_merge_wait_minutes": 5,
   "max_entries_to_build": 5, "max_entries_to_merge": 5,
   "check_response_timeout_minutes": 60}}]}
JSON
```

Set `check_response_timeout_minutes` above your slowest required check. Count its wait for a runner too.

### 8. Keep existing bots working

The queue rule refuses every direct push to `main`. If a bot pushes there, add its App to the bypass list of the queue ruleset. Do the same for each other ruleset that blocks it. An update replaces the whole list. Include the present entries:

```bash
gh api "repos/$R/rulesets/QUEUE_RULESET_ID" --jq .bypass_actors
gh api -X PUT "repos/$R/rulesets/QUEUE_RULESET_ID" --input - <<'JSON'
{"bypass_actors": [{"actor_id": BOT_APP_ID, "actor_type": "Integration", "bypass_mode": "always"}]}
JSON
```

### 9. Allow the workflow's event

The workflow uses `pull_request_target`, which runs the file from `main`. For public repositories, GitHub [blocks that event by default](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target#default-policy-for-pull_request_target). Allow it for this one file:

```bash
gh api -X POST "repos/$R/actions/policies" -H 'X-GitHub-Api-Version: 2026-03-10' --input - <<'JSON'
{"name": "Allow pull_request_target for auto-approve only", "enforcement": "active",
 "conditions": {"workflow_path": {"include": [".github/workflows/auto-approve.yml"], "exclude": []}},
 "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": ["pull_request_target"]}}]}
JSON
```

### 10. Add the workflow and the opt-out label

Copy [`auto-approve.yml`](../../.github/workflows/auto-approve.yml) to the same path in your repository, and change these values:

| Value | Change it to |
|---|---|
| `APPROVER_SLUG` | Your App's slug, without `[bot]` |
| The title pattern in `test("^…")` | Your own rule. Drop the optional `BE` number prefix, which is specific to Bajutsu |
| `.base.ref == "main"` | Your default branch, if it has another name |
| `no-automerge` | Your opt-out label, if you pick another name |
| Comments that cite a Bajutsu proposal | Remove them |

Never add a checkout step to this file. It runs with access to the key. [`test_auto_approve_workflow.py`](../../tests/test_auto_approve_workflow.py) tests the rule and is worth adapting too.

```bash
gh api -X POST "repos/$R/labels" -f name=no-automerge -f color=B60205 \
  -f description='Keep this pull request for a human: no automatic approval'
```

Merge the workflow to `main`, with the team's approval. A copy on another branch has no effect.

### 11. Switch it on

```bash
gh variable set AUTO_APPROVE_ENABLED --body true --repo "$R"
```

## Check the result

Use a real, small fix that touches no `CODEOWNERS` path. Do not approve or merge it by hand. An administrator's manual merge can skip both the approval and the queue, and then proves nothing.

1. Open a pull request with an eligible title, such as `fix(parser): reject an empty name`. Mark it ready for review.
2. Wait for the run of the auto-approve workflow. The approver App's approval appears on the latest commit.
3. Confirm that GitHub counts it: `gh pr view NUMBER --json reviewDecision` prints `APPROVED`.
4. Turn on auto-merge: `gh pr merge NUMBER --auto`.
5. Wait for the checks. The pull request enters the queue, and runs with the `merge_group` event start.
6. Confirm that the pull request merges.

Then test two refusals. First add the `no-automerge` label to an approved pull request. The App withdraws its approval. Then change a `CODEOWNERS` path in an eligible pull request. The App approves, but `reviewDecision` stays `REVIEW_REQUIRED`.

For an unexpected result, see [the problem guide](auto-approve-problems.md).
