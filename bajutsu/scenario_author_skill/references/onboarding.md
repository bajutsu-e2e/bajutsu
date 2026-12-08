# Onboard your app

This guide adds your own app as a target in `bajutsu.config.yaml`. You give its controls stable
identifiers, grade them with `bajutsu doctor`, and run a first scenario. Per-app differences live
in the target block ([concepts](../concepts.md)).

## Prerequisites

- The platform setup from the [quickstart](quickstart.md), [iOS](ios.md), or [Android](android.md).
- Permission to change the app's source so its controls carry identifiers.

## Give controls an identifier

A selector `id` matches the identifier below ([selectors](../reference/scenario/selectors.md)). A control without one needs a label selector instead.

| Platform | App sets | Bajutsu reads |
|---|---|---|
| iOS | `accessibilityIdentifier` | the XCUITest element identifier |
| Android | `resource-id` (Views `android:id`, Compose `testTag`) | `resource-id` with the package prefix stripped ([`_strip_pkg`](../../bajutsu/common/drivers/adb/_functions.py)) |
| Web | `data-testid` | the attribute named in [`driver.idAttributes`](../../bajutsu/common/config/schema/platform/web.py), default `data-testid` |

Rules for every platform:

- Name an id `<namespace>.<element>`, for example `auth.email`. The namespace is the text before the first dot ([`namespace_of`](../../bajutsu/common/doctor/_functions.py)).
- Keep each id unique on one screen. `doctor` grades a screen with a duplicate as `Blocked` ([`score`](../../bajutsu/common/doctor/_functions.py)).
- Declare the namespaces in `subject.idNamespaces`. An id outside them lowers the score ([`idNamespaces`](../reference/config.md#subject)).

On Android, add the [`IdentifierTool`](../../IdentifierTool/README.md) library. It sets Compose
`testTag` as a `resource-id`, including inside modal dialogs, and resolves Views ids. A Views id
must also exist as an `android:id` resource. On the web, name a different attribute with
`driver.idAttributes: [data-testid, id]`.

## Add the target

Create `bajutsu.config.yaml` at the repository root of your tests. Relative paths resolve against
the config file ([config reference](../reference/config.md#file-discovery-and-sources)). The config loader accepts each block below.

```yaml
targets:
  myapp-ios:
    platform: ios
    subject:
      id: com.example.myapp          # bundle id
      path: build/MyApp.app
      idNamespaces: [auth, home]
    paths: { scenarios: scenarios }
  myapp-android:
    platform: android
    subject:
      id: com.example.myapp          # package name
      path: app/build/outputs/apk/debug/app-debug.apk
      idNamespaces: [auth, home]
    paths: { scenarios: scenarios }
  myapp-web:
    platform: web
    subject:
      url: http://localhost:3000/    # the page under test
      idNamespaces: [auth, home]
    paths: { scenarios: scenarios }
```

Set `platform` and `subject.id`, or `subject.url` on the web ([subject](../reference/config.md#subject)). Nothing else is mandatory.
iOS also needs the runner set up as in [iOS](ios.md). The [config reference](../reference/config.md)
lists the other keys, such as `build`, `runsOn`, and `driver`.

## Read the doctor score

Run [`doctor`](../reference/generated/cli.md#bajutsu-doctor) with the app running on the screen to grade.

```bash
uv run bajutsu doctor --target myapp-web --backend web
```

```text
grade: Ready
idCoverage: 1.00 (3/3)
namespaceConformance: 1.00
duplicateIds: 0
```

| Line | Meaning |
|---|---|
| `idCoverage` | Actionable elements with an id, over all actionable elements ([`score`](../../bajutsu/common/doctor/_functions.py)) |
| `namespaceConformance` | Ids whose namespace is declared, over all ids |
| `duplicateIds` | Ids that appear more than once |

| Grade | When |
|---|---|
| `Ready` | Coverage is at least 0.9, every id is in a declared namespace, and no id repeats ([`doctor`](../reference/config.md#doctor)) |
| `Partial` | The screen is neither `Ready` nor `Blocked` |
| `Blocked` | No actionable element, a duplicate id, or coverage below 0.7 |

Under the grade, `doctor` lists every element missing an id and every off-namespace id. It
lists every duplicate too. Set the two coverage limits with [`doctor.idCoverageOk` and `doctor.idCoverageFail`](../../bajutsu/common/config/schema/doctor_config.py)
in the config. `--environment-only` checks the tools and skips the screen score ([`doctor.py`](../../bajutsu/cli/commands/doctor.py)).

## Run the first scenario

1. Write `first.yaml` in the scenarios directory with a short list of steps and one assertion.

    ```yaml
    scenarios:
      - name: sign in
        steps:
          - type: { text: "a@b.com", into: { id: auth.email } }
          - tap: { id: auth.submit }
          - wait: { for: { id: home.title }, timeout: 10 }
        expect:
          - exists: { id: home.title }
    ```

2. Lint it, then run it. A `PASS` line means the scenario held.

    ```bash
    uv run bajutsu lint <scenarios-dir>/first.yaml
    uv run bajutsu run --target myapp-web --backend web
    ```

Add `--score` to `run` to print the same grade from the run's own first launch ([`run`](../reference/generated/cli.md#bajutsu-run)).
For the next steps, see the [cookbook](../guides/cookbook.md).

## References

- [`bajutsu/common/doctor/`](../../bajutsu/common/doctor/)
- [`bajutsu/cli/commands/doctor.py`](../../bajutsu/cli/commands/doctor.py)
- [`bajutsu/common/config/schema/`](../../bajutsu/common/config/schema/)
- [`bajutsu/common/drivers/`](../../bajutsu/common/drivers/)
- [`IdentifierTool/`](../../IdentifierTool/README.md)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
