**English** · [日本語](ja/cli.md)

# CLI reference

> Implementation: `bajutsu/cli/`, built on Typer. Each command lives beside its owning feature, such as `run/cli.py` or `record/cli.py`. `cli/commands/` holds only the commands that belong to no feature: `doctor` / `lint` / `schema` / `config` / `report` / `runner` / `bundle`. The entry point is `bajutsu = "bajutsu.cli:app"` in
> `pyproject.toml`. Every command in this command-line interface (CLI) selects one [app](glossary.md#target-app-device) with `--target <name>` and points at config with
> `--config` (default `bajutsu.config.yaml`). App-specific differences live in config
> ([configuration](configuration.md)).

Related: [run-loop](run-loop.md) · [recording](recording.md) · [codegen](codegen.md) · [configuration](configuration.md)

---

## Common

- Every command loads `.env` first (`_bootstrap`, below).
- A missing config, an undefined app, or no available actuator prints a message and exits with **code 2**.
- `--backend` is a check, not a choice. A target names one `platform`, which decides the actuator
  ([drivers](drivers.md#backend-selection-and-the-actuator)). The flag accepts three values:
  - the target's platform, such as `ios`;
  - that platform's actuator name: `xcuitest`, `adb`, or `playwright`;
  - `fake`.

  Any other value exits 2, and so does a comma list. Empty uses the target's own platform
  ([BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)).
- `--udid` takes no URL. A command that drives a device through an Appium grid names the grid in an
  `appium` environment of its `--worker-config` file instead (see [`run`](#run)).

## `run`

Runs a scenario **deterministically**. Pass/fail is machine-only, and since [BE-0402](../roadmaps/BE-0402-run-alert-guard-drop-vision-fallback/BE-0402-run-alert-guard-drop-vision-fallback.md) **no flag of `run` reaches a model at all**.

The **alert guard** is on unless `--no-system-alert-handling` turns it off. The guard answers each OS prompt that a `systemAlert` interrupts entry names, in the scenario or its target. It answers through the native SpringBoard path (iOS XCUITest, no model). Any other prompt stays untouched, and the failure of the blocked step names it. See [the `systemAlert` interrupts entries](scenarios.md#systemalert-the-system-alert-guard).

```bash
bajutsu run --target <name> [--scenario <file.yaml>] [options]
bajutsu run --scenario <self-declaring.yaml> [options]          # --target optional
```

By default `run` loads **every `*.yaml`** in the app's configured scenarios dir
(`targets.<name>.paths.scenarios`, see [configuration](configuration.md)), so the config alone is enough
to run. Pass `--scenario <file>` to run one file instead, or repeat the flag to run several
specific files in one process, sharing a single warm runner.

The scenarios run in a child process of `run`
([BE-0449](../roadmaps/BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md)). `run` passes
its flags to that process through the one-shot path of `bajutsu worker --once`. The command line
and a worker thus share one implementation. The child process inherits the terminal's standard
input, output, and error. The `PASS|FAIL` line stays on stdout and progress on stderr. `--step`
reads the terminal as before.

The child process starts in a session of its own, so a Ctrl-C reaches `run` alone. `run` turns a
SIGINT, a SIGTERM, or a SIGHUP into the cancel that a `serve` job receives. The run then stops at its
next safe boundary and still writes its manifest and report
([BE-0370](../roadmaps/BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md)). A signal
that the caller already ignores stays ignored, as SIGHUP does under `nohup`.

Running the child in its own session changes three more things at the terminal:

- **Ctrl-C twice.** The first Ctrl-C asks the run to stop, which can take up to the grace window
  (90 seconds by default, `BAJUTSU_CANCEL_GRACE`) when a driver call is in flight. Press Ctrl-C again
  to stop the run immediately, without its manifest.
- **Ctrl-Z.** `run` stops the run's process group and then itself. `fg` or `bg` continues both.
- **A background `--step` run.** The run does not belong to the terminal's job control, so a
  `--step` prompt in a run started with `&` still reads the terminal instead of stopping the job.
  Run `--step` in the foreground.

If `run` itself dies without a signal that it can catch (`kill -9`, an out-of-memory kill), the run
notices that its caller is gone and cancels itself the same way.

On Windows, where the web backend runs, `run` executes the run body in the `run` process itself,
with no child process, as it did before BE-0449. The child process, the signal relay, and the three
terminal behaviors above apply on macOS and Linux only.

| Exit code | When |
|---|---|
| 0 | every scenario passed; a not-applicable record beside them does not change this |
| 1 | a scenario failed, or every record was not applicable (`no run executed`) |
| 1 | a rerun has a not-found or not-applicable cell |
| 2 | a usage error, such as an unknown flag or an unloadable config |
| 128 + the signal number | `run` received SIGINT (130), SIGTERM (143), or SIGHUP (129), whatever the cancelled run reported |

### Rerunning what did not pass

`--rerun-failed <run>` reruns the cells that an earlier run left unconfirmed
([BE-0531](../roadmaps/BE-0531-rerun-failed-scenarios/BE-0531-rerun-failed-scenarios.md)).
The argument is a run id under `--runs-dir`. It can also be the store URI that
`--evidence-store` uploaded the run to. A rerun needs no AI call and adds no verdict rule.
The rerun is an ordinary run over a smaller set.

```bash
bajutsu run scenarios/ --target shop                          # some scenarios do not pass
bajutsu run scenarios/ --target shop --rerun-failed <run-id>  # run those cells again
```

- **What counts as unconfirmed.**
  An entry whose `ok` is not `true` in the earlier manifest runs again. That covers a cancelled scenario, a data row, and a matrix cell.
  A matrix cell means one `--browsers` engine, or one device condition.
  A `notApplicable` record counts too, because nothing ever confirmed that cell.
- **The earlier run stays untouched.** `run` reads its `manifest.json` and writes nothing there.
  The rerun gets its own run id and manifest. The manifest records `rerunOf`, the earlier run id.
  It also records `notFound`, described next.
  The report, JUnit, and CTRF outputs label the run as a rerun.
- **A cell that cannot rerun fails the run.**
  A `notFound` entry names a cell the suite does not form now.
  A scenario that left the suite is one example.
  A device condition that the suite stopped declaring is another.
  A `notApplicable` cell is one that no device matched.
  Either kind sets `ok: false` and exit code 1. A rerun never reads green over an unconfirmed cell.
  When the selection comes up empty, `run` still writes the manifest.
- **The target comes from the earlier run.** The manifest records the target, so `--target` is
  optional. A `--target` that names another target exits 2. So does an earlier run with no
  recorded target. A scenario that declares its own target resolves it as an ordinary run does.
- **The engines come from the earlier run.**
  A `--browsers` run reruns the engines that did not pass. Adding `--browser` or `--browsers` next to such cells exits 2.
- **A changed scenario triggers a warning.**
  A definition may differ from the earlier run's record. Then `run` warns on stderr and uses the current definition.
  Compare `provenance.scenarioHash` in the two manifests to see which scenarios changed.
- **An ambiguous name exits 2.** Two scenarios in the suite may share the name of an unconfirmed
  cell. Then `run` cannot tell which scenario the earlier run meant.

The `serve` run view has no rerun button. Rerunning is a command-line step.

### When `--target` is optional

A scenario that declares its own
[`targets`](scenarios.md#targets--target-multi-target-scenarios-be-0428) resolves every target it
needs from the config. `--target` then has nothing left to decide. Four rules follow:

| Rule | What happens |
|---|---|
| `--scenario` becomes required in its place | The whole-suite shorthand globs one target's configured scenarios dir. A scenario naming two or more targets belongs to no one such dir, so it names its files explicitly |
| An explicit `--target` is checked, never ignored | Passed beside a self-declaring scenario, it must name one of that scenario's own declared targets. A stale flag left over from editing the file exits 2, instead of picking a target the file dropped |
| The scenarios dir refuses a self-declaring file | A file carrying its own `targets` inside a target's configured dir fails before the run starts. The error names the file and points at `--scenario`. The check applies after `--tag` / `--exclude`, so a suite that selects the file away runs the rest |
| A batch mixing both shapes still needs `--target` | A file declaring no `targets` has nothing but the invocation's `--target` to resolve one from. Omitting the flag with even one such file in the batch fails, naming that file |

Passing `--target` alongside a mix of both shapes keeps working. Each file declaring no targets
uses it as always. Each self-declaring file has it checked for membership instead.

| Option | Default | Description |
|---|---|---|
| `--target` | (required, unless every `--scenario` file declares its own `targets`) | the target app (config's `targets.<name>`); see [when `--target` is optional](#when---target-is-optional) |
| `--scenario` | config's `paths.scenarios` dir | run these `*.yaml` files instead of the app's whole scenarios dir; repeat the flag to run several in one process, sharing one warm runner |
| `--backend` | the target's `platform` | a check against the target's platform: the platform, its actuator name, or `fake` (see [Common](#common)) |
| `--tag` | "" | comma list; run only scenarios carrying any of these tags |
| `--exclude` | "" | comma list; skip scenarios carrying any of these tags |
| `--udid` | `booted` | the target Simulator (comma list = a device pool for `--workers`); a URL exits 2. Under a `leased` environment, an entry may name its platform, as `ios=AAAA,android=emulator-5588` ([BE-0511](../roadmaps/BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker.md)) |
| `--erase / --no-erase` | scenario › config › `clean` | move every scenario's effective `subject.reinstall` along its ladder (`overwrite` < `clean` < `erase`). `--erase` makes it `erase` (wipe the simulator first); `--no-erase` lowers an `erase` to `clean` and leaves `overwrite` and `clean` alone. Omit both and each scenario's `preconditions.subject.reinstall` applies, then the target's `subject.reinstall`, then `clean` ([BE-0473](../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)). A target that states `erase` therefore uninstalls under `--no-erase`; a scenario that must keep the app's data writes `preconditions.subject.reinstall: overwrite` |
| `--system-alert-handling / --no-system-alert-handling` | on | turn the system-alert guard on or off for every scenario. On, the guard answers the `systemAlert` entries of the scenario's `interrupts` and of the target's `hooks.interrupts` — the reactive guard that dismisses system alerts the iOS backend cannot see, natively on XCUITest (no model, BE-0315). No scenario or target switches the whole guard off: one that handles a prompt itself writes `choice: leave` on that prompt's entry ([BE-0473](../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)). An alert no entry names is left alone. A guarded `wait` names what the guard saw in its own timeout; a blocked step outside one names it when the native query enumerated the alert, and on a backend with no native query fails as it always did (BE-0402). No AI credential is needed ([recording](recording.md#dismissing-system-alerts-automatically)) |
| `--ios-tipkit-handling / --no-ios-tipkit-handling` | scenario › config › off | dismiss a blocking Apple **TipKit** tip (the framework-owned popover), or keep it: the flag sets every scenario's `tipKit` interrupts entry to `dismiss` or `leave`, over the scenario's own entry and the target's, so that no scenario has to hand-author the same recovery. The guard recognizes a tip by its dismiss scrim (`PopoverDismissRegion`) **and** its own container (`TipView`) together, because a `confirmationDialog` installs an identical scrim and must be left alone; an author who does write a screen entry in `interrupts` (or in a target's `hooks.interrupts`) for a tip keys it on `TipView` for the same reason. iOS only (inert on other backends) and **off** unless asked for, since a tip is sometimes the assertion's own subject; omit and each scenario's own `tipKit` entry applies, then the target's, then off. Needs no credential ([scenarios](scenarios.md)) |
| `--alert-poll-interval` | unset | seconds between the native system-alert presence queries. A scenario's own `systemAlert` entry's `pollInterval` wins over this flag, and this flag wins over the target's; within one layer the smallest value applies. The entries themselves carry no flag: an entry pairs a prompt with a choice, which one flag value cannot carry legibly, so it stays a scenario-file and target-config declaration ([BE-0406](../roadmaps/BE-0406-system-alert-declared-prompts/BE-0406-system-alert-declared-prompts.md)) |
| `--log-predicate` | "" | an NSPredicate narrowing the `deviceLog` stream (e.g. subsystem) |
| `--log-level` | `info` | the iOS `deviceLog` stream's `log stream --level`: `default`, `info`, or `debug` |
| `--log-subsystem` | "" | the os_log subsystem for `appTrace` (defaults to the app's `subject.id`) |
| `--network / --no-network` | config › on | collect the app's network exchanges for `request` assertions; omit and it resolves the target's `evidence.collectNetwork` config, then on ([BE-0177](../roadmaps/BE-0177-run-behavior-target-config/BE-0177-run-behavior-target-config.md)). iOS needs BajutsuKit in the app; web observes natively via Playwright, and stubs scenario `mocks` in-process |
| `--workers` | 1 | parallel scenarios over a device pool. A scenario declaring several targets holds one device per target for its whole length, so `run` caps this to what the pools can serve without starving a worker. On iOS, needs `--udid u1,u2,…` and is capped to that pool size. On web, `--workers N` alone is N parallel browser-context lanes — no `--udid` needed ([BE-0054](../roadmaps/BE-0054-web-backend-completion/BE-0054-web-backend-completion.md)). Each lane carries its own network collector, interval recordings, and (iOS) device control, so network / video / `setLocation` / `push` work the same as a single-device run |
| `--baselines` | config's `paths.baselines`, then `baselines/` beside the scenario | override the target's `paths.baselines`: the directory of baseline images for `visual` assertions; `baseline: home.png` resolves inside it |
| `--schemas` | config's `paths.schemas`, then `schemas/` beside the scenario | override the target's `paths.schemas`: the directory of JSON Schema files for `responseSchema` assertions; `schema: items.json` resolves inside it (needs the `schema` extra) |
| `--goldens` | config's `paths.goldens`, then `goldens/` beside the scenario | override the target's `paths.goldens`: the directory of golden JSON files for `golden` assertions; `golden: response.json` resolves inside it |
| `--headed / --no-headed` | target `driver.headless` (headless) | web backend: show the run in a visible, slow-motion Chromium window instead of headless, so you can watch each step (the window opens on the machine running the command). Omit to use the target's `driver.headless` config; iOS ignores it |
| `--browser` | target `runsOn.browser.kind` (chromium) | web backend: the browser to drive for this run — `chromium` / `chrome` / `edge` / `firefox` / `webkit`; omit to use the target's `runsOn.browser.kind` config. The flag replaces that field, so a browser list the target declares stops counting as a device condition. On a target that lists its browsers, the flag names one of them, and any other browser exits 2 ([configuration](configuration.md), [BE-0076](../roadmaps/BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md), [BE-0468](../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)) |
| `--browsers` | "" | web backend: run the **cross-browser matrix** — a comma list of browser kinds (e.g. `chromium,firefox,webkit`); each scenario runs once per browser and the run is green only if every browser passes ([configuration](configuration.md#cross-browser-matrix---browsers-be-0076)). On a target that lists its browsers, every named browser must be listed, or the flag exits 2. A single engine is exactly `--browser` |
| `--kind` | every kind in the target's `runsOn.<platform>.kind` | iOS and Android: run these kinds alone — `simulator` or `device` on iOS, `emulator` or `device` on Android, or a comma list; one run per named kind. Each must be a kind the target declares: a kind its `kind` list leaves out exits 2 and names the target's kinds, and a target with a single kind accepts that kind alone. A named kind keeps its coordinate, so `--kind device` keys the same history as the device run of the full list. A target whose kind is `any` takes one named kind and runs on it; without the flag, the run picks the kind from the scenario and the free devices, virtual first ([BE-0518](../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md)). The flag applies to the command's `--target`, so a run whose scenarios declare a second iOS or Android target exits 2 ([BE-0468](../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)) |
| `--rerun-failed` | — | rerun only what did not pass in an earlier run, named by its run id or its store URI (`s3://…` or `gs://…`). Reads that run's `manifest.json` and never writes to it. See [Rerunning what did not pass](#rerunning-what-did-not-pass) |
| `--progress / --no-progress` | off | stream per-scenario / per-step progress lines to stderr (the `serve` UI consumes these) |
| `--score / --no-score` | off | print the app's entry-screen convention score (doctor's Ready/Partial/Blocked grade) to stderr, computed from this run's own first launch — so CI reads the tell without a separate `doctor` step that cold-spawns a second runner. Diagnostic only; never affects pass/fail |
| `--trace-driver` | off | write `<sid>/driver_trace.json` per scenario, recording every Python↔driver call — the driver method invoked, its host-device round trips, and (on Android) which of those fell back to a subprocess — with a start time and an elapsed duration, attributed to the step it happened during ([BE-0415](../roadmaps/BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md)). Diagnostic only; never affects pass/fail |
| `--step` | off | debug one scenario: stop before each step at a `step>` prompt (see [Stepping through a scenario](#stepping-through-a-scenario)). Needs a terminal, exactly one scenario, one engine, and one worker |
| `--break` | — | stop at a step, by its `name` or its index as a failure reason shows it (`step 3 (tap): …` is index 3), and run freely until then. Repeatable; implies the prompt |
| `--break-on-fail` | off | stop at the prompt when a step fails, while its screen is still up; implies the prompt |
| `--zip` | off | after the run, also write `runs/<id>.zip` — one portable artifact (report + evidence) for CI upload or sharing. Runs **after** the verdict, so it can't affect pass/fail; see [`export`](#export) |
| `--runs-dir` | `runs` | directory to write the run tree into. Lets a caller run from one working directory but persist the run elsewhere — `serve` uses it when the active config is bound from a different tree (a Git checkout or an uploaded bundle) to run from that tree while keeping the run in `serve`'s store ([BE-0073](../roadmaps/BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload.md)) |
| `--evidence-store` | "" (also `BAJUTSU_EVIDENCE_STORE`) | after the run, upload the whole run tree to object storage at this URI — `s3://bucket/prefix` (AWS / R2 / MinIO) or `gs://bucket/prefix` (Google Cloud Storage). The remote layout mirrors the local one under the prefix (`<prefix><runId>/…`), so the upload path selects the cloud lifecycle policy (retain main-branch evidence, expire feature-branch evidence). Runs **after** the verdict, so an upload failure is reported as a warning and can't affect pass/fail. Needs the `s3` or `gcs` extra ([BE-0110](../roadmaps/BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md)) |
| `--config` | `bajutsu.config.yaml` | the config file |
| `--label` | the config's own name | tag this run's history entry with a short free-text label, so the runs of two configs stay readable apart in the run list, the Run screen, and the run-stats dashboard ([BE-0404](../roadmaps/BE-0404-collapse-project-layer/BE-0404-collapse-project-layer.md)). Opaque to the tool: never parsed, never matched against config, never consulted by authorization. A value longer than 120 characters is refused rather than shortened |
| `--config-offline` | off | for a Git `--config` ([configuration](configuration.md#config-from-a-git-repository-be-0063)): use the local cache and never touch the network — needs a pinned `@<sha>`, since a branch can't be resolved offline |
| `--require-pinned-config` | off | for a Git `--config`: fail unless it pins a commit SHA — a branch or tag can move under a gate, so only a SHA is accepted |
| `--rebuild` | off | run the target's `subject.build` before the run even when its built app (`subject.path`) already exists, so a source change is never tested against a stale build. Without the flag, `run` builds only a missing app, for an iOS or an Android target and from a local or a Git config. Each target the run drives builds once per run, the primary first, including the device-group members it installs. A target that declares no `subject.build` exits 2, and so does a target whose device comes from a `devicefarm-host` or `appium` worker environment, which installs the app itself and never builds it here. The run also exits 2 when it needs a build and this machine's [worker capability file](drivers.md#worker-capability-check-be-0450) does not list the target's platform under `build` |
| `--worker-config` | the shipped default (`bajutsu/common/capability/worker.yaml`) | the worker capability file `run` checks each scenario against; it replaces the default and never merges with it ([BE-0450](../roadmaps/BE-0450-worker-capability/BE-0450-worker-capability.md)); see [what this machine can run](drivers.md#worker-capability-check-be-0450). `run` drives devices on its own host or through an Appium grid, so the file's `environment` is `local`, `leased`, or `appium`. A `leased` file borrows a device per target when `--udid` is absent ([lease broker](self-hosting.md#borrowing-devices-from-a-lease-broker-be-0511)); a device-cloud environment such as `devicefarm` exits 2. The run inside a Device Farm package takes `devicefarm-host`, whose device Device Farm booted and installed the app on, so the run launches that build instead of installing `app.path` ([BE-0465](../roadmaps/BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md)). An `appium` file names the grid's `endpoint` and its one `platform` (today `ios`): targets of that platform take the endpoint as their device, the scenario's other targets stay on this machine, and a scenario with two grid targets is refused ([BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)). `record`, `crawl`, `repl`, `audit`, `doctor`, and `bajutsu mcp` take the same flag |

- The run writes evidence to `FileSink(runs/<runId>, udid=..., log_predicate=...)`
  ([evidence](evidence.md#sinks-where-evidence-goes)).
- `runId` is `YYYYMMDD-HHMMSS`.
- Output: `PASS|FAIL  runs/<runId>/manifest.json`. The command **exits 0 if every scenario passes and 1 on failure.**
- **Worker capability (BE-0450).** Before `run` resolves any target, it checks each scenario
  against the worker capability file and the host operating system. The file is `--worker-config`,
  or the shipped default. A scenario fails when it needs a driver this machine cannot run. It also
  fails when it declares more targets than `maxTargetsPerJob`. Its reason starts with
  `worker-capability-unsupported:`. The run's results and report record the scenario like any other
  scenario that did not pass. `run` acquires no device for that scenario and runs the rest. When no scenario
  can run, `run` exits 2 and lists each reason.
- **Device conditions form runs (BE-0452).** A target may declare a device condition:
  `runsOn.ios.model`, `runsOn.ios.os`, `runsOn.ios.family`, `runsOn.android.avd`, `runsOn.android.apiLevel`,
  `runsOn.browser.version`, or a list on `kind`, `model`, `avd`, or `browser.kind`. A scenario declares no condition of its own (BE-0469).
  `run` reads every device of the `--udid` pool, makes one run
  per listed value and per major version of a range, and runs each on its own eligible devices
  ([configuration](configuration.md#device-conditions-runson)). Each run's evidence lands under
  `runs/<id>/run-NN/`. Its JUnit and Common Test Report Format (CTRF) test names carry its
  coordinates. A run that no device fits fails. A run an open range left without a device is "not
  applicable": the console, the manifest, and the reports list it apart
  ([reporting](reporting.md)). The line before the verdict counts passes, failures, and
  not-applicable records.
  When every record is not applicable, `run` exits with code 1 and prints `no run executed`.
  `audit --repeat` and an MCP run form runs the same way. `record`, `crawl`, and `repl` take the first run alone. `doctor`
  lists the runs ([below](#doctor)). `--backend fake` matches none, with one notice.
  `--browsers` beside a remaining condition such as `browser.version` exits 2, and `--step` exits 2
  when the conditions form more than one run.
- **Preconditions come first (BE-0452).** Before any device work, `run` and `audit` check each
  scenario. They check it against the targets it drives. Some fields exist on one platform alone, such
  as `subject.launch.args` or a `tipKit` interrupts entry. When no driven target's platform has such a field,
  the command exits 2 and names it. So does a merged iOS `seedPhotos` without an effective `subject.reinstall: erase`
  ([scenarios](scenarios.md#preconditions-environment-setup)).
- No `AI usage:` line: `run` spends no tokens under any flag (BE-0402), so it installs no usage
  ledger and reports none. `record`, `crawl`, and `triage --ai` still do.

```bash
bajutsu run --target showcase-swiftui --udid <UDID> --backend ios --no-erase            # the app's whole scenarios dir
bajutsu run --scenario demos/showcase/scenarios/smoke.yaml --target showcase-swiftui --no-erase   # one file
bajutsu run --scenario cross-platform.yaml --config both-targets.yaml                   # the file names its own targets
bajutsu run --target showcase-swiftui --worker-config worker.yaml                         # iOS targets on an Appium grid
```

The `worker.yaml` behind the last line names the grid in an `appium` environment:

```yaml
version: 1
environment: appium
appium:
  endpoint: https://grid.example.com/wd/hub
  platform: ios          # the one value today
drivers: [xcuitest, adb, playwright, fake]
```

### Running a Maestro flow

`bajutsu run --maestro <flow.yaml> --target <name>` runs a Maestro flow file. A deterministic
translator turns the flow into an ordinary scenario, and the same runner judges it. Neither the
translator nor the run calls a language model.

```bash
bajutsu run --maestro flows/login.yaml --target demo
```

| Flag | Effect |
|---|---|
| `--maestro <flow.yaml>` | translate and run the flow; needs `--target`, and cannot be combined with `--scenario` |
| `--maestro-dump` | print the translated scenario as YAML and exit; `bajutsu run --scenario` runs that output unchanged |
| `--maestro-timeout <s>` | seconds each translated wait lasts (default 7, the wait Maestro documents for `assertVisible`) |
| `--maestro-while-max <n>` | reserved for `repeat` with `while`, which the translator still refuses until Bajutsu has a bounded `while` step |

The flow's `appId` must equal the target's `subject.id`. A web flow's `url` must share the origin of
the target's `subject.url`. Files that `runFlow` names resolve from the including file's directory
and become [components](scenarios.md). `${NAME}` is filled from the flow's own `env`.

The report goes to stderr, one line per entry, with the file, line, command, and reason:

- **unsupported**: the command has no faithful form. The run exits 2 before any device starts.
- **strictness divergence**: the command translates, and Bajutsu is stricter. An ambiguous selector
  fails instead of taking the first match.
- **narrowed**: the command translates with the stated limit.

A script (`evalScript`, `runScript`, `assertTrue`, JavaScript in `${...}`), a model judgment
(`assertWithAI` and its relatives), and implicit tolerance (`retry`, `optional`,
`retryTapIfNoChange`) never translate. Several other commands have no Bajutsu step yet, among them
the screen-wide `scroll`, orientation, airplane mode, and recording.

The translation differs from Maestro in these ways, which the report does not repeat per line:

- A `text` selector matches the accessibility label only, case-sensitively.
- On web, an `id` selector resolves as Bajutsu resolves ids, through `data-testid` unless the target
  sets [`driver.idAttributes`](configuration.md).

`make maestro-compat` prints how many documented command forms translate, as a share of all forms
and of the eligible ones. The gate fails when that count falls below `maestro-compat-floors.json`.

### Stepping through a scenario

These flags hold the step loop at a `step>` prompt, so an operator can look at the app between steps.
The prompt goes to stderr, and stdout stays the `PASS|FAIL` line. `--step` stops before every step.
`--break` runs freely until it reaches the named step. `--break-on-fail` stops once, on the step that
fails; a scenario-level `expect` mismatch does not stop.

| Command | Effect |
|---|---|
| `next` (or `n`, or an empty line) | run the step, then stop before the next one |
| `continue` (or `c`) | run on until the next breakpoint, or the end |
| `quit` (or `q`, `exit`, or end of input) | end the run here; the scenario is reported as `cancelled` and the run exits 1. At a failure pause, the failure keeps its own reason |
| Ctrl-C | ends the run like `quit`, and the run exits 130 (see [`run`](#run)) |
| `tree`, `find`, `screenshot` | read the live app, exactly as in [`repl`](#repl) |
| `tap`, `type`, `scroll`, `back`, `step <yaml>` | act on the app, exactly as in `repl` |

A command that acts on the app makes the run hand-driven. Whatever its assertions say, the scenario
then fails with `interactive: <verb>`, naming the first such command's verb. `result.json` records
that verb under `interactive`; the rest of the line is never kept, since it can hold a typed value. Assertions judge a run that reads or steps, as usual. A long pause can still change the outcome for an app that reacts to time, such as a session timeout. Steps an `interrupts` rule runs never stop at the prompt. The prompt needs a terminal on
stdin and stderr, so a piped or CI run exits 2. A run with more than one scenario, a `--browsers`
matrix, or `--workers` above 1 exits 2 as well.

### Measuring step latency

`make step-bench` repeats one scenario on one device. It reports how long each step takes, with a
95 percent confidence interval. A driver change then comes with a number and its error bars
([BE-0538](../roadmaps/BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md)).

The command is diagnostic. It reads `manifest.json` and `driver_trace.json` as `run --trace-driver`
writes them. It never touches a verdict.

```bash
make step-bench ARGS="--config demos/showcase/showcase.config.yaml \
  --scenario demos/showcase/scenarios/controls.yaml --target showcase-compose"
```

| Flag | Default | Meaning |
|---|---|---|
| `--config`, `--scenario` | required | The config and the scenario file to repeat |
| `--target` | the config's default | The target to run on |
| `--runs` | 30 | Measured repetitions per variant |
| `--warmup` | 3 | Repetitions per variant that run first and stay out of the result |
| `--variant NAME=SPEC` | one variant, `base` | A named variant. Give it twice to compare two |
| `--keep-partial` | off | Keep the passing steps of a repetition that stopped partway |
| `--out` | `runs/bench/<timestamp>` | The directory for every run and the report |

A variant spec is `KEY=VALUE` pairs joined by commas. Two keys have a fixed meaning:

- `args` adds arguments to `bajutsu run`.
- `cmd` replaces the command that starts `bajutsu`. A variant can then run another worktree.

Every other key becomes an environment variable. A value cannot contain a comma. The command checks
every spec before the first repetition. A typo then stops it in seconds.

```bash
make step-bench ARGS="... --variant dump= --variant traverse=BAJUTSU_ADB_TREE_READ=traverse"
```

The loop runs the warm-ups first. It then alternates the variants in a fixed order. Both variants
see the same device drift. A repetition whose scenario does not pass stays out of the sample. The
report counts it.

The command writes `bench.md` and `bench.json` into the output directory. The report has one table
for each of five kinds:

- The step.
- The driver call.
- The number of round trips per driver call.
- The transport round trip.
- The adb subprocess call.

Each table gives the figures below, in seconds. The round-trip table counts trips instead.

- `n`, the sample count.
- `p50` and `p90`, the median and the 90th percentile.
- The smallest and the largest sample.
- `ci95`, the interval of the median. It comes from a bootstrap with a fixed seed.

With two variants, a table gives the ratio of the medians and its interval. A difference whose
interval contains 1.0 reads as within the noise.

The report also records each variant's commit and the machine. It adds the device and a hash of
the scenario file. The web backend records no transport round trips. Its report carries step durations and driver
calls alone.

The `setup` and `cleanup` phases number their steps from zero, as the main steps do. The trace
carries no phase. Driver time from such a step adds to the main step with the same index and kind.
A driver figure can then read larger than the step duration beside it. Compare the driver tables of
a target with these phases with care.

### Splitting an Android read by stage

The resident server on Android answers each tree read in stages. The step-bench tables time whole
calls. Two switches and one script show where a read spends its time
([BE-0537](../roadmaps/BE-0537-android-direct-tree-read/BE-0537-android-direct-tree-read.md)).
Each one is diagnostic. None sits on the `run` verdict path.

| Variable | Value | Effect |
|---|---|---|
| `BAJUTSU_ADB_TREE_READ` | `traverse` | The server walks the accessibility nodes instead of calling `dumpWindowHierarchy` |
| `BAJUTSU_ADB_IDLE_WAIT` | `0` | The server cuts every idle wait of a read to nothing and keeps `dumpWindowHierarchy` |

Any other value leaves the request unchanged. The waits between dumps count as `idle` in the lap
table below. The two waits that `dumpWindowHierarchy` runs inside itself land in each `dump` row.
The switch cuts those too.

Two variants' `idle` and `dump` rows compare when both settles closed after the same number of
dumps. A `dump` row sums every dump of a request.
A differing count adds a whole walk to the difference.
The `n` column cannot show a differing count. Count the dump laps on each line of the raw log
instead. The same caution rules out the difference of two whole-call medians. With no idle wait
between its dumps, the settle can close after a different number of dumps.

The server logs one line per request under the logcat tag `BajutsuResidentServer`.
`scripts/resident_laps.py` reads that log. For each request label, it prints the median and the
90th percentile of every stage. It adds `n`, the number of requests that recorded the stage.

```bash
adb -s <serial> logcat -c
make step-bench ARGS="... --warmup 0 --variant idle0=BAJUTSU_ADB_IDLE_WAIT=0"
adb -s <serial> logcat -d -s BajutsuResidentServer:D | uv run python scripts/resident_laps.py
```

The output is one table for each label, such as `source` or `act`, with one row for each stage. A stage that
repeats inside a request, such as the two settle dumps, adds up. A stage that the server laps
sometimes reads low when its `n` is below the request count. The `postdate` stage runs for a read
that carries a mark and for no other. A settle records `drop` or `dropFailed`, never both.

Run each variant on its own. Clear the log between them, since the log does not name the variant.
Pass `--warmup 0`. Step-bench leaves the warm-up repetitions out of its own tables. The lap
script cannot drop them.

## `doctor`

A **runnability gate** plus the **convention score** for the current screen (AI-independent;
[configuration](configuration.md#doctor-the-convention-score)).

```bash
bajutsu doctor --target <name> [--udid booted] [--backend ...] [--config ...] [--scenario <file.yaml>] [--environment-only | --capabilities-only] [--worker-config <worker.yaml>]
```

- `doctor` first runs the environment gate (`preflight.py`). The gate checks the required CLIs for the
  actuator (`xcrun` and `xcodebuild` for XCUITest) and a **booted Simulator**, and prints a ✓/✗ checklist.
  A missing check **exits 1**, failing fast with a fixable hint.
- `--environment-only` stops right after that gate — render the `environment:` section, then exit 0
  (a pass) or 1 (a `✗`), skipping the screen probe below (on iOS, the cost of bringing up a
  short-lived XCUITest runner). A CI lane that only needs to verify the environment gate against a
  real host (BE-0304) uses this to skip the probe's unrelated failure modes, the runner's own
  startup flakiness included.
- `--scenario <file.yaml>` runs a device-free **capability preflight** (BE-0024): before the screen
  probe, it checks whether the scenario uses constructs the chosen backend can't perform and **exits
  1** if any are unsupported.
- `--capabilities-only` (with `--scenario`) stops right after that capability preflight
  ([BE-0330](../roadmaps/BE-0330-scenario-authoring-skill/BE-0330-scenario-authoring-skill.md)).
  The mode acquires no device and skips the environment gate. It exits 0 when the backend supports
  every construct the scenario uses, and 1 when it does not. A scenario drafted before anyone boots a
  device gets its verdict this way. The environment gate would stop on the missing device instead.
  The config gate still runs first, so a target error exits 2. The flag needs a scenario file. The
  flag cannot combine with `--environment-only` either.
- `--worker-config` takes the same worker capability file as [`run`](#run). An `appium` file sends
  the screen probe of a target on the grid's platform to the grid.
- A device condition adds a `runs:` section. The conditions are `kind`, `family`, `model`, and `os`
  on iOS, `kind`, `avd`, and `apiLevel` on Android, and `browser.*` on the web.
  The conditions come from the target's `runsOn`. The section lists the runs they form, for each
  scenario of the `--scenario` file, or for the target itself without `--scenario`.
  `doctor` reads the `--udid` pool the way `run` does and forms the same runs. Each line names the
  devices that fit the run:

  ```
  runs:
    checkout:
      ✓ iPhone SE (3rd generation) / iOS 17 [kind: simulator]: iOS 17.5 "iPhone SE (3rd generation)" (5A3F...)
      ✘ iPad Pro 13-inch (M4) / iOS 17 [kind: simulator]: fails: no available device fits this run
      – one run [kind: simulator]: not applicable: runsOn.ios.os  ">=19"  available: ...
  ```

  `✓` marks a run with its eligible devices. `✘` marks a run that fails for want of a device. `–`
  marks a not-applicable record. An iOS line names, in brackets, the kind and the family the run
  took when its label leaves them out: a single `kind` or `family` adds no coordinate, so
  `family: ipad` reads `one run [kind: simulator, family: ipad]`. A listed `kind` and a `family`
  list are coordinates, so the label carries them, as in `device / ipad` (BE-0468). The section is
  informational and never changes the exit code.
  A target with no pool to read lists the declared runs alone, marked `•`. This covers a grid
  target, a physical device under a condition other than `kind` and `family`, and a pool whose
  devices cannot be read. An open range then reads as
  "one run per available major version". `--backend fake` evaluates no condition and prints no
  section.
- When no earlier check stops it, `doctor` calls `query()` through the actuator and renders
  `score(elements, subject.idNamespaces)`. Under a
  device condition, the probe scores the device of the target's first run, the one
  [`record`](#record) takes. **Exits 1 when the grade is Blocked, 0 otherwise.**

## `audit`

A **static determinism score** for a scenario: the device-free counterpart of `doctor`'s convention
score (AI-independent; [selectors](selectors.md); [BE-0049](../roadmaps/BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)).
`audit` reads a scenario file, expanding components and data like `trace --explain`. It reports, per
scenario, how reproducible the scenario is, without running it.

```bash
bajutsu audit <scenario.yaml> [--json] [--config bajutsu.config.yaml]
```

`--config` names the config whose directory bounds
[component file refs](scenarios.md#where-a-component-file-may-live).

- Grades each selector on the **stability ladder** ([selectors](selectors.md)): a unique `id` /
  `idMatches` is **stable**; `label` / `labelMatches` / `traits` / `value` is **moderate** (auxiliary,
  no id); an `index` (the nth of several matches) or a web `css` selector (BE-0525) is **fragile**. The audit also flags **coordinate gestures**
  (`swipe {from,to}`, which a stable id could replace), **over-loose waits** (`until:
  screenChanged` / `settled`, which wait for no concrete condition), and every **fixed sleep**
  (`sleep`, with its reason); more than 10 seconds of fixed sleep in one scenario grades it
  `Moderate`.
- Lists each `wait until: renderSettled` as a `render-wait` finding, with its effective thresholds
  and its onset cap. The cap counts toward the same fixed-pause total as `sleep`.
  `--target` reads
  that target's [`renderSettle`](configuration.md#render-settle). Without it, the finding says the
  schema defaults applied.
- Lists each `wait until: settled` and `renderSettled` as a `cycle-settle` finding, with the
  effective [`cycleSettle`](configuration.md#cycle-settle) values, so a reviewer sees which waits
  accept a repeating screen. The finding changes no grade.
- Emits a per-scenario `grade` (`Stable` / `Moderate` / `Fragile`), a stability fraction, and the
  located findings, as text or as `--json` for tooling. A scenario with `css` selectors also reports
  their count (`css` in the JSON). A team can track that count and retire them over time.
- **Advisory and read-only**: it never runs the scenario, never edits it, and **never gates CI** —
  a successful audit **exits 0 even with findings** (only a missing / unreadable scenario file
  exits 2). A finding is something to harden, not a verdict — the opposite of retry-to-pass, which
  hides flakiness.

Two further modes prove determinism by *observation* instead of static grading:

```bash
bajutsu audit <scenario.yaml> --repeat K --target <name>   # run K times, diff the outcomes (takes --worker-config, like run)
bajutsu audit --history <runs-dir> [--include-reruns]      # mine past runs for flakiness
```

- `--repeat K` runs the scenario `K` times under identical preconditions and reports anything whose
  outcome varied (`deterministic` vs `flaky`) — a divergence is a finding to fix, never a retry that
  turns red into green.
- `--history <runs-dir>` is the **longitudinal view**: it groups each scenario's accumulated runs by
  the run's scenario **fingerprint** (the `provenance.scenarioHash` each `manifest.json` carries) and
  classifies each scenario (`flaky` / `deterministic` / `unproven`). A verdict that flipped while the
  fingerprint stayed constant is *true* flakiness — not an edited scenario, since editing changes the
  hash and starts a fresh group. Keying by scenario name as well as fingerprint pins *which* scenario
  in a suite flaked. Runs with no fingerprint (pre-provenance) can't be grouped and are reported as
  skipped. Like the other modes it is read-only and **exits 0 even when it finds flakiness** (only a
  missing runs dir exits 2).
- **Reruns stay out by default.** A rerun holds the cells that did not pass before. Counting it
  would score a retried cell as a new flip. `--include-reruns` counts reruns anyway.
  The command does not report a skipped rerun as a skipped run.
- **A history is per OS version**
  ([BE-0358](../roadmaps/BE-0358-device-os-as-a-first-class-fact/BE-0358-device-os-as-a-first-class-fact.md)).
  The group key also carries the device operating-system (OS) version the run happened on, parsed
  from the `device_runtime` label each `manifest.json` records per scenario. One scenario run on iOS
  18.6 and on iOS 26.5 forms two histories, each classified on its own evidence. A verdict that
  differs *because the versions differ* then reads as what it is — a reproducible difference on one
  OS — rather than as flakiness. Two spellings of one version (`iOS 18.6` and `iOS 18.6.1`) are the
  same OS, so a history never splits across patch releases. A run whose label is missing or
  unrecognized (a web run, or one recorded before the label was mined) groups under `unknown OS`
  rather than joining any version's history, and the output states that count.

## `coverage`

A **static end-to-end (E2E) coverage map** for a suite: the read-only counterpart of `doctor`'s convention score
(AI-independent; [BE-0050](../roadmaps/BE-0050-e2e-coverage-map/BE-0050-e2e-coverage-map.md)).
Where `doctor` grades the ids one screen *exposes*, this grades the ids a whole *suite* exercises:
it walks every `*.yaml` in the app's configured `paths.scenarios` dir (expanding components / data), groups
the stable ids they reference by namespace, and measures them against the app's declared
`subject.idNamespaces` ([configuration](configuration.md#doctor-the-convention-score)) — without running anything.

```bash
bajutsu coverage --target <name> [--config ...] [--runs <dir>] [--crawl <screenmap>] [--json] [--html <path>]
```

- Reports the **coverage fraction** (declared namespaces the suite references / declared namespaces),
  the **per-namespace ids** that touch each, the **gap list** (declared namespaces no scenario
  references — what is untested), and **off-namespace ids** (referenced ids whose namespace was never
  declared). As text, or `--json` for tooling.
- A referenced id is any `id` / `idMatches` a scenario addresses — across steps, nested control flow,
  `within` scopes, and assertions. A placeholder the run binds later is not one: the suite loader
  expands components (`params.*`) and data rows (`row.*`) before building the map, and a `${vars.*}`
  or `${secrets.*}` token surviving that expansion names no element, so the map excludes it rather
  than counting the token's own text as an id.
- **`--runs <dir>`** folds in two **run-evidence** dimensions:
  - **Endpoint coverage**: it reads every `network.json` under the runs dir (the union of observed
    exchanges) and measures how many **observed endpoints** (`METHOD path`) the suite's network
    assertions (`request` / `event` / `requestSequence`) cover. It reports the fraction asserted,
    the **unasserted** observed endpoints (traffic the suite never asserts on), and matchers
    **declared but not observed** in any run.
  - **Observed-id coverage**: it reads every per-step `elements.json` under the runs dir and collects
    the stable ids the runs actually **rendered** (each element's `identifier`; null and empty ids
    are dropped),
    grouping them by the declared namespaces — the run-evidence counterpart to the static id map. It
    reports the per-namespace observed ids, the namespaces **observed in no run**, and observed ids
    whose namespace was never declared (**off-namespace**).

  Omit `--runs` for the static id-namespace map only.
- **`--crawl <screenmap>`** (with `--runs`) folds in a **screens-visited** dimension against an
  autonomous crawl's discovered surface ([BE-0038](../roadmaps/BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md)):
  the **denominator** is the screens the crawl found (`screenmap.json` nodes; pass the file or its
  run dir), the **numerator** is the screens the run set reached — each per-step `elements.json` is
  fingerprinted with the *same* `crawl.fingerprint`, so a visited screen matches a discovered one.
  It reports the fraction reached and the **unvisited** screens the crawl discovered but no run
  touched. Needs `--runs` for the visited evidence; given `--crawl` without it, the dimension is
  skipped with a warning.
- **`--html <path>`** also writes a **self-contained HTML report** of the same figures (inline CSS,
  no JavaScript, no external asset — it opens straight from disk), with a coverage bar per dimension
  and the gap / off-namespace / unvisited lists called out. The endpoint, observed-id, and
  screens-visited sections render only when `--runs` (and, for screens, `--crawl`) supply them. The
  text (or `--json`) output is unchanged; the path is confirmed on stderr.
- **Advisory and read-only**: it never runs a scenario, never edits anything, and **never gates CI** —
  it **exits 0 even with gaps** (only a missing config / scenarios dir or an unreadable scenario exits
  2). A gap is a namespace to cover, not a verdict.

## `impact`

**Test impact analysis** finds, from a source change, the scenario steps that the change is likely to affect
(AI-independent; [BE-0321](../roadmaps/BE-0321-test-impact-analysis/BE-0321-test-impact-analysis.md)).
`impact` is the reverse of `coverage`: where `coverage` walks the suite forward to the app surface it
exercises, `impact` inverts the same static analysis into a map from each
[stable id](glossary.md#scenario-authoring), screen, and asserted endpoint to the `(scenario, step)`
pairs that reference it, then reads a change as a `git` diff and reports the steps a developer should
review. A developer sees exactly the steps at risk before pushing, and a continuous-integration (CI) pipeline can order those steps first
for fast feedback.

```bash
bajutsu impact --target <name> [--config ...] [--range HEAD~1..HEAD] [--diff <path>|-] [--repo <dir>] [--json]
```

- **The change is a `git` diff.** `--range` names a revision range to diff (the default `HEAD` diffs
  the working tree against `HEAD`); `--repo` picks the repository (default: the current directory).
  Alternatively `--diff <path>` reads a unified diff from a file, or `--diff -` from stdin — the form
  a CI pipeline that already has the diff feeds in. In working-tree mode (a range with no `..`), an
  untracked new file is folded in too — read for its referenced ids, or marked unattributable when it
  is binary — so a brand-new screen is not silently missed.
- **The match is a plain string search**, over the [stable ids](glossary.md#scenario-authoring) (and
  screen names / endpoint paths) the suite already declares: an id is *touched* when its literal
  appears on an added or removed line of the diff. This needs no language-specific parsing and encodes
  no per-app knowledge, so it works identically for a Swift, Kotlin, or TypeScript diff.
- **Reports** the affected `(scenario, step)` pairs, each carrying the touched literal that implicates
  it (so you see not just *which* step but *why*), as text or `--json` for a CI consumer.
- **Soundness is bounded, and the bound is surfaced.** A change the scan cannot vouch for is
  *unattributable*: a change that edits no referenced literal (a handler's logic, a shared helper), or
  one the string match can never see into (a binary file). When the change carries any such part, the
  report is flagged **incomplete** and lists the unattributable files, so a CI narrowing must **fall
  back to the full suite** on that signal (`--json`'s `complete` is `false`). Over-selection is the
  safe direction — a short or common id may widen the affected set, but no affected step is silently
  skipped.
- **Safe CI use.** The affected set is a *mechanism*; a team chooses the policy. The safe default is
  additive: order the affected steps first, or flag them for a human, while still running the whole
  suite. Narrowing a pre-merge run down to the affected set is opt-in, and sound only with two
  safeguards — the **conservative fallback** above, and a **full-suite safety cadence** (the whole
  deterministic suite still runs on merge to the main branch, nightly, or at release), so a step the
  scan misses is caught before it ships. In every case the pass/fail verdict stays with the
  deterministic runner.
- **Advisory and read-only**: it never runs a scenario, never edits anything, and **never gates CI** —
  it **exits 0 whatever the affected set** (only a missing config / scenarios dir, an unreadable
  scenario, or a `git` / diff read failure exits 2). No model is consulted at any point.

## `stats`

An **aggregate run-stats dashboard** — the read-only trend *across* many runs, complementing the
per-run `report.html` (AI-independent;
[BE-0102](../roadmaps/BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md)). Where `coverage`
answers *"what surface do we test?"* and `audit` answers *"is a scenario reproducible?"*, `stats`
answers *"how is the whole suite doing over time?"* It aggregates the `manifest.json` of every run
under a directory, with no device, no AI, and no verdict.

```bash
bajutsu stats --runs <dir> [--json] [--html <path>] [--include-reruns]
```

- **`--runs <dir>`** is the directory of past runs to aggregate. `stats` reads each run's `manifest.json`
  and skips an unreadable or malformed one. A missing directory exits 2.
- **`--include-reruns`** counts the runs that `run --rerun-failed` wrote. Without it, `stats`
  skips them. A rerun holds the cells that did not pass before and would skew every rate.
  The `serve` stats panel always skips them and has no such option.
- Reports, as text or `--json` for tooling:
  - **Pass-rate over time** — overall and per day (the day is parsed from the run id's timestamp
    prefix; a custom-labelled run id has no day and buckets under `(no date)`).
  - **Duration / performance** — total wall-clock across the set (each run's duration is summed from
    its scenarios' `duration_s`) and the **slowest scenarios** by average duration.
  - **Failure hotspots** — the scenarios, steps (`scenario > action`), and assertion kinds that fail
    most, each with its most frequent failure reason.
  - **Flakiness** — each scenario's classification (`flaky` / `deterministic` / `unproven`) reused
    from the [BE-0049](../roadmaps/BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)
    longitudinal audit.
  - **Volume** — run count per backend, the denominator the rates are read against.
- Scenario series are keyed by the BE-0049 `(scenarioHash, name)` identity, widened with the device
  OS version the run happened on
  ([BE-0358](../roadmaps/BE-0358-device-os-as-a-first-class-fact/BE-0358-device-os-as-a-first-class-fact.md)),
  so a verdict that flips at a constant fingerprint on one OS is true flakiness while an edited
  scenario — or the same scenario on another OS version — starts a fresh series. Each series names
  its OS and averages durations within it, so two OS versions' timings never pool into one average
  that neither ran. A run without a `provenance.scenarioHash` still counts toward the
  run-level trend but can't join a scenario series (reported as skipped).
- **`--html <path>`** also writes a **self-contained HTML dashboard** of the same figures (inline CSS,
  a minimal inline-SVG trend line, no JavaScript, no external asset — it opens straight from disk).
  The text (or `--json`) output is unchanged; the path is confirmed on stderr.
- **Advisory and read-only**: the command never re-runs a scenario, never recomputes a verdict, and **never
  gates CI**. An older manifest that lacks a newer field renders as "not captured", never as a failure.
  Any threshold a team sets on its numbers is that team's own informational check.

## `flakiness`

A **ranked flaky-scenario surface** over the run history: the actionable counterpart to `audit
--history` (AI-independent;
[BE-0220](../roadmaps/BE-0220-flaky-suggestion-and-cross-run-fix/BE-0220-flaky-suggestion-and-cross-run-fix.md)).
Where `audit --history` labels each scenario `flaky` / `deterministic` / `unproven`, `flakiness`
sorts the whole suite flaky-first and scores how badly each one flips, so a team sees its worst
offenders at a glance, with no device, no AI, and no verdict.

```bash
bajutsu flakiness --history <runs-dir> [--json] [--window N] [--include-reruns]   # mine a directory of run manifests
bajutsu flakiness [--org <org>] [--json] [--window N]          # read the serve database (BAJUTSU_DATABASE_URL)
```

- **Two sources, one ranking.** `--history <runs-dir>` mines a directory of past runs' `manifest.json`
  (the CI / scripting form); omitting it reads the serve database (`BAJUTSU_DATABASE_URL`), grouping
  straight from the `provenance.scenarioHash` stamped on each run row. A missing runs directory or an
  unconfigured database exits 2.
- Runs are grouped by `provenance.scenarioHash` and each scenario is scored by its **verdict flip
  rate** — `2·min(passed, failed)/runs` (0 when consistent, 1 at a 50/50 split) — reusing the
  [BE-0049](../roadmaps/BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)
  classification. The output is ordered flaky-first, then by descending flip rate, then by run count.
- **The grouping is per OS version too**, under the same rule as `audit --history`
  ([BE-0358](../roadmaps/BE-0358-device-os-as-a-first-class-fact/BE-0358-device-os-as-a-first-class-fact.md)).
  A fleet running one suite across a device matrix no longer scores a genuine OS difference in it as
  flakiness. This surface groups per *run* where `audit --history` groups per scenario, so a run
  whose scenarios spanned two OS versions can speak for neither and joins the same `unknown OS`
  group an unrecognized label gets. Reading the database, the OS comes from the column each run row
  carries. A run recorded before that column existed is repaired from its stored manifest each time
  the `serve` panel ranks it — in memory, never written back, since a write on a read path could
  re-insert a run an operator had purged. Where the manifest is gone the row stays `unknown OS`, and
  the report discloses that count.
- **The grouping is per target and per run coordinates as well**
  ([BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)).
  Device conditions can split a scenario into runs, such as one per listed model. Each run's
  coordinates then join the key. A layout bug on one model thus never reads as a flaky scenario.
  A run of a `kind: any` target adds the kind it chose
  ([BE-0518](../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md)).
  Virtual and real devices thus keep separate histories.
  The target joins the key as well, so a scenario run against two targets keeps two histories. The
  text output names the coordinates in brackets after the OS. A run with no condition keeps empty
  coordinates. A history recorded before BE-0452 thus continues. One run can hold results on two or
  more coordinates, since an invocation records every run its conditions formed under one run id.
  Such a run groups under `*`, apart from every other history.
- Each entry carries the newest passing and newest failing run ids, so `--json` consumers (and the
  serve panel) can link straight to the representative evidence on both sides.
- **`--window N`** keeps only each history's newest `N` runs before scoring — per *history*, since
  that is the group being scored (0, the default, uses the whole history). A history holds one
  scenario's runs on one OS version, target, and set of run coordinates. Windowing per scenario instead would evict an older OS version's history once the newest runs had all moved
  to a newer one, hiding the very cross-version finding the grouping exists to surface. **`--org
  <org>`** picks the tenant whose runs the database read mines.
- A run with no `provenance.scenarioHash` (a pre-provenance run) or no recorded verdict can't be
  grouped and is reported as skipped, exactly as in `audit --history`.
- **Reruns stay out by default**, as in `audit --history`. **`--include-reruns`** brings back the
  runs that `run --rerun-failed` wrote. The `serve` flakiness panel always skips them.
- **Advisory and read-only**: the command only reports flakiness already recorded in history. It re-runs
  nothing, recomputes no verdict, and **never gates CI**.

## `export`

Bundles a finished run into a single portable `.zip`. The archive holds `report.html` together with `manifest.json`,
`junit.xml`, `ctrf.json` ([reporting](reporting.md#ctrfjson)), the executed `scenario.yaml`, and
**all** of its evidence (screenshots, video, `network.json`, …)
([BE-0060](../roadmaps/BE-0060-run-report-zip-export/BE-0060-run-report-zip-export.md)).
The whole `runs/<id>/` tree is rooted under a single `<id>/` folder, so `report.html`'s **relative**
links resolve offline, so the report opens by double-click with no server.

```bash
bajutsu export <run-id | run-dir> [-o out.zip] [--force]
```

- `<run>` is a run id (resolved under `--runs`, default `runs/`) or a path to a run directory.
- Output defaults to `<id>.zip` beside the run dir; `-o/--output` overrides. It **refuses to
  overwrite** an existing file without `--force` (mirroring how `record` never silently overwrites).
- `export` is pure packaging of what the run already wrote, with no device, no AI, and no effect on any verdict. It
  archives **strictly the run dir** (never `.env`, config, or anything above it) and inherits the
  run's secret-scrubbing. `bajutsu run --zip` is the same archiver, run inline after the verdict;
  `bajutsu serve` offers it as a **Download** button beside the embedded report.

## `trace`

Inspects a finished run as a **text timeline**: per scenario, steps and observed network
exchanges interleaved chronologically, followed by expectations, app-trace intervals, and an evidence
summary. Read-only (reads the saved `manifest.json` / `network.json` / `appTrace.json`, and
`scenario.yaml` for provenance).

- Each step shows the natural-language phrase that it was recorded from, its [`from:`](scenarios.md#from-provenance)
  provenance (BE-0044), inline as `← "<phrase>"`; a run of steps sharing one phrase is labeled once.
  A hand-authored scenario or an older run without provenance simply shows none.

```bash
bajutsu trace [<run-dir>] [--scenario <substr>] [--runs runs]
bajutsu trace --explain <scenario.yaml>     # pre-run dry run (no device)
bajutsu trace --explain <scenario.yaml> --config <config.yaml>
```

- With no `<run-dir>`, `trace` uses the latest run under `runs/`. `--scenario` filters by name substring.
- **Exits 2** if no run is found.
- **`--explain <scenario.yaml>`** is the *pre-run* counterpart: instead of reading a finished run,
  it previews how the scenario's `capturePolicy` would fire (BE-0028). Action-triggered rules are
  counted exactly and their matching steps listed; `event` / `result` rules are reported as
  runtime-conditional; and a heavy capture (`video` / `deviceLog` / `appTrace` / `network`) on a
  broadly-matching rule is flagged with ⚠ so you can tighten the match before a run pays for it.
  Read-only and deterministic — no device, no LLM. (Components and data rows are expanded;
  a target's `hooks.setup` is not included.) **Exits 2** if the scenario file is missing.
- **`--config`** (with `--explain`) names the config whose directory bounds
  [component file refs](scenarios.md#where-a-component-file-may-live). The default is
  `bajutsu.config.yaml` in the working directory.

## `report`

Re-renders a finished run's `report.html` (and re-emits `junit.xml` and `ctrf.json`,
[reporting](reporting.md#ctrfjson)) from its **stored data**, with
the **current** template, and needs no device, no LLM, and no re-run
([BE-0068](../roadmaps/BE-0068-regenerable-reports/BE-0068-regenerable-reports.md)). A
template improvement or a rendering-bug fix reaches past runs without re-executing them; the
verdict is read from the stored model, never recomputed.

```bash
bajutsu report <run-id | run-dir>      # re-render one run
bajutsu report --all [--runs runs]     # re-render every run dir (with a manifest.json) under runs/
```

- The render model is `manifest.json` (a versioned, lossless render input — `schemaVersion`) plus
  the executed `scenario.yaml`; the renderer reads only the run dir. An **older** run renders
  without error, with any newer-only section shown as "not captured" rather than invented.
- `report` re-presents recorded outcomes. It never re-evaluates an assertion or alters a verdict, so it
  sits inside the determinism contract. `serve` uses the **same renderer on view**: it renders
  `report.html` fresh from each run's stored model on every request (falling back to the baked file
  if the model can't be loaded), so upgrading `serve` refreshes every report with no re-bake. This
  holds for a run kept in the object store too
  ([self-hosting](self-hosting.md)).
- **Exits 2** if the run (or, with `--all`, the runs root) has no readable `manifest.json`.

## `triage`

Diagnoses the first **failed** scenario in a run and suggests a minimal fix. The diagnosis is **advisory**: it
never judges pass/fail (the AI boundary). It assembles failure context (the failing step and its
reason, failed expectations, the element tree nearest the failure, the scenario) and runs a
`TriageAgent`. The default is rule-based (`HeuristicTriageAgent`, no API key): it categorizes the
failure (selector / timing / assertion) and, when a target id is absent but a similar id is on
screen, suggests "did you mean …?" (the classic renamed-id self-heal). `--ai` swaps in a
Claude-backed agent (needs `ANTHROPIC_API_KEY`) that reasons over the same context plus the
failure **screenshot** for richer diagnoses.

An agent may also return a **structured fix** the tool can apply: `renameId`, `addIndex`
(disambiguate an ambiguous match), or `raiseTimeout`. `--apply <scenario-file>` prints it as a
**dry-run diff**; `--write` applies it to the source; `--rerun --target <name>` then re-runs the
patched scenario (`--no-erase`) and reports whether it now passes. The boundary holds: a fix
is applied only when the user opts in after reviewing the diff, and a fragment that no longer matches the
source is a safe no-op.

```bash
bajutsu triage [<run-dir>] [--scenario <substr>] [--runs runs] [--ai]
bajutsu triage [<run-dir>] --ai --apply <scenario-file> [--write] \
               [--rerun --target <name> [--backend ios] [--udid <udid>]]
```

- The default run is the latest one under `runs/`. The command **exits 0** when the run has no failed scenario.
- `--rerun` requires `--write` (nothing to verify otherwise) and `--target`.
- With `--ai`, an `AI usage:` line of the tokens the diagnosis consumed is printed to stderr after
  the diagnosis. The rule-based default uses no AI, so it prints nothing.
- `--json <path>` also writes the diagnosis as JSON (category, summary, suggestions, and the
  structured fix); combined with `--apply`, it includes the fix's unified diff and patched text.
  `--json` itself only writes that JSON file and never touches the scenario source — patching the
  source still requires `--write` (as it always has). The `serve` Web UI uses `--json` to surface
  triage in the browser (BE-0147).

### Cross-run flaky triage (`--flaky`)

Where the default `triage` explains *one* failed run, `--flaky` explains a *pattern*: why one
scenario intermittently passes and fails while its content fingerprint is unchanged
([BE-0220](../roadmaps/BE-0220-flaky-suggestion-and-cross-run-fix/BE-0220-flaky-suggestion-and-cross-run-fix.md)).
It is the fix-proposal counterpart to [`flakiness`](#flakiness): `flakiness` ranks *which*
scenarios flip, and `--flaky` diagnoses *why* one of them does and proposes a fix. It reads the
evidence of both the passing and the failing runs of the scenario and reasons about the **delta**
between them (a selector that resolved in one run but was ambiguous in another, a wait that beat a
spinner most of the time, a network response that varied).

```bash
bajutsu triage --flaky --scenario <name> --history <runs-dir> --ai [--apply <file> [--write]] [--json <path>]
```

- **Requires `--ai`.** Cross-run diagnosis has no rule-based agent. The delta reasoning is exactly
  the judgement-free investigator work that the LLM does, so `--flaky` without `--ai` exits 2. It stays
  advisory: the runs already decided pass/fail; this only explains and proposes, never on the
  verdict path (prime directive 1).
- `--scenario <name>` picks the flaky scenario (matched as a substring of the run's scenario name,
  resolved to one exact name so two scenarios sharing a substring never mix), and `--history
  <runs-dir>` is a directory of past runs (each with a `manifest.json`) to contrast — the same
  directory shape `bajutsu flakiness --history` and `audit --history` read. Both are required; a
  missing one exits 2.
- The report shows the passing / failing run counts, the fingerprint, the intermittency category
  (`selector-ambiguity` / `timing` / `network-variance` / `state-leak` / `unknown`), and the
  proposed fix as a **reviewable diff** against the current scenario — never applied on its own.
- Reuses the same structured fixes and flags as single-run triage: `--apply` / `--write` patch the
  scenario, `--json` writes the machine-readable result, and any edit that would weaken an assertion
  is flagged as **laxer** ([BE-0023](../roadmaps/BE-0023-self-healing-guards/BE-0023-self-healing-guards.md))
  inline in both surfaces. A full YAML rewrite is deferred to a follow-up; the current fixes are the
  targeted structured edits.
- **Exits 0** when the scenario's history has no failing run or no passing run to contrast
  (nothing to diagnose as flaky). The mode is advisory, like the other read-only modes.

## `record`

Explores toward a goal with AI and **writes the recorded scenario** (Tier 1; [recording](recording.md)).
By default it auto-names a `*.yaml` under the app's configured scenarios dir
(`targets.<name>.paths.scenarios`); pass `--out` to write a specific path instead.

```bash
bajutsu record --target <name> --goal "<natural-language goal>" [--out <file.yaml>] [options]
```

| Option | Default | Description |
|---|---|---|
| `--target` | (required) | the target app |
| `--goal` | (required) | the goal to author (natural language) |
| `--out` | auto-named in config's `paths.scenarios` dir | explicit output path (overrides the app's scenarios dir) |
| `--name` | (from the goal) | file name for the auto-named scenario (ignored when `--out` is given) |
| `--udid` | `booted` | the target Simulator |
| `--backend` | the target's `platform` | a check against the target's platform (see [Common](#common)) |
| `--erase / --no-erase` | `--erase` | erase before launch (the app must be installed); `--erase` raises the effective `subject.reinstall` to `erase` and `--no-erase` lowers an `erase` to `clean`, so the target's `subject.reinstall: erase` does not decide the wipe here |
| `--system-alert-handling / --no-system-alert-handling` | on | clear prompts during authoring (needs an API key) |
| `--max-steps` | `30` | cap the number of authoring turns (and therefore worst-case token spend) ([BE-0194](../roadmaps/BE-0194-record-turn-payload-diet/BE-0194-record-turn-payload-diet.md)) |
| `--screenshot / --no-screenshot` | `--screenshot` | send a screenshot each turn; `--no-screenshot` records elements-only (cheaper), for an app fully instrumented with ids ([BE-0194](../roadmaps/BE-0194-record-turn-payload-diet/BE-0194-record-turn-payload-diet.md)) |
| `--headed / --no-headed` | target `driver.headless` | web backend: author against a visible (headed, slow-motion) browser instead of headless; omit to use the target's `driver.headless` config |
| `--browser` | target `runsOn.browser.kind` (chromium) | web backend: the browser to author against — `chromium` / `chrome` / `edge` / `firefox` / `webkit`; omit to use the target's `runsOn.browser.kind` config. On a target that lists its browsers, any other browser exits 2 |
| `--kind` | the first kind in the target's `runsOn.<platform>.kind` | iOS and Android: the one kind to author on — `simulator` or `device` on iOS, `emulator` or `device` on Android. It must be a kind the target declares, or the flag exits 2; a comma list exits 2 too, because the command runs once ([BE-0468](../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)). A target whose kind is `any` takes the first candidate kind with a fitting device, virtual first, unless the flag names one ([BE-0518](../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md)) |
| `--alert-vision-instruction` | "" | free text the vision guard reads instead of dismissing the prompt |
| `--language` | config `ai.language` (`auto`) | AI output language for the authored prose (`from:` provenance, reasoning) — `ja` / `en` / `auto`; overrides `ai.language`, `auto` follows the goal ([BE-0188](../roadmaps/BE-0188-configurable-ai-output-language/BE-0188-configurable-ai-output-language.md)) |
| `--config` | `bajutsu.config.yaml` | config |
| `--worker-config` | the shipped default | the worker capability file, as in [`run`](#run); an `appium` file authors a target of the grid's platform on the grid |

- Internally, `launch_driver` feeds `record_loop(driver, goal, ClaudeAgent(), ...)`, whose result goes to `dump_scenarios`.
- Output: `recorded <N> steps -> <path>`. **Needs `ANTHROPIC_API_KEY`** (`ClaudeAgent`).
- **A Git `--config` is read-only input** ([BE-0063](../roadmaps/BE-0063-git-config-source/BE-0063-git-config-source.md)):
  `record` reads the config from the fetched checkout, but the authored scenario goes **local** — with
  no `--out` it auto-names under the **current directory** (not the checkout's `paths.scenarios` dir, which
  is the read-only SHA-keyed cache), and an `--out` inside the checkout is refused. Review the file
  and commit it to the repository through normal git.
- An `AI usage:` line with the tokens the authoring (and any alert-guard) AI consumed follows on
  stderr.

## `crawl`

Explores the app **breadth-first** and writes a **screen map** of the reachable screens and the
transitions between them (Tier 1; [BE-0038](../roadmaps/BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md)). `record` is
*goal-directed*: AI explores toward one natural-language goal and writes one scenario. `crawl`
is instead *systematic discovery*: it visits the screens it can reach and reports what it found. The
exploration engine is **deterministic**, since a screen's identity and the order in which candidate actions are
tried are pure functions of the element tree. The engine involves **no AI**, and `crawl` is **never a
pass/fail gate**.

```bash
bajutsu crawl --target <name> [--max-screens N] [--max-steps N] [--out <dir>] [options]
```

| Option | Default | Description |
|---|---|---|
| `--target` | (required) | the target app |
| `--max-screens` | `50` | stop after discovering this many distinct screens |
| `--max-steps` | `200` | stop after taking this many actions |
| `--prune-global / --no-prune-global` | on | explore a global control (a tab/nav reused across screens) once instead of from every screen that shows it; the Web UI lets you resume a pruned branch on demand (see `--resume-src`/`--resume-key`) |
| `--udid` | `booted` | the target Simulator — or a comma list (`A,B,C`) for a parallel pool (see `--workers`) |
| `--workers` | `1` | crawl with this many workers at once, sharing one screen map: across this many simulators on iOS ([BE-0064](../roadmaps/BE-0064-parallel-crawl/BE-0064-parallel-crawl.md), capped to the `--udid` devices) or this many browser processes on web ([BE-0077](../roadmaps/BE-0077-parallel-web-crawl/BE-0077-parallel-web-crawl.md)). `1` = single-worker crawl |
| `--backend` | the target's `platform` | a check against the target's platform (see [Common](#common)) |
| `--erase / --no-erase` | `--erase` | erase before launch (the app must be installed); `--erase` raises the effective `subject.reinstall` to `erase` and `--no-erase` lowers an `erase` to `clean`, so the target's `subject.reinstall: erase` does not decide the wipe here |
| `--system-alert-handling / --no-system-alert-handling` | on | dismiss unexpected OS prompts while crawling (so they aren't read as crashes; uses the configured AI provider — `ANTHROPIC_API_KEY`, or AWS credentials for Bedrock) |
| `--alert-vision-instruction` | "" | free text the vision guard reads instead of dismissing the prompt |
| `--headed / --no-headed` | target `driver.headless` | web backend: crawl a visible (headed, slow-motion) browser instead of headless; omit to use the target's `driver.headless` config |
| `--kind` | the first kind in the target's `runsOn.<platform>.kind` | iOS and Android: the one kind to crawl on — `simulator` or `device` on iOS, `emulator` or `device` on Android. It must be a kind the target declares, or the flag exits 2; a comma list exits 2 too, because the command runs once ([BE-0468](../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)). A target whose kind is `any` takes the first candidate kind with a fitting device, virtual first, unless the flag names one ([BE-0518](../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md)) |
| `--language` | config `ai.language` (`auto`) | AI output language for the guide's streamed reasoning — `ja` / `en` / `auto`; overrides `ai.language`, `auto` stays English for crawl ([BE-0188](../roadmaps/BE-0188-configurable-ai-output-language/BE-0188-configurable-ai-output-language.md)) |
| `--out` | `runs/<timestamp>` | run dir the screen map is written into |
| `--resume-src` / `--resume-key` | "" | resume one pruned branch (from the Web UI's "tap to resume"): `--resume-src` is the screen fingerprint it was pruned on, `--resume-key` its replay key, both with `--out` pointing at the existing run. Mutually exclusive with `--continue` |
| `--continue` | off | continue a past run (point `--out` at it) — re-explore **every** screen it left with untried operations, not one branch; raise `--max-screens`/`--max-steps` to go deeper, and `--workers`/`--udid` run the continuation in parallel ([BE-0181](../roadmaps/BE-0181-crawl-continuation/BE-0181-crawl-continuation.md)). Mutually exclusive with `--resume-src`/`--resume-key` |
| `--config` | `bajutsu.config.yaml` | config |
| `--worker-config` | the shipped default | the worker capability file, as in [`run`](#run); an `appium` file crawls a target of the grid's platform on the grid |

- **A Git `--config` is read-only input** ([BE-0063](../roadmaps/BE-0063-git-config-source/BE-0063-git-config-source.md)):
  `crawl` reads the config from the fetched checkout, but the screen map / screenshots go to the local
  `--out` run dir (default `runs/<timestamp>`), never into the read-only SHA-keyed cache; an `--out`
  inside the checkout is refused.
- Traversal is by **deterministic replay**, not in-place backtracking. To revisit a known screen,
  the crawl relaunches the app to a clean start, replays the shortest recorded path to the screen,
  and then takes the next untried action, the same way `run` reaches any state.
- **Continue a past crawl** ([BE-0181](../roadmaps/BE-0181-crawl-continuation/BE-0181-crawl-continuation.md)):
  a crawl stops on `--max-screens`/`--max-steps` far more often than on `completed`, so
  `bajutsu crawl --out <existing run> --continue` picks the run's map back up and re-explores
  **every** screen it left with untried operations — the whole remaining frontier — instead of
  re-crawling from the entry screen with a bigger budget. It needs no extra saved state: each such
  screen's recorded path (`paths`) is replayed and its still-untried operations re-derived by the
  **deterministic** guide (`candidate_actions`) and matched against the saved `plan`. Because the
  reconstruction is deterministic, it reconstructs only the deterministically derivable operations;
  **AI-only operations are intentionally not reconstructed** — for an AI-guided run, the richer
  operations the model proposed (a realistic `fill`/`type`, a vision-located `tap_point`) are not
  re-seeded, only the deterministic taps/inputs are. A frontier that reconstructs to nothing is left
  untouched (the saved map keeps its `plan` and stop reason) rather than reported as completed. Raise
  `--max-screens`/`--max-steps` to go deeper, and `--workers`/`--udid` run the continuation across the
  same parallel pool a fresh crawl uses. This is distinct from the single-branch resume the Web UI's
  pruned-branch "tap to resume" fires (which re-explores one named pruned operation); `--continue`
  and that resume are mutually exclusive.
- Disabled controls (`notEnabled`) are reported per screen as `blocked` rather than tapped. To
  enumerate transitions the crawl explores the **combinations** of control states: it tries each
  empty text field (and toggles each switch, and switches each tab of a tab bar) independently,
  and — when several fields are empty —
  also a **compound fill** of them at once. The compound matters because a control can stay
  disabled until *several* fields are valid, and an intermediate single fill is often invisible (a
  masked password exposes no value), so filling one at a time can't reach the all-filled state.
  Crawl is **AI-driven**: it first inspects the screen deterministically, then hands those
  operations to Claude to reason about and **combine**, proposing **realistic inputs** (a valid
  email, a password meeting the rules, all of a form's fields in one fill) to enable controls whose
  precondition isn't obvious, plus operations on id-less elements, narrating its reasoning into the
  run log. The AI also handles a **tab
  bar whose individual tabs the accessibility tree can't address** — the iOS accessibility tree can
  surface a SwiftUI TabView as a single "Tab Bar" group with no per-tab identifiers, so the bar is visible but its tabs can't
  be tapped by selector. When that bar is present (and no tab is already addressable by id), it
  locates the tabs by vision — the same fallback the alert guard uses — and taps each by coordinate,
  still switching tabs before drilling in. (UIKit tab bars, whose tabs the accessibility tree exposes as individual
  elements, are a planned refinement — for now they fall back to the same vision path.) The AI only
  chooses *what to try* — screen identity, transitions, and crashes stay deterministic, so the crawl
  is never a verdict (it never gates CI).
- Output: `<out>/screenmap.json`, a JSON graph of `nodes` (screens — fingerprint, kind, ids,
  candidate actions, plus `blocked` disabled controls), `edges` (transitions), `crashes` (action
  paths that collapsed the app UI), `alerts` (OS prompts the guard dismissed mid-crawl — the
  triggering path + the button tapped), `plan` (the live frontier: still-untried operations per
  screen, refreshed as the crawl advances so a reader can see what it will try next), and
  `stop_reason` (`completed` / `max_screens` / `max_steps`), plus `<out>/screens/<fingerprint>.png`
  — a screenshot captured for each discovered screen (while the crawl is on it). The map is
  rewritten as the crawl advances, so a reader (the **Crawl** tab in `serve`) can draw it live: each
  screen is a label+info node, and screens that are the same UI in different states (a form empty vs
  filled) collapse into one node you can expand in place. Stops at the first of `--max-screens` /
  `--max-steps`.
- On completion the crawl also writes `<out>/screenmap.html`, a **self-contained** report (inline CSS, no
  JavaScript, no external asset) and the offline counterpart to the live **Crawl** tab: the screens
  laid out in BFS depth columns with their screenshots, the transitions drawn as a static inline SVG
  (amber, with a 🛡️ marker, where a step tapped through an OS alert), and the crash / dismissed-alert
  paths listed below. It sits beside `screenmap.json` and `screens/`, so it opens straight from the
  run dir — share or archive it without the web UI. Read-only and model-free, like the JSON.
- On completion the crawl also writes one `<out>/crashes/crash-NNN.yaml` per faithfully reproducible crash.
  Each file is a **repro scenario** built from the crash's recorded action path, directly runnable by `run`, so
  a discovered crash becomes a committed Tier 2 regression after human review. The conversion is
  pure, deterministic, and model-free (`tap` / `type` / `fill` map to their steps). A path that taps a
  normalized coordinate (a vision-located control) has no selector to address, so it emits no
  scenario rather than a lossy one.
- **Parallel pool** ([BE-0064](../roadmaps/BE-0064-parallel-crawl/BE-0064-parallel-crawl.md)):
  with `--workers N` over a `--udid A,B,C` pool the crawl runs across N booted simulators at once,
  all sharing the one screen map and frontier — independent branches explore concurrently and the AI
  guide's round-trips overlap across devices, so wall-clock time falls roughly with the device count.
  Only *scheduling* becomes concurrent: which worker reaches a screen first is timing-dependent, so
  for an app with its own non-determinism the recorded paths and discovery order can vary run to run,
  but screen identity, transitions, and crashes stay the same deterministic functions of the element
  tree (the crawl is still never a verdict). A wedged device drops its work and the others carry on.
  Default `--workers 1` is the single-worker crawl, unchanged. On **web** the same model runs N
  **browser processes** instead of simulators
  ([BE-0077](../roadmaps/BE-0077-parallel-web-crawl/BE-0077-parallel-web-crawl.md)): the
  worker count alone sizes the lane set (the web has no devices), each reset is a fresh browser
  context (the clean-state `erase`), and a browser that wedges is torn down and relaunched so one bad
  browser can't sink the crawl.

### How a screen is identified (the fingerprint)

Every screen is reduced to a **fingerprint**, a short, stable identity that lets the crawl tell a
revisit from a genuinely new screen. The reduction is a pure, deterministic function of the element tree (no
AI, no screenshot pixels), which is what keeps the screen map reproducible: the same screen always
hashes to the same value. Each node records both the fingerprint and its `kind`.

- **Identifier fingerprint (`kind: "id"`, the normal case).** The sorted *set* of accessibility
  identifiers present on the screen, hashed. Keying on *which* identifiers are present — not their
  on-screen text — makes the identity stable across locales and data changes: a list showing
  different rows, or a label in another language, is still the same screen. Each identifier is then
  tagged with its **interactive state**, but only when that state departs from the default, so the
  same layout in a different state hashes differently and the crawl explores the combinations:
  - `!` — a **disabled** control (`notEnabled`),
  - `=` — a **filled** text input (a field that now holds a value),
  - `+` — a **selected / toggled** control (a switch on, a tab selected).

  An enabled, empty, unselected screen contributes just the bare identifiers, so a screen with no
  such state hashes exactly as its plain identifier set would. This is why filling a form or
  flipping a switch yields a *new* node: it is a distinct, separately-explorable state, which is how
  the crawl discovers an action that only becomes available once a precondition is met (e.g. a
  submit button enabled after every field is filled).
- **Structural fingerprint (`kind: "structural"`, the fallback).** When a screen carries fewer than
  two accessibility identifiers, the id set is too thin to identify it reliably, so the crawl hashes
  the **actionable elements' traits bucketed by coarse on-screen position** instead. This is less
  stable — layout jitter can shift it, and unrelated screens with a similar control skeleton can
  collide — so it is flagged as `structural` to signal the identity is approximate. Raising
  accessibility-identifier coverage (see `doctor`) moves a screen back onto the stable id scheme.
- **Display grouping is a separate, view-only step.** The fingerprint above is the exact, *per-state*
  identity stored in the map. The **Crawl** tab additionally *groups* nodes that are the same screen
  in a different transient state — an empty vs filled form, a toggle, or an alert/overlay that adds a
  few elements — into one expandable unit, so the graph stays readable. That grouping never changes
  the fingerprints or what the crawl explores; it only collapses the drawing.

### Web backend (`--backend web`)

The crawl runs against a web app the same way it runs against the Simulator — the exploration
engine is platform-neutral, so `bajutsu crawl --target <web-app> --backend web` produces the same
`screenmap.json`, screenshots, and crash list. The web app is identified by `subject.url` (not
`subject.id`), and because a browser needs no Mac or emulator a web crawl runs on the Linux
`make check` / CI gate. Three things differ from iOS, and all stay deterministic
([BE-0066](../roadmaps/BE-0066-web-crawl/BE-0066-web-crawl.md)):

- **Clean start = re-navigate.** There is no app process to relaunch; returning to a clean state
  is `page.goto(subject.url)` against a fresh browser context (the `erase` equivalent, ~free), the
  same lifecycle seam `run` uses.
- **Crash detection.** The iOS signal (the accessibility tree collapsing) does not exist on the
  web, so the crawl uses the browser's own deterministic signals instead: an uncaught JS exception
  (`pageerror`), a 4xx/5xx main-frame navigation, or a blank document. Each is a machine fact (an
  event, a status number, an empty element set) — no model judges whether the page "looks broken".
- **Dialogs instead of OS alerts.** The web has no OS prompts; it has JS dialogs (`alert` /
  `confirm` / `beforeunload`). They are auto-handled by a fixed, model-free policy (dismiss) and
  recorded in `alerts`, replacing the iOS vision alert guard. `--system-alert-handling` and the
  vision path are iOS-only; `--headed` applies (watch the crawl in a visible browser).

## `repl`

Opens a **manual shell** against the running app. In the shell, you read the current element tree, act on one of its
ids, and read the tree again ([BE-0423](../roadmaps/BE-0423-cli-repl-inspect-actuate/BE-0423-cli-repl-inspect-actuate.md)).
Beside `record` (goal-directed AI authoring) and `crawl` (autonomous exploration), `repl` is a third way to reach a target through the same [driver](glossary.md#driver-backend-actuator-platform)
interface. Of the three, only `repl` asks no model anything and writes no scenario.
Use it to answer, in seconds, the question that otherwise costs a whole run-and-read-the-report
cycle: what does this screen actually expose, and does that id resolve?

```bash
bajutsu repl --target <name> [options]
```

| Option | Default | Description |
|---|---|---|
| `--target` | (required) | the target app |
| `--udid` | `booted` | the target Simulator; a URL exits 2 (an Appium grid comes from `--worker-config`) |
| `--backend` | the target's `platform` | a check against the target's platform (see [Common](#common)) |
| `--erase / --no-erase` | erase, except on the live route | erase before launch (the app must be installed); `--erase` raises the effective `subject.reinstall` to `erase` and `--no-erase` lowers an `erase` to `clean`, so the target's `subject.reinstall: erase` does not decide the wipe here; the live route to an `appium` grid rejects erase outright, so the default there is off, and an explicit `--erase` on that route exits with a CLI error instead |
| `--headed / --no-headed` | target `driver.headless` | web backend: inspect a visible (headed, slow-motion) browser instead of headless; omit to use the target's `driver.headless` config |
| `--browser` | target `runsOn.browser.kind` (chromium) | web backend: the browser to inspect — `chromium` / `chrome` / `edge` / `firefox` / `webkit`; omit to use the target's `runsOn.browser.kind` config. On a target that lists its browsers, any other browser exits 2 |
| `--kind` | the first kind in the target's `runsOn.<platform>.kind` | iOS and Android: the one kind to inspect on — `simulator` or `device` on iOS, `emulator` or `device` on Android. It must be a kind the target declares, or the flag exits 2; a comma list exits 2 too, because the command runs once ([BE-0468](../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)). A target whose kind is `any` takes the first candidate kind with a fitting device, virtual first, unless the flag names one ([BE-0518](../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md)) |
| `--attach` | off | local iOS Simulator (`xcuitest`) alone: connect to the app already running on the booted Simulator and leave it as it is — no erase, install, or relaunch (see *Attaching to a running app*, below) |
| `--config` | `bajutsu.config.yaml` | config |
| `--worker-config` | the shipped default | the worker capability file, as in [`run`](#run); an `appium` file opens the shell on the grid (the live route) for a target of the grid's platform |

Once the app is up, the shell prompts with `bajutsu>`:

| Command | What it does |
|---|---|
| `tree` | the current element tree, as an `id` / `label` / `traits` / `value` / `frame` table |
| `tree --json` | the same tree verbatim, as JSON — for piping, diffing, or reading a frame exactly |
| `find <substring>` | the same tree, filtered to rows whose `id` or `label` contains `<substring>` (case-sensitive, like every selector match) |
| `tap <target>` | tap the element `<target>` resolves to, or a raw coordinate (see *Targets*, below) |
| `type <target> <text>` | focus `<target>`, then type `<text>` |
| `scroll @<x1>,<y1> @<x2>,<y2>` | a raw one-shot drag/scroll gesture from one coordinate to another (`Driver.scroll`) |
| `back` | navigate back one level, each backend using its platform-correct primitive |
| `screenshot [path]` | write a screenshot; auto-named `repl-<UTC timestamp>.png` in the current directory when the path is omitted |
| `step <yaml>` | run one scenario step verbatim — any one-shot action a scenario's own steps accept (`swipe`, `pinch`, `rotate`, `setPickerValue`, `selectOption`, and more), none of which has its own shortcut command (see *Steps*, below) |
| `help` | list the commands above |
| `exit` / `quit` | leave the shell |
| `clear` | wipe the scroll pane's transcript — the ncurses shell only; the plain fallback (below) has no persistent transcript to wipe, so it reports `clear` as an unknown command |

**Targets** (`tap`/`type`): the shell reaches the same `id` / `label` / `index` vocabulary a
scenario selector does, plus a raw coordinate that `tap` alone accepts, bypassing selector
resolution entirely, plus (`--sel`) the full selector grammar for anything the shortcut forms
below cannot express:

| Form | Matches |
|---|---|
| `<id>` | the element carrying that id, verbatim — may contain a space for `tap` (its whole remainder is the id); `type` needs a quoted target (below) for that |
| `<id>#<index>` | the `<index>`-th (0-based; negative counts from the end) of several elements sharing that id |
| `label:<text>` | an element carrying no `id`, addressed by its exact `label` |
| `label:<text>#<index>` | the `<index>`-th of several elements sharing that label |
| `@<x>,<y>` | `tap` only — a raw pixel coordinate, bypassing the element tree entirely (`Driver.tap_point`) |
| `"<target with a space>"` | `type` only — quote a multi-word `label:` target so it can be told apart from the text that follows |
| `--sel <yaml>` | a full [selector](glossary.md#scenario-authoring) — `--sel {idMatches: row.*, index: 1}`, `--sel {label: Sign in, within: {id: form.login}}` — the same `id` / `idMatches` / `label` / `labelMatches` / `traits` / `value` / `within` / `index` fields `run` accepts, parsed with the scenario's own `Selector` model. Must be one flow-style `{...}` mapping (block YAML needs newlines a single typed line cannot hold); the closing `}` is what tells `type`'s target from its text, the way a quote does for `"<target with a space>"` |

The shortcut forms above cannot reach an id or label that itself ends in a literal `#<digits>`,
or starts with `@` or `label:`, and none of them reaches `idMatches`, `labelMatches`, `traits`,
`value`, or `within` — `--sel` is the escape hatch for all of these; the shortcuts exist because
`--sel {id: ...}` is more to type than `tap <id>` for the common case.

- **The columns are the fields a [selector](glossary.md#scenario-authoring) matches against**,
  normalized by the backend — not a platform inspector's own vocabulary. An id read off a `tree`
  row is the id `run` will resolve.
- **Nothing is guessed.** A `tap` whose target matches no element fails with `ElementNotFound`, and
  one matching several fails with `AmbiguousSelector` — immediately, with the same message `run`
  would raise (add `#<index>` to disambiguate, or read the tree again). The shell prints the failure
  and reads the next line. A raw `@<x>,<y>` coordinate tap skips this entirely, since it resolves
  no selector at all.
- **`tap` does not scroll a cover away.** `run` first retries a bounded scroll when another element
  obstructs the target; `repl` surfaces the driver's own `ElementNotTappable`, which names the
  covering element — the more useful answer while diagnosing a selector. The two can therefore
  disagree on a covered target; write the explicit `scroll` step in the scenario to get the recovery.
- **`scroll` is a raw gesture, not "scroll until visible."** A scenario's own `scroll` step always
  names a target and stops once it is on screen; this shortcut has no target, no stopping
  condition, and no selector to fail on — it is the same one-shot primitive `Driver.scroll` is,
  nothing more. Reach the target-seeking form, or any other gesture (`swipe`, `pinch`, `rotate`) or
  platform-specific action (`setPickerValue`, `selectOption`), through `step` instead.
- **Leaving the shell leaves the app running.** A Simulator- or device-backed app stays where you
  left it, so you can keep inspecting it by hand. The two sessions the command itself owns are
  closed: the web backend's browser, and the WebDriver session on the live route to an `appium` grid,
  which would otherwise stay reserved on the grid until it expires.
- A target declaring `hooks.beforeRun` runs those commands before the shell opens, and its
  `hooks.afterRun` commands when the shell exits. Without them, a web target would open the browser
  on a host that is not listening, and every `tree` would read the error page.

**Steps** (`step <yaml>`): one flow-style `{...}` mapping, the exact `Step` model a scenario file's
own steps validate against — `step {swipe: {on: {id: card}, direction: up}}`,
`step {pinch: {sel: {id: map}, scale: 0.5}}`. Runs through the same dispatcher `run` uses for a
one-shot action (`tap`, `type`, `scroll`, `swipe`, `drag`, `pinch`, `rotate`, `setPickerValue`,
`selectOption`, `select`, `copy`, `paste`, `handleSystemAlert`, and more), so a target it resolves fails the
same way `tap`'s target does (`ElementNotFound` / `AmbiguousSelector`). `wait`, `assert`, and
control flow (`if` / `forEach` / `while` / `web` / `app`) have no one-shot handler to run through — `step`
reports the gap by name rather than attempting them; only a whole scenario run has the loop those
need.

**The shell itself** is an ncurses-style screen when both stdin and stdout are a real terminal —
the command line stays pinned at the top; every command's answer accumulates in a scrollable pane
below it, each answer closed by its own `-- EOL --` line so a long scrollback still shows where one
command's output ends and the next begins. A banner on the line right below the input names the
current mode; in the input line and the scroll pane it also spells out the `Tab` binding, so the
mode switch stays visible without checking this table. The mouse wheel also scrolls the pane, in
every mode, on a terminal that reports it — a keyboard-free alternative to the rows below. And
because that same pane keeps drawing in every mode, a command's answer can land below the current
view unnoticed — while scrolled up in the pane, or typing the next command without having Tab'd
back down — so the banner grows a `[new output ↓]` suffix (in whichever mode's own text) the moment
that happens, clearing again as soon as the view returns to the bottom:

| Key | In the input line | In the scroll pane |
|---|---|---|
| `Tab` | switch to the scroll pane | switch back to the input line |
| `↑` / `↓` | recall the previous/next command from history | scroll the output up/down one line |
| `k` / `j` | typed as ordinary characters | scroll the output up/down one line (vim-style, alongside `↑`/`↓`) |
| `PgUp` / `PgDn` | — | scroll the output up/down a full pane |
| `←` / `→` / `t` / `b` | move the cursor left/right (`t`/`b` type as ordinary characters) | jump straight to the top/bottom |
| `/` | — | open a filter prompt; `Enter` sets it (a case-insensitive substring over the whole transcript), an empty pattern clears it, `Esc` abandons the edit |
| `Ctrl-C` | abandon the half-typed line | — |

Piped stdin/stdout (a script, a test harness, `bajutsu repl < commands.txt`) falls back to a plain
line-at-a-time shell instead — every command above except `clear` behaves identically either way,
and `exit` / `quit` leave the shell in both (Ctrl-D also does, in the plain fallback only — curses
has no Ctrl-D/EOF signal to read).

### Attaching to a running app

`--attach` connects the shell to the target app on a booted Simulator, as the operator left it. [BE-0455](../roadmaps/BE-0455-repl-attach-running-app/BE-0455-repl-attach-running-app.md)
records the design. Without the flag, the shell starts by launching the app. That launch replaces a
running process with a fresh one. The operator loses the screen they reached and the logged-in state.
A debugger attached from Xcode detaches too. With `--attach`, the XCUITest runner drives the existing
process. The first `tree` prints the screen already in front. The app keeps its process id.

The attach start touches nothing device-wide:

- **No device prep.** The shell never erases, boots, or installs anything. It also skips the locale
  pin, the permission grants, and the deeplink. `--attach` turns `--erase` off by default.
  `--attach --erase` exits 2.
- **No readiness wait.** The app sits wherever the operator left it. The shell does not wait for the
  target's `subject.startWhen` screen.
- **No retry.** The runner starts once, with no recovery ladder. A retry or a repair would end the app
  or reboot the Simulator. A runner that does not come up exits 2 with its log tail.
- **No app teardown.** Leaving the shell stops the runner and leaves the app running.

Before the runner starts, the shell checks the device. Before it serves, the runner checks the app:

| Situation | Result |
|---|---|
| No Simulator is booted, or the named `--udid` is shut down | exit 2: attach never boots a device |
| The target's bundle id has a live process | the runner attaches to that process |
| The app is running, but in the background | exit 2 with the runner's log tail; bring the app to the front first |
| The app is installed but not running | the shell prints `<bundle id> was not running; launching it`. The runner launches the app with the target's launch env and arguments, without erase or install |
| The app is not installed | exit 2, naming the bundle id |

On every other route, `--attach` exits 2 before touching any device. Those routes are:

- the `playwright` and `adb` backends;
- the live route to an `appium` grid;
- a target with `runsOn.ios.kind: device`.

`--target` stays required. The bundle id and the id namespaces come from the target's config.

## `codegen`

Generates a **native test** from a scenario (AI-independent, structural mapping; see [codegen](codegen.md)):
**XCUITest** (Swift, iOS), **Playwright** (TypeScript, web), or **UI Automator** (Kotlin, Android).

```bash
bajutsu codegen <scenario.yaml> --target <name> [--emit xcuitest | playwright | uiautomator] [-o <out>] [--config ...]
```

| Option | Default | Description |
|---|---|---|
| `--emit` | `xcuitest` | output format: `xcuitest`, `playwright`, or `uiautomator` (others exit with code 2) |
| `-o, --out` | `-` | output file. `-` for stdout |

- Config's `subject.launch.env` goes into the generated test: `app.launchEnvironment` (XCUITest) or seeded
  `localStorage` (Playwright).
- `--emit playwright` requires a web target (`platform: web`, with `subject.url`); `--emit
  uiautomator` requires an Android target (`platform: android`, with `subject.id`); otherwise it exits
  with code 2.
- On file output: `wrote <N> scenario(s) -> <out>`.

## `approve`

Promotes a run's captured screenshots into `visual` **baselines**, the second half of the
visual-regression loop (run, review, approve, re-run). `approve` reads `manifest.json`, so it needs
**no Simulator** and runs headless in CI. It is the CLI twin of the WebUI's **Approve** button.

```bash
bajutsu approve [<run_dir>] --baselines <dir> [--scenario <id>] [--all] [--runs runs]
```

| Option | Default | Description |
|---|---|---|
| `<run_dir>` | latest under `runs/` | the run to approve from |
| `--baselines` | (required) | where to write the promoted baseline PNGs |
| `--scenario` | "" | only this scenario id (e.g. `00-home`, as in the run dir) |
| `--all` | off | also refresh baselines whose comparison already passed (default: only failing / missing) |
| `--runs` | `runs` | runs root, used when `<run_dir>` is omitted |

- Copies each visual check's captured `visual-actual.png` to `<dir>/<baseline>`. **Exits 0**
  when at least one baseline was promoted and **1** when there was nothing to approve.

## `serve`

A local web UI to **author, run, and explore**. It is a Tier-1 convenience and **not part of the CI
gate**. Five top-level tabs sit over the CLI, plus a **Settings** button
([BE-0555](../roadmaps/BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md)).
**Run** groups three modes. **Run** runs a scenario and shows its report
(`python -m bajutsu.run.internal ...`, the body of `bajutsu run`). **Record** authors a scenario from
a goal (`python -m bajutsu record ...`). **Crawl** explores the app and draws its screen map live
(`python -m bajutsu crawl ...`). **Insights** groups the dashboards, among them the aggregate
run-stats dashboard across the run history (`bajutsu stats`). **Evidence**, **Author**, and
**Trash** are the other tabs. The tabs run against the **active config**, which you open from
**Settings** under **Config**. The sources are the file browser, a Git repository, and an uploaded
`.zip` bundle (see "Open config" below). The [web UI guide](web-ui.md) covers each screen.
Each request queues a job. A `bajutsu worker` runs it, since the server runs none itself
(BE-0449). The server streams the job's output. It serves the produced `runs/<id>/` tree. The
report's relative asset links resolve against it, as does the crawl's `screenmap.json`. The server
binds `127.0.0.1`.

```bash
bajutsu serve [--port 8765] [--config bajutsu.config.yaml] [--root .] [--runs runs] [--baselines <dir>]
              [--host 127.0.0.1] [--token <t>] [--max-concurrent-runs 4] [--evidence-store <uri>]
```

### Authentication and security headers

- **`--token` (or `$BAJUTSU_SERVE_TOKEN`) enables authentication (BE-0051).** With a token set, every
  request must authenticate: API clients send `Authorization: Bearer <token>`; the browser exchanges
  the token once via `POST /api/login` (the UI prompts on a 401), which sets an HttpOnly, SameSite
  session cookie, so the token is never put in a URL. **Binding a non-loopback `--host` (e.g. `0.0.0.0`)
  requires a token**, so the server is never exposed unauthenticated (it exits otherwise). With no
  token the server is open, as before, which is safe only on loopback. Full multi-user auth (OAuth/RBAC) is
  out of scope here ([BE-0015](../roadmaps/BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md)).
- **Organization-scoped API keys (BE-0509).** On a deployment with a database, an admin issues a key
  for one organization with `POST /api/orgs/<slug>/keys`, lists them with `GET`, and revokes one with
  `DELETE /api/orgs/<slug>/keys/<id>`. A key opens only the routes on an allowlist, which names
  `POST /api/runs/import` alone today. See [API keys for a script](self-hosting.md#api-keys-for-a-script).
- **CSRF + security headers (BE-0051).** When a token is set, a state-changing POST whose `Origin`
  doesn't match the `Host` is rejected (defense-in-depth atop the `SameSite=Strict` session cookie);
  non-browser clients (no `Origin`) are unaffected. Every response carries `X-Content-Type-Options:
  nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: no-referrer`.

### Opening a config

- `--config` is **optional**. Omit it and open a `config.yml` from the UI's file browser (the
  **Open config** button in Settings → Config); the browser is confined to `--root` (default: the current directory).
  `--scenarios <dir>` is available as an override of the selected app's configured dir.
- **From a Git repository ([BE-0063](../roadmaps/BE-0063-git-config-source/BE-0063-git-config-source.md)).**
  `--config` also accepts a Git source (`github:owner/repo@ref:path`), and the "Open config" dialog
  has a **From a Git repository** field for the same spec: serve materializes the repo subtree at the
  ref into its cache, binds that config, and serves from the checkout root — so the config's relative
  `paths.scenarios` / `subject.path` / `subject.build` resolve against the fetched tree. This Git binding is the self-hosted payoff
  ([BE-0016](../roadmaps/BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting.md) Tier A):
  point serve at the team's test repository instead of hand-syncing files, and switch branches in the
  UI rather than redeploying. The file browser stays confined to `--root`; the checkout is a managed
  content-addressed cache, and a Git-sourced run confines the config's path fields to the checkout
  root ([BE-0063](../roadmaps/BE-0063-git-config-source/BE-0063-git-config-source.md)).
- `--baselines` sets the visual-regression baselines dir (default: a `baselines/` folder under
  the app's scenarios dir); runs launched from the UI use it, and the report's **Approve** button
  promotes the captured screenshot into it via `POST /api/approve`.
- In the **Run** mode, pick an app (its scenarios populate the dropdown), set backend / udid / erase / `disable
  alert-dismiss`, hit **Run**; the output streams live and the `report.html` embeds on completion.
- The **Crawl** mode picks an app, a pool of simulators (multi-select, like the Run mode — two or more
  crawl in parallel, sharing one screen map; [BE-0064](../roadmaps/BE-0064-parallel-crawl/BE-0064-parallel-crawl.md)),
  and a budget (max screens / steps), then `POST /api/crawl` spawns the crawl; the returned run id
  lets the UI poll `runs/<id>/screenmap.json` and draw the screen map as it grows (screens laid out
  in breadth-first layers, transitions as arrows). The **Stop** button aborts it, like the Run mode's.
- The **Stats** section of Insights renders the aggregate run-stats dashboard
  ([BE-0102](../roadmaps/BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md)). The dashboard shows the same
  read-only trend as `bajutsu stats`, live over the server's run history: pass-rate over time,
  slowest and flakiest scenarios, failure hotspots, and run volume. It reuses the same deterministic
  aggregator, reading each run's `manifest.json` from the artifact store (the run-id list comes from
  the system of record when a database is wired, org-scoped, else the artifact store), with no device, no
  AI, and no verdict. The server serves the dashboard at `GET /stats`, and the section's refresh button refreshes it.
- The **Flaky** section of Insights renders the ranked flaky-scenario surface
  ([BE-0220](../roadmaps/BE-0220-flaky-suggestion-and-cross-run-fix/BE-0220-flaky-suggestion-and-cross-run-fix.md)).
  The section shows the same read-only ranking as `bajutsu flakiness`, live over the server's run history: scenarios
  sorted flaky-first by verdict flip rate, each row linking to the representative passing and failing
  runs' evidence. When a database is wired it groups straight from the provenance stamp on each run
  row (org-scoped); otherwise it builds the same records from each run's `manifest.json`. Each row
  also names the device OS version its runs happened on, and rows are grouped per version
  ([BE-0358](../roadmaps/BE-0358-device-os-as-a-first-class-fact/BE-0358-device-os-as-a-first-class-fact.md)).
  The section needs no device and no AI, and renders no verdict. The server serves it at `GET /flakiness`, and the section's refresh
  button refreshes it.
- **Upload a bundle ([BE-0073](../roadmaps/BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload.md)).**
  The "Open config" dialog (Settings → Config) has a third source, **Upload a bundle**, that lets a browser user **bring
  their own suite** to a hosted `serve` with no file-system access to the host. Drop a `.zip` whose
  layout is just a working local checkout — a `bajutsu.config.yaml`, its `paths.scenarios` tree, and the
  built app binary the config's `subject.path` names (a `.app` dir, a zipped `.app`, or an `.ipa`).
  `serve` extracts it into a confined sandbox (a sibling of `runs/`, never `--root`) and **binds it
  as the active config**, exactly like the file-browser and Git sources — so the **Run / Record /
  Crawl** modes then run from the extracted tree (the config's relative `subject.path` / `paths.scenarios` /
  `paths.baselines` resolve against the bundle). Runs land in `serve`'s own store (`--runs-dir`), not the
  sandbox, so they stay in the [evidence library](web-ui.md#evidence--the-library-of-past-runs-and-crawls); the upload's file name and the zip's **sha256** are
  recorded into each run's `manifest.json` (`provenance`), so "what did this run execute?" stays
  answerable. Only one bundle is bound at a time — opening another config (any source) removes the
  sandbox. The bundle carries **no secrets**: `${secrets.*}` resolve from the `serve` host's
  environment as on any run ([BE-0032](../roadmaps/BE-0032-secret-variables/BE-0032-secret-variables.md)),
  and an uploaded config's `subject.build` command is **never** executed on the host (the bundle ships a
  prebuilt binary; DESIGN §1). Extraction is hardened against zip-slip (absolute / `..` / symlink
  entries are rejected) and zip-bombs (entry-count, total-uncompressed, and per-entry
  compression-ratio caps); every target's path fields are confined to the bundle at bind; and binding
  a config is an admin-role action behind the same token auth as every other request — bringing an
  arbitrary binary is only exposed on an authenticated, single-Mac `serve`.

### Composing a config from artifacts

- **Compose from artifacts ([BE-0268](../roadmaps/BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md)).**
  A combined bundle couples three pieces of very different change cadence — a large binary that
  changes every build, a small scenario tree that changes every edit, and a config that almost never
  changes — so re-shipping the whole zip for a one-line scenario fix pays for the unchanged binary
  again. The "Open config" dialog's fourth source, **Compose from artifacts**, splits the bundle
  into three **independently uploadable, content-addressed** parts — **Config**, **Scenarios** (a
  `.zip` of the scenario tree **or** a single `.yaml`, told apart by content and, for a single file,
  written into the config's `paths.scenarios` directory with its extension normalized to `.yaml`), and
  **Binary** (a zipped `.app`, an `.ipa`, or an Android `.apk`, extracted or written raw by the
  config's `subject.path` suffix) — each stored by the sha256 of
  its bytes (`POST /api/artifacts/{config,scenarios,binary}`). Because a part is addressed by its
  content, an **unchanged** part is skipped entirely: the browser hashes the file and asks
  `GET /api/artifacts/exists` before uploading, so the same binary never travels the wire twice.
  A reader with the editor role lists the binaries the org already stores through
  `GET /api/artifacts/binaries` (digest, size, and time, capped at 200; newest first from a local cache). The Run form
  offers that list, so an editor can name a stored binary in a run's job-scoped override.
  **Compose & load** (`POST /api/compose`) then assembles a chosen `(config, scenarios, binary)`
  **triple** into exactly the same confined tree a combined bundle produces — the **config is the
  sole layout authority**, naming via its own relative `paths.scenarios` / `subject.path` where each part lands —
  and binds it as the active config, so the **Run / Record / Crawl** modes run from it just as with
  a bundle. A config alone binds too ([BE-0552](../roadmaps/BE-0552-config-only-bind/BE-0552-config-only-bind.md)):
  the reply lists as `missing` each part the config names and no artifact fills, and a job that reads
  a missing part is **refused** with a `400` before it is queued (never a half-built tree). Swapping one leg and composing again runs a new **combination** (binary A
  vs. B against the same scenarios, or several scenario sets against one binary) with **no re-upload**
  of the shared parts. Each run's `manifest.json` records the triple's provenance as a `compositionId`
  plus one `<kind>Sha` per part, so "what did this run execute?" is answerable to the exact bytes of
  each piece. Every artifact upload and the compose step are admin-role actions behind the same token
  auth, with the same zip-slip / zip-bomb hardening as the combined bundle. (The three-drop-zone UI
  and this compose endpoint are BE-0268's UI slice; the split-vs-combined internal unification of the
  combined `POST /api/upload` is a separate follow-up.)
- The **AI provider for authoring** (Record and Crawl) is one global choice in **Settings → AI
  provider**: **Anthropic API** (`ANTHROPIC_API_KEY`), **Amazon Bedrock** (AWS credentials +
  `BAJUTSU_BEDROCK_MODEL`), the **Anthropic CLI** (`ant`, a browser-based OAuth/SSO sign-in on your
  Pro/Max/Console seat — BE-0163, with its own `/api/ant/login` route), or the **Claude Code CLI**
  (`claude-code`, billed on a Claude Code Pro/Max/Console seat — BE-0176; the panel holds its
  long-lived OAuth token write-once, for a headless host that can't run `claude setup-token`
  interactively — [configuration](configuration.md#ai-provider-ai-be-0047), BE-0215). `serve` applies
  it to spawned jobs via `BAJUTSU_AI_PROVIDER`, so there is no per-tab picker; every AI path
  (authoring, the alert guard, triage) uses the one provider.

### Editing and validating a scenario

- **Inline scenario validation in the editor ([BE-0138](../roadmaps/BE-0138-serve-lint/BE-0138-serve-lint.md)).**
  The Author tab's YAML editor validates **as you type**, not only on Save: a debounced `POST /api/lint`
  runs the same `bajutsu lint` checks and returns line-anchored diagnostics, shown as a gutter marker
  on each offending line and a clickable problems list (click a finding to jump to its line). YAML
  parse errors carry the exact line and column; schema/validation errors resolve to their line
  best-effort. With a target selected, the request carries that target. The server then adds the
  findings of `bajutsu lint --config --target` against the bound config, each on its line
  ([BE-0467](../roadmaps/BE-0467-environment-specific-settings/BE-0467-environment-specific-settings.md)).
  With no target selected, the editor's lint reports nothing new. The scenario JSON Schema (`GET /api/schema`, the same output `bajutsu schema` prints)
  also drives lightweight key completion (Ctrl/⌘+Space) and hover descriptions. The validation is deterministic and
  AI-free, so no device or model runs; Save keeps its own validation guard, so the inline layer only
  surfaces failures earlier.
- If the app's built binary (config `subject.path`) is missing, the app's `subject.build` command runs first
  (its output streams into the job log); a build failure aborts the run before it spawns. Set
  `targets.<name>.subject.build` to the shell command that produces `subject.path` (e.g. `make -C demos/showcase
  swiftui-build`) to build on demand from the UI without a manual build first. The build runs for an iOS
  or an Android target. The Run mode's **rebuild the app first** checkbox (`rebuild: true` on `POST /api/run`)
  runs the build even when the app exists; the request is refused with 400 when the target declares no
  `subject.build` the server may run, or when it also names a `binaryArtifact`.
- The [evidence library](web-ui.md#evidence--the-library-of-past-runs-and-crawls) lists past runs
  newest first, with a pass/fail dot and scenario summary. Click one to reopen its report.
  `GET /api/runs` backs it.
- The worker spawns the run subprocess. The subprocess inherits the worker's environment, with the
  venv `bin` prepended to `PATH`. It also gets the stored secrets the lease relays. A local job
  runs from its config's directory, so `bajutsu.config.yaml` resolves.
- **Input validation on `/api/run`.** The scenario must be an existing `*.yaml` **inside the
  selected app's scenarios dir** (no arbitrary host paths or `..` traversal), and `backend` / `udid`
  must be known tokens, not free text — so a request can't run an arbitrary file or smuggle
  surprising argv. `backend` follows the same check as `run --backend`, and any other value is a 400.
  This hardening is the prerequisite for
  hosting `serve` beyond loopback
  ([BE-0015](../roadmaps/BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md) / [BE-0016](../roadmaps/BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting.md));
  it still binds `127.0.0.1` and has no auth, so don't expose it to an untrusted network yet.
- **Running on an Appium grid from `/api/run` (BE-0452).** The request takes an optional
  `environment: appium`, which routes the job to a worker whose worker capability file names an
  `appium` environment. Such a job requires `environment:appium` alone. Any other value is a 400.
- **Per-job artifact overrides on `/api/run` (BE-0431).** Hosted, `POST /api/run` takes two
  more fields. `binaryArtifact` and `scenariosArtifact` each hold the sha256 of an artifact stored
  for the org. One job installs that binary at its target's `subject.path`. The same job runs against
  that scenarios zip. The org's active config keeps its binding. The run's `manifest.json` records
  each overridden sha256 under `provenance`. A server with no job queue refuses both fields. See
  [self-hosting](self-hosting.md#per-job-artifact-overrides-for-a-ci-run-be-0431).

### Run limits, evidence, and hosting

- **`--max-concurrent-runs` (default 4)** caps how many run/record jobs may run at once so one
  caller can't monopolize the scarce device (BE-0051); dispatch over the cap returns **429**. Set
  `0` for unlimited.
- **`--evidence-store <uri>` (or `$BAJUTSU_EVIDENCE_STORE`) uploads each run's evidence
  ([BE-0110](../roadmaps/BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md)).** Point it at
  `s3://bucket/prefix` or `gs://bucket/prefix` and every completed run's tree is uploaded there,
  keyed `<prefix><evidence_prefix><runId>/…` so the path selects the cloud lifecycle policy. Unlike
  the standalone `run --evidence-store` (which uploads directly with the runner's own credentials),
  **`serve` holds the credentials and never hands them to a worker**: the control plane signs a
  presigned PUT URL per file, and the worker uploads over plain HTTP with no cloud SDK or credentials
  of its own. A caller picks the per-run path by passing `evidence_prefix` in the `POST /api/run`
  body (validated as a safe relative segment); the server prepends its own bucket + base prefix, so
  the run id is always in the key and runs never collide. Upload runs after the verdict, so a failure
  only warns. Needs the `s3` or `gcs` extra **on the server** (the worker needs neither). See
  [self-hosting](self-hosting.md) for the topology.
- **`POST /api/runs/import` takes a run that finished elsewhere.** The route needs the `editor` role.
  An `editor` API key reaches it, so a script can import into a server with OAuth. The route accepts
  a zip of one run, which `scripts/upload_run.py` builds and sends
  ([BE-0510](../roadmaps/BE-0510-serve-run-import/BE-0510-serve-run-import.md)).
  [Self-hosting](self-hosting.md#importing-a-finished-run) covers the checks and the answers.
- **Every job runs on a worker (BE-0449).** `serve` queues every kind of job for a
  `bajutsu worker`. The `serve` process runs none of them. A queued job waits for a worker. With
  no live worker able to take it, the job carries a notice that no worker is available. `make serve` starts a worker beside the server. A bare
  `bajutsu serve` needs `bajutsu worker` beside it. The lease hands the worker the stored secrets
  of the job's org. On one machine, with no `BAJUTSU_SERVER_STORE`, a server needs no environment
  variables. It keeps a
  SQLite queue at `.bajutsu/queue.db` beside the runs directory. It generates a key there with mode
  `0600` for signed URLs. It also generates one for stored secrets, unless you provide
  `BAJUTSU_SECRETS_KEY`. Its artifact store reads the default org's runs straight from the runs
  tree, over URLs the server signs. Every other object goes to `.bajutsu/objects/`. At startup it
  indexes the runs already under `runs/` into its history. An admin's `POST /api/runs/rescan` picks
  up later ones. `BAJUTSU_DATABASE_URL`, `BAJUTSU_SECRETS_KEY`, `BAJUTSU_SERVER_STORE`, and
  `BAJUTSU_HOSTED` override those defaults. A server with no bucket uses the FastAPI
  transport, as `--asgi` does, and needs a fixed `--port`. A server with a bucket must also set
  `BAJUTSU_DATABASE_URL`. Without it, the server would have no queue and refuses to start. See
  [self-hosting → The server backend on one machine](self-hosting.md#the-server-backend-on-one-machine-be-0449).
- **`--backend` (deprecated).** The flag once chose between two backends. The `local` backend ran
  jobs in the `serve` process, and the `server` backend queued them. Both values now start the
  same server. `serve` accepts either value, prints a warning, and ignores it. An unknown value
  still stops the start with a usage error. The next release removes the flag, so drop it from
  your command lines.
- **Hosting flags (advanced).** `--emit-launchagent` prints a launchd plist. The plist runs `serve`
  as a token-authenticated LaunchAgent on a single Mac, as [self-hosting](self-hosting.md) covers.
- **Removed command-execution flags.** `serve` no longer decides whether a config's commands run.
  The worker that runs a job decides, through the `commandExecution` block of its `worker.yaml`.
  [Self-hosting](self-hosting.md#which-config-commands-a-worker-runs-be-0492) covers the block, and
  [BE-0492](../roadmaps/BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md)
  records the change. Four inputs went away with that move:
  - `--upload-exec` and `$BAJUTSU_UPLOAD_EXEC`. The pair governed the commands an uploaded bundle
    declares. Set `commandExecution.uploaded` on each worker instead.
  - `--allow-remote-build` and `$BAJUTSU_ALLOW_REMOTE_BUILD`. The pair allowed host builds for a Git
    config bound through the Web UI. Set `remote: allow` on each worker instead.

  `serve` refuses to start when it gets any of the four, and the message names the
  `commandExecution` block. The `--upload-exec` option of `run`, `record`, and `crawl` went away
  too.

## `mcp`

Starts a **Model Context Protocol (MCP) server** so an agent (Claude Desktop or Claude Code) can run
scenarios and read run evidence. Needs the optional `bajutsu[mcp]` extra (`fastmcp`).

```bash
bajutsu mcp [--config bajutsu.config.yaml] [--runs runs] [--transport stdio] [--worker-config <worker.yaml>]
```

| Option | Default | Description |
|---|---|---|
| `--config` | `bajutsu.config.yaml` | config the tools resolve targets against |
| `--runs` | `runs` | the runs dir exposed as resources |
| `--transport` | `stdio` | `stdio` (a local agent) or `sse` (HTTP) |
| `--worker-config` | the shipped default | the worker capability file the tools run under, as in [`run`](#run); an `appium` file sends `bajutsu_run` and `bajutsu_doctor` for a target of the grid's platform to the grid |

- **Tools**: `bajutsu_run` (deterministic run) and `bajutsu_doctor` (convention score). Both mirror
  the CLI, and no AI enters the verdict.
- **Resources**: a finished run's `manifest.json` / `report.html` / `junit.xml` and any nested
  artifact (`bajutsu://runs/<id>/…`), plus `runs/latest`.

## `worker`

Polls the control plane (`bajutsu serve`) for queued jobs and runs them. A worker is the half of
every deployment that runs jobs, on one machine as on the hosted server backend
([BE-0015](../roadmaps/BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md);
[self-hosting](self-hosting.md)). It leases a job from `/api/worker/lease` over plain HTTP (**no
Redis or RQ**, BE-0106), runs it with the unchanged `run_job`, and posts the result back to
`/api/worker/result`. It holds **no cloud credentials**: every object-store access, whether downloading
baselines before a run or uploading the run tree after, goes through presigned URLs the control
plane signs (BE-0160), so the worker needs only an HTTP client.

A lease with nothing to run answers `204`. A worker whose `maxJobConcurrency` is above 1 — a
device-cloud worker, a Device Farm one included — sends its free slots as `maxJobs`, from 1 to 100,
and the response is then a list; a one-slot worker sends no `maxJobs` and gets one body. The oldest
job the worker can serve may belong to a `run-set` group. The list then adds that group's next jobs,
within the server's concurrency caps. The slots can thus share the group's uploads.

A `run-set` job carries a run intent instead of a command
([BE-0484](../roadmaps/BE-0484-job-group-lease/BE-0484-job-group-lease.md)). The worker that
leases it turns the intent into its own run. A local worker runs a `bajutsu run` command. A Device
Farm worker submits its provider's batch.

A local `bajutsu serve` needs a worker as well, since it queues every run (BE-0449). `make serve`
starts one. The lease response hands a worker two more fields:

- `secret_env` holds the stored secrets of the leased job's org. Those are the AI key and each
  `${secrets.X}` value a user set in the UI. The server reads them at lease time and never stores
  them in the queue. The worker lays them over the run's environment, never its argv. A lease taken
  with the shared token receives them, as does a lease on a loopback start with no token. A
  browser login gets none.
- The spec's `cwd` names the bound config's directory, for a job that ships no files of its own.
  A run on a local start is such a job: it names its config, scenario, runs, and baselines by path.
  The worker builds and runs the job from that directory. The config's relative `subject.path` and
  `subject.build` then resolve as in the server's process. A worker on another machine lacks the
  directory, so it fails the job with a message saying the job needs a worker on the server's
  machine.

A SIGINT or SIGTERM stops the worker the way a cancel from the server does. The worker cancels its
leased job; a run gets its grace window to write its report. The worker then posts the cancelled
result and exits with 128 plus the signal number. The queue then records the job as cancelled and does not run it again. A second SIGINT ends
the job's process group at once, as with `--once`.

A device-cloud worker whose `maxJobConcurrency` is above one handles a stop signal differently
(BE-0448). It stops leasing, cancels nothing, and posts nothing. Each lease in flight lapses, and a
restarted worker resumes the run. A second SIGINT exits without waiting for the slots.
The Device Farm page says what happens to each run ([restart and lease loss](devicefarm.md#restart-and-lease-loss)).

```bash
bajutsu worker [--server-url <url>] [--token <t>] [--platform ios] [--capabilities <tokens>]
               [--poll-interval 2.0] [--heartbeat-interval 30.0] [--worker-id <id>]
               [--worker-config <worker.yaml>] [--workdir <dir>]
               [--machine-id <id> | --server-state-dir <dir>]
bajutsu worker --once <spec.json> [--worker-config <worker.yaml>]
```

| Option | Default | Description |
|---|---|---|
| `--once` | off | execute the one job spec in this JSON file on this machine, with no server, and exit with the job's exit code; see below |
| `--server-url` | `$BAJUTSU_SERVER_URL` or `http://localhost:8765` | the control plane's URL |
| `--token` | "" | operator token for auth (the control plane's `--token` / `$BAJUTSU_SERVE_TOKEN`) |
| `--platform` | `ios` | comma list of backends this worker can drive (`ios` / `web` / `android`) — the axis the control plane routes jobs on. A local worker exits at startup, naming the driver, when its worker capability file omits a listed platform's driver or its host cannot run that driver, so `--platform ios` stops a Linux worker ([BE-0450](../roadmaps/BE-0450-worker-capability/BE-0450-worker-capability.md)). A device-cloud or `appium` worker takes none |
| `--capabilities` | "" (also `$BAJUTSU_WORKER_CAPABILITIES`) | **deprecated** ([BE-0450](../roadmaps/BE-0450-worker-capability/BE-0450-worker-capability.md)): extra capability tokens to advertise beyond the platform, the host, and the Simulator inventory (for example `ios18,ipad`). Still honored for this release, with a one-time notice, and removed in the next; the inventory and the worker capability file now supply these tokens. A token with the reserved `environment:`, `host:`, `machine:`, `device:`, `cap:`, `setting:`, `job:`, `platform:`, `kind:`, `route:`, `runner:`, `build:`, `command-execution:`, `named-execution:`, or `named-command:` prefix stops the worker at startup |
| `--poll-interval` | `2.0` | seconds between lease attempts while idle |
| `--heartbeat-interval` | `30.0` | seconds between lease heartbeats during a run (kept under the control plane's lease timeout, so a long run is never mistaken for a dead worker and reclaimed) |
| `--worker-id` | "" (auto) | worker identifier |
| `--machine-id` | "" (also `$BAJUTSU_WORKER_MACHINE_ID`) | the server machine's identity, from its `.bajutsu/machine-id`. The worker advertises it as `machine:<id>` and so takes the jobs that name files by their paths on the server's machine: a local start's `run`, `triage`, `record`, and `crawl` ([self-hosting](self-hosting.md#the-server-backend-on-one-machine-be-0449)). Give it to a worker that sees those paths. A device-cloud worker takes none |
| `--server-state-dir` | none | the server's state directory (`.bajutsu` beside its runs directory) to read `--machine-id` from, for a worker on the server's own machine; `make serve` passes it. The worker exits at startup when the directory holds no identity yet. Give this flag or `--machine-id`, not both. This flag wins over `$BAJUTSU_WORKER_MACHINE_ID`, which stands in for `--machine-id` alone |
| `--workdir` | a new temporary directory | where leased jobs run: their materials, fetched bundles, and run trees before upload. The default directory is removed when the worker stops, so a worker started inside a project never writes into it |
| `--worker-config` | the shipped default | the worker capability file this worker runs under ([BE-0450](../roadmaps/BE-0450-worker-capability/BE-0450-worker-capability.md); see [drivers](drivers.md#worker-capability-check-be-0450)). The worker validates it at startup and exits before leasing anything when the file does not load. A file whose `environment` names a device cloud makes the worker register that provider and advertise `environment:<name>` ([Device Farm](devicefarm.md)). A `leased` file borrows devices for each job from a [lease broker](self-hosting.md#borrowing-devices-from-a-lease-broker-be-0511). Such a worker takes no `--platform` and advertises the file's `platforms`. An `appium` file makes the worker advertise `environment:appium` and take no `--platform`; it runs each job as a local `bajutsu run` that drives the grid ([BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)). Every worker also advertises `job:run-intent`, which says it can run a `run-set` job ([BE-0484](../roadmaps/BE-0484-job-group-lease/BE-0484-job-group-lease.md)). The worker passes the file's absolute path to every `bajutsu run` it spawns, so each leased run is checked against the same file; the server never reads it |

`--once` executes one job spec without a server
([BE-0449](../roadmaps/BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md)). The spec has
the shape the queue stores: a `cmd` list, plus the optional fields a queued job carries. The worker
validates `--worker-config` first and, as it does for a leased job, passes the file's absolute path
to the run it spawns. The job then runs through the same code as a leased job, with these
differences:

- The child process inherits the terminal's standard input, output, and error.
- The worker downloads and uploads nothing, so the run tree stays where the run wrote it.
- The worker reads the run id from the run tree, not from the `PASS|FAIL` line.
- A SIGINT, a SIGTERM, or a SIGHUP cancels the job as a heartbeat cancel does. The exit code is
  then 128 plus the signal number.

`--once` refuses some specs before it runs anything, and exits 2:

- a spec that names an uploaded bundle or artifact overrides, or asks for visual baselines
  (`materialize_baselines`), since those arrive by signed URL and a one-shot job has no server to
  sign one; point `--baselines` at a directory on disk instead
- a spec the `--worker-config` environment does not run: a Device Farm batch spec under a `local` or
  `appium` file, or a plain run spec under a device-cloud file
- a `udids` that is not a list of strings, or `materials` that do not map paths to strings
- a `cmd` that names a run in neither form a worker recognises (`python -m bajutsu.run.internal …`
  or the older `python -m bajutsu run …`)
- `materials` whose path is absolute, contains `..`, or leaves the current directory through a
  symbolic link
- `materials` that would overwrite a different file in the current directory
- any spec on Windows, since the signal relay and the liveness pipe need macOS or Linux

The worker writes a spec's `materials` (the scenario and config a server ships) into the current
directory, as a leased worker writes them into its workspace. A file with the same content is
reused. A file with different content is the caller's own, so `--once` refuses rather than
overwrite it. Run such a spec from an empty directory.

Only a `run` spec notices a `worker --once` that dies without a signal it can catch: a `kill -9` of
the worker leaves a `record`, `crawl`, or `triage` child running until it ends on its own.

Submitting a Device Farm job without a server arrives with
[BE-0448](../roadmaps/BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md).
The other options configure the polling worker, and `--once` ignores them.

## `lint`

Validates a scenario file against the grammar **without running it**, with the same strict validation
that `run` applies at load. The command exits 0 if the file is valid and non-zero with the error otherwise.

```bash
bajutsu lint <scenario.yaml>
bajutsu lint <scenario.yaml> --config <bajutsu.config.yaml> --target <name>
```

With `--config`, the lint also checks the scenario against the targets it would run on, the checks
`run` makes before it leases a device ([BE-0467](../roadmaps/BE-0467-environment-specific-settings/BE-0467-environment-specific-settings.md)). It resolves the targets the way `run`
does. The lint checks a scenario that declares its own `targets` against each of them. It checks a
scenario that declares none against `--target`. Each target gets three checks on the expanded
scenario:

- **Step check.** Each step routed to the target needs a capability the target's route has, as in
  the run's capability preflight.
- **Settings check.** Each setting the scenario puts in effect must be one the route can apply,
  unless the target declares it under `runsOn.ignoredSettings`
  ([configuration](configuration.md#environment-specific-settings-runsonignoredsettings-be-0467)).
- **Precondition check.** Each `preconditions` field must exist on a platform the scenario drives.

Each finding names the file, the line, the scenario, and the target. A step that a component
produced reports the line of the `use:` that pulled the component in. The checks need no device:
the actuator is the first implemented one the target's backend names.

| Exit code | Meaning |
|---|---|
| 0 | No finding |
| 1 | A schema error or a finding |
| 2 | The checks cannot run as asked: a missing config, an unknown target, a scenario with no `targets` and no `--target`, or `--target` without `--config` |

Without `--config`, the lint reads no config and behaves as it did before.

## `schema`

Prints the scenario **JSON Schema** to stdout, for editor integration (autocomplete and inline
validation). The command takes no options.

```bash
bajutsu schema > bajutsu.schema.json
```

## `config schema`

Prints the **JSON Schema** of `bajutsu.config.yaml` to stdout, for editor integration. The command takes no options.

```bash
bajutsu config schema > bajutsu.config.schema.json
```

The command generates the schema from the config models and the platform registry. Each target
is a `oneOf` with one branch per registered platform, and `platform` is its discriminator. An
editor that reads the schema completes the keys of the platform written in each group. Under
`defaults.platforms`, the same platforms list every field as optional. Each target completes what a
default leaves out.

The schema checks a target as written, before `defaults` merges into it. A default may supply
any group, so every group is optional in the schema. A target that names its `platform` alone
passes the schema. The loader still refuses that target when no default supplies `subject.id`.

## `skill install`

Copies Bajutsu's scenario-authoring skill into a project, for Claude Code to use
([BE-0330](../roadmaps/BE-0330-scenario-authoring-skill/BE-0330-scenario-authoring-skill.md)).
The skill drafts a `targets.<name>` entry and the first scenarios from the project's own source. The
command itself copies files and calls no model.

```bash
bajutsu skill install [--dest .claude/skills/bajutsu-scenario-author] [--force]
```

- The source is the installed `bajutsu` package, so the copy matches the version the project runs.
  The skill holds a playbook, `SKILL.md`, and verbatim copies of five pages: [scenarios](scenarios.md),
  [DSL grammar](dsl-grammar.md), [configuration](configuration.md), [selectors](selectors.md), and
  the [glossary](glossary.md).
- `--dest` names the skill directory. The default is `.claude/skills/bajutsu-scenario-author`
  under the working directory.
- Each install leaves a marker file, `.bajutsu-skill-install`, in the directory. A later install
  replaces a directory that carries the marker. A re-run after an upgrade of `bajutsu` thus
  refreshes the skill.
- Any other existing path makes the command **exit 1** and stay untouched. `--force` replaces that
  path anyway.

The skill checks every draft with four commands before it reports the draft ready. None of the four
changes a file:

1. `lint`
2. `audit`
3. `trace --explain`
4. `doctor --scenario --capabilities-only`

None of the four needs a device or a model. The skill's verdict stops at "well-formed". A `doctor` probe or a `run` against
the running app stays the step that decides pass or fail.

## `runner`

Builds the generic XCUITest runner.

Its one subcommand today, `build --device`, signs the runner for a real iPhone or iPad. The signing
comes from the per-user signing file, and the build lands in a cache. A target with
`runsOn.ios.kind: device` and no `driver.runner.testRunner` then resolves to that cache. The build is an
authoring step on macOS with Xcode, and never runs inside `bajutsu run`.
[iOS on a real device](ios-device-cloud.md#the-signed-device-runner) covers the signing file, the
cache key, and the errors a run reports.

```bash
bajutsu runner build --device [--signing PATH] [--out DIR] [--force]
```

| Option | Meaning |
|---|---|
| `--device` | Build the signed device runner. Required today; the flag leaves room for the Simulator build later. |
| `--signing PATH` | The signing file. Defaults to `BAJUTSU_SIGNING_FILE`, then `~/.config/bajutsu/signing.yaml` (honoring `XDG_CONFIG_HOME`). |
| `--out DIR` | Also copy the whole `Products` directory to `DIR`, for packaging (the Device Farm route). `DIR` must be empty or absent. |
| `--force` | Rebuild even when a matching build is cached. |

A successful build prints the path of the cached runner, with exit status zero. Omitting `--device` exits with
status 2. Any other outcome exits with status 1 and names the cause. The cause is a missing prerequisite, an error in the
signing file, or a build error.

## `bundle`

Zips a config's directory into a **project bundle**. The command prints the zip's sha256 digest.
A continuous integration (CI) pipeline uploads the bundle to `serve` and names it per run
(BE-0530). The command runs on the pipeline's machine. It talks to no server and needs no device
and no AI.

```bash
bajutsu bundle bajutsu.config.yaml --out bundle.zip [--no-app]
```

| Option | Meaning |
|---|---|
| `CONFIG` | The config file. The bundle packs this file's directory. |
| `--out PATH` | Where to write the zip. Required. |
| `--no-app` | Leave out each target's `subject.path`. Send the app as `binaryArtifact` instead. |

The same tree yields the same bytes, and so the same sha256, whatever the files' times and any mode
bit but the executable one.
A pipeline can then probe `GET /api/artifacts/exists?kind=bundle` before it uploads. The command
writes the archive by these rules:

| Property | Rule |
|---|---|
| Entries | Every file under the config's directory, in sorted path order |
| Left out | Symlinks and paths such as `.git`, `.venv`, and `.env` |
| Timestamps | One fixed value for every entry |
| Modes | 0644, or 0755 for an executable file |
| Compression | Deflate at one fixed level |
| Config | At the root as `bajutsu.config.yaml`, whatever the source file is called |

Exit status 2 means the command could not bundle the config. A path field that leaves the config's
directory is one cause, and the message names the target. A path field under a directory the bundle
leaves out, such as `tmp` or `node_modules`, is another, since the bundle would arrive without it.
`--no-app` exempts `subject.path`, which the bundle leaves out anyway. A missing or unreadable config
is a third.
The
[self-hosting guide](self-hosting.md#running-a-ci-verdict-off-a-project-bundle-be-0530) shows the
upload and the run request.

## Environment variables (.env)

`_bootstrap` (`@app.callback`) loads `.env` before every command (implementation: `bajutsu/dotenv.py`).

- The format is `KEY=VALUE`. The loader handles `#` comments, blank lines, an `export ` prefix, and quotes.
- **Never overrides an existing environment variable** (a real value always wins). `.env` is a
  fallback.
- The path defaults to `.env`, changeable via `BAJUTSU_DOTENV`. It is `.gitignore`d.
- Main use: `ANTHROPIC_API_KEY` (for `record`, `crawl`, and the alert guard, which runs by default).
- AI provider (BE-0053): set `BAJUTSU_AI_PROVIDER=bedrock` to reach Claude through **Amazon Bedrock**
  instead of the Anthropic API — authenticated by the standard AWS credential chain (env vars /
  shared profile / instance or role), so **no `ANTHROPIC_API_KEY`** is needed on that path. Set
  `BAJUTSU_BEDROCK_MODEL` to a provider-prefixed model id (e.g. `global.anthropic.claude-opus-4-6-v1`;
  the bare Anthropic id is not a valid Bedrock id) and `AWS_REGION` for the region. Anthropic is the
  default. The same selection drives `record`, `crawl`, `triage`, and the alert guard.
- Anthropic CLI (BE-0163): set `BAJUTSU_AI_PROVIDER=ant` (or `ai.provider: ant`) to reach Claude
  through the official `ant` CLI — run `ant auth login` (a browser-based OAuth/SSO sign-in) so a
  Claude Pro/Max/Console seat is billed instead of an API key; `ANTHROPIC_PROFILE` selects a named CLI
  profile. **No `ANTHROPIC_API_KEY`** is needed, and every AI path keeps full vision.
- `BAJUTSU_SIGNING_FILE` (BE-0456): the per-user signing file for the device runner, read by
  [`runner build --device`](#runner) and by a run on a real device.

```bash
# .env — Anthropic (default)
ANTHROPIC_API_KEY=sk-ant-...

# .env — Amazon Bedrock instead (authenticated by your AWS credentials)
BAJUTSU_AI_PROVIDER=bedrock
BAJUTSU_BEDROCK_MODEL=global.anthropic.claude-opus-4-6-v1
AWS_REGION=us-east-1

# .env — Anthropic CLI instead (no API key; run `ant auth login` first)
BAJUTSU_AI_PROVIDER=ant
# ANTHROPIC_PROFILE=work   # optional: select a named ant CLI profile
```

## Run diagnostics (`BAJUTSU_LOG_LEVEL`)

`BAJUTSU_LOG_LEVEL` sets how much a run says about itself. It defaults to `WARNING`, which is what a
run printed before the knob existed, so turning diagnostics on is always deliberate.

```bash
BAJUTSU_LOG_LEVEL=DEBUG uv run bajutsu run --scenario …
```

Reach for `DEBUG` when a step fails and the assertion message does not explain why: the timing
failures, where the question is not what the assertion said but which tree the actuator resolved
against. On the adb backend, debug records each read and its device event mark, when the read-lag
barrier opened and what closed it, how the tree settled, the frame each selector resolved to, and
whether a gesture went to the device or fell back to injecting a coordinate. Read together, those
lines say where a tap actually landed and whether the screen underneath it had caught up.

Two of them are warnings rather than debug, because each means an actuator is about to resolve
against a screen the driver could not vouch for: the read-lag barrier spending its whole budget, and
the settle poll falling through its deadline while the tree was still changing. Both name the
evidence they acted on, so a lane failure can be diagnosed from its log rather than re-run.

`serve` is the exception: it reads the same variable to set its own operational log level and owns a
secret-redacting sink on the root logger (BE-0055), so the CLI leaves its logging alone rather than
adding a second, unredacted one beside it.

Implementation: [`bajutsu/common/diagnostics.py`](../bajutsu/common/diagnostics.py). The Android e2e lane leaves it
at `WARNING` — a line per read lengthens the lane — and exposes `E2E_LOG_LEVEL` to raise it for one
run: `make -C demos/showcase/android e2e E2E_LOG_LEVEL=DEBUG`.
