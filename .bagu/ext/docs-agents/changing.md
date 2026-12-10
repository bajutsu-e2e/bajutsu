8. Delete a removed configuration key from the page too: the loader's error message tells users
   about it.
9. `make docs-reference` regenerates `docs/reference/generated/` from the code; `make lint-docs`
   fails when that directory drifts **(gate)**.
10. A page that `bajutsu/scenario_author_skill/references/` mirrors must be copied there again after
    every edit. `tests/test_scenario_author_skill.py` names the pairs and fails on drift **(gate)**.
