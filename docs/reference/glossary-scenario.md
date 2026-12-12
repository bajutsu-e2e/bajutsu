# Glossary: scenario language

This page defines the terms of the scenario language. Entries sit under topic headings, in alphabetical order. The [glossary](glossary.md) holds the general terms, and each entry links to the page that owns the topic.

## Steps

- **Text-editing steps**: Five steps edit a field's text. They are `clear` and `delete`. They also include `select`, `copy`, and `paste`. `select`, `copy`, and `paste` need the `textSelection` capability. See [input steps](scenario/steps-input.md#text-entry) and [`clear.py`](../../bajutsu/common/scenario/models/actions/clear.py).
- **`email`**: A step that waits for a new message and stores a regex capture from its body. The mailbox comes from `services.mailbox`. See [data steps](scenario/steps-data.md#email) and [`mailbox.py`](../../bajutsu/common/mailbox.py).
- **`eval`**: A step that runs a fixed pipeline of operations, such as `split` and `pick`, over a variable. It runs no code. See [data steps](scenario/steps-data.md#eval) and [`eval_step.py`](../../bajutsu/common/scenario/models/actions/eval_step.py).
- **`generate`**: A step that writes one generated value into a variable, such as a random string or a date. See [data steps](scenario/steps-data.md#generate) and [`generate.py`](../../bajutsu/common/scenario/models/actions/generate.py).
- **`handleSystemAlert`**: A step that waits for an iOS permission alert and taps one button. It answers at a chosen point, unlike an interrupt entry. See [app steps](scenario/steps-app-device.md#system-alerts) and [`handle_system_alert.py`](../../bajutsu/common/scenario/models/actions/handle_system_alert.py).
- **`installApp`**: A step that installs another device-group member's build on the step's device. It launches nothing. See [multi-target](scenario/multi-target.md#device-groups) and [`install_app.py`](../../bajutsu/common/scenario/models/actions/install_app.py).
- **`manual`**: A step that `record` writes for an operation a human performed. It always fails at `run`, so the author replaces it. See [data steps](scenario/steps-data.md#manual) and [`manual.py`](../../bajutsu/common/scenario/models/actions/manual.py).
- **`openUrl`**: A step that hands an absolute URL, such as a deep link, to the OS on iOS and Android. See [app steps](scenario/steps-app-device.md#navigation) and [`open_url.py`](../../bajutsu/common/scenario/models/actions/open_url.py).
- **`parallel`**: A step that sends 2 to 32 `http` steps together and waits for every one. See [data steps](scenario/steps-data.md#parallel) and [`parallel.py`](../../bajutsu/common/orchestrator/actions/handlers/parallel.py).
- **`parseJson`**: A step that reads JSON text and copies values into variables by path. It writes every value or none. See [data steps](scenario/steps-data.md#parsejson) and [`parse_json.py`](../../bajutsu/common/scenario/models/actions/parse_json.py).
- **`press`**: A step that sends one key from a fixed list, such as `Enter`, with an optional `count`. A backend without the key's capability fails preflight. See [input steps](scenario/steps-input.md#keys) and [`press.py`](../../bajutsu/common/scenario/models/actions/press.py).
- **`scroll`**: A condition wait that scrolls until the `to` element's center is on screen. It fails after `maxScrolls`. See [input steps](scenario/steps-input.md#gestures) and [`scroll.py`](../../bajutsu/common/orchestrator/actions/handlers/scroll.py).
- **`selectPhotos`**: A step that taps cells by index in an open system photo picker, then confirms. See [input steps](scenario/steps-input.md#pickers-and-files) and [`select_photos.py`](../../bajutsu/common/scenario/models/actions/select_photos.py).
- **`setMocks`**: A step that replaces the app's whole stub table mid-scenario. An empty list removes every stub. See [network](scenario/network.md) and [`control_channel.py`](../../bajutsu/common/orchestrator/control_channel.py).
- **`setPickerValue`**: A step that moves one picker wheel to the row with a matching value. It runs on iOS XCUITest and Android. See [input steps](scenario/steps-input.md#pickers-and-files) and [`set_picker_value.py`](../../bajutsu/common/scenario/models/actions/set_picker_value.py).
- **`setPrimaryTarget`**: A top-level step that moves the primary target. It changes routing and nothing else. See [multi-target](scenario/multi-target.md#setprimarytarget) and [`target_roster.py`](../../bajutsu/common/orchestrator/loop/target_roster.py).
- **`totp` and `otp`**: `totp` computes a time-based one-time password from a base32 secret. A `name` registers a generator that a later `otp` step reads. See [data steps](scenario/steps-data.md#totp-and-otp) and [`totp.py`](../../bajutsu/common/scenario/models/actions/totp.py).
- **`websocket`**: A step that opens a WebSocket connection and sends messages. It reads frames until one matches, and never observes the app's own traffic. See [data steps](scenario/steps-data.md#websocket) and [`websocket.py`](../../bajutsu/common/orchestrator/actions/handlers/websocket.py).

## Assertions

- **Golden**: The `golden` assertion, which compares the live element tree with a recorded file. See [assertions](scenario/assertions.md#golden) and [`golden_context.py`](../../bajutsu/common/assertions/evaluate/golden_context.py).
- **`streamEvents`**: An assertion over the events an `http` step saved from a Server-Sent Events response. It checks names, order, and count. See [assertions](scenario/assertions.md#streamevents) and [`stream_events_eval.py`](../../bajutsu/common/assertions/stream_events_eval.py).
- **Visual assertion**: The `visual` assertion, which compares a fresh screenshot with a stored baseline. It passes within `threshold`, and `bajutsu approve` promotes baselines. See [assertions](scenario/assertions.md#visual) and [`visual/`](../../bajutsu/common/assertions/visual/).

## Selectors

- **`css` selector**: A selector field for web, for an element that no id, label, or role reaches. It stands alone and takes standard CSS. See [selectors](scenario/selectors.md#css) and [`css_target.py`](../../bajutsu/common/orchestrator/css_target.py).
- **`tag` selector**: A selector field for web that matches an HTML element name such as `nav`. It combines with every field except `css`. See [selectors](scenario/selectors.md#tag) and [`element_selector.py`](../../bajutsu/common/scenario/models/element_selector.py).

## Control flow and reuse

- **File-scoped components**: A `components:` map in a scenario file that names step lists for `use` steps. A bare name resolves in that map. See [control flow](scenario/control-flow.md#use-and-components) and [`expand.py`](../../bajutsu/common/scenario/expand.py).
- **`group`**: A step that names a run of steps, which the report folds under the name. It adds no runtime behavior. See [control flow](scenario/control-flow.md#group) and [`group.py`](../../bajutsu/common/scenario/models/steps/group.py).
- **Target group**: A step with `target` and nested `steps` but no action. It names one target for the whole run. See [multi-target](scenario/multi-target.md#setting-a-target-for-many-steps) and [`step.py`](../../bajutsu/common/scenario/models/steps/step.py).
- **`while`**: A bounded loop that repeats steps while a condition holds. It needs `maxIterations` from 1 to 100. See [control flow](scenario/control-flow.md#while) and [`while_.py`](../../bajutsu/common/scenario/models/steps/while_.py).

## Scenario features

- **Device group**: A `targets: [[a, b]]` entry whose targets share one device, like two builds of one app. The backend needs the `deviceGroup` capability. See [multi-target](scenario/multi-target.md#device-groups) and [`pipeline.py`](../../bajutsu/common/runner/pipeline.py).
- **`hooks.use` component**: A reusable file with a preparation and its teardown. A target or scenario applies it under `hooks.use` with `with` parameters. See [config hooks](config-hooks.md#components) and [`hook_component.py`](../../bajutsu/common/scenario/models/hook_component.py).
- **Interrupt forms**: The three shapes of an `interrupts` entry: `condition`, `systemAlert`, or `tipKit`. Mixing the keys of two forms fails at load. See [interrupts](scenario/interrupts.md#forms) and [`interrupt.py`](../../bajutsu/common/scenario/models/steps/interrupt.py).
- **Interrupt layers**: The target's `hooks.interrupts` and the scenario's `interrupts` combine form by form. A scenario system-alert entry replaces the target's for the same prompt. See [interrupts](scenario/interrupts.md#layers) and [`_merge.py`](../../bajutsu/common/config/schema/_merge.py).
- **Network mocks**: The `mocks` list, whose stubs answer matching requests with a canned response. The first match in declared order wins. See [network](scenario/network.md#mocks) and [`mocks`](../../bajutsu/common/scenario/models/mocks/).
- **`permissions`**: The scenario field that grants or revokes an OS permission before launch. No prompt appears. See [phases](scenario/phases.md#permissions) and [`scenario.py`](../../bajutsu/common/scenario/models/scenario/scenario.py).
- **Primary target**: In a multi-target scenario, the first name in `targets`, or the `primaryTarget`. A step that omits `target` runs on it. See [multi-target](scenario/multi-target.md#keys) and [`_targets.py`](../../bajutsu/common/scenario/models/scenario/_targets.py).
- **Schema version gate**: The `schema` key, default 1. A version the tool does not read fails the load. See [scenario file](scenario/README.md#schema-version-gate) and [`load.py`](../../bajutsu/common/scenario/load.py).
- **System alert entry**: An `interrupts` entry shaped `systemAlert: <prompt>` with a `choice`. It answers an OS prompt by kind, such as `notifications` or `tracking`, and never matches button text. It works in any language the label table covers. It ignores any other prompt. See [interrupts](scenario/interrupts.md#system-alert-entries) and [`alert_guard_config.py`](../../bajutsu/common/orchestrator/types/alert_guard_config.py).

## References

- [`docs/reference/scenario/`](scenario/README.md)
- [`docs/reference/config-hooks.md`](config-hooks.md)
- [`bajutsu/common/scenario/models/`](../../bajutsu/common/scenario/models/)
- [`bajutsu/common/orchestrator/`](../../bajutsu/common/orchestrator/)
- [`bajutsu/common/assertions/`](../../bajutsu/common/assertions/)
- [`bajutsu/common/config/schema/_merge.py`](../../bajutsu/common/config/schema/_merge.py)
