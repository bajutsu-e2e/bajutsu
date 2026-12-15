**English** · [日本語](BE-0536-web-full-page-visual-ja.md)

# BE-0536 — Compare a whole web page in one full-page visual assertion

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0536](BE-0536-web-full-page-visual.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0536") |
| Implementing PR | [#2719](https://github.com/bajutsu-e2e/bajutsu/pull/2719) (unit 1), [#2731](https://github.com/bajutsu-e2e/bajutsu/pull/2731) (units 2-6), [#2766](https://github.com/bajutsu-e2e/bajutsu/pull/2766) (WebKit measured), [#2770](https://github.com/bajutsu-e2e/bajutsu/pull/2770) (Firefox measured) |
| Topic | Verification & coverage |
<!-- /BE-METADATA -->

## Introduction

This item adds a `fullPage` option to the web backend's `visual` assertion. With `fullPage: true`,
the assertion compares the whole scrollable page as one image. The image
includes everything below the first screen.

The comparison stays a deterministic pixel diff with no model in the loop. The option is a web
capability. A scenario that uses it against another backend stops at preflight, before the run.

## Motivation

The `visual` assertion ([BE-0029](../BE-0029-visual-regression-assertions/BE-0029-visual-regression-assertions.md)) compares the captured screenshot against a stored baseline. On the
web backend, that screenshot covers the viewport alone. Content the user must scroll to see stays
outside the comparison. Nothing in the repository requests Playwright's `full_page` capture today.

Long pages suffer most. On a settings form, a report, or a landing page, most regressions sit below
the first screen. A broken footer passes the assertion.

An author can scroll and assert one screen at a time, but that workaround is unstable and costly. A
fixed header overlaps each shot. A scroll offset that drifts by two pixels shifts the whole image.
Every screen needs its own baseline to review and approve.

Naming the page's wrapping element in `element` does not help either. The element-scoped comparison
([BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions.md)) crops the viewport screenshot. The part of the element beyond the viewport never reaches
the image.

A single full-page image removes all three problems. It also leaves a better artifact behind on a
run that does not pass. The actual image and the diff show the whole page. A reader sees where the
layout broke without paging through screens.

Take a page taller than the viewport whose footer changes. After this ships, a `visual` assertion
with `fullPage: true` fails on that page. The run's evidence then holds the full-page actual image. When the change keeps
the page's height, it also holds the diff. The same change passes a viewport assertion today, and that gap is what this item
closes.

## Detailed design

### The scenario surface

`fullPage` is an optional boolean on `visual`, and it defaults to false. Its spelling follows the
existing camelCase options such as `colorTolerance`.

```yaml
- assert:
    - visual:
        baseline: settings-page.png
        fullPage: true
        compare: pixelmatch
        threshold: 0.2
        exclude: [ { selector: { id: last-updated-at } } ]
```

`fullPage` combines with `element`, `compare`, `threshold`, and `exclude`. A full-page baseline is a
different image from a viewport baseline. A baseline that the author recorded in one mode does not
match the other. The existing size-mismatch check reports that case. The author then records a new
baseline through the usual approve flow.

The same check also applies to any change that moves the document's scroll size. One extra list row
is enough. A different font fallback or a reflowed line is enough too. The comparison stops at a size
mismatch before it writes a diff. Such a run carries no diff image. An `exclude` mask cannot absorb a region whose
height varies, unlike in viewport mode. The evidence still holds the full-page actual image. In this
mode, the message also names the axis that changed and by how much.

`threshold` reads differently in this mode, and the scenario reference says so. The value
measures against the whole image. A regression of a given size then counts for less as the page
grows. A footer change worth 1.5 percent of a viewport image is 0.15 percent of a ten-screen one. The
`threshold: 0.2` above would pass it. The masked `exclude` pixels count toward the total as well. An author who wants a bounded
tolerance below the first screen scopes the assertion with `element`.

A cross-browser run ([BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md)) refuses `fullPage`. Engines differ in whether a full-page capture
widens past the viewport. One baseline would then differ in size across engines. No `threshold`
reaches a size mismatch. Each approve would also overwrite the same file with another engine's
image. The capability preflight cannot make this
refusal. That check is a pure function of the scenario and the capability
set. `capabilities_for_run` reads
one resolved `platform_config.browser`. The refusal sits in `bajutsu/run/cli.py`, where the
run's kinds are still a list. It covers the `--browsers` engines. It also covers a listed
`runsOn.browser.kind` ([BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)). The device matrix ([BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)) fans that list out into one run per
kind. A `--browser` flag that names one kind leaves a single kind, and the run proceeds. The
`chromium` and `chrome` kinds count as two, though they share an engine. The message names the
assertion. Engine-scoped baselines can lift this limit in a later item.

### Capture

The web driver captures the page through Playwright's `page.screenshot(full_page=True)`. The
full-page capture shares the code path that `screenshot` already uses. That path holds the
`_wedge_guard` wrapper and `_settle_navigation`. It also holds the retry ladder for a timeout or a
refused capture (issues #2432 and #2509). A capture during navigation then recovers the same way in
both modes. A later fix to that path reaches both.

A new capability token, `fullPageScreenshot`, names this ability. Among the backends that drive a device or a browser, the web driver
alone advertises the token. The same pattern already keeps `selectOption` and `elementAttribute` on
the web. The fake driver advertises those two as well, so tests can drive their paths. The
implementation decides whether it also provides the full-page protocol.

The web driver keeps a table of this token for each browser kind. The fixture run decides each
entry. The table leaves the token out for a kind whose engine shows a relayout or a started load.

The preflight reads capabilities through `capabilities_for_run`, not from a driver instance. That
function looks up the run's browser kind (`platform_config.browser`) in the table. [BE-0238](../BE-0238-ios-device-cloud-execution/BE-0238-ios-device-cloud-execution.md) narrows the
set for an XCUITest real device in the same way. The preflight then stops the run on that kind. The docstring of
`capabilities_for_run` records the two XCUITest device targets as the sole narrowing. It also claims that no other backend changes.
The same change rewrites that docstring to include the web kind.

The table lists the three kinds that Playwright bundles: `chromium`, `firefox`, and `webkit`. The
`chrome` and `edge` kinds run system-installed builds that update outside Playwright. Nothing
measures those builds, so the table leaves the token out for them. The run refuses `fullPage` there.
The scenario reference states that the measurement covers the bundled builds alone.

The serve dispatch route reads the static capability set, not `capabilities_for_run`. The route
still advertises the token for every web kind. A `chrome` or `edge` job that asks for `fullPage`
goes to a worker. That worker's preflight then refuses the job.

This is a known exception. The route set and the run set otherwise agree. The docstring of
`capabilities_for_route` states that the two never disagree. The same change records this exception
there. Narrowing the route per kind can follow in a later item.

The preflight ([BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)) maps a `visual` assertion with `fullPage: true` to that token. A scenario
aimed at iOS or Android then stops before the run starts. The message names the construct and the
backends that support it. The scan follows `web:` and `app:` blocks and `interrupts`, the way
`_attribute_locations` does ([BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md)). A `fullPage: true` assertion in any of those places fails the
check before the run leases a device.

The `hooks.interrupts` of a target sit outside the scenario, so the preflight never reads them.
[BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md) checks an `attribute` there in `TargetConfig._attribute_needs_web` for that reason. Config
validation refuses a `fullPage: true` assertion in `hooks.interrupts` on every target. Neither the
per-kind table nor the multi-kind refusal then needs to read the config.

The core reaches the capture through a narrow opt-in protocol. `ViewportProvider` in
`bajutsu/common/drivers/base/` already follows that pattern. `Driver.screenshot` keeps its
signature. A driver without the protocol raises at capture time. That error is a backstop behind
the preflight.

`VisualContext.capture_actual` takes the screenshot that the `visual` assertions compare against. A
scenario can hold a viewport assertion and a full-page assertion together. The context captures one
image per mode that the assertions at that capture point ask for. A scenario that never writes
`fullPage: true` takes no extra capture. Each assertion reads the image for its own mode.

The capture keeps the image at full size. A downscale would change which pixels `pixelmatch`
compares. The compared image keeps the browser's device pixel ratio.

The comparison cost grows with the pixel count. The compare code walks both images in pure Python.
A five-screen page at a device pixel ratio of 2 holds about 20 million pixels. The two images then
occupy hundreds of megabytes. A differing pair costs a loop of that length. Byte-identical images
skip the loop. A run that passes within `threshold` still pays for it. The measurement for the compare
budget covers that case.

Two pixel budgets bound that cost. The compare code
holds both as documented constants.

The capture budget caps the memory that one full-page image takes. The core passes it to the capture
call. The capture checks the expected size against it before the shutter. An image over that budget is then
never allocated.

The compare budget caps the length of the compare loop. The visual assertion layer checks the image
it compares against this budget. With `element`, that image is the crop, not the whole page. The
capture budget sits above the compare budget. A page may exceed the compare budget. An author can still
compare an `element` crop that fits within it.

A second provider of the protocol inherits both constants. The layer also checks the
returned image against the capture budget. That provider cannot skip the ceiling. Either budget fails
the assertion. The message gives the size and the budget. The implementation sets the two values
from a measurement of time and memory. The measurement uses the motivating page shape. A faster
compare path stays an option for a later item.

### Coordinates of `exclude` and `element`

Element frames come from `getBoundingClientRect`, so each frame sits in viewport coordinates. The
current scale divides the image size by the viewport size on each axis. A full-page image is taller
than the viewport, so its height ratio goes wrong. The width ratio goes wrong too on a page that
overflows horizontally.

The full-page protocol returns a dedicated capture result. The result holds the image and an element
tree. The tree's frames are already in image pixels.

The tree's frame type differs from `base.Frame`. A reader of viewport-space frames cannot take
the tree by mistake.

The result also holds these items, all read at the same moment:

- the document's expected image size
- the document's vertical overflow
- each qualifying scroller's hidden height and its frame in image pixels
- the unmappable marker

The web driver does the mapping. It adds the scroll offset to each frame. It then multiplies by
`window.devicePixelRatio`. The backend-agnostic core derives no scale for a full-page image. It knows
nothing of browser engines either.

Right before the shutter, the driver reads three values. They are the scroll offset, the device
pixel ratio, and the document identity. It reads the element tree at the same point. The tree
comes through the reads that `query()` makes, iframes included.

Right after the shutter, the driver reads the scroll offset and the document identity again. The
identity is the Uniform Resource Locator (URL) without its fragment, and `performance.timeOrigin`.
The identity ignores a change of fragment alone. A scroll it causes already shows in the offset. A scroll-spy
that rewrites the fragment as the reader moves would otherwise fail the assertion. The trade-off is that the identity misses a hash router that swaps the view on a fragment change. It misses any other change
without a document navigation or a scroll too. The author waits for that content before the
assertion.

A changed offset or identity means the page moved, and the driver retakes the capture. A destroyed
JavaScript context counts as a refused capture. Each attempt of the shared retry ladder runs its own
reads, right before its own shutter. After a bounded number of attempts, the assertion fails. The
message names the cause.

The driver also watches each iframe that contributes elements to the tree. It reads the identity and
scroll offset of that iframe at the same two moments. A changed iframe does not trigger a retake. An
advertising iframe that reloads itself would otherwise use up every attempt. Instead, the driver
marks the elements of that iframe, nested iframes included, as unmappable. A selector that resolves
to a marked element stops the assertion. The message names that element.

The tree read skips a frame that detaches or navigates mid-snapshot. Such a frame contributes no
element to mark. Its hidden height stays unread too. The verdict would then depend on
timing. A mask aimed inside the frame would also resolve to nothing without any notice. A full-page capture
counts such a frame as a refused capture. The driver retakes, within the same bound as above. The
read also leaves out a frame with a zero-area box. It leaves out a frame clipped wholly outside its
enclosing iframe too. Such a frame is not on screen, so it triggers no retake.

A full-page assertion resolves its `exclude` selectors and its `element` against that tree. The
later tree read of the assertion poll never feeds a full-page assertion. A scroll between the two
reads cannot move a mask without notice.

The web query already returns elements outside the viewport. `query()` keeps off-screen Document
Object Model (DOM) nodes in the tree. Their frames stay in viewport coordinates. The `viewport()`
comment in `playwright_driver.py` records that behavior ([BE-0326](../BE-0326-scroll-to-element/BE-0326-scroll-to-element.md)). A selector below the first screen
resolves without a new query.

### Boundaries

#### Lazy loading and infinite scroll

The capture never scrolls to load lazy images. An engine that relays out the page during capture
would start such loads by itself. The fixture below measures both a relayout and a started load. An engine that shows either refuses
`fullPage`. On every other engine, the measurement shows that the capture starts no load. Pages with infinite scroll are out of scope.

The author completes the page with an explicit wait before the assertion. A `wait` on a content
condition serves that purpose. The condition names the element that the lazy content produces. The
wait `until: settled` does not serve it. That wait is best-effort and never fails the step. A
half-loaded page then proceeds into the baseline.

Scrolling on the author's behalf would add a hidden, timing-dependent step. Prime directive 2 rules
that step out.

#### Fixed and sticky elements

A `position: fixed` element keeps its frame while the page scrolls. A sticky element stuck to an
edge keeps its frame too. Adding the scroll offset to such a frame can aim the rectangle at the wrong
pixels. Each engine decides where it draws such an element in a full-page capture. The mapping
rests on a measurement of that choice, not a guess.

The implementation measures the placement on each engine that the web driver launches. Those
engines are Chromium, Firefox, and WebKit. A fixture page carries these items:

- a fixed header and a fixed footer
- a sticky heading
- a `100vh` block
- a `loading="lazy"` image below every engine's lazy-load margin

The `100vh` block shows whether an engine relays out the page during a full-page capture. A relayout
that the page keeps counts. A transient viewport resize that the engine undoes before the capture
returns does not: Chromium reports a one-pixel `100vh` for a few milliseconds inside a capture and
restores it, and a lazy load is the harm that the check guards. The lazy image shows whether a
capture starts a lazy load. Chromium's margin reaches 2,500 pixels. The test first confirms that the lazy image has not loaded.
It then captures the page in full and finds where each element landed.

The result is one rule per engine. The web driver keeps the rule, and the backend-agnostic mapping
never sees it. An example rule is "draw at the frame with no scroll offset".

An engine whose fixture shows a lasting relayout or a started load during capture refuses `fullPage`. The
preflight stops the run on that engine. A capture-time message that names the engine stays behind
it as a backstop. The tree read before the shutter would otherwise describe a layout that the image
no longer has.

Suppose the measurement shows the default engine relaying out or starting a load. Then this item
returns to design, and the Capture unit waits.

The same reads that build the tree, iframes included, also read each element's computed `position`.
For a sticky element, the read records whether the element sits stuck to an edge. The driver maps a
fixed or stuck element by the engine's measured rule in place of the scroll shift. The core then
receives every frame in image pixels, whatever its `position`. The mapping never varies from run to
run.

The fixture test carries the `web` marker, which the `addopts` of `pyproject.toml` deselects.
`web-e2e.yml` runs it by name, as it does every other `-m web` file. That job installs
Chromium alone today. The same change adds Firefox and WebKit to the install. Both steps land with
the fixture, or the measurement never re-runs. A Playwright upgrade that moves such an element breaks the
fixture test before it breaks a scenario. Some engine may show no single stable placement. On that
engine, the driver marks such an element as unmappable in the capture result. A selector that
resolves to a marked element stops the assertion, and the message names the element. A plain
`{ x, y, w, h }` rectangle still masks it on every engine.

#### Very tall pages

A browser caps the size of a single capture. A page over the cap fails the assertion with a clear
message. The assertion never compares a truncated image. The check does not rely on the browser to
raise. The expected size uses `document.documentElement`. The value is that
element's `scrollWidth` and `scrollHeight` times the device pixel ratio, rounded down. The overflow rule below reads the same
element.

Engines may differ in whether a full-page capture widens past the viewport. The check looks at the
axes that the measurement shows the engine expands. On such an axis, the image may fall short of the
expected size. The check fails when the gap exceeds the device pixel ratio, counted in device pixels.
That allowance equals one Cascading Style Sheets (CSS) pixel. `scrollWidth` and `scrollHeight` return
whole CSS pixels, rounded. An expected size can sit up to one CSS pixel above a faithful capture.
That holds at any ratio, an integer one included. Rounding never reads as truncation.

Take an engine that keeps the viewport width. The truncation check skips the horizontal axis there. Content beyond the viewport width never reaches
the image. A separate check keeps the assertion from passing over that band. It fails when
the expected width exceeds the image width by more than that same allowance. The message says that the engine
did not expand the horizontal axis. The scenario reference states this per engine once the measurement lands. The implementation measures the exact
cap and which axes each engine expands.

#### Pages that scroll inside an element

The capture extends the document's own scroll alone. Some pages pin the document and scroll an inner
wrapper instead. The image of such a page comes back at viewport height. The truncation check cannot
see that gap, because the document's scroll size equals the viewport. Without a further check, a
full-page assertion would pass on content it never compared.

The visual assertion layer detects this pattern, with or without a selector in the assertion. The
same reads that build the tree record two quantities, and the capture result carries them. The first is the document's vertical overflow. That value
equals `document.documentElement.scrollHeight` minus `document.documentElement.clientHeight`. A negative value
counts as zero.
Horizontal overflow does not count.

The second quantity is the hidden height of each qualifying scroller. A qualifying scroller has a
computed `overflow-y` of `auto` or `scroll`. Its hidden height is its `scrollHeight` minus its
`clientHeight`. The set leaves out the top
document's scrolling element. It also leaves out the top document's body when the body's overflow
propagates to the viewport. The document inside each iframe counts as a scroller, cross-origin
iframes included. A full-page capture never expands an iframe. Its hidden height uses its scrolling
element. The value is that element's `scrollHeight` minus its `clientHeight`. The exclusions below
apply to the iframe element.

The set also leaves out scrollers the user cannot see.

- A scroller with computed `visibility: hidden` stays out.
- A scroller whose computed `opacity` is 0, on itself or on an ancestor, stays out. A closed dropdown
  panel with an opacity transition is the common case.
- A scroller with a zero-area frame stays out.
- A scroller whose frame sits wholly outside the document's bounds stays out. An off-canvas drawer
  is an example.

A scroller whose frame an `exclude` mask covers wholly also stays out of the set. Its pixels are already outside the comparison. An author can acknowledge a panel on an otherwise
suitable page this way.

Layout rounding alone can leave a hidden height of one pixel. A hidden height of one CSS pixel or less counts as zero. The other exclusions read the same computed values as the
rest of the rule.

The assertion fails when the qualifying scrollers hide more than the document overflows. The test
sums their hidden heights and compares the sum with the document's vertical overflow. Nested scrollers count too. A scroller clips its own overflow. An inner scroller's hidden height
never appears in the outer one's `scrollHeight`. The sum counts each hidden pixel once.

The message names the largest scroller. It suggests an `exclude` mask over that scroller, or a
viewport assertion in place of `fullPage`. An `element` scope can narrow that viewport assertion to
part of the wrapper. An `element` scope on the full-page assertion does not narrow the rule. The rule
needs no tuned threshold, because it compares two heights from the same read.

The visual assertion layer decides this verdict from the numbers that the capture result carries.
The rule is arithmetic with no engine knowledge, so a test needs no browser. A second provider of
the protocol gets the same verdict. The verdict is an assertion result with `VisualEvidence`. The driver raises no error for
it.

The comparison closes the gap that a plain "does the document scroll" test leaves open. A pinned
shell often overflows by a margin's height. `body { height: 100vh }` plus a default margin does so.
Its document then scrolls, yet the wrapper hides far more. The wrapper's hidden height exceeds that
margin, so the assertion fails. A document that does not scroll at all has an overflow of zero. A
scroller that hides anything on it then exceeds that overflow and fails the rule. The message then
also notes that `fullPage: true` adds nothing there.

The rule reads computed values and the assertion's masks alone. The same page and assertion always
get the same verdict. A long document with a scrollable component, such as a code block or a list box, passes the rule. The component
hides less than the document overflows. Its hidden part stays outside the comparison, the same as in
a viewport assertion.

Some pages overflow a little yet hold a component that hides more. Such a page fails. On that page,
most hidden content sits inside the component. A full-page assertion cannot cover it. The message
says so. It suggests an `exclude` mask over the component. A viewport assertion also works, scoped with
`element` where needed.

#### Elements that map outside the image

A mapped `element` frame or `exclude` selector may extend past the image bounds. In that case,
the assertion fails, and the message names the selector. The assertion never crops or masks outside
the image.

#### Evidence policy

The per-step evidence screenshots keep the viewport size. A full-page option for them would multiply
file sizes, and no scenario needs one yet. A `fullPage: true` assertion's actual and diff images show
the whole page. With `element`, they show that element's crop of the page.

#### Other backends

A native app has no scrollable page in this sense. `fullPage` stays off for iOS and Android.

### Codegen

The Playwright codegen emits a `TODO` comment for every `visual` assertion today. The implementation
confirms that `fullPage` takes the same path. Codegen never emits a viewport check in its place.

### Work breakdown (MECE)

| Unit | Work |
|---|---|
| Schema and preflight | Add `fullPage` to `VisualMatch`. Map the assertion to `fullPageScreenshot` in the capability preflight, scanning `web:`, `app:`, and `interrupts` too. Refuse `fullPage` in `run/cli.py` for a run with more than one browser kind. Refuse `fullPage: true` in a target's `hooks.interrupts` at config validation. Record the `chrome` and `edge` exception in the docstring of `capabilities_for_route`, and rewrite the docstring of `capabilities_for_run`. Narrow the token per browser kind in `capabilities_for_run`, from the fixture's relayout and load results. Leave it out for `chrome` and `edge`. |
| Capture | First run the relayout and lazy-load fixture on each engine. If the default engine shows either, stop and return to design. Run the fixture by name in `web-e2e.yml`, and install Firefox and WebKit there. Then add the opt-in full-page protocol on the shared capture path, with the web driver as its one provider. Make `capture_actual` take one image per mode that a capture point asks for. Refuse an image over the capture budget before the shutter. Check the compared image against the compare budget. Name the changed axis on a size mismatch. Fail on a horizontal band that the engine did not capture. |
| Coordinate mapping | Return the tree from the same moment as the image. Mark the elements of an iframe that changed around the shutter. Count a frame that the tree read skipped as a refused capture, and retake. Map its frames to image pixels inside the web driver. Measure fixed and sticky placement per engine there. Return the document's vertical overflow and each qualifying scroller's hidden height alongside the tree, read at that same moment. Decide the inner-scroll verdict from those numbers in the visual assertion layer, with a message naming the largest scroller. |
| Tests | Cover a page taller than the viewport, an `exclude` selector below the first screen, and an `element` taller than the viewport. |
| Tests, boundary cases | Cover a page over the browser's capture cap, the placement fixture on each engine, a scroll between the tree read and the shutter (the retake, then the error after the last attempt), a scroll before the poll's later tree read that must not move a mask, a navigation between the tree read and the shutter, an element that maps outside the image, a pinned document with a scrolling wrapper and no selector, a pinned document that overflows only horizontally and scrolls a wrapper (must fail), a pinned shell whose document overflows by a margin's height (must fail), a wrapper whose content fits but holds a scrolling list (must fail), a selector that resolves to an element marked unmappable (must fail, naming the element), a long document whose root sets `overflow-y: scroll` (must pass), a hidden `html` with a scrolling body (must fail), an off-canvas drawer and a `visibility: hidden` scroller on a short page (must pass), a scroller hiding one pixel (must pass), a long document with a scrollable component (must pass), several panels that each hide less than the overflow but more once added up (must fail), a closed panel with `opacity: 0` (must pass), and a page whose hidden panels an `exclude` mask covers (must pass). Cover a fragment-only URL change around the shutter (no retake), a selector inside an iframe that navigates around the shutter (must fail), a changed iframe that no selector names (must not retake), a scroll height that differs from the baseline (the message names the axis), a horizontally overflowing page on an engine that keeps the viewport width (must fail), and a shell that embeds a tall, internally scrolling iframe (must fail). Cover a capture point with both a viewport and a full-page assertion (one image each, each assertion reading its own), a scenario without `fullPage` (no full-page capture taken), an image over the capture budget, a crop within the compare budget on a page over it (must pass), a crop over the compare budget (must fail), a frame that detaches or navigates during the tree read (retake, then an error after the last attempt), a zero-area iframe on the page (no retake, must pass), a run that asks for `fullPage` on two browser kinds, through `--browsers` and through a listed `runsOn.browser.kind` (both stop before the run), a page whose fractional height makes `scrollHeight` round up at a ratio of 2 (must pass), the preflight rejection on `chrome` and `edge`, a `fullPage: true` assertion in a target's `hooks.interrupts` (refused at config load), an engine that relays out during capture, an engine whose capture starts a lazy load, and the preflight rejection on such an engine. Cover the preflight rejection on iOS and Android, including a `web:` block and an interrupt. Each test breaks once someone reverts its fix. |
| Documentation | Update the scenario reference and `docs/architecture.md`, together with their `docs/ja/` mirrors. Add the `fullPageScreenshot` row to the capability tables in `docs/drivers.md` and `docs/platform-parity.md` and their mirrors, which `tests/test_platform_parity.py` pins. Widen the `web` marker's description in `pyproject.toml` beyond Chromium. |

## Alternatives considered

| Alternative | Why this item does not take it |
|---|---|
| Scroll and assert one screen at a time | A fixed header and scroll-offset drift make each image unstable. The baselines multiply. |
| Name a page-wrapping element with `element` | The comparison crops the viewport screenshot, so the part beyond the viewport stays missing. |
| Switch the element capture to Playwright's element screenshot | The switch fixes one element's overflow but cannot capture the whole page. It also changes how every element-scoped baseline comes out. `fullPage: true` with `element` already covers an element taller than the viewport. |
| Add a full-page mode to per-step evidence | The files grow large, and the assertion does not need that mode. A later item can add it if a scenario needs one. |
| Fail on every fixed or stuck sticky element in `fullPage` mode | A fixed header often holds the clock an author wants to mask. A strict rule would push that author back to pixel rectangles. The strict rule stays as the fallback for an engine without a stable placement. |
| Scroll automatically to load lazy content | That scroll would be a hidden, timing-dependent step. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Schema and preflight
- [x] Capture
- [x] Coordinate mapping
- [x] Tests
- [x] Tests, boundary cases
- [x] Documentation
- [x] Measure WebKit, and add it to the kind table
- [x] Measure Firefox, and add it to the kind table

Log:

- [#2719](https://github.com/bajutsu-e2e/bajutsu/pull/2719) — Unit 1: `fullPage` on `visual` and the `fullPageScreenshot` token. No backend advertises the token yet, so the preflight, the multi-kind `run` check, the `hooks.interrupts` config check, and an evaluation-time backstop refuse `fullPage: true` until the Capture unit lands.
- [#2731](https://github.com/bajutsu-e2e/bajutsu/pull/2731) — Units 2–6: the opt-in `FullPageCaptureProvider` and the Playwright capture with retakes, the element tree mapped into image pixels, per-mode capture in `VisualContext`, the pixel budgets, the inner-scroll rule, tests, and docs. Chromium is the one measured engine, so `FULL_PAGE_SCREENSHOT_KINDS` lists `chromium` only; measuring Firefox and WebKit stays open.
- [#2766](https://github.com/bajutsu-e2e/bajutsu/pull/2766) — WebKit: ran the relayout, lazy-load, placement, and horizontal-axis fixture on WebKit 26.4 (Playwright 1.60.0, macOS, headless). It passed, so `FULL_PAGE_SCREENSHOT_KINDS` lists `chromium` and `webkit`, and `web-e2e.yml` installs WebKit. Firefox could not launch in the sandboxed measuring session, so its measurement stays open.
- [#2770](https://github.com/bajutsu-e2e/bajutsu/pull/2770) — Firefox: ran the whole fixture on Firefox 150.0.2 (Playwright 1.63.0, Ubuntu 24.04 CI runner, headless). The first run passed 24 of 25 tests; the horizontal-axis test failed for a page with no doctype shorter than the viewport, because the state read took `documentElement.scrollHeight`, which Firefox reports as content height in quirks mode, so `expected_size` was 1500x300 against a 1500x400 PNG. The state read now takes the document's size from the scrolling element, a standards-mode twin of that test joins the fixture, and the whole fixture passes on Chromium, WebKit, and Firefox. `FULL_PAGE_SCREENSHOT_KINDS` lists `firefox`, `web-e2e.yml` installs it, and `chrome` and `edge` still never join. Every Progress box is ticked, so the item is Implemented.

## References

- [BE-0029](../BE-0029-visual-regression-assertions/BE-0029-visual-regression-assertions.md): the
  `visual` assertion this item extends.
- [BE-0165](../BE-0165-visual-compare-engines/BE-0165-visual-compare-engines.md): the compare engines
  that run on the full-page image.
- [BE-0171](../BE-0171-element-scoped-visual-assertions/BE-0171-element-scoped-visual-assertions.md):
  the element scope and selector masks whose coordinates this item maps.
- [BE-0441](../BE-0441-step-level-visual-assertions/BE-0441-step-level-visual-assertions.md): the
  step-level `visual` assertion that shares the capture path.
