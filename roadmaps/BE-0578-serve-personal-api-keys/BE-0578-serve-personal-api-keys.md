**English** · [日本語](BE-0578-serve-personal-api-keys-ja.md)

# BE-0578 — Issue personal API keys that act for their holder

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0578](BE-0578-serve-personal-api-keys.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0578") |
| Implementing PR | [#2915](https://github.com/bajutsu-e2e/bajutsu/pull/2915) |
| Topic | Hosting the web UI |
| Related | [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md), [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md) |
<!-- /BE-METADATA -->

## Introduction

This item adds personal API keys to `serve`. A signed-in user issues a key for themselves. A script
sends it as a bearer token and acts as that user inside one organization, never with more than the
role the user holds there. A run that a script uploads with any key is also recorded as uploaded by
key, whether the key is the organization's or a person's.

## Motivation

The organization keys of [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md) need an
administrator to issue them, and they act for nobody. A run that a script imports with one has no
owner, and the history cannot say who uploaded it. A developer who wants to upload runs from a laptop
must ask an administrator for a shared credential.

With a personal key, the developer issues it from the Account page. A run imported with it belongs to
that developer, and the audit entry names them. If the developer later loses a role, the key narrows at their next sign-in. A developer whom no organization admits can no longer sign in, so the key keeps its role until it expires. An administrator ends it at once from the organization's key list.

## Detailed design

### Key and storage

A personal key has the same format and hash as an organization key. Its row adds `api_keys.user_id`,
which is null for an organization key. The column is a plain one, not a foreign key, because the row
must outlive the user and SQLite cannot add a foreign-key column. Migration `0033` also adds
`runs.uploaded_via_key`.

### The role is a ceiling

The key's stored role is a ceiling. On every request, `admit` reads the holder's role in the key's
organization (`ServeState.eligible_orgs`) and uses the lower of the two. That role comes from `user_orgs`, which each
sign-in rewrites, so a change an administrator makes reaches a key at the holder's next sign-in. A sign-in that no
organization admits is refused before that write, so it never clears the row. A holder whose row for the key's organization is gone gets `401` with the reason `membership_lost`. Issuing refuses a role above the one the issuer holds.
The roles stay `viewer` and `editor`, so a key is never an administrator and the allowlist of
[BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md) is unchanged.

### Routes

The routes sit under `/api/account/keys`: `POST` issues, `GET` lists the caller's keys, and
`DELETE /{key_id}` revokes one. They need no role gate, because a key cannot exceed its holder. The
key and machine allowlists omit them, so a key cannot mint another. Another user's key, or an
organization's, answers `404` on revoke. An administrator sees personal keys in the organization's list
(`userId`) and revokes them there.

### Recording an upload

`import_run` records the key identifier in `runs.uploaded_via_key` for every key. For a personal key it
also sets `runs.created_by` to the holder. `_record_audit` uses the holder as `actor_id` and keeps the key
identifier in `detail.apiKey`. An organization key leaves both null.

### Web UI

The Account page shows an API keys section for a GitHub session on a database. It issues for the org
selected in the header, shows the key once with a copy button, lists the caller's keys, and revokes with
a confirmation.

### Tests and documentation

The tests cover issue, list, and revoke; the role cap at issue time; a demotion and a removal narrowing or ending a key once the holder's
membership record changes; the attribution of both key kinds on both backends; the closed key routes; and the page
in a browser against a stubbed API. `docs/guides/self-hosting/api-keys.md` describes the routes.

## Alternatives considered

- **Attribute by the issuer's `created_by`.** An administrator issues an organization key, so the field
  names the administrator, not the uploader.
- **Copy the holder's role into the key.** A demotion would then wait for expiry or a manual revoke, even after the holder signs in again.
- **Revoke personal keys on every roster edit.** Membership comes from GitHub Teams too, so the server cannot tell whom an edit drops. Revoking them all would end keys nobody lost access to.
- **Make the user key a session.** A session is for a browser. A key needs a bearer, an expiry, and a
  last-used time, which the existing table already holds.

## Progress

- [x] Store: migration `0033`, the `Repository` methods, and the models.
- [x] Gate: the role ceiling and the membership check in `admit`.
- [x] Routes: issue, list, and revoke under `/api/account/keys`.
- [x] Attribution: `runs.uploaded_via_key`, `created_by`, and the audit actor.
- [x] Web UI: the Account page section.
- [x] Tests and documentation.

Log:

- [#2915](https://github.com/bajutsu-e2e/bajutsu/pull/2915): all units landed in one change.

## References

- [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md): the organization keys and the allowlist.
- [BE-0510](../BE-0510-serve-run-import/BE-0510-serve-run-import.md): the run import that a key calls.
