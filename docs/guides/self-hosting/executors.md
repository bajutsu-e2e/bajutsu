# Registered environments

An org registers a worker or a CI runner by name and gives it its own signing key. A run that machine signs imports as `attested`, above `verified`. The signer is a machine the org named, not any holder of an API key. For the `verified` level, see [sign a run](api-keys.md#sign-a-run).

## Register an environment

An org admin registers one. The reply carries the token once. Serve keeps the public key.

```sh
curl -X POST "$SERVE/api/orgs/<slug>/executors" \
  -H "Authorization: Bearer $ADMIN_KEY" \
  -d '{"name": "ci box", "kind": "runner"}'
```

The `kind` is `worker` or `runner`. The reply holds `id`, `deployment`, and `executorKey`, a token that starts with `bajutsuexec1.`.

List the org's environments with `GET /api/orgs/{slug}/executors`. Revoke one with `DELETE /api/orgs/{slug}/executors/{id}`. Serve refuses its signatures on later imports. A stored run keeps its level.

## Sign a run

Put the token in the environment of the machine that runs scenarios. The command never takes it as an argument.

```sh
export BAJUTSU_EXECUTOR_KEY=bajutsuexec1....
bajutsu run ...
```

`bajutsu run` signs the finished manifest and a digest of every file an import keeps. It writes the result to `provenance.attestation`. A malformed key logs a warning and leaves the run unsigned. Signing never changes a run's result.

The signature names the org and the deployment. `BAJUTSU_DEPLOYMENT_ID` sets a server's name for itself, and the default is `default`. Give each deployment its own name. A zip signed for one then fails on the others.

## What an import does

| Upload | Stored trust |
|---|---|
| Signed by a registered environment of the caller's org | `attested` |
| Signed that way and by an API key of the org | `attested`, with the key as the executor |
| No attestation | The level its other evidence earns |
| A bad signature, a changed file, another org or deployment, or no run id in the manifest | Refused with 400 |
| An unknown, foreign, or revoked environment | Refused with 400, with one answer for all three |

The server audits each refusal as `run.import.refused`. An import never overwrites a stored run: a taken run id answers 409. See [`attestation.py`](../../../bajutsu/common/run_identity/attestation.py).
