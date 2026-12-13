**English** · [日本語](BE-0581-run-execution-attestation-ja.md)

# BE-0581 — Attested runs through executor keys, CI identity, and a step hash chain

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0581](BE-0581-run-execution-attestation.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0581") |
| Implementing PR | [#2933](https://github.com/bajutsu-e2e/bajutsu/pull/2933), [#2942](https://github.com/bajutsu-e2e/bajutsu/pull/2942), [#2946](https://github.com/bajutsu-e2e/bajutsu/pull/2946), [#2950](https://github.com/bajutsu-e2e/bajutsu/pull/2950), [#2955](https://github.com/bajutsu-e2e/bajutsu/pull/2955) |
| Topic | Security hardening |
<!-- /BE-METADATA -->

## Introduction

A signed run export proves who vouches for the run. It does not prove the run happened.
[BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md) lets an API key
sign a run's manifest and files, so serve can tell a forged executor claim from a real one. The
signer still decides what to sign. Any holder of an org key can sign evidence for a run that never
executed.

This item narrows the trust from "any key holder in the org" to "a registered execution
environment". It also lets serve detect a run cut short while it ran. It builds on [BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md) and
starts after that item lands. It adds three mechanisms.

- An executor-held key. The worker or CI runner that executed the run signs the manifest with a key
  the org registered only for that environment.
- A CI OIDC attestation. Serve binds the run to the verified job that uploaded it, and grants the
  `bound` mark only to workflows the org registered.
- A step hash chain. Each step record carries a hash that covers the record before it. The runner
  reports each hash to serve while the run executes, so serve holds a head the signer cannot rewrite
  afterward.

None of this proves a run to someone who owns the environment and lies. It moves the trust to a
place the org can name, audit, and revoke.

## Motivation

[BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md) defines the first layer: the run records its executor, and a signed export carries a
signature that serve checks on import. Its trust level `verified` means "a key of this org vouches
for the manifest and the files". Three gaps remain between that statement and "the run happened".

- **The signer is any key holder.** An org key is a bearer credential held by people and pipelines.
  A holder can write a manifest and screenshots by hand and sign them. The signature is valid.
- **A CI job is authenticated, but its run is not bound to it.** [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md)
  lets a job call serve with a GitHub Actions identity token, and [BE-0460](../BE-0460-ci-job-audit-provenance/BE-0460-ci-job-audit-provenance.md) carries the job's commit,
  workflow, and job id on the resulting session. An upload from that job still stores `declared`,
  or `verified` under an API key, and keeps none of those claims.
- **A signer can drop a step.** The manifest lists step results, and the signature covers the whole
  file. A signer who drops the failing step and signs the rest produces a valid signature over a
  shorter run. Nothing outside the signer's hands records how long the run was.

The outcome a reader can check is the run list and the run detail page. A run uploaded from a CI job
shows a new mark beside its trust level, "bound", with the repository, workflow, commit, and job id that serve
verified. A run that carries an executor key signature shows "attested". A run signed by an org key
alone keeps the `verified` mark and shows no attestation. A reader sees which guarantee a run carries.

Serve also refuses the import of a run whose final manifest disagrees with the step hashes the runner
reported while it ran. The refusal names the index of the first step that does not match.

The change touches no verdict. Attestation and the chain are metadata about a finished run. They
never enter the scenario hash, a step, or an assertion, so determinism and the rule that AI never
judges stay as they are.

## Detailed design

The design adds one trust level, one separate mark, and three producers of evidence for them. The
level and the mark anchor different things, so a run can earn both. The ranked column below ranks the
signature over the content. The `bound` mark records the session serve verified. A reader gets the
strongest signature level a run proves, and `bound` beside it when a registered workflow uploaded
the run.

| Trust | Meaning |
|---|---|
| `attested` | A registered executor key signed the manifest and the content digest |
| `verified` | An API key of the org signed the manifest and files ([BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md)) |
| `authenticated` | Serve dispatched the run and recorded the caller it authenticated |
| `declared` | The run states its own executor, unsigned |
| `unknown` | A run recorded before executor provenance |

The `bound` mark is not a rank. A registered CI workflow uploaded the run over a session serve
verified, and no signature covers the content. A run with the mark keeps its ranked level, which is
`declared` when nothing signed it, and shows `bound` beside that level.

The levels and the mark describe how a value was obtained. They never decide pass or fail. The step chain adds
no level of its own. It narrows what a signer can hide, as unit 3 explains.

### Unit 1 — Executor-held keys

An org admin registers an executor: a name, an Ed25519 public key, and a kind (`worker` or
`runner`). The private key stays on the machine that runs scenarios. It never reaches serve and
never appears in an API key. Revoking an executor stops serve accepting its signatures from then on.

`bajutsu run` on such a machine signs the finished manifest and the content digest with the executor
key. The digest is the one [BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md) defines. The signed manifest leaves out the `executor`,
`originalExecutor`, and `uploader` blocks, which serve and the export step rewrite after the run,
and the `signature` field the signing step adds last. The block's other fields, the executor id, the
org id, and the deployment, stay signed. The signature lives in its own `provenance.attestation` block, apart from the [BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md) signature.
The block names the executor id, the org id, and the deployment. Serve checks it against the
registered public key on import. A signature from an unregistered, revoked, or other-org executor is
refused.

### Unit 2 — CI OIDC attestation

The CI job uploads with the machine session it obtained from the [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) exchange. Serve verified the
identity token once, at that exchange. The session carries the job's repository, workflow
reference, commit, and check run id ([BE-0460](../BE-0460-ci-job-audit-provenance/BE-0460-ci-job-audit-provenance.md)). Serve compares the repository and check run id with
the run's `ciJob` claim, wherever the claim sits after export, and the commit with the source commit
[BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md) records. A mismatch refuses the import.

An org admin registers the workflows that may reach `bound`: a repository, a workflow reference,
and a ref or environment. A job outside the list gets no `bound` mark, because a token proves who
uploaded and nothing about the content. Its ranked level does not change. A collaborator who pushes a new workflow cannot reach
`bound` by that alone. Serve stores the verified claims next to the run as the attestation, so a
reader sees them without trusting the manifest.

### Unit 3 — The step hash chain

The runner computes a hash for each step record after the step finishes. The hash covers the
previous step's hash, the canonical step record, and the digest of the evidence files the step
wrote. The first step starts from a fixed seed. The manifest records the chain's algorithm, length,
and head hash under `provenance.chain`.

A chain the signer computes alone proves little. A signer who drops a step recomputes the hashes
over the shorter list and signs the result. The chain gains its value from a second holder. While
the run executes, the runner sends each step's hash to serve, which stores them in order. On import,
serve compares the manifest's chain with the hashes it received. A step that was dropped, edited,
or reordered after serve saw it changes every hash from that point on, and serve reports the first
index that differs.

The guarantee needs a runner that reports to serve: a dispatched worker, or a CI job with a
session. A run produced offline has a chain that proves internal consistency alone, and serve shows
it as such. The chain also cannot stop a signer who drops a step before the runner reports it.

The chain is computed after the step, from data the runner already holds. It adds no wait, reads no
clock, and cannot change a step's result.

### Unit 4 — Show and verify

The run list and detail page show the ranked level, and the `bound` mark beside it, with its source: the executor's name, or the verified
repository, workflow, commit, and job. The page also says whether serve compared the run's chain
with the hashes it received. The list filters by trust level. An offline command,
`bajutsu verify <run-dir>`, checks the signature, the chain, and the digest without serve, using a
public key or a pinned issuer the caller supplies.

### Unit 5 — Replay protection

Serve looks an API key up in its own database, so a second deployment does not accept a signature
made for the first. An executor key can be registered on two deployments, though, and a signed zip
can then land on both. The executor signature in unit 1 covers the org id and the deployment it
was made for. Serve also refuses a run id it already holds with a different digest, so a replay
cannot overwrite stored evidence.

### Extensions outside this item

Two stronger anchors fit the same envelope and stay out of scope.

- **Device attestation.** Apple App Attest and Google Play Integrity prove an app instance ran on a
  genuine device. A later item can add their verdicts as another evidence source for `attested`.
- **An external timestamp.** A timestamp authority (RFC 3161) signs the head hash, which proves the
  run existed before a given time. A later item can add it without changing the chain.

### Privacy

The attestation stores a repository name, a workflow reference, a commit, and a check run id. These
already appear in the CI provider's logs, and the session [BE-0460](../BE-0460-ci-job-audit-provenance/BE-0460-ci-job-audit-provenance.md) describes carries them. The
attestation never stores the identity token.

## Alternatives considered

- **Re-execute a sample of runs.** Serve could replay a random run and compare. It needs the same
  app build, device, and data, and a flaky or stateful app produces false alarms. The cost grows
  with the run count. We did not adopt it. The three mechanisms above need no second execution.
- **Sign the zip instead of the manifest.** The zip bytes change on every export, and serve
  regenerates several files on import. A signature over the zip never survives a round trip.
- **Hardware attestation of the runner.** A trusted execution environment would prove the runner's
  code. It limits Bajutsu to special hardware, and the CI providers do not expose it today. The
  executor key and the OIDC identity cover the common case.
- **Trust the org key and stop.** This is [BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md). It is the right floor for an org of people who
  trust each other. It is the wrong ceiling for a deployment that shares evidence across teams.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — Executor-held keys: register, sign on run, verify on import
- [x] Unit 2 — CI OIDC attestation: read the session claims, check the registered workflows, store the claims
- [x] Unit 3 — Step hash chain: compute in the runner, report each hash to serve, compare on import
  - [x] Compute the chain and record it under `provenance.chain`
  - [x] Report each hash to serve while the run executes, and compare on import, for a run a dispatched worker supervises
  - [x] Report the hashes of a CI job that runs `bajutsu run` itself, which needs a serve URL and a session on `run`
- [x] Unit 4 — Show the `attested` level and the `bound` mark, filter by them, and add `bajutsu verify`
- [x] Unit 5 — Replay protection: bind the executor signature to the org and deployment, refuse a changed digest

Log:

- [#2933](https://github.com/bajutsu-e2e/bajutsu/pull/2933): units 1 and 5 landed. An environment makes its own key pair
  (`bajutsu executor-key new`) and registers only the public key, so the seed never reaches serve. The
  token `bajutsu run` reads is built from the seed, the registration reply, and the deployment name
  (`BAJUTSU_DEPLOYMENT_ID`, default `default`), which the proposal left open. Signing sits in the run
  CLI, since the runner may not import `cryptography`. A leased job rewrites the manifest after the run,
  so the machine that ran it signs again when it holds the key and otherwise drops the stale block. The [BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md) signature
  ignores the `trust` and `executorName` fields serve stamps on an attestation. A taken run id already
  answered 409, so the replay unit adds the org and deployment binding and a test.
- [#2942](https://github.com/bajutsu-e2e/bajutsu/pull/2942): unit 2 landed. The registry of workflows that may reach `bound` is an `attest: true` flag on an
  `allowedRepositories` entry, which the proposal left open. It needs a `workflowRef` and a `ref` or `environment`, and it
  adds no table or migration. The session's job record and its identity are compared with the run's `ciJob` executor
  claim and its recorded source commits, and serve stores the verified claims under `provenance.ciAttestation`, outside
  both signatures so a stored run exports and imports again. Without a claim or a commit, nothing contradicts the job.
- [#2946](https://github.com/bajutsu-e2e/bajutsu/pull/2946): the first half of unit 3 landed. Each scenario run has its own chain, keyed by its evidence prefix and `sid`,
  because a matrix pass repeats the `sid`. A hash covers the previous hash and a record that is fixed when the step finishes:
  the step's kind, target, and verdict, the kind and result of each assertion, and the digest of each evidence file. Free text is
  left out, since redaction can rewrite it after the run, and evidence binds by content, since a matrix pass renames files. A
  closing record holds the scenario's verdict and its own evidence. One function builds the record from a manifest entry and from
  `dataclasses.asdict` of a finished step, so the runner and a checker agree. SHA-256 is the algorithm, which the proposal left
  open. Left for the second half: the runner's per-step hook, the serve table and endpoint, and the compare on import.
- [#2950](https://github.com/bajutsu-e2e/bajutsu/pull/2950): the second half of unit 3 landed for a dispatched worker. The run prints each hash as its step ends, when a
  worker asks for it through `BAJUTSU_REPORT_CHAIN`, and the worker relays them to a new `POST /api/worker/chain` route.
  Serve keeps them in `run_chain_hashes`, keyed by the job because it learns the run id only when the run ends. A record
  at a negative index starts its scenario's chain again, so a crash retry replaces the last attempt. The hook is the outcome list
  itself, since every handler appends through it, so a step kind added later needs no wiring. The closing record is not
  reported: a scenario's own evidence is complete only when it ends, so the comparison leaves that record to the manifest.
  Serve compares on import and refuses at the first record that differs, and a run with no reported hashes passes. A run
  a worker already finished cannot be refused, and its files are not on the control plane unless the deployment keeps its
  runs on that host, so serve compares there only when the files are local and audits a mismatch as `run.chain.mismatch`.
  A CI job that runs `bajutsu run` itself has no channel to serve yet, which stays a separate box above.
- [#2955](https://github.com/bajutsu-e2e/bajutsu/pull/2955): the rest of unit 3 and unit 4 landed. A CI job that runs `bajutsu run` itself names its serve and
  session through `BAJUTSU_CHAIN_SERVER` and `BAJUTSU_CHAIN_COOKIE`, which the proposal left open, and the run posts its hashes to a
  new `POST /api/runs/chain` that only a machine session reaches. Serve files them under the session's org, repository, and the run id, and the
  import of a job from that repository links and compares them, so no other job's hashes reach the comparison. A run reports through a background thread that flushes every two seconds and once
  at exit, and the run sends a post that does not land again at the next flush. Serve writes `provenance.chainCheck` when it compared reported hashes and they agreed, so the page can
  say which runs were compared, and no signature covers the block. The history row carries it and the verified `ciAttestation`, which
  holds the `bound` mark. The list filters by `attested`, `verified`, `bound`, or any other level in the UI and through
  `GET /api/runs?trust=`. `bajutsu verify` checks the digest, an API key signature, an attestation, and the chain offline. A key
  the caller does not supply reports `skip`, never a pass, and `--org` and `--deployment` pin where an attestation was made.

## References

- [BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md) — records the executor and signs it with an API key. This item raises the trust bar above it.
- [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) — authenticates a CI job with a GitHub Actions identity token. Unit 2 reuses its verifier.
- [BE-0460](../BE-0460-ci-job-audit-provenance/BE-0460-ci-job-audit-provenance.md) — carries the job's commit, workflow, and check run id on the machine session. Unit 2 reads them.
- [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md) — the org API keys that [BE-0576](../BE-0576-run-executor-provenance/BE-0576-run-executor-provenance.md) signs with.
- [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md) — the import path where serve checks signatures, attestations, and the chain.
- [BE-0506](../BE-0506-run-code-identity/BE-0506-run-code-identity.md) — records the app build and source commit a run exercised.