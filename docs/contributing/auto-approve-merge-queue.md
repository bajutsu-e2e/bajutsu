# Add a merge queue to the automatic approval setup

This guide adds a merge queue to a repository that already follows [the setup guide](auto-approve-setup.md). The queue is optional. The commands use the variables that the setup guide defines.

A [merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue) tests waiting pull requests combined before they merge. It closes the gap that step 6 of the setup guide describes, without branch updates by hand. It needs a public repository, or a private one on GitHub Enterprise Cloud.

The queue runs every required check a second time, and one red check drops the pull request. Two kinds of job raise that risk:

- **Unreliable jobs**, such as a build that downloads its dependencies. The server can refuse with HTTP 429. The queue drops the pull request within a minute. Its recorded reason is `failed_checks`.
- **Jobs on scarce runners**, such as macOS. GitHub can cancel a job that gets no runner for about 15 minutes. Its annotation says `not acquired by Runner of type hosted`.

A later rerun of the job does not put the pull request back. Leave the queue off while your required checks depend on such jobs. Never skip those jobs on `merge_group`, because the required check would then pass untested.

## Add the queue

1. Add a `merge_group:` line under `on:` in every workflow that reports a required check. Merge the change.
2. Look for a required-checks ruleset that targets every branch (`~ALL`). Add `refs/heads/gh-readonly-queue/**/*` to its `exclude` list. Otherwise GitHub refuses to create the queue's temporary branches.
3. Create the ruleset below. Set the timeout above your slowest check, and count its wait for a runner.
4. Put each bot from [step 4 of the setup guide](auto-approve-setup.md) in the `bypass_actors` list of this ruleset too. Never add the approver App.

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'JSON'
{"name": "Use merge queue", "target": "branch", "enforcement": "active",
 "bypass_actors": [],
 "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
 "rules": [{"type": "merge_queue", "parameters": {
   "merge_method": "MERGE", "grouping_strategy": "ALLGREEN",
   "min_entries_to_merge": 1, "min_entries_to_merge_wait_minutes": 5,
   "max_entries_to_build": 5, "max_entries_to_merge": 5,
   "check_response_timeout_minutes": 60}}]}
JSON
```

## Check the result

1. Open an eligible pull request, and wait for the App's approval and the required checks.
2. Confirm that the pull request enters the queue by itself.
3. Confirm that the queue's own run passes and that the pull request merges.

To turn the queue off, set this ruleset's enforcement to `disabled`. For a dropped pull request, see [the problem guide](auto-approve-problems.md).
