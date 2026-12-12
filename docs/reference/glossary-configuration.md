# Glossary: configuration

These terms describe how Bajutsu finds, layers, and resolves a config. They also cover where a config can come from. They appear in alphabetical order. Each entry gives a short definition and links to the page that owns the topic. For the other terms, see [the glossary](glossary.md).

- **AI provider**: The adapter that supplies the AI backend. The `ai.provider` key picks it from `api-key`, `bedrock`, and `ant`. The other choices are `claude-code` and `none`. Providers register by name in a registry. A new provider is one more adapter. See [config](config.md). See [`registry.py`](../../bajutsu/common/ai/registry.py).
- **Alert poll interval**: The seconds between alert-guard checks while a wait is pending. It resolves from the scenario, then `--alert-poll-interval`, then the target. It defaults to 1 second. See [interrupts](scenario/interrupts.md). See [`alert_guard_config.py`](../../bajutsu/common/orchestrator/types/alert_guard_config.py).
- **Config layering**: The order that builds a target's effective config, weakest first. The layers are `defaults`, `extends` templates, the target block, then the scenario's `preconditions`. Mappings merge key by key. Lists replace whole, and `null` clears a key. See [config](config.md#layering). See [`_merge.py`](../../bajutsu/common/config/schema/_merge.py).
- **Config-relative paths**: The rule that a local config's path fields resolve against its own directory. Examples are `scenarios`, `baselines`, and `schemas`. Others are `goldens` and `subject.path`. The working directory plays no part. See [config](config.md#file-discovery-and-sources). See [`resolve.py`](../../bajutsu/common/config/resolve.py).
- **Config source**: Where a config came from, which sets its trust level. `operator` means a terminal, CI, or the config `serve` started with. `remote` means a Git config bound in the web UI. `uploaded` means a browser bundle. The worker's command policy keys on it. See [config hooks](config-hooks.md#run-policy). See [`command_policy.py`](../../bajutsu/common/capability/command_policy.py).
- **Effective**: The resolved config for one target. `resolve()` merges defaults, the target, and the platform block into an `Effective` object. The rest of the code reads that object instead of the raw YAML. See [architecture](../internals/architecture.md). See [`effective.py`](../../bajutsu/common/config/effective/effective.py).
- **Git config**: A config loaded from a Git repository subtree at a given ref through `--config`. The form is `github:<owner>/<repo>[@ref][:path]` or `git+https://...`. Bajutsu resolves the ref to a commit. It caches the checkout by that commit. For a private repository, the loader reads a token from the environment or `gh`. The manifest records its `configSource`. See [config](config.md#file-discovery-and-sources). See [server](../guides/self-hosting/server.md). See [`git_config_spec.py`](../../bajutsu/common/config_source/git_config_spec.py).
- **`idAttributes`**: The web target's `driver.idAttributes` list of HTML attributes that count as an id. The list has priority order. The default is `[data-testid]`. See [config](config.md). See [`web.py`](../../bajutsu/common/config/schema/platform/web.py).
- **Ignored settings**: The `runsOn.ignoredSettings` map that waives a launch setting the route lacks. Each entry carries a reason. Declaring a setting the route supports is an error. See [platform support](platform-support.md). See [`settings_support.py`](../../bajutsu/common/capability/settings_support.py).
- **Mailbox provider**: The mail service a target names under `services.mailbox`. The `email` step reads from it. The step fails when the target names none. See [data steps](scenario/steps-data.md). See [`mailbox.py`](../../bajutsu/common/mailbox.py).
- **`subject.context`**: The web target block that starts a scenario already signed in. It holds cookies, a Playwright storage-state file, and extra request headers. See [config](config.md). See [`web.py`](../../bajutsu/common/config/schema/platform/web.py).
- **Target template**: A named block under `templates` that a target or template folds in with `extends`. Bases come first. It takes any target key. It sits between `defaults` and the target's own block. See [config](config.md#layering). See [`_templates.py`](../../bajutsu/common/config/schema/_templates.py).
- **`when` block**: The declarative condition that decides whether a config command runs. It matches on scenario `tags` and `exclude`. It also matches on `targets` and `platforms`. The last keys are `routes` and `env`. It holds no expression or probe command. See [config hooks](config-hooks.md#when). See [`_conditions.py`](../../bajutsu/common/config/schema/_conditions.py).

## References

- [`docs/reference/config.md`](config.md)
- [`docs/reference/config-hooks.md`](config-hooks.md)
- [`docs/reference/platform-support.md`](platform-support.md)
- [`bajutsu/common/config/`](../../bajutsu/common/config/)
- [`bajutsu/common/config_source/`](../../bajutsu/common/config_source/)
- [`bajutsu/common/ai/`](../../bajutsu/common/ai/)
