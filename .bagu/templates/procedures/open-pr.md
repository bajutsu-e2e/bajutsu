**Open a draft PR through REST.** Do it only once the self-review is clear and the gate is green.
Use `gh api`, never `gh pr`: REST is the one API every session reaches, and `gh api` fills
`{owner}/{repo}` from the checkout's remote.

1. **Push the branch.** `git push -u origin HEAD`. The pre-push hook runs the gate; never bypass it.
2. **Title.** `type(scope): summary`, imperative, at most @@pr.title_max@@ characters, with `type`
   one of @@pr.types@@.
3. **Body.** Fill `.github/PULL_REQUEST_TEMPLATE.md` when it exists: what changed and why, how it
   was verified (name `@@commands.gate@@`), and what remains. Write it in the language
   `@@pr.body_language@@`. Add `Closes #<N>` for each issue the PR finishes. Write the body to a
   temporary file.
4. **Create it as a draft.**

   ```bash
   gh api repos/{owner}/{repo}/pulls \
     -f title='<title>' -f head="$(git branch --show-current)" \
     -f base=@@project.default_branch@@ -F draft=true -F body=@<body-file> \
     --jq '.number, .html_url'
   ```

   `-F body=@<file>` reads the file's contents; `-F draft=true` sends a JSON boolean.

Report the PR URL. Marking the PR ready for review is the human's call, never the agent's, and
never while CI is red.
