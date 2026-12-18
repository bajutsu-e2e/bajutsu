# Stop or repair the automatic approval setup

This guide stops the setup from [the setup guide](auto-approve-setup.md), and matches each symptom to its cause and fix. The commands use the variables that the setup guide defines. Step numbers come from that guide.

## Stop it

- **One pull request:** add the opt-out label. The App withdraws its approval.
- **New approvals:** run `gh variable delete AUTO_APPROVE_ENABLED --repo "$R"`. An approval already given stays until the next event on its pull request.
- **A leaked key:** delete the key in the App's settings, or suspend the App's installation.
- **The queue, if you added one:** set the queue ruleset's enforcement to `disabled`.

## Solve a problem

| Symptom | Cause | Fix |
|---|---|---|
| Each auto-approve run ends in `startup_failure` | GitHub blocks `pull_request_target` on public repositories | [Step 8](auto-approve-setup.md) |
| The App approved, but `reviewDecision` is `REVIEW_REQUIRED` | The App lacks Contents write access, or nobody accepted the new permission | [Step 1](auto-approve-setup.md). An approval already posted then counts at once |
| The same symptom, and the App has the permission | The change touches a `CODEOWNERS` path | Ask the team for an approval |
| **Queue only:** the queue drops a pull request in seconds with `branch_protection_failure` | A required-checks rule covers the queue's temporary branches | [Optional queue section](auto-approve-setup.md#optional-add-a-merge-queue), step 2 |
| **Queue only:** the queue waits, then times out | A required workflow does not run on `merge_group` | [Optional queue section](auto-approve-setup.md#optional-add-a-merge-queue), step 1 |
| **Queue only:** the queue drops a pull request with `failed_checks` | A required check went red in the queue's own run | Read that run, then add the pull request again |
| GitHub refuses a bot's push to `main` | A ruleset accepts no direct push | [Step 7](auto-approve-setup.md), then rerun the bot's workflow |
| The run reports `the App is …, but APPROVER_SLUG is …` | The slug in the workflow is not the App's slug | [Step 9](auto-approve-setup.md) |
| The run warns that `app-id` is deprecated | The token step uses the App ID | Use `client-id` with `APPROVER_CLIENT_ID` |
| The approval job stops with `the decision is from attempt …` | Someone re-ran that job alone, and it refuses an earlier decision | Re-run all jobs |
| Approved and green, nothing happens, and the run warned `could not enable auto-merge` | The repository does not allow auto-merge or a merge commit, or the App's permissions lack Contents write access | [Step 6](auto-approve-setup.md), or [step 1](auto-approve-setup.md), then `gh pr merge NUMBER --auto --merge` |
| Approved and green, nothing happens, and no run warned | The App approved nothing here, so nobody turned on auto-merge | `gh pr merge NUMBER --auto --merge` |

To see which rule rejected a push or a queue branch, read the rule evaluations:

```bash
gh api "repos/$R/rulesets/rule-suites?rule_suite_result=fail" --jq '.[] | [.id, .ref, .actor_name] | @tsv'
gh api "repos/$R/rulesets/rule-suites/ID" --jq '.rule_evaluations[] | [.rule_source.name, .result, .details] | @tsv'
```
