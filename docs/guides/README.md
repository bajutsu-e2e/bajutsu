# Guides

Task-oriented steps for authoring, reporting, and running in CI. A second group covers advanced usage beyond one app on one machine. Each page answers one "how do I" question and lists its prerequisites first.

| Page | Covers |
|---|---|
| [Cookbook](cookbook.md) | Complete scenarios, one per task. |
| [AI authoring](ai-authoring.md) | The `record`, `crawl`, and `triage` commands that use a model and leave the verdict to the runner. |
| [Evidence](evidence.md) | Choosing which evidence a run keeps and masking secrets before they reach disk. |
| [Reports](reports.md) | Reading, regenerating, and sharing the run report, and the commands that analyse run history. |
| [CI](ci.md) | Running scenarios on every pull request and gating the merge on the exit code. |
| [Code generation](codegen.md) | Turning a scenario into a native XCUITest, Playwright, or UI Automator test. |
| [Web UI](web-ui.md) | Launching the browser app that runs scenarios, shows reports, and authors scenarios. |

## Advanced usage

| Page | Covers |
|---|---|
| [Multi-target scenarios](multi-target.md) | Driving more than one app or device in one scenario. |
| [Device cloud](device-cloud.md) | Running on a physical iPhone or iPad, or handing a batch to AWS Device Farm. |
| [Hardware integration](hardware/README.md) | Driving physical hardware, such as a robot arm, from a scenario through a local bridge process. |
| [Self-hosting](self-hosting/README.md) | Running the web UI, a server, and workers on your own machines. |
