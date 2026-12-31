"""`bajutsu serve` — a local web UI to author scenarios and run them.

A Tier-1 convenience (authoring / operation), **never part of the CI gate**.  Two top-level
tabs over the CLI: **Record** authors a scenario from a natural-language goal (``python -m
bajutsu record …``), streaming the agent's turn-by-turn progress and writing the result under
the scenarios dir; **Replay** runs a scenario (``python -m bajutsu.run.internal …``, the body
of ``bajutsu run``) and shows its self-contained ``report.html``.  Each request queues a job that a
``bajutsu worker`` runs (the server never runs one itself, BE-0449), its output streams back, and
the produced ``runs/<id>/`` tree is served so the report's relative asset links resolve.  The default transport is stdlib-only — the same
``ThreadingHTTPServer`` approach as the network collector ([[network]]); ``--asgi`` instead serves
the same UI/API as a FastAPI app over uvicorn (a base dependency, loaded lazily), the transport
the hosted backend uses (BE-0015).

Split into submodules:

* **helpers** — pure query/path/validation functions (no server state)
* **commands** — CLI command builders (the ``python -m bajutsu …`` argv a request spawns)
* **state** — the ``ServeState`` container and its ``Job``/``StoreBundle`` value types
* **jobs** — the run/cancel/build execution lifecycle that mutates a ``Job``
* **handler** — HTTP request handler, ``make_server``, and the embedded SPA
"""

from __future__ import annotations

import logging
import os
import sys
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from bajutsu.common.config_source import _bajutsu_cache_root
from bajutsu.common.run_meta.object_store import EvidenceTarget
from bajutsu.serve import gate, oplog
from bajutsu.serve.artifacts import Artifact, ArtifactStore, LocalArtifactStore
from bajutsu.serve.baselines import LocalBaselineStore
from bajutsu.serve.commands import (
    _int,
    crawl_command,
    record_command,
    run_command,
    triage_command,
)
from bajutsu.serve.executor import UNQUEUED_LINE, RunExecutor, UnqueuedExecutor
from bajutsu.serve.handler import make_server
from bajutsu.serve.helpers import (
    ServeStartupError,
    _scenario_path,
    list_crawl_runs,
    list_fs,
    list_runs,
    list_scenarios,
    list_simulators,
    list_targets,
    load_serve_config_file,
    mask_secret,
    parse_byte_range,
    range_reply,
    scenario_out_path,
    target_build_info,
    target_scenarios_dir,
    unique_scenario_path,
    valid_backend,
    valid_run_id,
    valid_udid,
)
from bajutsu.serve.jobs import cancel_job, index_run_trees, run_job
from bajutsu.serve.launchagent import launchagent_plist
from bajutsu.serve.logbus import InMemoryLogBus, LiveLineBudget, LogBus
from bajutsu.serve.oidc import GITHUB_ACTIONS, PROVIDERS, OidcConfig
from bajutsu.serve.operations.config import (
    materialize_binding,
    restore_org_binding,
    restore_persisted_provider_settings,
    seed_orgs_from_bound_config,
)
from bajutsu.serve.operations.run_import import sweep_stale_imports
from bajutsu.serve.orgs import DEFAULT_ORG, org_weights
from bajutsu.serve.provider_store import LocalProviderSettingsStore, ProviderSettingsStore
from bajutsu.serve.scenarios import (
    LocalScenarioScope,
    LocalScenarioStore,
    ScenarioScope,
    ScenarioStore,
)
from bajutsu.serve.secrets import SecretStore
from bajutsu.serve.state import (
    JOB_KINDS,
    MAX_SESSION_BINDINGS,
    Job,
    Popen,
    ServeState,
    SessionManager,
    SharedBindings,
    StoreBundle,
    launch_digest,
)

if TYPE_CHECKING:
    from bajutsu.serve.group_notify import GroupSink

__all__ = [
    "JOB_KINDS",
    "SERVE_BACKENDS",
    "UNQUEUED_LINE",
    "Artifact",
    "ArtifactStore",
    "InMemoryLogBus",
    "Job",
    "LiveLineBudget",
    "LocalArtifactStore",
    "LocalScenarioScope",
    "LocalScenarioStore",
    "LogBus",
    "MissingServerExtra",
    "Popen",
    "RunExecutor",
    "ScenarioScope",
    "ScenarioStore",
    "ServeStartupError",
    "ServeState",
    "UnqueuedExecutor",
    "_int",
    "_scenario_path",
    "cancel_job",
    "crawl_command",
    "launchagent_plist",
    "list_crawl_runs",
    "list_fs",
    "list_runs",
    "list_scenarios",
    "list_simulators",
    "list_targets",
    "load_serve_config_file",
    "make_server",
    "mask_secret",
    "parse_byte_range",
    "range_reply",
    "record_command",
    "run_command",
    "run_job",
    "scenario_out_path",
    "serve",
    "target_build_info",
    "target_scenarios_dir",
    "triage_command",
    "unique_scenario_path",
    "valid_backend",
    "valid_run_id",
    "valid_udid",
]


# The values the deprecated `--backend` flag still accepts (BE-0449 unit 9). Both now build the same
# server, which queues every job for a worker, so the CLI only warns and ignores the flag; the next
# release removes it.
SERVE_BACKENDS: tuple[str, ...] = ("local", "server")

_logger = logging.getLogger(__name__)


def _session_ttl_from_env(raw: str | None, default: int) -> int:
    """Parse ``BAJUTSU_SESSION_TTL`` (seconds) defensively — operator-facing config deserves a clear
    error, not a bare ValueError. Unset/empty falls back to *default*; non-integer or non-positive
    values are rejected with a message naming the variable."""
    if not raw:
        return default
    try:
        ttl = int(raw)
    except ValueError:
        raise ValueError(
            f"BAJUTSU_SESSION_TTL must be a whole number of seconds, got {raw!r}"
        ) from None
    if ttl <= 0:
        raise ValueError(f"BAJUTSU_SESSION_TTL must be a positive number of seconds, got {ttl}")
    return ttl


def _max_concurrent_from_env(raw: str | None, *, var: str) -> int:
    """Parse a non-negative concurrency cap from *var* (unset/empty/0 = unlimited). A clear error
    beats a bare ValueError for operator-facing config; negatives and non-integers are rejected.
    Shared by the per-user (BE-0015 7c-3) and per-org (BE-0016 Tier B fairness) caps."""
    if not raw:
        return 0
    try:
        n = int(raw)
    except ValueError:
        raise ValueError(f"{var} must be a whole number, got {raw!r}") from None
    if n < 0:
        raise ValueError(f"{var} must be >= 0, got {n}")
    return n


_DEFAULT_MAX_PENDING_PER_ORG = 100


def _max_pending_from_env(raw: str | None) -> int:
    """Parse ``BAJUTSU_MAX_PENDING_PER_ORG`` (BE-0170): how many jobs one org may have held at the
    concurrency caps. Unset or empty keeps the default; 0 lifts the bound."""
    if not raw:
        return _DEFAULT_MAX_PENDING_PER_ORG
    return _max_concurrent_from_env(raw, var="BAJUTSU_MAX_PENDING_PER_ORG")


def _launch_org_weights(config: Path | None) -> dict[str, int]:
    """The `orgs.<name>.weight` values of the launch configuration (BE-0170), or none without one.

    Read here, once, rather than from whatever configuration a session binds later: a bundle an org
    uploads must not be able to raise that org's own share of the pool.
    """
    parsed = load_serve_config_file(config)
    return {} if parsed is None else org_weights(parsed[1])


_DEFAULT_RUN_RETENTION_DAYS = 30


def _run_retention_from_env(raw: str | None) -> int:
    """Parse ``BAJUTSU_RUN_RETENTION_DAYS`` — days a soft-deleted run stays in the trash before the
    lazy sweep purges it (BE-0239). Unset/empty falls back to the 30-day default; a value <= 0
    disables the automatic purge (trash kept until a manual purge); a non-integer is rejected with a
    message naming the variable, like the other operator-facing knobs."""
    if not raw:
        return _DEFAULT_RUN_RETENTION_DAYS
    try:
        return int(raw)
    except ValueError:
        raise ValueError(
            f"BAJUTSU_RUN_RETENTION_DAYS must be a whole number of days, got {raw!r}"
        ) from None


_DEFAULT_OIDC_MAX_TOKEN_AGE = 300  # seconds since `iat` past which a token is refused
_DEFAULT_OIDC_SESSION_TTL = 900  # seconds a machine session lives, capped by the token's `exp`


def _oidc_from_env() -> OidcConfig | None:
    """The deployment's OIDC settings, or None when it configures no expected audience (BE-0414).

    The audience is the one check an operator must not skip: a workflow chooses its own, so a
    deployment accepting any would accept a token minted for an unrelated service. Unset therefore
    disables the whole caller shape rather than defaulting to "accept whatever arrives" — the
    endpoint is not even opened (`gate.is_open`). The issuer defaults to the selected provider's
    own and is overridable for a self-hosted installation (GitHub Enterprise Server).
    """
    audience = os.environ.get("BAJUTSU_OIDC_AUDIENCE")
    if not audience:
        return None
    # `or`, not a `get` default: `get` substitutes only when the variable is *absent*, so a
    # blank `BAJUTSU_OIDC_PROVIDER=` — how a docker-compose entry or an unset Helm value
    # arrives — would reach `PROVIDERS.get("")` and fail the boot telling the operator the
    # value they deliberately left empty is wrong. Every sibling read here treats empty as unset.
    name = os.environ.get("BAJUTSU_OIDC_PROVIDER") or GITHUB_ACTIONS.name
    provider = PROVIDERS.get(name)
    if provider is None:
        raise ValueError(f"BAJUTSU_OIDC_PROVIDER must be one of {sorted(PROVIDERS)}, got {name!r}")
    return OidcConfig(
        provider=provider,
        audience=audience,
        issuer=os.environ.get("BAJUTSU_OIDC_ISSUER") or provider.issuer,
        max_token_age=_positive_seconds_from_env(
            "BAJUTSU_OIDC_MAX_TOKEN_AGE", _DEFAULT_OIDC_MAX_TOKEN_AGE
        ),
        session_ttl=_positive_seconds_from_env(
            "BAJUTSU_OIDC_SESSION_TTL", _DEFAULT_OIDC_SESSION_TTL
        ),
    )


def _positive_seconds_from_env(var: str, default: int) -> int:
    """A positive whole number of seconds from *var* — the same defensive parse, and the same
    variable-naming error, the other operator-facing duration knobs above get."""
    raw = os.environ.get(var)
    if not raw:
        return default
    try:
        seconds = int(raw)
    except ValueError:
        raise ValueError(f"{var} must be a whole number of seconds, got {raw!r}") from None
    if seconds <= 0:
        raise ValueError(f"{var} must be a positive number of seconds, got {seconds}")
    return seconds


def _joserfc_installed() -> bool:
    """Whether the JOSE library the OIDC exchange verifies with is importable (BE-0414).

    Checked without importing it, so the boot-time probe does not itself pull an `oauth`-extra
    dependency onto the default path the import guard protects.
    """
    from importlib.util import find_spec

    try:
        return find_spec("joserfc") is not None
    except (ImportError, ValueError):  # a partially-installed or shadowed package
        return False


def _report_scratch_dir() -> Path:
    # Real disk beside serve's other cached trees, since a container's `/tmp` is often held in memory.
    return _bajutsu_cache_root() / "report-scratch"


def _provider_settings_file(runs_dir: Path) -> Path:
    """The file both backends keep the Settings panel's provider choice in (BE-0184, BE-0449).

    One owner for the path, so a user who switches backends keeps reading the same saved choice.
    """
    return runs_dir.parent / "provider-settings.json"


class MissingServerExtra(ImportError):
    """A server-backend optional extra (an object-storage SDK, the PostgreSQL driver, Redis) is not
    installed.

    Carries the install hint and lets the CLI exit cleanly. Distinct from a plain ImportError so a
    genuine `bajutsu.*` import bug is never mistaken for a missing dependency and swallowed."""


def _build_state(
    *,
    runs_dir: Path,
    config: Path | None,
    scenarios_dir: Path | None,
    root: Path | None,
    baselines_dir: Path | None,
    max_concurrent: int,
    token: str | None,
    evidence: EvidenceTarget | None = None,
    cwd: Path | None = None,
    config_provenance: dict[str, str] | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ServeState:
    """Assemble the server's `ServeState` — the one place the serve seams are wired.

    The server keeps a queue, sessions, and an artifact store from the environment, or from local
    defaults under ``.bajutsu/`` where it names none, and queues every job for a ``bajutsu worker``:
    it never runs a job itself (BE-0449). *host* and *port* are the bind, from which a local start
    builds the URL its file store signs. The transport (stdlib vs uvicorn) is a separate choice."""
    resolved_baselines = baselines_dir or (
        scenarios_dir / "baselines" if scenarios_dir else Path("baselines")
    )
    # FastAPI, uvicorn, SQLAlchemy, and Alembic are base dependencies (BE-0449). What stays optional
    # is the client for a service the environment names: boto3 for s3://, the GCS SDK for gs://,
    # psycopg for PostgreSQL. If one is missing, surface one clear install hint rather than a raw
    # ImportError naming whichever module happened to load first.
    try:
        return _build_server_state(
            runs_dir=runs_dir,
            config=config,
            scenarios_dir=scenarios_dir,
            root=root or Path.cwd(),
            baselines_dir=resolved_baselines,
            max_concurrent=max_concurrent,
            token=token,
            evidence=evidence,
            host=host,
            port=port,
            cwd=cwd,
            config_provenance=config_provenance,
        )
    except ImportError as e:
        # Only a missing third-party extra earns the install hint. A failed `bajutsu.*` import is a
        # real bug, not a missing dependency — re-raise it so its own traceback survives.
        if e.name and e.name.split(".")[0] == "bajutsu":
            raise
        raise MissingServerExtra(
            "the server needs the optional extra for a service it is configured "
            "with — install with: pip install 'bajutsu[server,db,gcs]' (server adds boto3 "
            "for s3://, db adds psycopg for a PostgreSQL BAJUTSU_DATABASE_URL, gcs is only "
            "needed if BAJUTSU_SERVER_STORE or --evidence-store uses gs://)"
        ) from e


def _retiring_stale_routes[R](repo: R) -> R:
    """*repo* after it fails the queued jobs an older server left on the retired Android route.

    Returns *repo* itself (None for no database), so a caller wraps its construction in one call and
    keeps its own type for the rest of the startup wiring.
    """
    if repo is not None and (retired := cast(Any, repo).retire_stale_route_jobs()):
        _logger.warning(
            "failed %d queued Android job(s) from before the route split (BE-0518): %s",
            len(retired),
            ", ".join(retired),
        )
    return repo


# The count folds in the nested closures below (`_warn`, `make_bundle` and its org-store helpers),
# which ruff checks on their own, plus a flat run of independent startup checks (BE-0386).
def _build_server_state(  # noqa: C901, PLR0915
    *,
    runs_dir: Path,
    config: Path | None,
    scenarios_dir: Path | None,
    root: Path,
    baselines_dir: Path,
    max_concurrent: int,
    token: str | None,
    evidence: EvidenceTarget | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    cwd: Path | None = None,
    config_provenance: dict[str, str] | None = None,
) -> ServeState:
    """Wire the queue seams from the environment (the server backend, BE-0015/BE-0106/BE-0449).

    Postgres (``BAJUTSU_DATABASE_URL``) backs the job queue, sessions, and the system of record
    (BE-0106); one bucket named by ``BAJUTSU_SERVER_STORE`` (``s3://bucket/prefix`` or
    ``gs://bucket/prefix``, BE-0204) holds artifacts and scenarios — the same URI-based selector
    ``--evidence-store`` uses, kept as its own independent setting. With no bucket, a local start
    fills the gaps from the state directory beside the runs tree (BE-0449): a SQLite queue migrated
    here unless a database is configured, a generated secrets key for it, and a ``file://`` store
    that reads the default org's runs from the runs tree, whose URLs point at *host* and *port*. A
    bucket with no database is refused: the server runs no job itself, so it needs a queue, and a
    SQLite file per replica would split one. Every job goes to a worker (BE-0449). Server extras
    (SQLAlchemy, boto3, google-cloud-storage) are imported lazily so the default path stays SDK-free.

    Raises:
        ServeStartupError: A bucket is named with no database, among the other startup checks.
    """
    import os

    from bajutsu.serve.authz import ADMIN_TEAM_ENTRY_RE, admin_teams_unusable
    from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore
    from bajutsu.serve.server.baselines import ObjectBaselineStore
    from bajutsu.serve.server.collection_store import DbCollectionStore
    from bajutsu.serve.server.db import engine_from_url, repository_from_env
    from bajutsu.serve.server.db_executor import DbQueueExecutor
    from bajutsu.serve.server.local_keys import local_state_dir, machine_id
    from bajutsu.serve.server.local_start import (
        artifact_store,
        hosted_from_env,
        local_database_url,
        secrets_fernet,
    )
    from bajutsu.serve.server.oauth import GitHubOAuthClient
    from bajutsu.serve.server.object_store import artifact_prefix, org_prefix
    from bajutsu.serve.server.provider_store import DbProviderSettingsStore
    from bajutsu.serve.server.queue_logbus import QueueLogBus, live_log_bus_from_env
    from bajutsu.serve.server.scenarios import (
        LocalTreeScenarioStorage,
        ObjectScenarioStorage,
        StorageScenarioStore,
    )
    from bajutsu.serve.server.secrets import DbSecretStore
    from bajutsu.serve.server.sessions import _DEFAULT_TTL, SqlSessionStore

    # Read before any local default is created, so a malformed BAJUTSU_SERVER_STORE or BAJUTSU_HOSTED
    # fails without leaving a state directory behind.
    hosted = hosted_from_env(server_store_set=bool(os.environ.get("BAJUTSU_SERVER_STORE")))
    db_url = os.environ.get("BAJUTSU_DATABASE_URL") or None
    # The local defaults (BE-0449) live in one owner-only directory beside the runs tree.
    state_dir = local_state_dir(runs_dir)
    # Anchored as `ServeState` anchors it, so the store's baselines mount, the approve, and a run's
    # `--baselines` all name one directory (BE-0449).
    if not baselines_dir.is_absolute():
        baselines_dir = Path.cwd() / baselines_dir
    store, prefix, local_layout = artifact_store(
        runs_dir, state_dir, host=host, port=port, baselines_dir=baselines_dir
    )
    if not local_layout and not db_url:
        # The server runs no job itself (BE-0449), so a deployment without a queue could run
        # nothing. A bucket marks a deployment that may run several replicas, where a SQLite file
        # per replica would split the queue, so it gets no local default and must name its database.
        raise ServeStartupError(
            "BAJUTSU_SERVER_STORE names a bucket but BAJUTSU_DATABASE_URL is unset: the server "
            "queues every job for a `bajutsu worker` and runs none itself, so a bucket-backed "
            "deployment needs a database for its queue — set BAJUTSU_DATABASE_URL, or unset "
            "BAJUTSU_SERVER_STORE for a local start"
        )
    # Only a local start (no bucket) gets the default SQLite (BE-0449); a bucket was refused above
    # unless it names a database.
    local_db_url = local_database_url(state_dir) if local_layout and not db_url else None
    # `repository_from_env` migrates the default SQLite, since no operator will.
    repo = _retiring_stale_routes(repository_from_env(default_url=local_db_url))
    engine_url = db_url or local_db_url
    # Every start that reaches here has a database: the configured one, or a local start's SQLite.
    assert repo is not None and engine_url is not None
    _db_engine = engine_from_url(engine_url)
    _secrets_fernet = secrets_fernet(state_dir, local_database=local_db_url is not None)
    # GitHub OAuth login is optional: wired only when all three OAuth vars are set, else None (token
    # auth only). Once configured, sign-in and the viewer/editor role follow GitHub org/Team
    # membership (BE-0313); `BAJUTSU_OAUTH_ADMIN_TEAMS` names the server-wide admin Teams (a member of
    # any of them also clears the sign-in gate itself, so an admin can still sign in and repoint a
    # broken `orgs:` config).
    cid = os.environ.get("BAJUTSU_OAUTH_GITHUB_CLIENT_ID")
    secret = os.environ.get("BAJUTSU_OAUTH_GITHUB_CLIENT_SECRET")
    redirect = os.environ.get("BAJUTSU_OAUTH_GITHUB_REDIRECT_URI")
    oauth = (
        GitHubOAuthClient(client_id=cid, client_secret=secret, redirect_uri=redirect)
        if cid and secret and redirect
        else None
    )
    oauth_admin_teams = tuple(
        t.strip() for t in os.environ.get("BAJUTSU_OAUTH_ADMIN_TEAMS", "").split(",") if t.strip()
    )
    # Collected alongside each `print` below (nothing is configured to route through `oplog` this
    # early) so `serve()` can re-emit them once logging is live — see `ServeState.startup_warnings`.
    # Each entry pairs a stable *check* name with the human-readable *msg*, so an operator's alert can
    # key on `check=` -- a plain structured field `oplog` passes through as-is, not one it validates
    # the way it validates an `event` name -- instead of substring-matching free text that rewords
    # out from under it (BE-0352).
    startup_warnings: list[tuple[str, str]] = []

    def _warn(check: str, msg: str) -> None:
        # Print *and* collect in one call, so a later check can't do one without the other and
        # leave `server.startup_warning` silently missing a condition -- stderr would still show
        # the warning (a manual check passes) while the oplog-keyed alert never fires for it.
        print(f"bajutsu serve: {msg}", file=sys.stderr)  # noqa: T201
        startup_warnings.append((check, msg))

    # A half-configured deployment (one of the three BAJUTSU_OAUTH_GITHUB_* vars unset) falls back
    # to token auth silently -- or, with no BAJUTSU_SERVE_TOKEN either, to no auth at all -- while
    # the operator believes OAuth is gating it. This check is deliberately the opposite gate from
    # the three below it, which each read `oauth is None` as "token-auth-only, deliberately". Name
    # which of the two shapes this deployment fell into, since *token* is already a parameter here
    # (BE-0352).
    if oauth is None and any((cid, secret, redirect)):
        # Name which variable(s) are unset -- the three are all in scope here, and a typo'd variable
        # NAME (e.g. _REDIRECT_URL for _REDIRECT_URI) leaves all three look present in a quick .env
        # read; naming the actual unset one ends that hunt on the first line of the log.
        unset = [
            name
            for name, value in (
                ("BAJUTSU_OAUTH_GITHUB_CLIENT_ID", cid),
                ("BAJUTSU_OAUTH_GITHUB_CLIENT_SECRET", secret),
                ("BAJUTSU_OAUTH_GITHUB_REDIRECT_URI", redirect),
            )
            if not value
        ]
        fallback = (
            "the shared-token login is enabled instead"
            if token is not None
            else "no token is configured either, so the request gate is skipped entirely and every "
            "endpoint is served unauthenticated"
        )
        msg = (
            "GitHub OAuth is only partly configured — all three of BAJUTSU_OAUTH_GITHUB_CLIENT_ID, "
            f"_CLIENT_SECRET and _REDIRECT_URI must be set, but {', '.join(unset)} "
            f"{'is' if len(unset) == 1 else 'are'} unset; OAuth is off, so every GitHub sign-in "
            f"will 404 and {fallback}"
        )
        _warn("oauth_half_configured", msg)
    # Never lose an admin quietly to the rename itself: a deployment that adds the new plural name
    # but leaves the old singular one set (the likelier migration mistake — an operator remembers
    # one Team, not that the old name must go) has that Team silently drop out of both the role and
    # the sign-in gate, with `oauth_admin_teams` non-empty so the check below never fires. This check
    # is independent of whether the list ends up empty, so it runs even when it isn't.
    if oauth is not None and os.environ.get("BAJUTSU_OAUTH_ADMIN_TEAM"):
        msg = (
            "BAJUTSU_OAUTH_ADMIN_TEAM is retired and no longer read — rename it to "
            "BAJUTSU_OAUTH_ADMIN_TEAMS (comma-separated), folding in every Team it named"
        )
        _warn("admin_team_retired_name", msg)
    # Never lose every admin quietly. An empty list with OAuth wired means no login can ever
    # resolve to admin — whether because the rename's hard cutover (BE-0313's own precedent for
    # retiring BAJUTSU_OAUTH_ADMINS) left only the retired singular name set, or because the new
    # name was simply never set at all — and since this same list is now a sign-in credential, that
    # deployment also has no admin left to sign in and repair a broken `orgs:` block.
    if oauth is not None and not oauth_admin_teams:
        msg = (
            "BAJUTSU_OAUTH_ADMIN_TEAMS is empty, so no login will have admin access and no admin "
            "can sign in to repair a broken `orgs:` block"
        )
        _warn("admin_teams_empty", msg)
    malformed = [t for t in oauth_admin_teams if not ADMIN_TEAM_ENTRY_RE.fullmatch(t)]
    if oauth is not None and malformed:
        msg = (
            'BAJUTSU_OAUTH_ADMIN_TEAMS entries must each be "<github-org>/<team-slug>"; '
            f"these will never match: {malformed}"
        )
        # `oauth_callback` treats an entirely-malformed list as the same total lockout as an empty
        # one (`admin_teams_unusable`) -- match that severity here too, or the worst shape (every
        # entry malformed) gets the mildest boot message: a syntax note about one entry, not the
        # "no login will have admin access" consequence `admin_teams_empty`'s message names, which
        # never fires here since the list isn't empty (BE-0352).
        if admin_teams_unusable(oauth_admin_teams):
            msg += (
                " -- no entry is well-formed, so no login will have admin access and no admin can "
                "sign in to repair a broken `orgs:` block"
            )
        _warn("admin_teams_malformed", msg)

    # Sign-in gates the deployment on its own, but a worker has no credential except the token.
    if oauth is not None and token is None:
        _warn(
            "oauth_without_token",
            "GitHub OAuth is configured but BAJUTSU_SERVE_TOKEN is not — every worker is refused, "
            "so no queued job runs until a token is set",
        )

    # A CI job's own credential (BE-0414): wired only when an expected audience is configured. The
    # exchange spends each token's `jti` in the database, which every start now has (BE-0449).
    oidc = _oidc_from_env()
    if oidc is not None and token is None:
        # `oidc_exchange` refuses outright with no token configured; say so here, where an operator
        # is looking.
        _warn(
            "oidc_without_token",
            "BAJUTSU_OIDC_AUDIENCE is set but no token is — every exchange will be refused",
        )
    if oidc is not None and not _joserfc_installed():
        # Verification imports `joserfc` lazily, so a deployment missing the extra would otherwise
        # discover it as a 500 per exchange with no `oidc.denied` behind it. Say it once at boot,
        # where an operator is looking, rather than once per pipeline run where nobody is.
        _warn(
            "oidc_without_joserfc",
            "BAJUTSU_OIDC_AUDIENCE is set but 'joserfc' is not installed — it ships with the "
            "'oauth' extra (`uv sync --extra oauth`), and without it every OIDC exchange fails",
        )

    state = ServeState(
        runs_dir=runs_dir,
        config=config,
        scenarios_dir=scenarios_dir,
        root=root,
        baselines_dir=baselines_dir,
        # The startup config's directory and its Git provenance, as the local
        # backend always took them (BE-0449): a config's relative paths resolve from its own folder.
        cwd=cwd or Path.cwd(),
        config_provenance=config_provenance,
        max_concurrent=max_concurrent,
        max_concurrent_per_user=_max_concurrent_from_env(
            os.environ.get("BAJUTSU_MAX_CONCURRENT_PER_USER"),
            var="BAJUTSU_MAX_CONCURRENT_PER_USER",
        ),
        max_concurrent_per_org=_max_concurrent_from_env(
            os.environ.get("BAJUTSU_MAX_CONCURRENT_PER_ORG"),
            var="BAJUTSU_MAX_CONCURRENT_PER_ORG",
        ),
        max_pending_per_org=_max_pending_from_env(os.environ.get("BAJUTSU_MAX_PENDING_PER_ORG")),
        org_weights=_launch_org_weights(config),
        evidence=evidence,
        # Uploaded bundles (BE-0073) extract under the shared Bajutsu cache root, a sibling of the
        # Git source's own checkout cache — the server backend previously left this at ServeState's
        # bare `Path("uploads")` default (BE-0243), never overriding it here.
        uploads_dir=_bajutsu_cache_root() / "uploads",
        # The hosted object store the control plane signs worker upload/download URLs against, and
        # its tenant base prefix (BE-0160). The worker never receives these credentials — only signed
        # URLs — so it needs no cloud SDK of its own.
        object_store=store,
        object_store_prefix=prefix,
        run_retention_days=_run_retention_from_env(os.environ.get("BAJUTSU_RUN_RETENTION_DAYS")),
        local_file_store=local_layout,
        # A deployment setting, not implied by the repository (BE-0449): a hosted deployment drops
        # the file browser (BE-0108) and refuses the device takeover (BE-0185); a local start keeps
        # both.
        hosted=hosted,
        # Every job goes to the queue for a worker; the server never runs one itself (BE-0449). On a
        # local start, a job naming files by their paths here is routed to a worker on this machine
        # by its identity; a bucket-backed deployment keeps no state directory to hold one.
        executor=DbQueueExecutor(repo, machine_id=machine_id(state_dir) if local_layout else None),
        # Workers post their log lines while a queued job runs, so the bus accepts writes (in
        # memory, or Redis across replicas) and falls back to the uploaded console.log (BE-0449).
        logbus=QueueLogBus(
            repo,
            live_log_bus_from_env(),
            artifacts_fn=lambda org: ObjectStorageArtifactStore(
                store,
                prefix=artifact_prefix(org_prefix(prefix, org)),
                scratch_dir=_report_scratch_dir(),
            ),
        ),
        repository=repo,
        # A paused `record` on a worker waits for a person's answer in the jobs table, encrypted
        # under the same key as the stored secrets (BE-0449 unit 8).
        handoff_cipher=_secrets_fernet,
        # The authentication cluster (BE-0248): the shared token, the database-backed login-session
        # store (so sessions survive restarts), and the GitHub OAuth client + the server-wide admin
        # Teams (BE-0313).
        auth=SessionManager(
            token=token,
            sessions=SqlSessionStore(
                _db_engine,
                ttl=_session_ttl_from_env(os.environ.get("BAJUTSU_SESSION_TTL"), _DEFAULT_TTL),
            ),
            oauth=oauth,
            oauth_admin_teams=oauth_admin_teams,
            oidc=oidc,
        ),
        startup_warnings=tuple(startup_warnings),
    )
    # Jobs written before the id counter existed keep their ids, so raise the counter past them
    # before the first dispatch.
    repo.seed_job_ids()

    # Build the object-storage seams per org (BE-0015 multi-tenancy): each org's artifacts/
    # scenarios/baselines live under its own key prefix, and its scenario store only acknowledges
    # the targets that org owns. The scenario targets are read from the live config, so a config
    # opened later is reflected.
    def _apps_for_org(org: str, session: str | None, _org: str) -> list[str]:
        """`ScenarioStorage`'s (session, org) shape with the bundle's own org already bound.

        The org the storage passes is the one the scope was asked for, which is the org this bundle
        was built for — so it is ignored in favour of the bound one.
        """
        return _org_apps(session, org)

    def _org_apps(session: str | None, org: str) -> list[str]:
        # The target set follows the configuration the *asking session* is bound to (BE-0393 unit 2),
        # so a target only that session's config declares is still a known app.
        return state.targets_for(org, session)

    def make_bundle(org: str) -> StoreBundle:
        base = org_prefix(prefix, org)
        # Secrets are encrypted per org in the database (BE-0136), under the key `secrets_fernet`
        # guarantees.
        secrets: SecretStore = DbSecretStore(_db_engine, org, _secrets_fernet)
        # The per-org AI provider selection (BE-0229), in the database so a saved choice survives a
        # restart per org. Not sensitive, so it is stored in the clear.
        provider_settings: ProviderSettingsStore | None = DbProviderSettingsStore(_db_engine, org)
        # The org's evidence collections (BE-0574): a table row per collection, scoped by org.
        db_collections = DbCollectionStore(_db_engine, org)
        if local_layout and org == DEFAULT_ORG:
            # A local start keeps the default org's scenarios, baselines, and AI provider settings
            # on the local tree (BE-0449), as it already does that org's runs. A saved scenario then
            # lists back from the tree it was saved to, an approved baseline lands in the
            # `--baselines` directory a run reads, and the provider settings file stays the one
            # source of truth. Another org keeps the bucket layout, so no tenant writes into the
            # default org's tree.
            return StoreBundle(
                artifacts=ObjectStorageArtifactStore(
                    store, prefix=artifact_prefix(base), scratch_dir=_report_scratch_dir()
                ),
                scenarios=local_scenarios,
                baselines=LocalBaselineStore(baselines_dir),
                secrets=secrets,
                provider_settings=local_provider_settings,
                collections=local_collections,
            )
        # Scenarios are read from the bound config's local-tree dir, not this org's object-storage
        # prefix (BE-0324): a Git- or zip-sourced scenario is already extracted onto the control
        # plane's disk by the time a request arrives, so `list`/`read` resolve it from there. The
        # object storage still backs `save` (the hosted web editor / a `record` job) — the one
        # purpose `LocalTreeScenarioStorage` holds it for.
        # `_org_apps` takes (session, org); the bundle is built per org, so the org is bound here and
        # only the session is left for the storage to supply per call.
        object_scenarios = ObjectScenarioStorage(store, partial(_apps_for_org, org), prefix=base)
        return StoreBundle(
            artifacts=ObjectStorageArtifactStore(
                store, prefix=artifact_prefix(base), scratch_dir=_report_scratch_dir()
            ),
            scenarios=StorageScenarioStore(LocalTreeScenarioStorage(state, object_scenarios)),
            baselines=ObjectBaselineStore(store, prefix=base),
            secrets=secrets,
            provider_settings=provider_settings,
            collections=db_collections,
        )

    # The default org's local stores on a local start (BE-0449), taken before the default bundle
    # below overwrites the bare fields: `ServeState` built the scenario store over the bound
    # config's tree.
    local_scenarios = state.scenarios
    local_provider_settings = LocalProviderSettingsStore(_provider_settings_file(runs_dir))
    local_collections = state.collections
    state.org_stores = make_bundle
    # The default-org bundle backs the bare ServeState fields, so code paths that don't resolve an
    # org (and local-parity tests) keep working.
    default = make_bundle(DEFAULT_ORG)
    state.artifacts, state.scenarios, state.baselines, state.secrets = (
        default.artifacts,
        default.scenarios,
        default.baselines,
        default.secrets,
    )
    # A local start's history is the database now, so the runs already under `runs/`, and those
    # `bajutsu run` wrote from the command line, are indexed into it (BE-0449). A bucket-backed
    # deployment's runs tree is not where its artifacts live, so there is nothing to index there.
    if local_layout:
        repo.ensure_org(DEFAULT_ORG, slug=DEFAULT_ORG, name=DEFAULT_ORG)
        index_run_trees(state)
    return state


def _configure_oplog(state: ServeState) -> None:
    """Install the operational-logging channel for a serve process (BE-0055).

    Serve defaults to structured JSON; the process-lifetime redactor is seeded with the secrets
    that exist at startup (operator token, OAuth client secret, API key) so they can never reach a
    log line. Per-run ``${secrets.X}`` values are masked separately, run-scoped, on the worker.
    """
    from bajutsu.serve import oplog

    static = (
        state.auth.token,
        os.environ.get("ANTHROPIC_API_KEY"),
        os.environ.get("BAJUTSU_SERVE_TOKEN"),
        os.environ.get("BAJUTSU_OAUTH_GITHUB_CLIENT_SECRET"),
    )
    oplog.configure(
        fmt=os.environ.get("BAJUTSU_LOG_FORMAT") or "json",
        level=os.environ.get("BAJUTSU_LOG_LEVEL") or "INFO",
        secrets=tuple(v for v in static if v),
    )


def _emit_startup_warnings(state: ServeState) -> None:
    """Re-emit `_build_server_state`'s startup warnings (already printed to stderr, since nothing was
    configured that early) through the now-live log sink, under the registered
    `"server.startup_warning"` event. A separately-callable boot seam, like its two siblings below,
    rather than an inline loop in `serve()` — so a rename or drop of that event name from
    `oplog.EVENTS` has a direct test to fail, instead of only surfacing as a boot-time `ValueError`
    on the first deployment that actually has a startup warning to re-emit. Every check shares this
    one event name, so each entry also carries its own stable `check` field (`"oauth_half_configured"`,
    `"admin_team_retired_name"`, `"admin_teams_empty"`, `"admin_teams_malformed"`,
    `"oauth_without_token"`) — an operator's
    alert keys on `check=`, not on substring-matching a message that can reword out from under it. A
    no-op when `state.startup_warnings` is empty (local serve, or a server deployment with nothing to
    warn about) (BE-0352)."""
    for check, msg in state.startup_warnings:
        oplog.log_event(_logger, "server.startup_warning", msg, level=logging.WARNING, check=check)


def worker_platforms(config: Path | None, host: str | None = None) -> str:
    """The `--platform` list a worker beside this server needs, for the startup note (BE-0449).

    The platforms the bound config's targets require that this machine can drive. With no config,
    none readable, or none drivable here, the ones this machine can drive, as `scripts/serve.sh`
    advertises: the iOS Simulator only on macOS. A platform the host cannot drive is left out
    because a local worker refuses to start with it (BE-0450); its runs wait with the no-worker
    notice instead.

    Args:
        config: The bound config, or None.
        host: The host operating system; `backends.current_host_os()` when None (for tests).
    """
    from bajutsu.common.backends import IMPLEMENTED, PLATFORMS, current_host_os, host_os_for
    from bajutsu.serve.capabilities import PLATFORM_PREFIX
    from bajutsu.serve.helpers import target_capabilities

    machine = current_host_os() if host is None else host
    # Judged against the shipped default worker.yaml (every driver), since `scripts/serve.sh` starts
    # its worker with no `--worker-config`; the host is the one fact that can rule a platform out.

    def drivable(platform: str) -> bool:
        # An actuator with no driver yet drives nothing, as `filter_actuators` skips it too, and
        # `host_os_for` would raise for it.
        return any(
            a in IMPLEMENTED and ((hosts := host_os_for(a)) is None or machine in hosts)
            for a in PLATFORMS.get(platform, ())
        )

    found: set[str] = set()
    if config is not None:
        found = {
            cap.removeprefix(PLATFORM_PREFIX)
            for target in list_targets(config)
            for cap in target_capabilities(config, target)
            if cap.startswith(PLATFORM_PREFIX)
        }
    found = {p for p in found if drivable(p)}
    if not found:
        found = {"ios", "web", "android"} if machine == "darwin" else {"web", "android"}
    return ",".join(sorted(found))


def make_asgi_server(state: ServeState, host: str = "127.0.0.1", port: int = 8765) -> Any:
    """A uvicorn ``Server`` running the FastAPI control-plane app over *state*. uvicorn and the app
    (FastAPI) are base dependencies (BE-0449) but imported lazily — only when the ASGI transport is
    selected — so the CLI path stays server-free (`tests/serve/test_import_guard.py`). (Return type
    is Any so the module needn't import uvicorn to annotate it.)"""
    import uvicorn

    from bajutsu.serve.server.app import make_app

    # Derive the Host allowlist from the bound interface, exactly as make_server does for the stdlib
    # transport, so the ASGI gate enforces the same DNS-rebinding defense (BE-0121).
    state.allowed_hosts = gate.allowed_hosts(host)
    return uvicorn.Server(
        uvicorn.Config(make_app(state), host=host, port=port, log_level="warning")
    )


def serve(
    host: str,
    port: int,
    scenarios_dir: Path | None,
    config: Path | None,
    runs_dir: Path,
    root: Path | None = None,
    baselines_dir: Path | None = None,
    max_concurrent: int = 4,
    token: str | None = None,
    *,
    evidence: EvidenceTarget | None = None,
    asgi: bool = False,
    cwd: Path | None = None,
    config_provenance: dict[str, str] | None = None,
    group_sinks: dict[str, GroupSink] | None = None,
) -> None:
    state = _build_state(
        runs_dir=runs_dir,
        config=config,
        scenarios_dir=scenarios_dir,
        root=root,
        baselines_dir=baselines_dir,
        max_concurrent=max_concurrent,
        token=token,
        evidence=evidence,
        cwd=cwd,
        config_provenance=config_provenance,
        host=host,
        port=port,
    )
    # No startup sweep of uploads_dir: every entry is now a content-addressed cache keyed by its
    # sha256 (BE-0243), as valid a cache hit moments after a restart as one extracted just before
    # it — the same reason nothing sweeps the Git source's own checkout cache at startup either.
    _configure_oplog(state)
    # After `_configure_oplog`, the same placement `restore_persisted_provider_settings` below uses,
    # and for the same reason: a warning from before logging was live must still reach the live sink.
    _emit_startup_warnings(state)
    # What a run import that died mid-way left behind (BE-0510), swept before any request can hit it.
    sweep_stale_imports(state)
    # Restore the operator's last-saved provider/model/effort before the first request, so a restart
    # reflects it rather than resetting to the launch environment (BE-0184). After `_configure_oplog`
    # so a malformed-file warning reaches the live log sink; a no-op when nothing is persisted (BE-0101).
    restore_persisted_provider_settings(state)
    # Seed the launch config's `orgs:` block into the database, once per org row (BE-0375), so a
    # deployment upgrading from config-only org membership keeps admitting exactly who it did
    # before the database became the source. Shares the boot placement above for the same reason —
    # its "this entry is no longer read" warning must reach the live log sink — and re-runs at every
    # config rebind; a no-op without a database or a loadable config.
    seed_orgs_from_bound_config(state)
    # Wire the lazy restore (BE-0393 unit 6), so a session with no binding of its own inherits the
    # configuration its org last bound on that session's first request. Nothing runs here: the seam
    # fires on a slot miss, and stays inert on a deployment with no database to remember into.
    state.restore_binding = partial(restore_org_binding, state)
    # A hosted deployment may run several replicas, so its bindings live in the database, where each
    # replica reads them (BE-0521).
    if state.hosted and state.repository is not None:
        state.shared_bindings = SharedBindings(
            state.repository,
            partial(materialize_binding, state),
            launch=launch_digest(state.binding.config),
            capacity=MAX_SESSION_BINDINGS,
        )
    # A poll sweeps lapsed leases too, but with every worker stopped none arrives.
    if state.repository is not None:
        from bajutsu.serve.lease_reaper import start_lease_reaper

        start_lease_reaper(state)
    # Deliver group events to the operator's sinks (BE-0500), after the verdict and apart from it.
    if group_sinks:
        from bajutsu.serve.group_notify.runtime import start_group_notify

        state.group_sinks = group_sinks
        start_group_notify(state, os.environ)
    hint = str(config) if config else "open a config.yml in the UI"
    if not gate.allowed_hosts(host):
        # A wildcard bind can't enumerate its reachable hostnames, so the Host allowlist is off
        # (BE-0121). Say so, rather than silently downgrading the DNS-rebinding defense — CSRF stays
        # the cross-origin guard, and a non-loopback bind already requires a token.
        print(  # noqa: T201
            f"note: Host-header enforcement is off for the wildcard bind {host!r}; "
            "CSRF remains the cross-origin defense (BE-0121)"
        )
    if not asgi and state.local_file_store:
        # A local start's file store is read and written over signed URLs that only the FastAPI app
        # serves (BE-0449), so the stdlib transport would hand out links that 404.
        print("note: the local file store is served by the FastAPI transport; using --asgi")  # noqa: T201
        asgi = True
    # Jobs wait in the queue until a worker leases them (BE-0449); say how to start one, since
    # `bajutsu serve` executes none itself.
    from bajutsu.serve.server.local_start import loopback_base_url

    print(  # noqa: T201
        "note: jobs are queued for a worker; start one with "
        f"`bajutsu worker --server-url {loopback_base_url(host, port)} "
        f"--platform {worker_platforms(config)}` (`make serve` starts one for you)"
    )
    if asgi:
        # The FastAPI app over uvicorn — the transport the hosted backend will use; runnable now
        # with the local backend (a single-process ASGI server) so the path is exercised before
        # the hosted seams land.
        print(f"bajutsu serve (asgi) → http://{host}:{port}  (config: {hint} · Ctrl-C to stop)")  # noqa: T201
        make_asgi_server(state, host, port).run()
        return
    server = make_server(state, host, port)
    bound = server.server_address[1]
    print(f"bajutsu serve → http://{host}:{bound}  (config: {hint} · Ctrl-C to stop)")  # noqa: T201
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping…")  # noqa: T201
    finally:
        server.shutdown()
        server.server_close()
