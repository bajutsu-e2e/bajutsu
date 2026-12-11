# Registered environments

An org registers a worker or a CI runner by name and gives it its own signing key. A run that machine signs imports as `attested`, above `verified`. The signer is a machine the org named, not any holder of an API key. For the `verified` level, see [sign a run](api-keys.md#sign-a-run).

## Make a key

Make the key pair on the machine that runs scenarios. The seed stays there and serve never sees it.

```sh
bajutsu executor-key new -o executor-seed.key
```

The command writes the seed to an owner-readable file and prints the public key.

## Register an environment

An org admin registers the environment and sends the public key.

```sh
curl -X POST "$SERVE/api/orgs/<slug>/executors" \
  -H "Authorization: Bearer $ADMIN_KEY" \
  -d '{"name": "ci box", "kind": "runner", "publicKey": "<public key>"}'
```

The `kind` is `worker` or `runner`. The reply holds `id`, `org`, and `deployment`. Build the signing token from them:

```sh
bajutsu executor-key token executor-seed.key --id <id> --org <org> --deployment <deployment>
```

List the org's environments with `GET /api/orgs/{slug}/executors`. Revoke one with `DELETE /api/orgs/{slug}/executors/{id}`. Serve refuses its signatures on later imports. A stored run keeps its level.

## Sign a run

Put the token in the environment of the machine that runs scenarios. The command never takes it as an argument.

```sh
export BAJUTSU_EXECUTOR_KEY=bajutsuexec1....
bajutsu run ...
```

`bajutsu run` signs the finished manifest and a digest of every file an import keeps. It writes the result to `provenance.attestation`. A malformed key logs a warning and leaves the run unsigned. Signing never changes a run's result.

The signature names the org and the deployment. `BAJUTSU_DEPLOYMENT_ID` sets a server's name for itself, and the default is `default`. Give each deployment its own name. A zip signed for one then fails on the others.

Serve leases a bundle run to a worker, and the machine that ran it rewrites the manifest afterwards. That machine signs the manifest again when it holds the key. Otherwise it drops the stale block, and the run keeps the level its other evidence earns.

## What an import does

| Upload | Stored trust |
|---|---|
| Signed by a registered environment of the caller's org | `attested` |
| Signed that way and by an API key of the org | `attested`, with the key as the executor |
| No attestation | The level its other evidence earns |
| A bad signature, a changed file, another org or deployment, or no run id in the manifest | Refused with 400 |
| An unknown, foreign, or revoked environment | Refused with 400, with one answer for all three |
| An attested run sent to a serve with no database | Refused with 400: a serve without a database keeps no registry to check it against |

The server audits each refusal as `run.import.refused`. An import never overwrites a stored run: a taken run id answers 409. See [`attestation.py`](../../../bajutsu/common/run_identity/attestation.py).

## Bind a run to a CI job

A CI job uploads with the machine login from the OIDC exchange. Serve checked the identity token there and kept the job's claims on the login. On `POST /api/runs/import`, serve compares the run with those claims. It stores the claims in `provenance.ciAttestation`, and never the token.

- A run whose executor or original executor is a `ciJob` must name the uploader's job. The id is `repository#checkRunId`. A token without a check run gives `repository#runId`, and one with neither gives the repository alone. A mismatch gets 400.
- Serve compares the source commits a run records with the job's commit, as prefixes. The commits are under `provenance.targets.<name>.appSource.commit`. Serve answers 400 when none matches.
- `bound` is `true` when an `allowedRepositories` entry with `attest: true` admits the job. Any other job stores `bound: false`.

`bound` sits beside the trust level and never raises it. A token proves who uploaded the run. It says nothing about the content, so an unsigned run stays `declared`. Serve drops a `ciAttestation` the zip carries, as it does `uploader`.
