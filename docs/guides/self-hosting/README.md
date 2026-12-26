# Self-hosting

Run the web UI, a server, and workers on your own machines. Pick single-machine hosting for one Mac and one shared token. Pick the server deployment for a team, then add workers and operate it.

| Page | Covers |
|---|---|
| [Single machine](single-machine.md) | Keeping the web UI running on one Mac so a team reaches it over a private network. |
| [Server](server.md) | The control plane for a team, with GitHub sign-in, roles, organizations, a database, and an object store. |
| [API keys](api-keys.md) | Org and personal keys that let a script upload a run without a browser login. |
| [Registered environments](executors.md) | Register the workers and runners that sign a run, so it imports as `attested`. |
| [Workers](workers.md) | Adding Mac and Linux workers that lease queued jobs and upload results. |
| [Serve and workers](../../internals/serve-and-workers.md) | How the server and its workers share one job, for readers who want the model before the setup. |
| [Back up and restore](backup.md) | What the single node risks, and how to copy its data off the machine and restore it. |
| [Operations](operations.md) | Day-two tasks for a server you run, from reading logs to upgrading it. |
