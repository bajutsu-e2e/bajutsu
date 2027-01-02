"""`bajutsu serve` — launch the local web UI (Tier 1; not for CI)."""

from __future__ import annotations

import ipaddress
import logging
import os
from pathlib import Path

import typer
import yaml

from bajutsu.common import _yaml
from bajutsu.common.native_windows import unsupported_on_windows
from bajutsu.common.run_meta.files import DEFAULT_RUNS_DIR

# The notice a passed `--backend` prints (BE-0449). It names what replaced the flag, so an operator
# knows to drop it and to start a worker rather than wait for a removal to break their command.
BACKEND_DEPRECATION = (
    "warning: --backend is deprecated and ignored, and the next release removes it: `bajutsu "
    "serve` always queues every job for a `bajutsu worker` (start one beside the server; "
    "`make serve` does), with the queue and artifact store from BAJUTSU_DATABASE_URL and "
    "BAJUTSU_SERVER_STORE, or local defaults under .bajutsu/ when they are unset"
)

_log = logging.getLogger(__name__)


def _is_loopback(host: str) -> bool:
    """Whether binding `host` keeps the server private to this machine.

    Uses real loopback semantics (so `127.0.0.2`, `::1` in any form, etc. all count), plus the
    `localhost` name.
    """
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  # a hostname we can't classify — treat as non-loopback (needs a token)


# A token reachable over the network has to outlast guessing.
_MIN_TOKEN_LENGTH = 16


def _require_network_token(host: str, token: str) -> None:
    """Refuse to expose the server beyond loopback without a token that resists guessing."""
    if _is_loopback(host):
        return
    if not token:
        typer.echo(
            f"refusing to bind non-loopback host {host!r} without a token — "
            "pass --token or set BAJUTSU_SERVE_TOKEN"
        )
        raise typer.Exit(2)
    if len(token) < _MIN_TOKEN_LENGTH:
        typer.echo(
            f"refusing to bind non-loopback host {host!r}: the token must be at least "
            f"{_MIN_TOKEN_LENGTH} characters (`openssl rand -hex 24` makes one)"
        )
        raise typer.Exit(2)


def _refuse_removed_command_policy(*, upload_exec: str, allow_remote_build: bool) -> None:
    """Refuse the server-wide command options BE-0492 moved onto each worker, naming the new home.

    The worker that runs a config's commands now decides whether they run, so a value given to the
    server would silently decide nothing; failing loudly tells the operator where it went.
    """
    removed = [
        name
        for name, given in (
            ("--upload-exec", bool(upload_exec)),
            ("$BAJUTSU_UPLOAD_EXEC", bool(os.environ.get("BAJUTSU_UPLOAD_EXEC"))),
            ("--allow-remote-build", allow_remote_build),
            # A value that read as "off" before asked for nothing, so it need not stop the server.
            (
                "$BAJUTSU_ALLOW_REMOTE_BUILD",
                os.environ.get("BAJUTSU_ALLOW_REMOTE_BUILD", "").strip().lower()
                in {"1", "true", "yes", "on", "y", "t"},
            ),
        )
        if given
    ]
    if removed:
        typer.echo(
            f"{', '.join(removed)}: removed (BE-0492). Whether a config's commands run is now each "
            "worker's decision: set the commandExecution block of its worker.yaml (for example "
            "`remote: allow` in place of --allow-remote-build)"
        )
        raise typer.Exit(2)


def _bind_startup_config(config: str) -> tuple[Path | None, Path | None, dict[str, str] | None]:
    """Resolve `--config` to the served config path, its working directory, and its provenance.

    `--config github:…` binds a Git source at startup (BE-0063), the same way a local path does:
    materialize the checkout and serve from its root, so the config's relative scenarios/build/
    baselines resolve against the fetched tree. A non-spec value stays a local path.
    """
    if not config:
        return None, None, None
    from bajutsu.common.config_source import materialize, parse_config_spec, source_provenance

    spec = parse_config_spec(config)
    if spec is not None:
        try:
            mat = materialize(spec)
        except (OSError, ValueError) as e:
            typer.echo(f"--config {config}: {e}")
            raise typer.Exit(2) from None
        # Stamp the resolved commit so the UI's "view config" can show which commit this opaque
        # cache-path config was materialized from, not just the path (BE-0063).
        return mat.config_path, mat.root, source_provenance(spec, mat)
    # A local config's relative paths resolve from its own directory, so the served config behaves
    # the same wherever serve was started, matching the CLI and the Git bind (BE-0242). Resolve
    # config_path itself too — a run job passes it as `--config` to a subprocess launched with
    # cwd=cwd (the config's directory); left relative to the original launch cwd, that argument
    # would no longer resolve once cwd moves.
    config_path = Path(config).resolve()
    return config_path, config_path.parent, None


def serve(
    port: int = typer.Option(8765, "--port"),
    config: str = typer.Option(
        "", "--config", help="config to bind at startup; omit to open one from the UI"
    ),
    root: str = typer.Option(
        "", "--root", help="root the UI's file browser may explore (default: current directory)"
    ),
    scenarios: str = typer.Option(
        "", "--scenarios", help="override the app's scenarios dir (default: from config)"
    ),
    runs: str = typer.Option(DEFAULT_RUNS_DIR, "--runs", help="runs root to serve reports from"),
    baselines: str = typer.Option(
        "",
        "--baselines",
        help="visual-regression baselines dir (default: a `baselines` folder under --scenarios)",
    ),
    host: str = typer.Option("127.0.0.1", "--host"),
    max_concurrent_runs: int = typer.Option(
        4,
        "--max-concurrent-runs",
        help="cap on concurrently-running run/record jobs (0 = unlimited); over the cap a job waits",
    ),
    token: str = typer.Option(
        "",
        "--token",
        help="shared token required for every request (or set BAJUTSU_SERVE_TOKEN). "
        "Required to bind a non-loopback --host.",
    ),
    emit_launchagent: bool = typer.Option(
        False,
        "--emit-launchagent",
        help="print a launchd LaunchAgent plist for these flags and exit (self-hosting, BE-0016)",
    ),
    asgi: bool = typer.Option(
        False,
        "--asgi",
        help="serve the FastAPI app over uvicorn instead of the stdlib server",
    ),
    backend: str = typer.Option(
        "",
        "--backend",
        help="deprecated and ignored (BE-0449): the server always queues every job for a "
        "`bajutsu worker`; the queue, keys, and artifact store come from the environment, or from "
        "local defaults under .bajutsu/. Removed in the next release",
    ),
    upload_exec: str = typer.Option(
        "",
        "--upload-exec",
        hidden=True,
        help="removed (BE-0492): set commandExecution in each worker's worker.yaml",
    ),
    evidence_store: str = typer.Option(
        "",
        "--evidence-store",
        envvar="BAJUTSU_EVIDENCE_STORE",
        help="upload each completed run's evidence to object storage at this URI "
        "(s3://bucket/prefix or gs://bucket/prefix); the upload path picks the cloud lifecycle "
        "policy. The server holds the credentials and hands workers presigned PUT URLs, so a "
        "worker uploads without any cloud credentials of its own (BE-0110). Needs the s3 or gcs extra",
    ),
    allow_remote_build: bool = typer.Option(
        False,
        "--allow-remote-build",
        hidden=True,
        help="removed (BE-0492): set commandExecution.remote in each worker's worker.yaml",
    ),
    group_notify_config: str = typer.Option(
        "",
        "--group-notify-config",
        envvar="BAJUTSU_GROUP_NOTIFY_CONFIG",
        help="file of group-notify sinks a run-set request may select with its notify field, such "
        "as a github-check sink that publishes the group as a GitHub check run (BE-0500)",
    ),
) -> None:
    """Launch a local web UI to run scenarios and view their reports (Tier 1; not for CI).

    Without `--config`, open a config.yml from the UI's file browser (limited to `--root`).
    With `--token` (or $BAJUTSU_SERVE_TOKEN) every request must authenticate; binding a
    non-loopback `--host` requires one so the server is never exposed unauthenticated.
    With `--emit-launchagent`, print a LaunchAgent plist matching these flags (for self-hosting)
    and exit without starting the server. With `--asgi`, serve the same UI/API as a FastAPI app
    over uvicorn. The server runs no job itself: every job is queued for a `bajutsu worker`
    (`make serve` starts one beside the server). The FastAPI transport is used whenever the
    artifacts stay on this machine.
    """
    if (why := unsupported_on_windows("`bajutsu serve`")) is not None:
        typer.echo(why, err=True)
        raise typer.Exit(2)

    from bajutsu.serve import (
        SERVE_BACKENDS,
        MissingServerExtra,
        ServeStartupError,
        launchagent_plist,
    )
    from bajutsu.serve import serve as _serve

    resolved_token = token or os.environ.get("BAJUTSU_SERVE_TOKEN") or ""
    _require_network_token(host, resolved_token)

    if backend:
        # Deprecated for one release (BE-0449): a typo still fails loudly, and a known value only
        # warns, since both values now build the same server.
        if backend not in SERVE_BACKENDS:
            typer.echo(f"unknown --backend {backend!r} (available: {', '.join(SERVE_BACKENDS)})")
            raise typer.Exit(2)
        typer.echo(BACKEND_DEPRECATION, err=True)

    _refuse_removed_command_policy(upload_exec=upload_exec, allow_remote_build=allow_remote_build)

    # Resolve --evidence-store to a credentialed store now (BE-0110), failing fast with a clean hint
    # — not a traceback — on a malformed URI or a missing cloud SDK, mirroring the --asgi / --config
    # handling below. The server holds the credentials; workers upload via presigned PUT URLs.
    evidence = None
    if evidence_store:
        from bajutsu.common.run_meta.object_store import evidence_target_from_uri

        try:
            evidence = evidence_target_from_uri(evidence_store)
        except (ValueError, ImportError) as e:
            typer.echo(f"--evidence-store {evidence_store}: {e}")
            raise typer.Exit(2) from None

    if emit_launchagent:
        typer.echo(
            launchagent_plist(
                host=host,
                port=port,
                config=config or None,
                token=resolved_token or None,
            )
        )
        return

    group_sinks = {}
    if group_notify_config:
        from bajutsu.serve.group_notify import GroupNotifyConfigError, load_group_sinks

        try:
            group_sinks = load_group_sinks(Path(group_notify_config), os.environ)
        except GroupNotifyConfigError as e:
            typer.echo(f"--group-notify-config: {e}")
            raise typer.Exit(2) from None

    config_path, cwd, config_provenance = _bind_startup_config(config)

    _warn_retired_default_theme(config_path)

    try:
        _serve(
            host=host,
            port=port,
            scenarios_dir=Path(scenarios) if scenarios else None,
            config=config_path,
            runs_dir=Path(runs),
            root=Path(root) if root else Path.cwd(),
            baselines_dir=Path(baselines) if baselines else None,
            max_concurrent=max_concurrent_runs,
            token=resolved_token or None,
            evidence=evidence,
            asgi=asgi,
            cwd=cwd,
            config_provenance=config_provenance,
            group_sinks=group_sinks,
        )
    except ServeStartupError as e:
        # A startup check refused the settings (a `--port 0` for a local start, a malformed key):
        # say which, rather than a traceback.
        typer.echo(f"bajutsu serve: {e}")
        raise typer.Exit(2) from None
    except MissingServerExtra as e:
        # The server backend was selected without its optional extras: show the install hint and
        # exit cleanly rather than dumping a traceback (mirrors worker). Only this specific error is
        # caught — a plain ImportError (e.g. a real internal bug) keeps its traceback.
        typer.echo(str(e))
        raise typer.Exit(2) from None


def _warn_retired_default_theme(config_path: Path | None) -> None:
    """Warn when the startup config still sets the retired `ui.default_theme` key.

    The Web UI has exactly two appearance modes, chosen per browser in the UI, so serve no longer
    reads the key. The core loader drops `ui:` silently, so this warning is the one place an operator
    learns the key is inert. It never raises: the authoritative loader reports a missing or
    malformed config on its own path.
    """
    if config_path is None:
        return
    try:
        data = _yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return
    ui = data.get("ui") if isinstance(data, dict) else None
    if isinstance(ui, dict) and "default_theme" in ui:
        _log.warning(
            "ignoring ui.default_theme in %s: the key is no longer read; "
            "choose the appearance in the Web UI instead",
            config_path,
        )


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(serve)
