# Bajutsu Showcase fixture specification

> This document is the single source of truth for the showcase dogfood targets. The UIKit and SwiftUI
> codebases both implement *this* spec, identifier for identifier, so one scenario set
> drives every variant. Read it before changing any app source. Design rationale:
> [`docs/concepts.md`](../../docs/concepts.md); roadmap item: the `dogfood-showcase-apps` BE item.

## 1. Purpose

The showcase is Bajutsu's **next-generation dogfood target**, the practice ground for
`record` (Tier 1 authoring), `crawl` (Tier 1 exploration, [BE-0038](../../roadmaps/BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md)),
and `run` (Tier 2 deterministic gate). It deliberately packs the interaction surface a real
app has — tabbed + navigation + modal screen transitions, text entry, gestures, async
loading, networking (live and mockable), and a screen that intentionally raises OS-level
alerts — into the smallest coherent app that still tells that whole story.

It is the **single iOS fixture** ([BE-0079](../../roadmaps/BE-0079-consolidate-demos-on-showcase/BE-0079-consolidate-demos-on-showcase.md) retired the older `demo`/`sample`/`sample2` apps).
A single-variant app is one codebase. The showcase instead ships **the same app written twice**
(UIKit and SwiftUI), **each in two accessibility variants**, to make visible a teaching point
that Bajutsu's whole design rests on:

| Variant | Accessibility identifiers | Demonstrates |
|---|---|---|
| **`*-a11y`** (identifiers ON) | every actionable element carries a stable `accessibilityIdentifier` | `run`: id-based selectors resolve uniquely, scenarios replay deterministically, and `doctor --target` grades **Ready** |
| **`*-noax`** (identifiers OFF) | no identifiers at all | `record`: the AI author must fall back down the stability ladder ([the design](../../docs/concepts.md)) to `label`/`traits`/coordinates, and `doctor --target` grades **Blocked**. This makes the cost of skipping accessibility concrete |

> **Why the pairing matters.** Selector stability is the determinism lever
> ([the design](../../docs/concepts.md)). The `-a11y` ↔ `-noax` twins are the controlled experiment:
> same app, same flows, identifiers the only difference. Run the same goal through `record`
> against both, and the diff *is* the value of accessibility work.

## 2. App matrix

The iOS matrix below is 2 codebases × 2 build variants = 4 products; §2.1 adds the 4 Android twins.
Each toolkit is **one codebase, two build targets**. The variant difference is a single Swift
active-compilation condition, `ACCESSIBLE`, and there is no forked source (see §8).

| App name (`targets.<name>`) | Toolkit | `ACCESSIBLE` | Bundle id | Deeplink scheme | Display name |
|---|---|---|---|---|---|
| `showcase-swiftui` | SwiftUI | defined | `com.bajutsu.showcase.ios.swiftui` | `showcaseswiftui` | Showcase SwiftUI |
| `showcase-swiftui-noax` | SwiftUI | — | `com.bajutsu.showcase.ios.swiftui.noax` | `showcaseswiftuinoax` | Showcase SwiftUI (no a11y) |
| `showcase-uikit` | UIKit | defined | `com.bajutsu.showcase.ios.uikit` | `showcaseuikit` | Showcase UIKit |
| `showcase-uikit-noax` | UIKit | — | `com.bajutsu.showcase.ios.uikit.noax` | `showcaseuikitnoax` | Showcase UIKit (no a11y) |

The two `-a11y` apps MUST expose **byte-for-byte identical** identifier sets, launch-env hooks,
and deeplinks, so `demos/showcase/scenarios/*.yaml` runs unchanged against either. The UIKit and
SwiftUI views may differ in construction but never in the contract below.

### 2.1 Android twins ([`android/`](android/), [BE-0007](../../roadmaps/BE-0007-android-backend/BE-0007-android-backend.md) preparation)

The same fixture exists for Android, built ahead of the
[BE-0007 Android backend](../../roadmaps/BE-0007-android-backend/BE-0007-android-backend.md)
as the app pair that backend will drive. **Jetpack Compose** mirrors the SwiftUI codebase,
**Android Views** mirrors UIKit, and the a11y/noax pair is one Gradle flavor switch
(`BuildConfig.ACCESSIBLE`). Like `ACCESSIBLE` on iOS, it forks no source.

| App name (`targets.<name>`) | Toolkit | `ACCESSIBLE` | Application id | Deeplink scheme | Display name |
|---|---|---|---|---|---|
| `showcase-compose` | Compose | true | `com.bajutsu.showcase.android.compose` | `showcasecompose` | Showcase Compose |
| `showcase-compose-noax` | Compose | false | `com.bajutsu.showcase.android.compose.noax` | `showcasecomposenoax` | Showcase Compose (no a11y) |
| `showcase-views` | Views | true | `com.bajutsu.showcase.android.views` | `showcaseviews` | Showcase Views |
| `showcase-views-noax` | Views | false | `com.bajutsu.showcase.android.views.noax` | `showcaseviewsnoax` | Showcase Views (no a11y) |

The §5 contract is the shared **logical** inventory; how each platform surfaces it differs only
in the channel (the [BE-0007](../../roadmaps/BE-0007-android-backend/BE-0007-android-backend.md) selector mapping):

| iOS (§5, §8) | Android Compose | Android Views |
|---|---|---|
| `accessibilityIdentifier` | `testTag` → `resource-id` (`testTagsAsResourceId`), dotted ids **verbatim** | `android:id` → `resource-id`, ids with `.`/`-` → `_` (`stable.refresh` → `stable_refresh`) |
| `accessibilityValue` mirror | `content-desc` | `content-desc` |
| `launchEnv` via `ProcessInfo` | intent extras | intent extras |
| deeplink scheme + host | VIEW intent-filter, same host grammar (§4) | same |
| SpringBoard alerts (§7) | runtime-permission dialogs (`POST_NOTIFICATIONS`, `ACCESS_FINE_LOCATION`) | same |
| `UIPasteboard` round-trip (§5.4) | `ClipboardManager` | same |

Both Android toolkits mirror the state value to `content-desc` (not Compose's `stateDescription`,
which a `uiautomator dump` does not expose). The shared contract has three Android-only carve-outs:

- **`SHOWCASE_UITEST` (disable animations, §3).** On iOS the app itself disables animations; on Android
  animations are disabled device-wide by the driver (`adb shell settings put global
  animator_duration_scale 0`), so the app reads the hook but takes no in-app action.
- **The notification prompt (§7) needs API 33+.** `POST_NOTIFICATIONS` is a runtime permission only on
  Android 13 (API 33) and later; on older emulators the prompt never appears. Run the fixture on an
  API 33+ emulator so the alert-guard flow has a prompt to guard.
- **The Log tab's native alert (§5.3) has no Android twin yet.** Neither `LogScreen.kt` (Compose) nor
  `LogTab.kt` (Views) renders a `log.openAlert` affordance, so its scenario lives apart in
  `scenarios/alert.yaml` rather than the shared `modals.yaml`, which every Android target runs unchanged.

Because Compose testTags reproduce the dotted ids verbatim, the shared [`scenarios/`](scenarios)
set drives `showcase-compose` unchanged. The Views ids are underscore-mapped (an `android:id`
name allows neither `.` nor `-`); the shared scenarios a Views lane runs drive `showcase-views`
unchanged too because each of their selectors lists **both** id forms — `id: [stable.refresh,
stable_refresh]` matches whichever the tree renders, an OR resolved by the deterministic core, keeping
the id convention explicit in the scenario rather than a driver-side `.` ↔ `_` rewrite ([BE-0221](../../roadmaps/BE-0221-android-scenario-portability-guarantee/BE-0221-android-scenario-portability-guarantee.md)). A
scenario no Views lane runs carries the dotted id alone, since no lane would ever resolve its underscore
form ([cross-platform ids](../../docs/reference/scenario/selectors.md)). Networking goes through **OkHttp** with
`BajutsuAndroid`'s interceptor, so `network` evidence works on Android too ([BE-0283](../../roadmaps/BE-0283-android-network-capture/BE-0283-android-network-capture.md), §6); `mocks`
stay a follow-up. Everything else below holds for all four Android products, except the native alert
carve-out above.

## 3. Launch environment hooks

The scenario sets these variables via `launchEnv` ([the design](../../docs/concepts.md)). The app reads each once at launch from
`ProcessInfo`. Each name carries the prefix `SHOWCASE_`.

| Variable | Effect | Default |
|---|---|---|
| `SHOWCASE_UITEST` | disable animations (tight condition waits) | unset |
| `SHOWCASE_API_URL` | base URL for the catalog GET (`/horses`) | `https://example.com` |
| `SHOWCASE_HTTP_BASE` | base for the echo POST/DELETE endpoints | `https://httpbin.org` |
| `SHOWCASE_BROWSER_URL` | page the in-app browser opens (§5.4) | `https://example.com` |
| `SHOWCASE_MOTION` | swap the tab UI for a screen whose off-target node never stops moving (§5.4; Android Compose only) | unset |
| `SHOWCASE_CYCLE` | swap the tab UI for one repeating screen: `blink`, `pulse`, `progress`, or `fade` (§5.4; SwiftUI and Compose only) | unset |
| `SHOWCASE_SAVED_NOTE` | swap the tab UI for the persisted saved-note screen (§5.6; SwiftUI and Compose only) | unset |
| `SHOWCASE_DUO` | swap the tab UI for the foldable horse browser (§5.7; SwiftUI only) | unset |

> The app has **no auth gate**: it launches straight into the tab UI, always on the Stable tab.
> Every other tab is reached by tapping the native tab bar, which the XCUITest backend does by
> label ([BE-0107](../../roadmaps/BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut.md) retired the `SHOWCASE_TAB` launch shortcut, which the retired idb backend needed because it could not tap the tab bar, [BE-0290](../../roadmaps/BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend.md)). The
> catalog is **fixed** at five horses — there is no launch-env seed knob ([BE-0079](../../roadmaps/BE-0079-consolidate-demos-on-showcase/BE-0079-consolidate-demos-on-showcase.md)): a scenario
> observes the app's own data, it cannot inject a data state. Likewise, no launch-env
> shortcut leads onto a *pushed* screen (see §4).

## 4. Deeplinks

The scheme differs per variant (§2); the host grammar is shared. A deeplink **selects a tab** (and
dismisses modals / pops that tab to root); it does **not** push a detail screen ([BE-0079](../../roadmaps/BE-0079-consolidate-demos-on-showcase/BE-0079-consolidate-demos-on-showcase.md)). A
detail is reached only by tapping its catalog row, so there is no shortcut straight onto a
pushed screen.

| Deeplink (host) | Effect |
|---|---|
| `…://stable` / `search` / `log` / `notices` / `permissions` | select that tab |

## 5. Screen-by-screen specification

The app has a **five-tab main UI and no auth gate**: it launches straight into the tabs. This section lists every actionable
element's identifier; the `-noax` variants omit all of them. Identifiers follow
[the design](../../docs/concepts.md): `<namespace>.<element>`, lowercase, data-derived, unique per
screen. State is mirrored to `accessibilityValue` (in `-a11y`) so assertions read it.

### Screen inventory

| # | Screen | Reached via | Kind | Namespace(s) | Spec |
|---|---|---|---|---|---|
| 1 | Stable (catalog list) | `stable` tab | tab · list | `stable` | §5.1 |
| 2 | Horse Detail | Stable row | push | `horse` | §5.1 |
| 3 | Search | `search` tab | tab · filter list | `search` | §5.2 |
| 4 | Log | `log` tab | tab · form + modals | `log` | §5.3 |
| 5 | — Filter sheet | `log.openFilter` | sheet (detents) | `log` | §5.3 |
| 6 | — Gallery cover | `log.openGallery` | full-screen cover | `log` | §5.3 |
| 7 | — Delete dialog | `log.openDelete` | action sheet | `log` | §5.3 |
| 8 | — Alert | `log.openAlert` | native alert (iOS-only) | `log` | §5.3 |
| 9 | Notices (list) | `notices` tab | tab · long list (scroll) | `notice` | §5.5 |
| 10 | Notice Detail | Notices row | push | `notice` | §5.5 |
| 11 | Permissions | `permissions` tab / `…://permissions` | tab · **OS alerts** + pasteboard round-trip | `perm`, `sys` | §5.4 |

Tabs, left to right: **Stable · Search · Log · Notices · Permissions**.

Each tab item is itself identified by its own namespace root — `stable`, `search`, `log`,
`notice`, `perm` — with no `.`/`-`, so the one literal `id` selects it on iOS, Compose, and Views
alike (`scenarios/tabs.yaml`); the `-noax` variants carry none, as elsewhere.

### 5.1 Tab: Stable — `stable`, `horse` namespaces

A `NavigationStack` (SwiftUI) / `UINavigationController` (UIKit). Catalog list with async load.

> **Screen titles carry no id.** On iOS 26 a navigation-bar title is not exposed as an
> addressable accessibility element (only its buttons are), so the tab screens have **no**
> `<ns>.title` identifier — they use a plain `navigationTitle` / `titleView` for display only.
> A scenario confirms it is on a screen via a screen-unique **content leaf** (e.g. `stable.row.1`
> or `stable.status` for Stable, `search.field` for Search, `perm.requestNotif` for Permissions).
> The detail screens keep `horse.title` / `notice.detail.title` — those are real content (the
> entity's name shown in the body), not a nav-bar title.

- `stable.refresh` — toolbar/button that re-fetches the catalog (GET `SHOWCASE_API_URL` + `/horses`); sets `stable.status` value to `loading` → `done`/`error`
- `stable.status` — text; `accessibilityValue` = `idle`/`loading`/`done`/`error`
- `stable.row.<horseId>` — one per catalog row, `<horseId>` data-derived (e.g. `stable.row.3`). Tapping pushes Horse Detail. Use `idMatches: "stable.row.*"` + `count` for set assertions.
- `stable.empty` — shown only when the catalog is empty; the catalog is fixed non-empty ([BE-0079](../../roadmaps/BE-0079-consolidate-demos-on-showcase/BE-0079-consolidate-demos-on-showcase.md)), so this is defensive markup, not a reachable state in the showcase

**Horse Detail** (pushed by tapping a Stable row):
- `horse.title` — the horse's name
- `horse.id.value` — id, mirrored to value
- `horse.fetch` — button: GET detail (`/horses/<id>`); `horse.status` value `loading`→`done`/`error`
- `horse.status` — value as above
- `horse.favorite` — toggle; `selected` trait reflects state; mirrored to `horse.favorite.value` (`on`/`off`)
- **Back** — the standard system back button (pushed by the navigation stack). The backend drives it by its OS-provided id `BackButton`; there is no app-defined back id.

### 5.2 Tab: Search — `search` namespace

- `search.field` — search field; filters the same catalog by name, case-insensitive
- `search.row.<horseId>` — filtered rows (same id scheme as Stable rows but `search.` namespace)
- `search.count` — text, `accessibilityValue` = number of matches
- `search.empty` — `search.results-empty`, shown when the query matches nothing
- `search.clear` — clears the field

### 5.3 Tab: Log — `log` namespace (forms + modals)

A training-log composer that exercises every input control and every modal style.

- `log.note` — multiline text field
- `log.count` — stepper for a numeric count, starting at 1 (the shared `extract.yaml` asserts an absolute count, so every target starts here); `log.count.value` mirrors the number
- `log.intense` — a button-backed toggle "Intense" (the retired idb backend could not flip a native Toggle/UISwitch on iOS 26, [BE-0290](../../roadmaps/BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend.md)); `log.intense.value` = `on`/`off`
- `log.segment.<one|two|three>` — a button-backed segmented control (the retired idb backend could not switch a native `Picker(.segmented)` / `UISegmentedControl` on iOS 26, [BE-0290](../../roadmaps/BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend.md)); the selected button carries the `selected` trait and the choice mirrors to `log.segment.value` (`one`/`two`/`three`, default `one`)
- `log.submit` — button: POST to `SHOWCASE_HTTP_BASE` + `/post` with the note/count as JSON; on success shows `log.toast` (auto-dismiss ~3 s, long enough for a scenario to observe it appear and go across a step boundary → exercises `wait until gone`) and appends a row
- `log.status` — value `idle`/`loading`/`done`/`error`
- `log.row.<n>` — submitted entries

Dedicated gesture targets (a long-press and a double-tap, each mirroring its result so a
scenario can assert the gesture landed; both start below the form's fold, so a run scrolls
them into view first):
- `log.longpress` — long-press target; `log.longpress.value` = `idle`/`pressed`
- `log.doubletap` — double-tap target; `log.doubletap.value` mirrors the tap count (`0`, `1`, …)

Modals reachable from Log (the five presentation styles):
- `log.openFilter` → **sheet** with detents: `log.sheet.title`, `log.sheet.apply`, `log.sheet.close`
- `log.openGallery` → **fullScreenCover**: `log.cover.title`, `log.cover.close`
- `log.openDelete` → **action sheet** (a custom overlay of plain buttons, not a confirmationDialog / UIAlertController, whose actions the retired idb backend could not drive on iOS 26, [BE-0290](../../roadmaps/BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend.md)): choices `log.dialog.archive`, `log.dialog.delete` (destructive), `log.dialog.cancel`; result mirrored to `log.dialog.value` (`none`/`archive`/`delete`)
- `log.openAlert` → **native alert** (SwiftUI `.alert` / UIKit `UIAlertController` style `.alert` — unlike the action sheet above, this genuinely native style is drivable on the XCUITest backend): two actions, `log.alert.cancel` ("Cancel") and `log.alert.ok` ("OK"); result mirrored to `log.alert.value` (`none`/`cancel`/`ok`). On UIKit the alert action is the one identifier surface that needs a helper of its own (§8), a `UIAlertAction` being no kind of view; SwiftUI's alert buttons take the ordinary helper. In the `-noax` twin, which carries no identifier at all, `label` + `traits` stays the only route to either button. **iOS-only for now** — the Compose / Views / Flutter Log screens carry no native-alert affordance, which is why its scenario lives apart in `scenarios/alert.yaml`
- `log.toast` — the transient toast described above

### 5.4 Tab: Permissions — `perm`, `sys` namespaces (**the OS-integration screen**)

A `NavigationStack` (SwiftUI) / `UINavigationController` (UIKit). **The one screen that
intentionally raises OS-level alerts** (§7) — promoted to a top-level tab so the alert-guard
flow is reached directly — plus a System section with a pasteboard round-trip.

- `perm.requestNotif` — button → `UNUserNotificationCenter.requestAuthorization`. Raises the **SpringBoard notification prompt** (out-of-process; an in-app accessibility query cannot see it — cleared by the run's vision alert guard, or tapped "Allow" via `systemAlertHandling`).
- `perm.notif.value` — `notDetermined`/`authorized`/`denied`
- `perm.notif.authorized` — element shown only once granted (gives the run a positive condition to wait for)
- `perm.requestLocation` — button → `CLLocationManager.requestWhenInUseAuthorization`. Raises the **system location prompt** (also SpringBoard).
- `perm.location.value` — `notDetermined`/`authorizedWhenInUse`/`denied`
- `perm.location.read` — Android only: button that asks the `gps` provider for one fresh fix ([BE-0481](../../roadmaps/BE-0481-android-device-set-location/BE-0481-android-device-set-location.md))
- `perm.location.reading` — Android only: that fix as `lat,lon` with three decimals, `reading` while
  the request runs, `(none)` without a fix, or `denied` without the permission
- `perm.push.received` — Android only. The title of the last push the app's push handler received
  ([BE-0498](../../roadmaps/BE-0498-android-push-notification/BE-0498-android-push-notification.md)). Empty until a push arrives. Views names it `perm_push_received`.
- `perm.requestTracking` — button → `ATTrackingManager.requestTrackingAuthorization`, the last row of the form. Raises the **App Tracking Transparency prompt** (SpringBoard), which [BE-0445](../../roadmaps/BE-0445-system-alert-locale-agnostic-answer/BE-0445-system-alert-locale-agnostic-answer.md)'s probe measures beside the notification and paste prompts.
- `perm.tracking.value` — `notDetermined`/`authorized`/`denied`

**Password AutoFill** — iOS's *real* "Save Password" alert, with the notification request stacked on
top of it: the pair whose ordering the reactive guard has to get right. Nothing here is simulated.
Signing in to the page the in-app browser loads (`browser/login.html`) makes iOS offer to save the
credential, and it needs no associated domain, entitlement, or HTTPS — iOS offers for a web form's
own origin exactly as Safari does. The alert reaches the *app's* tree (`app.alerts`, its buttons
labelled and identifier-less) while `springboard.alerts` never sees it, so only the guard's in-tree
dismissal can clear it; the notification request beside it is a SpringBoard alert in another process,
answerable only through the native path. Driven by `save_password_browser.yaml` and
`save_password_interrupts_step.yaml`, which `make -C demos/showcase e2e-savepassword` runs in
sequence, each against a freshly erased device:
- `SHOWCASE_NOTIF_AFTER_BROWSER` — seconds after the in-app browser opens before the notification
  request is raised, so the second prompt arrives without a tap. Only those two scenarios set it: a
  scenario cannot tap its way into either ordering, because an element tap made while a system
  alert is showing is answered by the interruption monitor first
- The delay is what picks the ordering, and the two scenarios take opposite ones.
  `save_password_browser.yaml` sets it short, so the notification request lands *first* and the save
  alert stacks under it, and the guard answers both. `save_password_interrupts_step.yaml` sets it
  long enough to outlast the sign-in, so the save alert holds the screen alone — measured, iOS
  raises no SpringBoard authorization alert over it — and a `handleSystemAlert` step placed with no
  `wait` step covering the interruption answers the prompt, which iOS raises only once the guard has
  cleared the save alert ([BE-0406](../../roadmaps/BE-0406-system-alert-declared-prompts/BE-0406-system-alert-declared-prompts.md))

**Sign In** (`SHOWCASE_SIGNIN`, SwiftUI and Android) — the *other* route iOS raises the same alert from: the
app's own `.username` / `.password` fields rather than a page in the browser. A launch-env swap like
`SHOWCASE_GESTURES`, so no other scenario's tab bar moves. Two things about it are load-bearing and
were measured: the fields are plain `UITextField`s in a plain view controller (Password AutoFill did
not engage for the same content types inside a SwiftUI `Form`), and submitting **pushes** a different
view controller so the credential-bearing view goes away, which is the event AutoFill watches for.
This route also needs the associated-domain apparatus `make -C demos/showcase
e2e-savepassword-native` stands up; without it iOS offers nothing, so every other lane simply sees a
sign-in screen. Driven by `save_password_native.yaml`:
- `signin.username` / `signin.password` — the content-typed fields
- `signin.submit` — pushes the signed-in screen
- `signin.value` — `idle` / `signedIn`
- `signin.signedIn` — element shown only on the pushed screen (a positive condition to wait for)

The Android Compose and Views apps carry the same screen ([BE-0548](../../roadmaps/BE-0548-android-on-device-key-text-entry/BE-0548-android-on-device-key-text-entry.md)), without AutoFill's apparatus.
It exists so a 7-bit `type` step can enter a real password field. Submitting pushes nothing.
The screen sets `signin.value` to `signedIn` and shows `signin.signedIn` in place. A masked field
reads back as dots, so the Android screens add one element. Driven by
`text_entry_password_android.yaml`:
- `signin.passwordLength` — the character count of the password field

**Motion** (`SHOWCASE_MOTION`, Android Compose only) — a screen with one tap target and one node that
slides back and forth for as long as the screen is up ([BE-0550](../../roadmaps/BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md)). The slide changes the node's layout
bounds, and the node sits far from the target, so a whole-screen settle never sees two equal reads
while the target's own neighborhood stays still. It exists to measure the Android driver's
target-scoped settle exit. A launch-env swap like `SHOWCASE_SIGNIN`, so no other scenario's tab bar
moves. Driven by `tap_with_motion_android.yaml`:
- `motion.target` — the button the scenario taps
- `motion.count` — how many taps landed
- `motion.ticker` — the node that keeps moving
- `motion.sweeps` — how many end-to-end sweeps the ticker has made, saturating at 2 in the mirrored value
  (the visible text keeps the true count), so a `wait` for it is a latch. It follows the frame clock, not
  the device animation scale, so it proves the motion even with animations disabled

**Cycle** (`SHOWCASE_CYCLE`, SwiftUI and Compose only) — one repeating screen per value, each with one
moving region ([BE-0562](../../roadmaps/BE-0562-cycle-aware-settle/BE-0562-cycle-aware-settle.md)). The motion follows a timer or the frame clock, not an animation, so disabled
animations cannot freeze it. `tests/test_cycle_settle_ondevice.py` and its Android twin drive these:
- `cycle.title` — the screen's static title
- `cycle.banner` — `blink`: switches on and off once a second without a fade, mirrored as `on` / `off`
- `cycle.button` — `pulse`: steps through four fixed opacity levels; `fade`: fades without steps
- `cycle.start` and `cycle.progress` — `progress`: a tall bar that fills for eight seconds once
  started, mirrored as `0` to `1000`

**System** — a pasteboard round-trip, mirroring state the backend's app-scoped query cannot
otherwise observe. A value this app itself wrote reads back silently; a pasteboard seeded by another
process trips iOS's paste-consent prompt, which `paste_system_alert.yaml` answers with
`handleSystemAlert` ([BE-0369](../../roadmaps/BE-0369-ios-paste-consent-prompt-choice/BE-0369-ios-paste-consent-prompt-choice.md)). The iOS apps read the pasteboard **off the main thread**, because
that read blocks its caller for as long as the prompt is up — a blocked main thread would never let
the tap that triggered it return:
- `sys.copy` — button that writes a known string (`bajutsu-clip`) to the pasteboard
- `sys.paste` — button that reads the pasteboard back into `sys.paste.value`
- `sys.paste.value` — the pasted text; a scenario taps `sys.copy` then `sys.paste`, waits for the
  value, and asserts it. A read that comes back with no string — the paste consent refused, or an
  empty pasteboard — publishes `(none)`, so a scenario answering that prompt with `choice: deny` has
  a value to wait for rather than a field it cannot tell from one never read
- `sys.locale.value` — Android only: the language tag of the app's own configuration (`en-US`,
  `ja-JP`) — the per-app locale that `runsOn.android.locale`, or a scenario's
  `preconditions.device.android.locale` override, applies ([BE-0478](../../roadmaps/BE-0478-android-device-control-parity/BE-0478-android-device-control-parity.md))

**In-app browser** — the same section opens `SFSafariViewController` on `SHOWCASE_BROWSER_URL`.
The browser draws its interface in a separate process, `com.apple.SafariViewService`. The backend
reads that process's tree, not the app's own. Chrome and rendered page reach a scenario through
that process's application handle. The frames arrive in the app's coordinate space. The
pasteboard above is the fixture for device state an app-scoped query cannot see. This section is
the fixture for out-of-process UI a scenario must still drive.
[`browser.yaml`](scenarios/browser.yaml) is this fixture's scenario. Its own lane,
`make -C demos/showcase e2e-browser`, serves the page the browser loads.
- `sys.openBrowser` — button that presents the browser on `SHOWCASE_BROWSER_URL`
- `sys.browser.value` — `idle`/`loaded`/`loadFailed`. A `SHOWCASE_BROWSER_URL` that does not parse
  as a URL opens no browser and publishes `badURL`. The value mirrors the one fact the app observes:
  whether the page finished loading. `SFSafariViewControllerDelegate` reports that outcome. Opening
  the browser resets the value to `idle`, so a wait for `loaded` never reads an earlier one. A
  scenario reads the mirror after dismissing the browser, once this screen is back in the tree

**Photos** (SwiftUI, Compose, and Views; the UIKit and Flutter apps have none) — presents the system
photo picker: `PHPickerViewController` on iOS, and on Android the photo picker that
`PickMultipleVisualMedia` / `PickVisualMedia` open for images only (the Views twin spells each id with
underscores). Two buttons cover the two ways the picker leaves the screen. The
unlimited-selection button always exercises the confirm tap `_confirm_photo_selection` performs; the
`selectionLimit = 1` button auto-dismisses the picker on the one required tap, with no confirm
control ever shown, so it exercises that method's no-op path instead. Both back `selectPhotos`, the
DSL action gated on `Capability.SELECT_PHOTOS` (iOS XCUITest, and adb on Android 13 and later).
Android's single-selection picker closes on its one tap the same way.
[`select_photos.yaml`](scenarios/select_photos.yaml) and
[`select_photo_single.yaml`](scenarios/select_photo_single.yaml) each seed the photo library with
`preconditions.device.ios.seedPhotos` (an effective `subject.reinstall: erase` required alongside it) or
`preconditions.device.android.seedPhotos` before opening their picker.
- `perm.openPhotoPicker` — button that presents the unlimited-selection picker
- `perm.openPhotoPickerSingle` — button that presents the picker with `selectionLimit = 1`
- `perm.photos.value` — the picked count, mirrored back once the picker dismisses (0 until then)

### 5.5 Tab: Notices — `notice` namespace (long list → detail, scroll-to-element)

A `NavigationStack` (SwiftUI) / `UINavigationController` (UIKit) holding a plain vertical list of
**50** static notices, seeded identically in both apps (ids `1…50`, title "Notice `<id>`"). The
list is **intentionally longer than one screen** — 50 rows is past what a tall tablet screen
shows at once, so the bottom rows start *off-screen*. Where rows render lazily, an off-screen row is
**not in the accessibility tree at all** until scrolled into view; the UIKit table is the exception
and lists every row. So `notice.row.50` is the canonical **scroll-to-element** target — a scenario
must `scroll` the list until the row is on-screen (§6.2), then `tap` it.
A plain list → detail flow distinct from the data-loading Stable catalog; a clean target for
navigation, scroll, and crawl scenarios.

- `notice.row.<id>` — one per notice in the tree, `<id>` data-derived. Where rows render lazily that is only the on-screen ones (the tail appears after scrolling); the UIKit table carries all 50, so the scenarios' off-screen assertions fail there. Tapping pushes Notice Detail. (Don't assert a fixed `count` over `notice.row.*` — it varies with the toolkit and the screen.)

**Notice Detail** (pushed by tapping a Notices row):
- `notice.detail.title` — the notice's title (the screen's identifying element; the nav title carries no id)
- `notice.detail.body` — the notice's body text
- **Back** — the standard system back button; the backend drives it by its OS-provided id `BackButton` (see §5.1).

### 5.6 Saved note — `saved` namespace (`SHOWCASE_SAVED_NOTE`, SwiftUI and Compose only)

The fixture for an app update ([BE-0447](../../roadmaps/BE-0447-install-app-step/BE-0447-install-app-step.md)).
Everything else in the app is in-memory, which [`relaunch.yaml`](scenarios/relaunch.yaml) relies on,
so this flat screen is the one place a value outlives the process. The note is written synchronously
to the app's data container (a file in Documents on iOS, `SharedPreferences` committed on Android),
so it survives an install over the app that keeps its data. Like `SHOWCASE_SIGNIN`, it swaps the UI
at launch, so the tab app every other scenario drives is untouched. Only `showcase-swiftui` and
`showcase-compose` implement it, together with their "previous" builds: the same bundle id or
package, built from the same sources with one flag that changes `saved.build`
(`BajutsuShowcaseSwiftUIPrevious` with `SHOWCASE_PREVIOUS`, and the Compose `previous` flavor).
[`device_group_update.yaml`](scenarios/device_group_update.yaml) starts on the previous build, saves
a note, installs the current build over it, and reads the note back.

- `saved.build` — which build is running, mirrored as `previous` or `current`
- `saved.field` — text field for the note
- `saved.save` — button that persists the field's text
- `saved.value` — the persisted note, mirrored (`none` until one is saved)

The SwiftUI and Compose tab apps show one extra element in a landscape window, `layout.landscape`, at
the trailing edge, in its own `layout` namespace (§9). Tapping it changes its label from `landscape`
to `tapped`. [`orientation.yaml`](scenarios/orientation.yaml) rotates the Simulator or the emulator
and asserts both.

### 5.7 Foldable horse browser — `duo` namespace (`SHOWCASE_DUO`, SwiftUI only)

The fixture for the `setPosture` step ([BE-0582](../../roadmaps/BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step.md)).
It runs on an iPhone Duo Simulator through the `showcase-duo` target, and its scenarios live in
[`scenarios-duo/`](scenarios-duo/) so no other lane picks them up. The layout follows the fold's
reserved region first and the window width second. The selection and the favorites survive every
layout change.

| Layout | When | What shows |
|---|---|---|
| `compact` | Closed | The list, or the detail with a button back to it |
| `split` | Open | The list and the detail side by side |
| `book` | Partially open, vertical fold | The horse on the left page, the controls on the right |
| `tabletop` | Partially open, horizontal fold | The horse above the fold, the controls below. No scenario covers it, because a scenario cannot rotate the device |

- `duo.layout`, `duo.hinge` — the current layout and hinge status, mirrored
- `duo.row.<id>`, `duo.back` — the list rows and the compact detail's way back
- `duo.detail.title`, `duo.detail.empty`, `duo.favorite`, `duo.favorite.value` — the detail
- `duo.stage.title`, `duo.previous`, `duo.next` — the half-folded stage and its controls

`make -C demos/showcase run-duo SIM=<udid>` runs the scenarios. It needs Xcode 27.3 or later and an
iPhone Duo Simulator on iOS 27.3.

## 6. Networking

The app uses the standard in-app collector integration (iOS: BajutsuKit; Android: BajutsuAndroid):

- **iOS** — the app links **BajutsuKit** and calls `BajutsuNet.startIfEnabled()` at launch (a no-op
  unless one of BajutsuKit's launch-env keys is injected — `BAJUTSU_COLLECTOR` for network capture,
  `BAJUTSU_MOCKS` for stubbing, `BAJUTSU_TOUCH_MARKERS` for the touch visualization). All requests
  then flow through the interceptor, so `network` evidence and `mocks` work without app changes
  ([the design](../../docs/concepts.md)).
- **Android** — the app links **BajutsuAndroid**, calls `BajutsuNet.configure(launchEnv)` at launch,
  and adds `BajutsuNet.interceptor()` to its OkHttp client ([BE-0283](../../roadmaps/BE-0283-android-network-capture/BE-0283-android-network-capture.md)). `network` evidence then works
  the same way; `mocks` stay a follow-up, and capture is OkHttp-only (the `URLSession`-only bound's
  Android twin).
- Endpoints: catalog GET `SHOWCASE_API_URL` (default `https://example.com`), detail GET
  `<base>/horses/<id>`, log POST `SHOWCASE_HTTP_BASE/post`. Each request mirrors its status to
  the relevant `*.status` `accessibilityValue` so a scenario can `wait` on the response before
  asserting.
- A request deliberately carries a secret header (`Authorization: Bearer …`) and body field
  (`password`) so redaction has something to mask ([the design](../../docs/concepts.md)).

## 7. OS-alert policy (deliberate, scoped)

> Requirement: OS alerts (push-notification permission, location) are **off by default**,
> and appear **only on a specific screen**.

- **No launch-time prompts.** The app never requests notification/location authorization at
  startup — only on explicit taps inside the **Permissions** tab (§5.4).
- **The deliberate alerts** live only on the **Permissions** tab: the notification prompt and the
  location prompt. Both are SpringBoard (out-of-process) — invisible to any in-app accessibility query —
  so they are the canonical fixture for the run's **reactive alert guard** / its `systemAlert` interrupts entries
  ([`permission.yaml`](scenarios/permission.yaml) is this fixture's scenario). Reading a pasteboard
  seeded by another process raises a third on that same tab — the paste-consent prompt, answered
  natively by [`paste_system_alert.yaml`](scenarios/paste_system_alert.yaml)'s `handleSystemAlert`
  ([BE-0369](../../roadmaps/BE-0369-ios-paste-consent-prompt-choice/BE-0369-ios-paste-consent-prompt-choice.md)).

## 8. The `ACCESSIBLE` build flag (how the variants share one codebase)

A single Swift active-compilation condition, `ACCESSIBLE`, set on the `-a11y` target only.

The helpers are named to echo Apple's own API (`accessibilityIdentifier` / `accessibilityValue`)
without shadowing it: `accessibilityID(_:)` attaches the identifier, `accessibilityStateValue(_:)`
mirrors state into `accessibilityValue`.

**SwiftUI** — `View` helpers apply the identifier / value only when the flag is set:

```swift
extension View {
    /// Attach a stable accessibility identifier in the a11y build; no-op otherwise.
    func accessibilityID(_ id: String) -> some View {
        #if ACCESSIBLE
        return AnyView(self.accessibilityIdentifier(id))
        #else
        return AnyView(self)
        #endif
    }

    /// Mirror state into accessibilityValue (a11y build only) so assertions can read it.
    func accessibilityStateValue(_ value: String) -> some View {
        #if ACCESSIBLE
        return AnyView(self.accessibilityValue(value))
        #else
        return AnyView(self)
        #endif
    }
}
```

**UIKit** — an extension on `UIAccessibilityIdentification` (which `UIView`/`UIBarItem` conform to),
plus an `accessibilityStateValue(_:)` on `UIView`/`UIBarItem`:

```swift
extension UIAccessibilityIdentification {
    /// Set a stable accessibility identifier in the a11y build; no-op otherwise.
    @discardableResult func accessibilityID(_ id: String) -> Self {
        #if ACCESSIBLE
        accessibilityIdentifier = id
        #endif
        return self
    }
}
```

`UIAlertAction`, the native alert's two actions in §5.3, takes an overload of its own. It is not
a `UIView`, and its header never declares `UIAccessibilityIdentification`, yet the class does
implement `setAccessibilityIdentifier:` and the identifier reaches the alert button XCUITest sees;
key-value coding is what gets to that setter, guarded so an SDK that ever drops it leaves the button
unidentified rather than raising `NSUnknownKeyException`. Nothing absorbs that loss silently: the
a11y build's `scenarios/alert.yaml` addresses both buttons by `id`, so a dropped setter reddens the
gating lane. Only the `-noax` twin, which never carried an identifier, addresses them by `label` +
`traits`:

```swift
extension UIAlertAction {
    /// Set the identifier the alert button carries in the a11y build; no-op otherwise.
    func accessibilityID(_ id: String) {
        #if ACCESSIBLE
        guard responds(to: Selector(("setAccessibilityIdentifier:"))) else { return }
        setValue(id, forKey: "accessibilityIdentifier")
        #endif
    }
}
```

Every identifier in §5 is applied through `accessibilityID(...)`. The state-mirroring
`accessibilityStateValue(...)` (and any `accessibilityLabel` that exists **for assertions**) is
likewise gated behind `#if ACCESSIBLE`; labels that exist purely for VoiceOver semantics may stay
unconditional. The `-noax` build therefore
presents a tree with no identifiers and no mirrored values — exactly the app a team that
skipped accessibility ships, and exactly what `record` must cope with and `doctor` must flag.

## 9. Identifier namespace summary (`idNamespaces`)

For the `-a11y` apps' `targets.<name>.idNamespaces` ([the design](../../docs/concepts.md)). There are no
reserved (shared cross-screen) namespaces; the back control is the OS-provided system back button
(id `BackButton`), outside the app's namespaces.

```
stable, horse, search, log, notice, perm, sys, net
```

`showcase-swiftui` and `showcase-compose`, with their previous builds, also declare `saved` (§5.6). `showcase-swiftui`, `showcase-swiftui-bundled`, and `showcase-compose` also declare `layout`, the landscape element (§5.6). `showcase-duo` declares `duo` alone (§5.7).

The `-noax` apps declare an **empty** `idNamespaces: []` — an honest declaration that the build
exposes no identifiers, which is what makes `doctor --target showcase-…-noax` grade **Blocked** on
`idCoverage` rather than appearing to "pass".

## 10. What each Bajutsu command demonstrates against this fixture

| Command | Variant | Story |
|---|---|---|
| `run` | `-a11y` | Deterministic replay of every scenario in `scenarios/` — tabs, push nav, all five modal styles, networking (live + mocked), and the alert-guarded Permissions flow. |
| `doctor --target` | both | `-a11y` → **Ready**; `-noax` → **Blocked** (`idCoverage` ≈ 0). The pair quantifies accessibility debt. |
| `record` | `-noax` | AI authors a scenario for a natural-language goal against an app with no identifiers, falling to label/traits/coordinates — the stability-ladder cost made visible. The `-a11y` twin shows the clean id-based output for the same goal. |
| `crawl` ([BE-0038](../../roadmaps/BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md)) | `-a11y` | Breadth-first exploration over a genuinely branchy app (5 tabs × pushes × 5 modal styles) → a screen map; the id-based state fingerprint is stable because §5 identifiers are. (Forward-looking: lands when [BE-0038](../../roadmaps/BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md) ships.) |
