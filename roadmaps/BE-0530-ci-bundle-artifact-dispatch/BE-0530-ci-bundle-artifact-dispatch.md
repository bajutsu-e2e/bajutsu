**English** · [日本語](BE-0530-ci-bundle-artifact-dispatch-ja.md)

# BE-0530 — Run a CI dispatch from an uploaded project bundle named per request

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0530](BE-0530-ci-bundle-artifact-dispatch.md) |
| Author | [@paihu](https://github.com/paihu) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0530") |
| Implementing PR | [#2667](https://github.com/bajutsu-e2e/bajutsu/pull/2667) |
| Topic | Configuration sourcing |
| Related | [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md), [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md), [BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload.md), [BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage.md), [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md), [BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory.md), [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md), [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md), [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) |
<!-- /BE-METADATA -->

## Introduction

A continuous integration (CI) pipeline reaches a hosted `bajutsu serve` as a **machine identity**.
The pipeline trades a GitHub Actions OpenID Connect token for a serve login ([BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md)). That login
acts as one org. It can upload artifacts and dispatch runs. It cannot bind a config.
`POST /api/config`, `POST /api/upload`, and `POST /api/compose` all stay off its allowlist.

This item lets the pipeline bring its own project. A new artifact kind, `bundle`, stores a project
zip and binds nothing. The zip holds the config and its scenario tree. It also holds every file
the config refers to inside its directory. A new command, `bajutsu bundle`, writes that zip. Given the same Bajutsu
and Python, the same tree always yields the same sha256. A new request field, `bundleArtifact`, names a stored bundle by sha256. `POST /api/run` and
`POST /api/run-set` both accept it. Such a request runs against the named bundle in place of any
binding. The `binaryArtifact` override ([BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md)) can swap the app binary on top, on `run-set` too.

The result is a CI verdict that depends on the commit alone. The config, the scenarios, and the app
all come from what the pipeline uploaded. What the org or the deployment has bound plays no part.

## Motivation

### A machine identity reads the deployment's fallback, which a multi-org deployment leaves empty

A machine identity resolves its config through `binding_for(None, org)`. [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) chose that on
purpose. A slot per login would cost a Git or bundle fetch per token exchange. It would also evict
members' slots from a map that `MAX_SESSION_BINDINGS` bounds. The call with `None` reads the
deployment's fallback binding instead. That binding holds the config that `serve` started with.

A multi-org deployment gives each org its own config, so its operator starts `serve` with no
`--config`. The fallback then holds nothing. Every `POST /api/run` and `POST /api/run-set` from
a pipeline answers `open a config first` (400). Such a deployment cannot run a CI verdict at all.

### The ways around it each cost a member or a concurrent pipeline

[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) already names why a pipeline must not compose before it dispatches. `POST /api/compose`
rebinds the org's active config. It also writes the org's remembered configuration ([BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory.md)), which a
member's next login inherits. Two pipelines of one org also race for one binding. One job then runs
what the other asked for. [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) answered with a per-job reference named at dispatch. It left that
field to a later item. This item specifies it as a bundle reference, in place of the triple that
[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) sketched.

A shared-token bind has the same flaw at a wider scope. It replaces the fallback that every caller
without a login reads, in every org.

### The per-leg overrides cannot carry a project

[BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md) overrides two legs per job, the binary and the scenario tree. A pipeline that also changes
its config has no third leg. A three-leg triple would still fall short:

- An override zip lands in the target's scenarios directory alone. A fixture or a component that the
  config keeps in another directory never reaches the worker.
- The override tree holds a `bajutsu.config.yaml` and the scenarios directory, and nothing else. A
  config path that refers outside the scenarios directory resolves to nothing.
- Three separately uploaded legs need a coherence check across them. A bundle is coherent because
  the pipeline zipped one checkout.

`run-set` also refuses both overrides today, in `_run_set_refusal`. Issue
[#2639](https://github.com/bajutsu-e2e/bajutsu/issues/2639) asks to lift that refusal.

An uploaded bundle ([BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload.md)) already carries the whole tree. A worker already fetches one by sha256
([BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage.md)). What is missing is a way to name a bundle per request without binding it.

### Verifiable outcome

A GitHub Actions workflow targets a multi-org deployment that started with no `--config`. The
workflow uploads a bundle and a binary. It then posts `POST /api/run-set` with `bundleArtifact`
and `binaryArtifact`. The group runs, and each run's manifest records the bundle's sha256. Before
this item, the same request answers `open a config first`. After the run, the org's remembered
configuration and every member's binding stay unchanged. Suppose `--no-app` built the bundle from a
config directory without app source. A later commit that changes app code alone then uploads no new
bundle. The `exists` probe already answers true for its sha256.

## Detailed design

### Unit 1 — A store-only `bundle` artifact

`POST /api/artifacts/bundle` takes a raw zip body, like the other artifact kinds. Like them, it reads the org through
`org_for`, because `org_of` finds no user row for a pipeline.

The route reuses what `POST /api/upload` runs before its bind:

- The streaming size cap, `MAX_UPLOAD_BYTES`.
- `materialize_bundle`. It extracts the zip into the org-scoped, sha256-keyed cache and validates
  the tree.
- `_locate_config_or_heal`. It finds the bundle's `bajutsu.config.yaml`.
- The object-store write under `upload_store_key`. Every replica and every worker then resolves
  the same key.

The route stops there. It calls neither `state.bind_upload` nor `remember_org_config_source`. Its
response has the same shape as the other kinds, `{ok, kind, sha256, size}`.

`GET /api/artifacts/exists` accepts `kind=bundle` as a query. A pipeline can then skip an upload
that the store already holds. For that kind, it looks under `upload_store_key` and in the extraction
cache.

`POST /api/artifacts/bundle` joins the machine allowlist in `bajutsu/serve/gate.py`. It sits beside
the three kinds that [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) admitted. The probe is already on the list. The route also joins
`_ADMIN_PATHS` in `bajutsu/serve/authz.py`, as its three siblings do. Otherwise any signed-in
member, a viewer included, could store bundles.

### Unit 2 — `bundleArtifact` on `run` and `run-set`

A request that names `bundleArtifact` builds a request-local `ConfigBinding` from the stored
bundle. It resolves the bundle as `restore_uploaded_config` does. The extraction cache comes first,
then the object store. It skips the bind at the end. The request uses that binding in
place of `binding_for`. The job thus resolves its target, scenarios, and routing against the bundle.

| Question | Answer |
|---|---|
| Who may name a bundle | Any caller that may dispatch, a machine identity included |
| Which bundle a sha256 resolves to | The one stored under the caller's org; another org's identical upload never resolves |
| Unknown sha256 | 400, or 503 when the store cannot answer. The check has the three states of `artifact_presence`, keyed on `upload_store_key` |
| Path confinement | Every target's path fields are rebased into the bundle (`Effective.rebased`, [BE-0051](../BE-0051-serve-hardening-for-hosting/BE-0051-serve-hardening-for-hosting.md)) |
| Command trust | The job carries the `uploaded` config source, so the worker applies its command policy ([BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md)) |
| What the job carries | `Job.bundle` set to the bundle's `worker_ref`, as for a bound upload |
| Target outside the org | Refused by `_target_forbidden`. It and `ServeState.targets_for` read the request-local binding, whose `org` is the caller's. Through `binding_for`, each would read the empty fallback |

The two existing overrides combine with the bundle this way:

| Field with `bundleArtifact` | Effect |
|---|---|
| `binaryArtifact` | Allowed. The binary lands at the target's `appPath` in the bundle's tree, inside the override workspace that [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md) keys per bundle |
| An iOS or Android target, no `binaryArtifact`, and no file at `appPath` in the bundle | Refused (400). The target would have nothing to install. Nothing checks today that this file exists inside an uploaded bundle, so the check is new. A web target installs nothing and stays exempt |
| `scenariosArtifact` | Refused (400). The bundle already carries the scenario tree. Two sources for it would leave the run's provenance unclear |

On `run-set`, `_run_set_refusal` stops refusing `binaryArtifact` when the request also names a
bundle. Without a bundle, `run-set` keeps refusing both overrides. [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) left this
refusal in place until each override could map onto a Device Farm request. The worker needs no
change for that mapping. It already builds an override tree for a batch job. Since commit `4986e51b5`, it also keeps
an override job out of its group's upload sharing.

On `run-set`, the fan-out lists the bundle's scenarios directory, as for a bound upload. The
scenario scope reads the request-local binding for that, like the org check above. The bundle's
sha256 and any `binaryArtifact` sha256 join the group's request digest ([BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md)). A reused
`groupKey` with another bundle or another binary thus answers 409 Conflict. Each run's manifest records the sha256 in its provenance. Any
`binaryArtifact` digest sits beside it.

### Unit 3 — A `bajutsu bundle` command that writes a reproducible zip

A bundle's sha256 is the key that `exists` probes. The zip has to stay the same while its
content does. A plain `zip` of a checkout fails that test. The archive records each entry's
modification time, its mode, and extra fields. A GitHub Actions checkout sets every modification
time to the checkout's own time. `git archive` stamps the commit's time instead, so the bytes still
change with every commit.

Most of the zipper already exists. `build_package` walks a tree in sorted order, applies
`is_package_excluded`, and skips symlinks. `_store_config_dir` already writes a run-set's bundle
through it. It also puts the config at the root under the conventional name. What `build_package` lacks is
reproducibility: it stamps each file's own modification time and mode.

This unit makes `build_package` reproducible. It then adds a command on top of it. The
command, `bajutsu bundle <config> --out <zip>`, writes its archive by these rules:

| Property | Rule |
|---|---|
| Entries | The config's directory, walked and written in sorted path order |
| Left out | Symlinks, and every path that `is_package_excluded` skips, such as `.git`, `.venv`, and `.env` |
| Timestamps | One pinned value for every entry, as `zip_tree` already does for a run archive ([BE-0060](../BE-0060-run-report-zip-export/BE-0060-run-report-zip-export.md)) |
| Modes | 0644, or 0755 for a file with its executable bit set |
| Extra fields | None |
| Compression | Deflate at one fixed level |
| Config | Written at the bundle root as `bajutsu.config.yaml`, the name `_locate_config_or_heal` looks for, whatever the source file is called |
| Escaping paths | The command fails and names the field when a target's path field resolves outside the bundle. It reuses the confinement step of `_bundle_refusal`, which confines against a directory other than the source, as upload does |

With `--no-app`, the command leaves out each target's `appPath`. The bundle's sha256 then holds
across builds. The pipeline sends the app as `binaryArtifact` instead.

The bundle that `_store_config_dir` writes for a run-set gains a stable digest as a side effect.
`_app_digest` passes that digest on to `_compat_key` for the group. Two fan-outs over one unchanged tree can then
share the app upload while their jobs overlap.

The command prints the archive's sha256, so a pipeline can probe `exists` before it uploads. It
runs on the pipeline's machine and talks to no server. It needs no device and no AI.

### Unit 4 — Tests and documentation

The fast suite covers each seam without a network or a device:

- A stored bundle binds nothing and writes no remembered configuration.
- A run and a run-set dispatch against a bundle on a state with no fallback config.
- The request refuses an unknown digest and another org's digest.
- The request refuses a `scenariosArtifact` beside the bundle.
- The request refuses a bundle with no app file for an iOS or Android target and no `binaryArtifact`.
- The request digest changes with the bundle and with the binary. A worker builds the right tree for
  a bundle with a `binaryArtifact`.
- `bajutsu bundle` writes identical bytes for one tree, whatever the files' times and any mode bit but the executable one.
- `bajutsu bundle` leaves out the excluded paths, and each `appPath` under `--no-app`.
- `bajutsu bundle` fails on a path field that leaves the config's directory.
- The upload route refuses a viewer.

The documentation gains the field, the new artifact kind, the command, and a GitHub Actions example.
It lands in both languages, in these pages:

| Page | What it gains |
|---|---|
| `docs/self-hosting.md` | The CI dispatch guide, with the GitHub Actions example |
| `docs/devicefarm.md` | The field on `run-set` |
| `docs/architecture.md` | The artifact kind and the request-local binding |
| `docs/cli.md` | The `bajutsu bundle` command |

### Out of scope

| Not in this item | What stays as today |
|---|---|
| A default config for a machine identity | Without `bundleArtifact`, a machine identity still reads the deployment's fallback |
| Recursive scenario listing | A run-set still fans out the scenarios directly under the directory, as every scenario store does |
| A config-only override | A pipeline that changes the config uploads a bundle |
| Overrides on `run-set` without a bundle | `run-set` keeps refusing `binaryArtifact` and `scenariosArtifact` |

Two open issues ask for overrides on `run-set`. Issue
[#2639](https://github.com/bajutsu-e2e/bajutsu/issues/2639) asks for both fields. Issue
[#2646](https://github.com/bajutsu-e2e/bajutsu/issues/2646) asks for `scenariosArtifact` over a
Git-sourced config. For CI, a bundle with a `binaryArtifact` meets both needs. Both issues close
once this item ships.

## Alternatives considered

| Alternative | Why we did not take it |
|---|---|
| Give a machine identity a binding slot of its own | The slot still needs a bind before every dispatch. Two pipelines of one org would overwrite each other's slot between the bind and the dispatch. [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) found the same race for `POST /api/compose`. |
| Let a machine identity read the org's remembered configuration | The remembered configuration is whatever a member bound last. A member trying a branch config would silently change what CI runs. The pull request's own config would still never reach the run. |
| Add a `configArtifact` leg and compose a triple per request | An override lands in the scenarios directory alone. Fixtures and components outside it never reach the worker. Three legs also need a coherence check that one zipped checkout does not. |
| Open `POST /api/upload` to a machine identity | That route binds the bundle and writes the org's remembered configuration. That write is the member-facing effect this item exists to avoid. |
| Key a bundle by a digest of its extracted tree | Any zip of the same tree would then match. The cost is the chain that [BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage.md) set up, in which the zip's sha256 is the store key and the key a worker fetches. Every reader of that key would change. |
| Leave a reproducible zip to each pipeline | Each pipeline would rediscover the rules for modification times, modes, and entry order. A pipeline that got one wrong would upload a new bundle every run, with nothing to tell it why. |
| Require the binary inside the bundle | A build changes with every commit, while the config and scenarios rarely do. A separate `binaryArtifact` keeps the bundle's sha256 stable. The pipeline then uploads the bundle once and the binary per build. A bundle that carries its binary still works. |
| Accept both overrides on `run-set` over the bound config | Closed pull request [#2649](https://github.com/bajutsu-e2e/bajutsu/pull/2649) built that. A Git-sourced config then had to refuse `scenariosArtifact`, since the fan-out would ship the whole repository. The bound config also stays empty on a multi-org deployment. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — A `bundle` artifact kind that stores without binding. Its `exists` probe. The
      upload route on the machine allowlist.
- [x] Unit 2 — `bundleArtifact` on `POST /api/run` and `POST /api/run-set`. The request-local
      binding, the org check, the combination rules, and the request digest.
- [x] Unit 3 — `bajutsu bundle`, writing a reproducible zip, with `--no-app`.
- [x] Unit 4 — Tests for each seam. The `self-hosting`, `devicefarm`, `architecture`, and
      `cli` pages in both languages.

Log:

- [#2667](https://github.com/bajutsu-e2e/bajutsu/pull/2667) — Units 1–4 in one change. `POST /api/artifacts/bundle` stores a bundle unbound,
  and `exists?kind=bundle` probes it. `bundleArtifact` on `run` and `run-set` pins a
  request-local binding through `ServeState.pinned_binding`. Every reader of `binding_for` then
  sees the bundle, and nothing binds it. `build_package` became reproducible, and
  `bajutsu bundle` builds on it. Four deviations from the design follow today's code:
  - The design calls the app's config field `appPath`. [BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename.md) renamed it `subject.path`, and
    messages and docs use that name. `--no-app` keeps its name.
  - The app check accepts a directory, because a simulator `.app` is one.
  - A bundle's targets all belong to the org that stored it, as for a bound upload ([BE-0375](../BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management.md)). The
    org boundary is the store key, which another org's request never resolves.
  - A `run` whose target declares `subject.build` skips the app check, since the worker builds
    the app. A `run-set` keeps the check, because a device-cloud worker never builds.

## References

- [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) — the machine identity, its allowlist, and the per-job reference it left to a later item.
- [BE-0431](../BE-0431-job-scoped-artifact-override/BE-0431-job-scoped-artifact-override.md) — the per-job `binaryArtifact` / `scenariosArtifact` overrides this item builds on.
- [BE-0073](../BE-0073-serve-zip-bundle-upload/BE-0073-serve-zip-bundle-upload.md) and [BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage.md) — the uploaded bundle and its durable, sha256-keyed storage.
- [BE-0268](../BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md) — the composed triple that the Alternatives compare against.
- [BE-0393](../BE-0393-per-org-config-memory/BE-0393-per-org-config-memory.md) — per-login bindings and the org's remembered configuration.
- [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md) — the worker's command policy for an uploaded config.
- [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md) — groups, `groupKey`, and the request digest.
- [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) — the Device Farm worker dispatch, which left the `run-set` overrides refused.
- [`docs/self-hosting.md`](../../docs/guides/self-hosting/server.md) — the CI dispatch guide this item extends.
