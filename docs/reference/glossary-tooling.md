# Glossary: CLI and contributor tooling

This page defines the command-line features and contributor tools that [the glossary](glossary.md) does not cover. Entries are in alphabetical order. Each links to the page that owns the topic and to the code.

- **Agent Package Manager (APM) skills**: Agent skills kept under `.apm/skills/<name>/SKILL.md`. `make skills` generates the deployed copies and `apm.lock.yaml`. `make lint-skills` fails when they drift. See [contributing guide](../contributing/README.md) and [`.apm/skills`](../../.apm/skills).
- **Approver App**: The GitHub App that approves eligible pull requests, except `ci` and `docs`. It cannot bypass a ruleset. Its workflow token writes to pull requests and contents. Enabling auto-merge needs the contents permission. See [pull requests](../contributing/pull-requests.md#the-automatic-approval-lane) and [`auto-approve.yml`](../../.github/workflows/auto-approve.yml).
- **Contributor License Agreement (CLA)**: The agreement in [`CLA.md`](../../CLA.md) that every contributor signs once. The `CLA` check fails a pull request until its contributors have signed. A signature is a comment with the signing phrase. See [contributor license agreement](../contributing/cla.md) and [`cla.yml`](../../.github/workflows/cla.yml).
- **Coverage floor**: The per-file lowest coverage recorded in `coverage-floors.json`. `make lint-coverage-floors` fails when a file drops below its floor. It also fails when a change lowers a floor. A rise never fails. After coverage rises, `make coverage-floors` rewrites the file, so the floors ratchet up. See [gate and CI](../contributing/gate-and-ci.md#the-coverage-ratchet) and [`coverage_floors.py`](../../scripts/coverage_floors.py).
- **Docs-refresh workflow**: A daily GitHub Actions workflow that syncs `docs/` pages with the code. On drift, it opens or updates one rolling draft pull request. See [gate and CI](../contributing/gate-and-ci.md#ci-workflows) and [`docs-refresh.yml`](../../.github/workflows/docs-refresh.yml).
- **Impact analysis**: See [Impact analysis](glossary-evidence-reporting.md), which owns this term. In CI the result is advisory: it exits 0 even with findings, and 2 when `git` or the diff fails. See [CI guide](../guides/ci.md).
- **Maestro flow run**: `bajutsu run --maestro <flow.yaml>`, which runs a Maestro flow as a scenario. A command with no faithful translation stops the run. `--maestro-dump` prints the translated YAML without running. See [`run` flags](generated/cli.md#bajutsu-run) and [`flow.py`](../../bajutsu/maestro/flow.py).
- **Post-evidence action**: The GitHub Action `.github/actions/post-evidence`. It reads a finished run's manifest and posts one sticky comment on a pull request or issue. The comment names each scenario that did not pass and links the uploaded evidence. It never changes the job result. See [CI guide](../guides/ci.md) and [`action.yml`](../../.github/actions/post-evidence/action.yml).
- **Post-PR-artifact action**: The GitHub Action `.github/actions/post-pr-artifact`. It publishes a finished run as a pull request artifact. That is a Markdown page in the pull request's Artifacts tab. The page shows screenshots and videos in place. It never changes the job result. See [CI guide](../guides/ci.md#composite-actions) and [`action.yml`](../../.github/actions/post-pr-artifact/action.yml).
- **Project bundle**: One config's directory, packed by `bajutsu bundle` as a reproducible zip. The command prints the archive's SHA-256, so the same tree always gives the same bytes. See [CLI](cli.md#bundle) and [`project_bundle.py`](../../bajutsu/common/project_bundle.py).
- **Read Eval Print Loop (REPL)**: `bajutsu repl`, a prompt on the running app. It reads the element tree and acts on an id by hand, makes no model call, and writes no scenario. `--attach` joins the app already running on the booted Simulator. See [CLI](cli.md#repl) and [`repl/cli.py`](../../bajutsu/repl/cli.py).
- **Rejected**: A roadmap `Status` for a proposal the team declined, with no condition to reopen it. Its `Introduction` carries the reason. It closes the tracking issue. See [roadmap items](../contributing/roadmap-items.md).
- **Required check**: A CI job whose status blocks a merge, matched by job `name:`. A signal job reports without blocking. See [gate and CI](../contributing/gate-and-ci.md#required-checks).
- **Rerun**: `bajutsu run --rerun-failed <run>`, which runs again the cells an earlier run left unconfirmed. The new manifest records `rerunOf`. Nothing retries on its own. See [rerun](cli-rerun-skill.md#run---rerun-failed) and [`rerun.py`](../../bajutsu/run/rerun.py).
- **Roadmap dashboard**: The page that [`build_roadmap_dashboard.py`](../../scripts/build_roadmap_dashboard.py) generates from item metadata. It groups cards by `Topic` and buckets them by `Status`. See [roadmap items](../contributing/roadmap-items.md).
- **Signed-contributors file**: `signatures/cla.json` on the `cla-signatures` branch. Each entry holds a contributor's account id, login, signing time, and agreement version. The `CLA` check matches on the account id. It counts an entry when its version equals the `Version:` line of `CLA.md`. See [contributor license agreement](../contributing/cla.md#records) and [`cla_check.py`](../../scripts/cla_check.py).
- **Stats**: `bajutsu stats`, which reads every `manifest.json` under `--runs`. It prints pass rate, durations, hotspots of failing scenarios, and flakiness. Reruns drop out unless you pass `--include-reruns`. See [CLI](cli.md#stats) and [`stats.py`](../../bajutsu/analysis/cli/stats.py).
- **Step-through debugging**: `run --step`, `--break`, and `--break-on-fail` open a terminal prompt. It pauses before steps. A command that acts on the app fails the run. See [CLI](cli.md#run) and [`run/cli.py`](../../bajutsu/run/cli.py).

## References

- [CLI reference](cli.md)
- [Rerun and skill install](cli-rerun-skill.md)
- [Gate and CI](../contributing/gate-and-ci.md)
- [Roadmap items](../contributing/roadmap-items.md)
- [CI guide](../guides/ci.md)
- [`bajutsu/analysis/cli/`](../../bajutsu/analysis/cli/)
- [`bajutsu/repl/`](../../bajutsu/repl/)
- [`bajutsu/maestro/`](../../bajutsu/maestro/)
