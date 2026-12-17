Two gate steps bite most often. `lint-roadmap` checks the item's links and `Author` handle, and
`lint-coverage-floors` fails when a file drops below its floor in
[`coverage-floors.json`](../../../coverage-floors.json). The fix for a floor is normally a real
test; run `make coverage-floors` only for a drop you can defend, such as a change that deletes
covered lines, and say so in the PR body. The gate also fails a floor this branch set lower than at
the branch point; the fix for that is tests too. Only for a drop you can defend, push with
`ACCEPT_COVERAGE_DROP=1` and ask the human to label the PR `accept-coverage-drop`.

On-device E2E (`make -C demos/showcase run-swiftui`) is a separate, heavier path outside the gate;
never block core work on it. When the item's correctness depends on a Simulator or browser run,
drive it yourself (the iOS Simulator tools, or the Browser pane for web) and report what you saw.
