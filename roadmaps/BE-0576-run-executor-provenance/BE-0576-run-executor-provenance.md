**English** · [日本語](BE-0576-run-executor-provenance-ja.md)

# BE-0576 — Record who executed a run, and sign the claim with the API key

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0576](BE-0576-run-executor-provenance.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0576") |
| Implementing PR | [#2924](https://github.com/bajutsu-e2e/bajutsu/pull/2924) |
| Topic | Hosting the web UI |
| Related | [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md), [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md), [BE-0460](../BE-0460-ci-job-audit-provenance/BE-0460-ci-job-audit-provenance.md), [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md) |
<!-- /BE-METADATA -->

## Introduction

A hosted `bajutsu serve` knows who called it, but a finished run does not. The run's row keeps a
user id only when a signed-in person started the run, and the manifest names no one. This item stamps
every run with an executor, shows it in the run list and the run detail, and lets a reader filter the
list by it. A run imported from outside carries a signature made with the uploader's API key, so
serve checks the stamp instead of taking the caller's word.

## Motivation

Today the answer to "who ran this?" lives in the `audit_log` table, apart from the run. A reader
joins the run id against audit entries, and the join fails in three places.

- **The run row cannot name a key or a job.** `runs.created_by` is a foreign key to `users.id`, and
  `bajutsu/serve/jobs.py` writes it only for a user that exists. A run dispatched with an API key
  ([BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md)) or from a CI job
  ([BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md)) therefore
  stores null.
- **The manifest names no one.** `manifest.json` records the tool and the scenario
  (`toolVersion`, `gitRevision`, the scenario hash) and nothing about the person or pipeline. A run
  exported as a zip and imported elsewhere
  ([BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md)) leaves its audit trail behind.
- **An import is taken on trust.** `run.import` audits the caller, but the manifest's contents are
  whatever the zip says. Anyone holding a key can upload evidence that looks like another person's
  run, and the stored run does not reveal the difference.

The outcome a reader can check is the run itself. A run list row and a run detail page show the
executor: a user name, an API key name, or the CI job. The list filters by it, for example "only the
runs this key started". An imported run shows whether a key of the org signed its executor, and serve
refuses a forged claim at the import. The question is answered without opening the audit log.

The change touches no verdict. The executor is metadata about a run. It never enters the scenario
hash, a step, or an assertion, so determinism and the rule that AI never judges stay as they are.

## Detailed design

The design adds one value, the executor, and carries it from where a request is authenticated to
where a reader looks. A trust level records how far a given value can be believed.

| Trust | Meaning |
|---|---|
| `verified` | The manifest's signature checked out against the public key of an API key of the org |
| `authenticated` | Serve dispatched the run itself and recorded the caller it had authenticated |
| `declared` | The CLI stamped a local run, or an importer supplied the value unsigned; the stored run shows it as a claim |
| `unknown` | A run recorded before this item |

The levels describe how the value was obtained. They never decide pass or fail.

### Unit 1 — The executor value and the manifest stamp

The manifest's provenance gains an `executor` block: `{kind, id, label, trust, keyId?, contentDigest?, signature?}`.
`kind` is `user`, `apiKey`, `ciJob`, or `local`. `id` is stable: a user id, the key identifier from
[BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md), or the repository with the job's `check_run_id`
([BE-0460](../BE-0460-ci-job-audit-provenance/BE-0460-ci-job-audit-provenance.md)). `label` is the
display text. A signed export also carries `originalExecutor`, the same shape without the signature fields,
holding the identity the run had when it ran (see Unit 5). The scenario hash excludes both blocks.

### Unit 2 — Store it on the run row

A run row gains an `executor` JSON column, an `original_executor` JSON column, and indexed
`executor_id` and `original_executor_id` columns for the filter.
`created_by` stays, because user-scoped queries still use its foreign key. A migration adds all four new
columns as plain columns, because the SQLite gate cannot ALTER-ADD a foreign key. A row recorded
before this item reads as `unknown`.

### Unit 3 — Stamp a server-dispatched run from the authenticated principal

When serve dispatches a run, it resolves the executor from the request's principal and sets it on the
job. A worker returns a manifest, and serve overwrites the manifest's `executor` with the job's value
before it stores the run. A worker cannot name a different executor. The trust is `authenticated`.

### Unit 4 — Signing keys

A signature needs a secret the server can verify without holding. The current key stores only a
SHA-256 hash of its secret, which lets serve check that a bearer holds the secret but cannot verify a signature. A
shared HMAC key would make serve keep a recoverable copy of the secret. The design therefore moves to
an asymmetric pair.

The new key format carries a version marker. Issuing a key generates an Ed25519 key pair. Serve
stores the bearer-secret hash as it does now, and the public key beside it. The issued value, shown
once, carries the bearer secret and the private seed. A key issued before this item keeps working for
bearer admission and cannot sign, so its imports store `declared`. A key's expiry applies to its
signatures as it does to its bearer use, and revoking a key stops its signatures from verifying.

The exact encoding, including whether the seed is a second token or part of one string, is settled at
implementation. The tests fix two points: an old key parses unchanged, and the secret is shown once.

### Unit 5 — Sign on export and verify on import

A signing step for a run directory first moves the run-time identity into `originalExecutor`, unless the
manifest already carries one, in which case it keeps that value. It then rewrites `executor` to name
the signing key (`kind: apiKey`, `id` equal to the key identifier). The
key therefore vouches for the run under its own name, and the person, CI job, or local CLI that ran
it stays on record. Then it writes `executor.contentDigest`, a digest over every other
file in the directory that an import keeps (sorted by path), so a re-zipped run with swapped
screenshots no longer matches. An import drops the other file types and regenerates the reports, so
the digest leaves those out. It then writes `executor.keyId`, canonicalizes the manifest without the fields serve
sets or the signer adds last (`trust`, `uploader`, and `signature`, plus `provenance.source` and the original executor's `trust`), signs that digest with the key's
seed, and writes `executor.signature`. Serve may therefore rewrite `trust` on import without
breaking a later re-export. The CLI reads the
key from an environment variable, never from an argument. At `run.import`, serve looks up the key id's
public key within the caller's org, checks the signature, and recomputes the content digest. A
signature verifies only when `executor` names the signing key itself (`kind: apiKey` and an `id`
equal to `keyId`). `verified` means a key of the org vouches for the manifest and its files. It does
not prove that `originalExecutor` is true: the key's holder wrote that field, so the run detail
shows it as the key holder's claim. The outcomes:

- A valid signature from a key of the caller's org stores `verified`.
- Serve refuses the import with a 4xx and audits the refusal when the signature fails, the content
  digest does not match, the executor is not the signing key, the key id is unknown, the key belongs
  to another org, or the key is revoked.
- No signature stores `declared`.

The uploader is always the authenticated caller. When the executor and the uploader differ, serve
stores both and the detail page shows both.

### Unit 6 — Show it and filter by it

`GET /api/runs` and the run detail response gain `executor`, `originalExecutor` when the run was
signed, and `uploader` when it differs. The list accepts `executor=<id>`, which matches either
identity. The Web UI list shows an executor column with a trust marker, and the detail
page shows the whole block. The pages for the manifest, the API, and API keys change in the same
commit, and `make docs-reference` runs.

### Privacy

The executor reaches a manifest that leaves the server in a zip export. The `label` therefore holds a
display name or a key name, never an email address.

## Alternatives considered

- **Read the audit log on demand.** It needs no schema change, but the answer does not survive an
  export, and it keeps the join that already fails for keys and jobs.
- **A shared-secret HMAC.** Serve would store each key's secret in a recoverable form, so an operator
  or a database leak could forge any key's signature. The asymmetric pair keeps the signing secret
  with the uploader.
- **Store an unverifiable signature as `declared`.** A run signed by a key of another org, or by a
  key since revoked or expired, would still import, with the reason recorded. The item refuses it
  instead: a signature serve cannot verify is not evidence, and a run must be signed again with a
  current key to cross orgs or outlive a rotation.
- **A free-text `--executor` flag.** It is simple and unverifiable, so it can only produce `declared`.
- **Keyless signing through the CI provider's token.** [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) already authenticates CI jobs, and a
  later item could attest a CI import without a key. This item leaves it out, because a key covers a
  person's script and a pipeline alike.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — The executor value and the manifest stamp
- [x] Unit 2 — Store it on the run row
- [x] Unit 3 — Stamp a server-dispatched run from the authenticated principal
- [x] Unit 4 — Signing keys
- [x] Unit 5 — Sign on export and verify on import
- [x] Unit 6 — Show it and filter by it

Log:

- [#2924](https://github.com/bajutsu-e2e/bajutsu/pull/2924): the six units landed in one change. The signing seed is a second token
  (`bajutsusign1_<id>_<seed>`, returned as `signingKey`) rather than part of the bearer string, so the
  bearer parses as before. The digest covers only the files an import keeps, and the canonical form
  also leaves out `provenance.source` and the original executor's `trust`, so a stored signed run
  exports and imports again. An API key cannot call `/api/run`, so an `apiKey` executor reaches a run
  only through a signed import. The detail pane reads the list row, and `report.html` is unchanged.

## References

- [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md): API keys and their format.
- [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) and
  [BE-0460](../BE-0460-ci-job-audit-provenance/BE-0460-ci-job-audit-provenance.md): CI machine
  identity and the job claims.
- [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md): run import.
- [BE-0459](../BE-0459-real-device-collector-hmac-auth/BE-0459-real-device-collector-hmac-auth.md):
  an earlier HMAC design in this repository, kept for traffic where both ends share a token.
