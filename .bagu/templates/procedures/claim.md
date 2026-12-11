**Claim the work before starting it.** The assignee field is how parallel sessions signal
ownership, so read it before you write anything. Find your own login with
`gh api user --jq .login`.

@@if pack:proposals@@
- **A proposal** is claimed through its tracking issue: the open issue labeled
  `@@proposals.tracking_label@@` whose title carries the proposal id.

  ```bash
  gh api "repos/{owner}/{repo}/issues?labels=@@proposals.tracking_label@@&state=open&per_page=100" \
    --paginate --jq '.[] | select(.title | contains("<proposal-id>")) | {number, assignees: [.assignees[].login]}'
  ```

  When no tracking issue exists yet (its sync lags the default branch, or the proposal is new),
  note that and continue.
- **A plain issue** is claimed on the issue itself.
@@else@@
The work is a GitHub issue, claimed on the issue itself.
@@endif@@

Read the issue (`gh api repos/{owner}/{repo}/issues/<N> --jq '{state, assignees: [.assignees[].login]}'`),
then:

- **Closed:** stop. Say whether it was fixed or declined, and let the user decide whether to reopen.
- **Assigned to someone else:** stop. Name the assignee and write no code. Continue only when the
  user explicitly says to proceed anyway.
- **Unassigned, or assigned to you:** claim it. Re-assigning yourself is harmless.

  ```bash
  gh api repos/{owner}/{repo}/issues/<N>/assignees -f 'assignees[]=<your-login>'
  ```

When you cannot look (no `gh`, no authentication), ownership is unknown, not free: say so, and tell
the user they carry the collision risk. When you stop or hand the work back, release the claim:

```bash
gh api -X DELETE repos/{owner}/{repo}/issues/<N>/assignees -f 'assignees[]=<your-login>'
```
