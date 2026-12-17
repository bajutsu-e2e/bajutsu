**Open the PR through REST.** Do it only once the self-review is clear and the gate is green.
Use `gh api`, never `gh pr`: REST is the one API every session reaches, and `gh api` fills
`{owner}/{repo}` from the checkout's remote.

1. **Push the branch.** `git push -u origin HEAD`. The pre-push hook runs the gate; never bypass it.
@@if pr.title_max@@
2. **Title.** `type(scope): summary`, imperative, at most @@pr.title_max@@ characters, with `type`
   one of @@pr.types@@.
@@else@@
2. **Title.** `type(scope): summary`, imperative, with `type` one of @@pr.types@@.
@@endif@@
@@if pr.scopes@@
   The scope is one of @@pr.scopes@@.
@@endif@@
@@if pr.id_example@@
   Prefix `[@@pr.id_example@@] ` when the branch encodes a numbered item's id; CI requires it.
@@endif@@
@@if pr.title_pattern@@
   The title must contain a match for `@@pr.title_pattern@@`; CI requires it.
@@endif@@
3. **Body.** Fill `.github/PULL_REQUEST_TEMPLATE.md` when it exists: what changed and why, how it
   was verified (name `@@commands.gate@@`), and what remains. Write it in the language
   `@@pr.body_language@@`. Add `Closes #<N>` for each issue the PR finishes. Write the body to a
   temporary file.
@@if pr.all_ready@@
4. **Pick the state.** Every PR opens Ready for review: `draft=false`. Open a draft only when the
   human asks for one.
@@else@@
@@if pr.docs_only_ready@@
4. **Pick the state.** A PR whose every changed file is documentation (Markdown, or a file under
   `@@docs.dir@@/`) opens Ready for review: `draft=false`. Any other PR opens as a draft:
   `draft=true`.
@@else@@
4. **Pick the state.** Every PR opens as a draft: `draft=true`.
@@endif@@
@@endif@@
5. **Create it.**

   ```bash
   gh api repos/{owner}/{repo}/pulls \
     -f title='<title>' -f head="$(git branch --show-current)" \
     -f base=@@project.default_branch@@ -F draft=<true|false> -F body=@<body-file> \
     --jq '.number, .html_url'
   ```

   `-F body=@<file>` reads the file's contents; `-F draft=…` sends a JSON boolean.
@@if pr.ready_reviewers@@
6. **Request reviewers on a PR opened Ready.** Request @@pr.ready_reviewers@@: a user login goes in
   `reviewers[]`, and an `org/team` entry goes in `team_reviewers[]` by the part after the slash.

   ```bash
   gh api repos/{owner}/{repo}/pulls/<N>/requested_reviewers \
     -f 'reviewers[]=<login>' -f 'team_reviewers[]=<team-slug>'
   ```

@@if pr.all_ready@@
@@if pr.auto_merge_types@@
   Skip this step when the title type is one of @@pr.auto_merge_types@@ and the base is
   `@@project.default_branch@@`: the auto-merge step requests the review once CI is green.
@@endif@@
@@else@@
   A draft gets no request: whoever marks it ready requests the review.
@@endif@@
@@endif@@

@@if pr.all_ready@@
Report the PR URL. An open PR is not a finished one: follow it until CI is green and review is quiet.
@@else@@
@@if pr.auto_merge_types@@
Report the PR URL. Never mark the draft ready for review at this point. Later, only a PR
against `@@project.default_branch@@` whose title type is one of @@pr.auto_merge_types@@ is yours to
mark ready, once CI is green and review is quiet. Any other is the human's call.
@@else@@
Report the PR URL. Marking a draft ready for review is the human's call, never the agent's, and
never while CI is red.
@@endif@@
@@endif@@
