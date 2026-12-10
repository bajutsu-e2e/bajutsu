**English** · [日本語](BE-0571-serve-account-page-ja.md)

# BE-0571 — Account page in the serve Web UI: who am I, which org, which role, and sign out

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0571](BE-0571-serve-account-page.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0571") |
| Implementing PR | [#2881](https://github.com/bajutsu-e2e/bajutsu/pull/2881) |
| Topic | Hosting the web UI |
<!-- /BE-METADATA -->

## Introduction

We propose an **Account** page in the `serve` Web UI. The page shows the signed-in login name, the active organization (org), and the role the login holds in it. It also carries a **Sign out** button. A signed-in user can then answer "who am I here, and what may I do?" without opening any other tab, and can end the session from the same page.

The facts already exist on the server. This item gathers them in one place and adds the one operation the server lacks: signing out.

## Motivation

A hosted `serve` deployment decides what each user may do by role: viewer, editor, or admin. GitHub Team membership sets the role at every sign-in. Today the Web UI tells a user almost nothing about it. The header shows the login name and an org badge or selector ([BE-0395](../BE-0395-serve-active-org-selection/BE-0395-serve-active-org-selection.md)). No field in `GET /api/config` names the role: the payload carries the boolean `canEdit` and the admin-tier `capabilities.orgs` and `capabilities.workers` flags, so a user reads their role off which surfaces appear rather than off anything the server states.

That gap bites when a request fails. A viewer who presses a button that needs the editor role receives a 403 and cannot tell whether the cause is their role, their org, or a stale session. Support questions of the form "am I an admin here?" have no self-service answer.

Sign-out is the second gap. `serve` has no logout route: a session ends only when its lifetime (`BAJUTSU_SESSION_TTL`, seven days by default) runs out. On a shared machine, a user who walks away stays signed in for that whole window.

The outcome a reader can check after shipping: opening the Account page shows the login name, the active org, and the role (viewer, editor, or admin) without a visit to any other tab, and pressing **Sign out** returns the browser to the sign-in screen, where the old session cookie no longer opens any API route.

The idea stays inside the prime directives. The page reads server state and changes no run behavior, so no model call and no pass/fail decision is involved. The page is not tied to any app under test.

## Detailed design

**A read-only account route.** `GET /api/account` returns the caller's identity as one object:

- `actor`: the login name, or `null` for a shared-token or local session.
- `kind`: `github`, `shared-token`, or `local`, so the page can say why no login name exists.
- `org`: the org the request acts as, as `ServeState.org_for` resolves it.
- `role`: the role the request gate enforces, as `forbidden_for_role` reads it (`repository.user_role`, defaulting to viewer). A shared-token or local session, or any session on a deployment without a database, reports `null` and `roleGated: false`, because the gate reads a role only for an OAuth identity with a database wired. The page says that no role limits this session rather than leaving the row blank, so `null` never reads as "no permissions". A deployment without a database still refuses the org and worker admin routes, as `capabilities` already reports.

A machine session or an API key cannot reach the route: their default-deny allowlists (`_MACHINE_PATHS`, `_API_KEY_PATHS` in `gate.py`) do not list it. The route needs no role gate: every caller may read their own identity. It returns nothing about other users or other orgs, so it discloses less than `GET /api/config` already does.

**The page.** A new **Account** entry in the Web UI header opens a section with three read-only rows (login, org, role) and the Sign out button. The org selector from [BE-0395](../BE-0395-serve-active-org-selection/BE-0395-serve-active-org-selection.md) stays in the header. The page links to it and does not duplicate it. A shared-token session sees the page with a note that no per-user login applies, and keeps the Sign out button, because the token login issued a session cookie. Only a local session with no authentication omits the button, since it has no session to end.

**Sign out.** `POST /api/logout` deletes the caller's session record from the session store and clears the session cookie with `Set-Cookie` and a past expiry. Clearing the cookie is why the route cannot dispatch from the shared route table: like `POST /api/login`, it writes its own response, so the stdlib handler (`handler.py`) and the FastAPI app (`server/app.py`) each gain it, and a test per transport keeps the pair from drifting. The route answers 200 for the caller's own live session. Once that session is gone, the gate answers 401 before the route runs, so a repeated call is refused rather than repeated. It is a POST so that a link or an image tag cannot trigger it. The three session store implementations (in-memory, Redis, SQL) each gain a single-session delete beside the existing `revoke_identities`. Sign-out emits an oplog event (`oauth.logout`), as sign-in emits `oauth.login`.

**Tests and docs.** Tests cover three cases: the route's answer per caller kind, the role per org, and that a session id stops validating after logout on every store. The Web UI guide (`docs/guides/web-ui.md`) adds the Account entry to its tab table, the self-hosting server guide (`docs/guides/self-hosting/server.md`) describes the page and sign-out, and the route table in `docs/internals/serve.md` lists the two routes.

**Out of scope.** Session expiry time, a per-org role table, the caller's API keys, and "sign out everywhere" are left out. The last needs a user-scoped revoke that `revoke_identities` partly provides, but the decision to expose it deserves its own item.

## Alternatives considered

**Extend `GET /api/config` instead of adding a route.** The payload already carries `actor`, `org`, and `canEdit`, so one more `role` field is the smaller change. But it would make a config read the carrier of identity, while `GET /api/config` is shaped around the bound configuration. A named route keeps the Account page's contract in one place and lets the header keep its existing reads.

**Show every org with its role.** `eligible_orgs` already holds the mapping, so the table is cheap to render. It duplicates the header's selector, and the roles in orgs other than the active one do not explain any current 403. We leave it for a follow-up if users ask.

**Leave sign-out out.** The page would be a pure read and need no write route. Without a logout, though, the page shows who is signed in on a shared machine and offers no way to end it, which makes the page the place users look for the missing control.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] `GET /api/account` route and operation, with tests per caller kind.
- [x] `POST /api/logout` route in both transports (the stdlib handler and the FastAPI app) and a single-session delete on the three session stores, with a test per transport.
- [x] Account page and header entry in the Web UI.
- [x] Docs: Web UI guide tab table, self-hosting server guide, and `docs/internals/serve.md` route table.

Log:

- [#2881](https://github.com/bajutsu-e2e/bajutsu/pull/2881) — Added `GET /api/account` and `POST /api/logout`, a single-session delete on the in-memory, Redis, and
  SQL session stores, and the `oauth.logout` event. Added the Account screen, opened from a header
  button beside Settings and Admin. After sign-out the page shows a signed-out screen with a Sign in
  button rather than redirecting at once, because under GitHub OAuth an immediate redirect signs the
  user straight back in. Updated the Web UI guide, the self-hosting server and operations guides, and
  the serve internals route table.

## References

- [BE-0395](../BE-0395-serve-active-org-selection/BE-0395-serve-active-org-selection.md): the active-org selector in the header.
- [BE-0313](../BE-0313-github-org-team-rbac/BE-0313-github-org-team-rbac.md): GitHub Team based roles.
- [BE-0375](../BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management.md): the header's actor and org display.
- [`bajutsu/serve/authz.py`](../../bajutsu/serve/authz.py): `role_for`, `required_role`, `forbidden_for_role`.
- [`bajutsu/serve/state/serve_state.py`](../../bajutsu/serve/state/serve_state.py): `org_of`, `eligible_orgs`.
