# Run the web UI on one Mac

Keep the [web UI](../web-ui.md) running on one Mac so a team reaches it over a private network. The server and its worker share the Mac's disk, and the iOS Simulator runs on that Mac. For more than one user, a database, or more than one worker, use [the server deployment](server.md).

## Prerequisites

- A Mac that stays logged in. The Simulator needs a GUI login.
- A checkout with `make setup` done, and a config file for the app under test.
- A private network path to the Mac, such as a tailnet. The UI has no user accounts in this mode.

## The GUI constraint

The Simulator needs a logged-in user's desktop. Run the server as a per-user LaunchAgent, never a LaunchDaemon, and keep that user logged in. A LaunchDaemon starts before login and cannot reach the Simulator. The plist builder is [`launchagent.py`](../../../bajutsu/serve/launchagent.py).

## Generate and load the LaunchAgent

1. Generate a token with `openssl rand -hex 24`. Read it into the environment so it stays out of
   the command line and the shell history:

   ```sh
   read -r -s BAJUTSU_SERVE_TOKEN && export BAJUTSU_SERVE_TOKEN
   ```

2. Print the plist for your flags. The command prints and exits without starting a server:

   ```sh
   uv run bajutsu serve --emit-launchagent --host 127.0.0.1 --port 8765 \
     --config bajutsu.config.yaml > ~/Library/LaunchAgents/com.bajutsu.serve.plist
   ```

3. Load it with `launchctl`:

   ```sh
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.bajutsu.serve.plist
   ```

4. Stop it with `launchctl bootout gui/$(id -u)/com.bajutsu.serve`.

What the plist holds ([`launchagent.py`](../../../bajutsu/serve/launchagent.py)):

| Key | Value |
|---|---|
| `Label` | `com.bajutsu.serve` |
| `ProgramArguments` | The current Python interpreter, then `-m bajutsu serve --host <h> --port <p>` and `--config` when given. |
| `WorkingDirectory` | The directory you ran the command in, so a relative config resolves. |
| `RunAtLoad`, `KeepAlive` | `true`: start at login and restart on exit. |
| `StandardOutPath`, `StandardErrorPath` | `~/Library/Logs/bajutsu-serve.out.log` and `~/Library/Logs/bajutsu-serve.err.log`, with `~` expanded. |
| `EnvironmentVariables` | `BAJUTSU_SERVE_TOKEN`, only when a token was given by `--token` or the environment. |

The token sits in the plist, not in `ProgramArguments`, so `ps` does not show it. Protect the plist like a credential.

## Start a worker

The server runs no job itself, and the plist starts no worker. Without a worker every run stays queued. `make serve` starts one for you ([`scripts/serve.sh`](../../../scripts/serve.sh)), but a LaunchAgent runs `bajutsu serve` directly.

Start a worker from the same logged-in desktop:

```sh
export BAJUTSU_TOKEN="$BAJUTSU_SERVE_TOKEN"
uv run bajutsu worker --server-url http://127.0.0.1:8765 \
  --platform ios,web --server-state-dir ./.bajutsu
```

| Option | Why |
|---|---|
| `--platform` | The backends this worker drives. Default: `ios`. List every platform the config's targets need ([`worker.py`](../../../bajutsu/serve/cli/worker.py)). |
| `--server-state-dir` | The server's `.bajutsu` directory. The worker reads the machine id there and takes the jobs that name files by their paths on this Mac ([`worker.py`](../../../bajutsu/serve/cli/worker.py)). |

`--server-state-dir` is `.bajutsu` beside the server's `--runs` directory. The worker and the server must see the same config, runs, and baselines paths. The repository generates no plist for the worker. Keep it alive with a LaunchAgent you write yourself. Worker options are in [workers](workers.md).

## Network exposure

The bind rules come from [`serve.py`](../../../bajutsu/serve/cli/serve.py) and [`gate.py`](../../../bajutsu/serve/gate.py).

| Bind | Rule |
|---|---|
| `127.0.0.1` (default) | Reachable from this Mac only. No token needed. |
| Any other address | The server refuses to start without a token (exit 2). |
| `0.0.0.0` or `::` | Host-header checking is off, so a proxy may use any name. Cross-origin requests stay blocked. |

Bind to the Mac's tailnet address, or keep loopback and front it with `tailscale serve --bg 8765`. Never expose the port to the public internet: this mode has one shared token and no roles.

## Token authentication

With a token set, every request must carry it ([`is_authorized`](../../../bajutsu/serve/gate.py)). The index page, the frontend modules, and the login endpoint stay open ([`is_open`](../../../bajutsu/serve/gate.py)).

- A browser opens the UI and enters the token once. It then holds a `cookie` for the login (`SameSite=Strict`, set in [`handler.py`](../../../bajutsu/serve/handler.py)).
- A script sends `Authorization: Bearer <token>`.
- A request with an `Origin` header must match the `Host`. Another site then cannot drive the UI ([`csrf_ok`](../../../bajutsu/serve/gate.py)).
- Every holder of the token has full access, including binding configs and setting secrets. Roles and per-user audit need [the server deployment](server.md).

## Server state

A local start keeps its state in `.bajutsu`, beside the runs directory ([`local_keys.py`](../../../bajutsu/serve/server/local_keys.py)).

| File | Holds |
|---|---|
| `queue.db` | The job queue and run history, a SQLite database. |
| `secrets.key` | The key that encrypts stored secrets. |
| `store-signing.key` | The key that signs the local store's URLs. |
| `machine-id` | The server machine's identity, used to route jobs to a worker on this Mac. |
| `serve.lock` | Held while a server runs. A second server on the same directory refuses to start. |

The directory is `0700`, readable by its owner alone, and the key files are `0600`. The server refuses a symlink, a foreign owner, or a loose mode rather than repairing it. Back up `.bajutsu` with the runs directory. See [operations](operations.md).

## References

- [`bajutsu/serve/launchagent.py`](../../../bajutsu/serve/launchagent.py)
- [`bajutsu/serve/gate.py`](../../../bajutsu/serve/gate.py)
- [`bajutsu/serve/cli/serve.py`](../../../bajutsu/serve/cli/serve.py)
- [`bajutsu/serve/cli/worker.py`](../../../bajutsu/serve/cli/worker.py)
- [`bajutsu/serve/server/local_keys.py`](../../../bajutsu/serve/server/local_keys.py)
- [`bajutsu/serve/server/local_start.py`](../../../bajutsu/serve/server/local_start.py)
- [`scripts/serve.sh`](../../../scripts/serve.sh)
- [`bajutsu/serve/handler.py`](../../../bajutsu/serve/handler.py)
