# API keys

An API key lets a script import a finished run without a browser login ([`api_keys.py`](../../../bajutsu/serve/api_keys.py)). A key is an org's or a person's. A key can also sign a run's executor claim. The server records a run uploaded with either as uploaded by API key. An org key's run belongs to no user.

## Org keys

1. As an admin, create it. The reply holds the key and its signing key once.

   ```sh
   curl -b cookies.txt -X POST https://<host>/api/orgs/acme/keys \
     -H 'Content-Type: application/json' \
     -d '{"name":"ci-import","role":"editor","expiresInDays":90}'
   ```

2. Send it as `Authorization: Bearer bajutsu_<id>_<secret>`.

| Field | Rule |
|---|---|
| `role` | `viewer` or `editor`. A key is never admin. |
| `expiresInDays` | 1 to 365. Default 90. |
| Reach | `POST /api/runs/import`, within the key's role. |

List keys with `GET /api/orgs/{slug}/keys`. Revoke with `DELETE /api/orgs/{slug}/keys/{key_id}`. The list shows personal keys too, with their `userId`. The script [`scripts/upload_run.py`](../../../scripts/upload_run.py) imports a run and reads the key from `BAJUTSU_SERVE_KEY`.

## Personal keys

A signed-in person can issue a key of their own. It acts for them inside one org. A run it uploads becomes their run, and the server notes the key.

```sh
curl -b cookies.txt -X POST https://<host>/api/account/keys \
  -H 'Content-Type: application/json' \
  -d '{"name":"my-laptop","role":"editor","org":"acme","expiresInDays":90}'
```

| Field | Rule |
|---|---|
| `org` | An org you may act as. Default: your active org. |
| `role` | `viewer` or `editor`, and no higher than the role you hold in that org. |
| Reach | The same as an org key. The role your last sign-in recorded for the org caps it. A demotion reaches the key at your next sign-in. A person no org admits cannot sign in, so their key keeps its role until it expires. An org admin ends it at once from the org's key list. |

You can also manage them in the web UI: open **Account** and use the API keys section. It issues keys for the org selected in the header and shows each key and its signing key once.

List your keys with `GET /api/account/keys`. Revoke one with `DELETE /api/account/keys/{key_id}`. An org admin can also revoke it from the org's list. A key cannot reach these routes.

## Sign a run

Each new key has a signing key, `bajutsusign1_<id>_<seed>`, returned beside the key as `signingKey`. The server stores the public half. The issue reply shows the seed once, and no request carries it. A key issued without a signing key admits a bearer but cannot sign.

1. Export the run with the signing key in the environment. The command never takes it as an argument.

   ```sh
   export BAJUTSU_SIGNING_KEY=bajutsusign1_...
   bajutsu export runs/<runId> --sign -o run.zip
   ```

2. Import the zip with `curl`. `scripts/upload_run.py` zips the run itself and does not sign.

The export moves the run's identity into `originalExecutor` and names the key as `executor`. It then signs the manifest and a digest of every file the import keeps. The import checks both. A signed run must name its own run id in `manifest.json`. The zip's directory name is not signed.

| Upload | Stored trust |
|---|---|
| Signed by a key of the caller's org | `verified` |
| Not signed | `declared`, whatever trust the zip wrote |
| The signature fails, a file changed, the executor is not the signing key, or the manifest names no run id | Refused with 400 |
| The key is unknown, of another org, revoked, expired, or cannot sign | Refused with 400 |

The server audits each refusal as `run.import.refused`. `verified` means a key of the org vouches for the manifest and its files. The key's holder wrote `originalExecutor`, so the signature does not prove it. See [`run_signature.py`](../../../bajutsu/common/run_identity/run_signature.py).
