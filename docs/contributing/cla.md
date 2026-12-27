# Contributor License Agreement (CLA)

Guide to the `CLA` check on pull requests: its rules, how to sign, and how to fix a failing check.

Every contributor signs the [CLA](../../CLA.md) once for each version. The [`CLA` workflow](../../.github/workflows/cla.yml) fails a pull request until its contributors have signed. It records each signature on the `cla-signatures` branch. The workflow does nothing, and passes, until the repository variable `CLA_ENABLED` is `true`. A merge waits for the check once the default branch ruleset lists `CLA` as a required check. See [required checks](gate-and-ci.md#required-checks).

## Sign

1. Open your pull request. When the `CLA` check fails, a bot comment names who must sign.
2. Read the [CLA](../../CLA.md).
3. Post a comment with the signing phrase: `I have read the CLA and I agree to its terms.`
4. Wait for the workflow to re-run. The check turns green with no new commit.

One signature covers every later pull request under the same version. A person signs for themselves. An agent never posts the phrase for a person.

## Who must sign

Legend: ✅ signs, ❌ does not sign.

| Contributor | Must sign |
|---|---|
| The pull request author | ✅ Always, unless exempt |
| Each other Git commit author with a GitHub account (a `Co-Authored-By` trailer is not read) | ✅ |
| A commit author named `Claude` | ❌ The pull request author signs for the work |
| The listed bots and the steering committee | ❌ A pull request they open skips the check |

GitHub authenticates the pull request author. A commit author name is free text. It can add a person who must sign, and it never removes the pull request author. The exempt logins are the `EXEMPT_LOGINS` set in [`cla_check.py`](../../scripts/cla_check.py).

## Fix a failing check

| Symptom | Fix |
|---|---|
| The comment lists `@you` as still to sign | Post the signing comment from your own account. |
| The comment says a commit author has no linked account | Add the commit email to a GitHub account, or rewrite the author. Then push again. |
| You signed and the check still fails | Post the signing phrase alone in a new comment, because the workflow records an exact match. When the pull request has no `CLA` run to re-run, push a commit or reopen it. |
| Your employer holds rights in your work | Ask the maintainers for a corporate agreement before you sign. |

## Records

Each entry in `signatures/cla.json` on the `cla-signatures` branch holds six fields:

- the account id
- the login
- the signing time
- the agreement version, which is the rest of the `Version:` line of `CLA.md`
- the commit that last changed `CLA.md`, for audit
- the link to the signing comment

A signature counts for the version it names. A person changes the `Version:` line when the terms change, and every contributor then signs again. A typo fix keeps the version. The earlier entries stay on record. A signature matches on the account id, so a renamed login stays signed. The workflow commits to the `cla-signatures` branch. That branch holds the sole record. The person who enables the check excludes the branch from the ruleset's required status checks. They also block its deletion and force pushes.

## References

- [`CLA.md`](../../CLA.md)
- [`cla.yml`](../../.github/workflows/cla.yml)
- [`cla_check.py`](../../scripts/cla_check.py)
