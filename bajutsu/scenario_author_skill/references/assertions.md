# Assertions

An assertion is one machine-checkable condition. This page covers every kind, where assertions may appear, and how they run. It also lists the options of each kind.

The docs build generates the field tables: [assertion models](../generated/scenario-assertions.md). Pass or fail comes from assertions alone, never from an AI call. See [concepts](../../concepts.md).

## Form

An assertion is a map with a single kind key. Two kinds in one map, or none, fail to load ([`assertion.py`](../../../bajutsu/common/scenario/models/assertions/assertion.py)).

| Modifier | Meaning |
|---|---|
| `from` | The natural-language phrase the assertion came from. `run` ignores it. |
| `target` | The declared target to check. Allowed only on a top-level `expect` entry. See [multi-target](multi-target.md). |

`from` and `target` are not kinds, so they do not count toward the one-kind rule.

### Where assertions appear

| Position | Shape | Evaluation |
|---|---|---|
| `steps[].assert` | List | All entries must pass. The step fails with the reasons of the entries that did not pass, joined by `;` ([`evaluate/`](../../../bajutsu/common/assertions/evaluate/)). An empty list fails to load. |
| `expect` | List | Run after `steps`. Any entry that does not pass fails the scenario. |
| `if.condition`, `while.condition` | One assertion | A single read decides the branch or loop. |
| `interrupts[].condition` | One assertion | Decides whether the interrupt handler runs. |

### Polling

A step `assert` and the `expect` block re-read the screen until all pass or the budget ends. The budget is the `BAJUTSU_MIN_WAIT_TIMEOUT` floor in seconds. The floor is `0` when unset. The default is one read ([`_functions.py`](../../../bajutsu/common/orchestrator/loop/_functions.py)). Put a [wait](waits.md) before an assertion on a screen still changing.

A tree re-read cannot change `clipboard` / `visual` / `var` / `streamEvents` / the network kinds. The run reads them once, and polling stops when they alone still do not pass.

## Kinds

| Kind | Checks | Needs |
|---|---|---|
| `exists` | An element is present, or absent with `negate`. | |
| `enabled` | The element lacks the `notEnabled` trait. | |
| `disabled` | The element has the `notEnabled` trait. | |
| `selected` | The element has the `selected` trait. | |
| `value` | The element's value matches. | |
| `label` | The element's label matches. | |
| `count` | The number of matching elements. | |
| `attribute` | One HTML attribute of an element. | `elementAttribute` (web) |
| `clipboard` | The device pasteboard text. | Device control (iOS Simulator, Android) |
| `var` | A variable an earlier step wrote. | |
| `request` | Network exchanges the app made. | Network observation |
| `requestSequence` | Requests observed in order. | Network observation |
| `responseSchema` | A response body against a JSON Schema. | Network observation, `schema` extra |
| `event` | Analytics events the app sent. | Network observation |
| `streamEvents` | Events saved from an `http` stream step. | |
| `visual` | A screenshot against a baseline image. | `screenshot` |
| `golden` | The element tree against a recorded golden file. | |

A scenario that needs a capability its backend lacks stops at preflight, before any device work. [`capability_preflight.py`](../../../bajutsu/common/capability/capability_preflight.py) does the check. Each kind's model is in [`models/assertions/`](../../../bajutsu/common/scenario/models/assertions/).

## Element kinds

### Selector resolution by kind

| Kind | Selector | Matches required |
|---|---|---|
| `exists`, `count` | Written inline (`exists`) or under `sel` (`count`) | Any number. `exists` needs one or more, and with `index` it needs the element at that position, so `index: 3` needs at least four matches. `count` counts them and ignores `index`. |
| `value`, `label`, `attribute` | Under `sel` | Exactly one, by the [uniqueness rule](selectors.md#resolution). |
| `enabled`, `disabled`, `selected` | The selector itself | Exactly one. |

A kind that needs one element fails with the resolution error on no match or an ambiguous match. See [`_common.py`](../../../bajutsu/common/assertions/_common.py). A `css` selector follows the same rules over visible matches. A `css` string the browser refuses fails even a negated `exists`. Without `css`, a negated `exists` also fails over [an iframe the driver cannot place](selectors.md#web-iframes).

### `exists`

```yaml
- exists: { id: home.title }
- exists: { id: home.spinner, negate: true }
```

The selector fields sit beside `negate`, which defaults to `false`. `negate: true` passes when no element matches. `negate` belongs to `exists` alone ([`exists.py`](../../../bajutsu/common/scenario/models/assertions/exists.py)).

### `value` and `label`

```yaml
- value: { sel: { id: counter.value }, equals: "3" }
- label: { sel: { id: home.title }, matches: "^Home" }
```

| Field | Rule |
|---|---|
| `sel` | The element selector. |
| `equals` | The text equals the string exactly. |
| `contains` | The text contains the string. |
| `matches` | A regex found anywhere in the text (`re.search`). |

Write a single operator from `equals`, `contains`, and `matches`. An empty `contains` or `matches` fails to load, because it would match every value. A `${...}` token that substitutes to an empty string fails the assertion at run time. The reason names the field, not the value. An element with no value or label fails every operator. Values are strings: quote a number ([`text_match.py`](../../../bajutsu/common/scenario/models/assertions/text_match.py)).

### Rejected values

The loader refuses a regex that does not compile, in selectors and assertions alike. It also refuses an empty `labelMatches` or `$matches`. A negative count and an infinite or NaN number fail to load too.

Some tokens get substituted: `params`, `row`, `vars`, `secrets` and `hooks`. A regex that holds one loads as written. The runner checks it after substitution. Any other `${...}` text is literal, so the loader checks it as written. A token that no component or data row fills is literal too. A rejected result fails the step or the `expect` phase. The reason names the field and omits the value.

### `count`

Write `sel` and one of `equals`, `atLeast`, and `atMost`, each an integer ([`count_match.py`](../../../bajutsu/common/scenario/models/assertions/count_match.py)). Example: `count: { sel: { idMatches: "list.row.*" }, atLeast: 2 }`.

### `enabled`, `disabled`, `selected`

The value is the selector itself, with no `sel` key: `enabled: { id: auth.submit }`.

### `attribute`

```yaml
- attribute: { sel: { id: docs.link }, name: href, contains: bajutsu }
- attribute: { sel: { id: panel }, name: aria-busy, absent: true }
```

| Field | Rule |
|---|---|
| `sel` | The element selector. |
| `name` | A valid HTML attribute name, passed to the browser as written. |
| `equals`, `contains`, `matches`, `absent` | Exactly one. `absent` takes only `true`. An empty `contains` or `matches` fails to load. |

The web backend reads the attribute when the assertion runs. Other backends fail preflight ([`attribute_match.py`](../../../bajutsu/common/scenario/models/assertions/attribute_match.py)).

## Network kinds

These read the exchanges the run observed. [network](network.md) owns the matcher fields, the collector, and mocks. The kinds come from [`network.py`](../../../bajutsu/common/assertions/network.py) and [`schema.py`](../../../bajutsu/common/assertions/schema.py).

| Kind | Value | Behavior |
|---|---|---|
| `request` | A matcher | Passes with one or more matches. With `count`, the number of matches must equal it. |
| `requestSequence` | A list of one or more matchers | Each matcher matches a distinct exchange later than the previous one. Other traffic may interleave. |
| `event` | A matcher with `count` as `equals`, `atLeast`, or `atMost` | Filters by endpoint, `query`, and `body`. Passes with one or more matches unless `count` says otherwise. |
| `responseSchema` | `request` and `schema` | Validates the first matching exchange's JSON response body against the schema file. |

- In one block, two `request` entries with no `count` need two different exchanges.
- A `request` or `event` matcher needs at least one criterion. An empty `urlMatches`, `pathMatches`, or `bodyMatches` fails to load. An empty `query` or `body` map fails to load.
- `responseSchema` resolves `schema` in the schemas directory. A path that leaves it fails. The directory is `--schemas`, else the target's `paths.schemas`, else `schemas/` beside the scenario. See [`paths.py`](../../../bajutsu/common/config/schema/paths.py).
- `responseSchema` works in `expect` and in a step-level `assert`. A step-level entry reads the exchanges observed up to that step. Placed before the request, it fails with "no matching exchange". The same entry in `expect` reads the whole timeline.
- A `query` or `body` value must be a quoted string, an operator map, or a nested map/list (`body` alone).

## `clipboard`

```yaml
- clipboard: { equals: "COUPON123" }
- clipboard: { matches: "COUPON-\\d+" }
```

Write one of `equals` and `matches`. An empty `matches` fails to load. With no device-control channel, it fails with `no clipboard read (device control unavailable)`. See [`_functions.py`](../../../bajutsu/common/assertions/evaluate/_functions.py) and [`clipboard_match.py`](../../../bajutsu/common/scenario/models/assertions/clipboard_match.py).

## `var`

```yaml
- var: { name: token, matches: "^[0-9a-f]{8}$" }
- var: { name: reply, json: { path: answer, equals: "ok" }, normalize: casefold }
```

`var` judges a variable an earlier step wrote ([`var_eval.py`](../../../bajutsu/common/assertions/var_eval.py), [`var_match.py`](../../../bajutsu/common/scenario/models/assertions/var_match.py)). It needs no device.

| Field | Type | Meaning |
|---|---|---|
| `name` | string, required | The variable's literal name. No `${...}` token. |
| `contains` | list of strings | Every string appears in the value. |
| `excludes` | list of strings | None of the strings appears. |
| `matches` | regex | The regex is found in the value. |
| `json` | map | One check on a JSON path of the value. |
| `normalize` | `none`, `casefold`, `nfkc`, or a list of the last two | Applied to the value and the expected strings alike. |

- Write at least one of `contains`, `excludes`, `matches`, and `json`. Every one written must hold.
- A string list holds no empty string.
- `${vars.*}` and `${secrets.*}` tokens in the arguments get substituted at evaluation. The reason an assertion does not pass never quotes a secret value.
- `json` takes a `path` and one operator: `equals`, `exists: true`, `notExists: true`, or `matches`. `equals` takes a scalar and compares its JSON text. The path syntax is in [data steps](steps-data.md).

## `streamEvents`

```yaml
- streamEvents: { from: chat, include: [done], order: [start, delta, done] }
```

`streamEvents` checks the events an `http` step's stream saved under `saveEvents`. See [`stream_events_eval.py`](../../../bajutsu/common/assertions/stream_events_eval.py) and [`stream_events_match.py`](../../../bajutsu/common/scenario/models/assertions/stream_events_match.py). See [data steps](steps-data.md).

| Field | Meaning |
|---|---|
| `from` | The `saveEvents` name. Required. |
| `include`, `exclude` | Event names that must or must not appear. |
| `order` | Event names that must appear as a subsequence, in that order. |
| `name` | Limits `count` or `monotonic` to events of this name. |
| `count` | `equals`, `atLeast`, or `atMost` over the (named) events. |
| `monotonic` | A JSON path into each event's data. The numbers must rise strictly. |

Write at least one check. `name` needs `count` or `monotonic`. Every check written must hold.

## `visual`

`visual` is Visual Regression Testing (VRT). It compares a fresh screenshot with a stored baseline image. It passes when the difference stays within `threshold`. It catches layout and style changes that no element assertion sees. The pixel comparison gives the verdict, so the check stays deterministic.

1. Write a `visual` assertion with a baseline name. The first run fails with `baseline not found` and keeps the captured image ([source](../../../bajutsu/common/assertions/visual/_functions.py)).
2. Review the image, then run `bajutsu approve` to promote it to the baseline ([approve](../cli.md#approve)).
3. Later runs compare against that baseline. A mismatch fails. It writes a `diff-<name>` image beside the `baseline-<name>` copy. `<name>` is the baseline name with each `/` replaced by `-`.

A baseline name that resolves outside the baselines directory fails the assertion.

The model is [`visual_match.py`](../../../bajutsu/common/scenario/models/assertions/visual_match.py), and the comparison is [`visual/`](../../../bajutsu/common/assertions/visual/).

```yaml
- visual: { baseline: home.png, threshold: 0.5, exclude: [{ x: 0, y: 0, w: 1300, h: 130 }] }
```

| Field | Default | Meaning |
|---|---|---|
| `baseline` | required | Baseline image path inside the baselines directory. |
| `element` | whole screen | A selector. The screenshot and baseline are cropped to that element's frame. It never takes `css`. |
| `fullPage` | `false` | Compare the whole scrollable page. Web only. |
| `compare` | the target's `evidence.visualCompare`, else `exact` | Engine: `exact` or `pixelmatch`. |
| `threshold` | `0.0` | Allowed difference, in percent of pixels. It must be below 100, which would pass every screen. |
| `colorTolerance` | `0.1` | Per-pixel tolerance from 0 to 1. `pixelmatch` only. |
| `antialiasing` | `true` | Discount anti-aliased pixels. `pixelmatch` only. |
| `exclude` | none | Regions to ignore: `{ x, y, w, h }` in screenshot pixels, or `{ selector: <selector> }`. |

- Baselines come from `--baselines`, else `paths.baselines`, else `baselines/` beside the scenario. See [`paths.py`](../../../bajutsu/common/config/schema/paths.py).
- The `exact` engine counts a pixel as different when any channel (R, G, B, or A) differs at all.
- Images of different sizes fail with `size mismatch`.
- `colorTolerance` or `antialiasing` with the `exact` engine fails. Remove them or use `pixelmatch`.
- A `selector` region follows the element across reflow. A selector that matches nothing masks nothing, and an ambiguous one fails.
- `visual` needs the `visual` extra (Pillow). `fullPage` needs the `fullPageScreenshot` capability.
- A step-level `visual` takes its own fresh screenshot.

## `golden`

The model is [`golden_match.py`](../../../bajutsu/common/scenario/models/assertions/golden_match.py), and the comparison is in [`evaluate/`](../../../bajutsu/common/assertions/evaluate/).

```yaml
- golden: { path: home.json }
```

`golden` compares the live element tree with a recorded golden file. Identity and state fields must match. Traits compare as sets. Frames get a loose check.

`path` resolves in the goldens directory: `--goldens`, else `paths.goldens`, else `goldens/` beside it. A missing file or an escaping path fails.

## References

- [`bajutsu/common/scenario/models/assertions/`](../../../bajutsu/common/scenario/models/assertions/)
- [`bajutsu/common/assertions/`](../../../bajutsu/common/assertions/)
- [`bajutsu/common/orchestrator/loop/_functions.py`](../../../bajutsu/common/orchestrator/loop/_functions.py)
