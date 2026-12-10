**English** · [日本語](BE-0564-serve-org-api-keys-ui-ja.md)

# BE-0564 — Manage an organization's API keys from the Orgs page

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0564](BE-0564-serve-org-api-keys-ui.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0564") |
| Implementing PR | [#2799](https://github.com/bajutsu-e2e/bajutsu/pull/2799) |
| Topic | Hosting the web UI |
<!-- /BE-METADATA -->

## Introduction

This item adds a key panel to the Orgs page of the `serve` web UI. The keys are application
programming interface (API) keys. An administrator issues a key for an organization from the page. The same
panel shows the key once beside a **Copy** button. It also lists the organization's keys and
revokes any of them. The panel drives the three routes that [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md) already ships, so the server does not change.

## Motivation

[BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md) shipped the routes that issue, list, and revoke an organization's API keys. Nothing in the
web UI calls them. An administrator who wants a key must send `POST /api/orgs/<slug>/keys`. That
request carries the browser credential from an OAuth sign-in. The administrator must copy that
credential from the browser's developer tools for `curl`.

A key exists to spare a script that kind of work. Issuing the key demands the same work from a
person. With this item, an administrator needs one page and no `curl`. An administrator opens Admin → Orgs and
presses **API keys** on an organization's row. The administrator names a key and reads it off the
page.

A browser test checks three facts. The page shows the key once. The list never carries the key. A
revoked key leaves the list.

The guide's example had a second flaw. It issued a `viewer` key, and the one route that a key opens
is the run import. The run import needs `editor`, so a script that followed the example got `403`.
The panel now defaults to `editor`, and the guide's example asks for `editor` too.

## Detailed design

### The panel

Each row of the Orgs list gains an **API keys** button. The button opens a panel under the row. Opening
it first closes any open membership form or key panel, because the input ids are singletons.
The panel holds three parts:

- An issue form with a name, a role, and the days until expiry.
- A reveal area that appears after an issue.
- The list of unrevoked keys.

The issue form offers `editor` and `viewer` in a select. The `editor` option is the default, and its
label reads "may import runs". The days field starts at 90, the server default. The server alone
judges the range.

The reveal area shows the key in a selectable block beside a **Copy** button. It warns that the page
will not show the key again. The next successful issue replaces the area. A reload of the Orgs list also replaces it.
The refresh button is one such reload, and it rebuilds the panel. The key
stays in the page during that time and nowhere else.

The list comes from `GET /api/orgs/<slug>/keys`. The page reads it when the panel opens. It reads again
after each issue or revoke. Each row shows the key's name, role, and identifier. It also shows the
issuer, the expiry, and the last-used time. A **Revoke** button on the row asks for confirmation first.

### Behavior at the edges

The page prints the server's error text in the error line that the Orgs page already uses. A missing
name or an expiry out of range reads as the server words it.

The sign-in fallback organization (`default`) keeps its API keys button. The API accepts keys for
that organization. An administrator admitted by the admin-Team bypass belongs to it. Hiding the button
would hide a legitimate case. The membership and delete buttons stay inactive for it, as before.

The Orgs tab appears when the deployment has a database and the caller is an administrator. The panel
inherits that gate. A key request that still fails with `409` prints the server's message.

### Tests and documentation

The structural tests in `tests/serve/test_http_orgs_ui.py` pin five facts about the page:

- It wires the three routes.
- It reads the secret from the issue reply alone.
- It renders no secret in the list.
- It keeps one panel open at a time.
- It defaults to `editor`.

A browser test drives the panel against a database-backed `serve`. It walks through issue, reveal,
list, and revoke. The test carries the `web` marker, which `make check` skips.

`docs/self-hosting.md` and its `docs/ja/` mirror describe the panel. Both now give `editor` in the
`curl` example.

## Alternatives considered

- **A `bajutsu` command that issues a key.** A command still needs the administrator's login. The
  credential problem moves into the command and stays.
- **A separate Admin section for keys.** A key belongs to one organization. The Orgs page lists
  organizations already. A second section makes the administrator pick twice.
- **A `viewer` default for the role.** No route accepts a `viewer` key today. That default would
  hand out a key that can do nothing. The least privilege that works is `editor`.
- **A second view of a key.** The server stores a hash of the secret and cannot return it. [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md)
  chose that on purpose, and the page keeps the property.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Panel: the button, the issue form, the one-time reveal, and the key list with revoke.
- [x] Tests: the structural checks and the browser test.
- [x] Documentation: the guide section, its `docs/ja/` mirror, and the `editor` example.

## References

- [BE-0509](../BE-0509-serve-org-api-keys/BE-0509-serve-org-api-keys.md): the key routes, the roles, and the allowlist that this page drives.
- [BE-0375](../BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management.md): the Orgs page that holds the panel.
