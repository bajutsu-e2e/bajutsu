# Run-history fixtures (BE-0181, BE-0545)

This directory holds committed, deterministic past runs. The serve-UI dogfood points the inner
serve's `--runs` at it, so the history lists have real entries to open without depending on host
state. The first is a **past crawl run** for the Crawl tab's **History** list.

`20260101-000000/screenmap.json` is a hand-authored screen map with two screens, one transition, and
one pruned global control. It stops on a budget (`stop_reason: max_screens`) with one screen left in
its `plan`, which makes the **frontier** non-empty. That frontier lets
[`scenarios/crawl-history.yaml`](../../scenarios/crawl-history.yaml) assert both:

- **BE-0180**: selecting a past run reopens its map read-only (the *past crawl* badge).
- **BE-0181**: a run with a remaining frontier offers the *continue exploring* control.

`20250101-000000/` is a hand-authored **failed regular run** (BE-0545): a `manifest.json` and a
`report.html`. [`scenarios/evidence.yaml`](../../scenarios/evidence.yaml) opens it from the Evidence
tab. Its older id keeps it below the crawl run when sorted newest first.

Both directories are named like real run ids (timestamps), but they hold fixed data, not generated
output. That is why they live under `fixtures/` and not under the git-ignored `runs/`. The dogfood
scenarios never delete here. A person poking the UI by hand can: **Delete** writes a `.deleted`
marker into the run's directory, which hides the run and makes its scenario time out. Remove the
marker to bring the run back. After **Delete forever** in Trash, restore the files with
`git restore demos/serve-ui/fixtures`.
