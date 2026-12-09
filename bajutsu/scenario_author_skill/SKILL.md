---
name: bajutsu-scenario-author
description: Draft a Bajutsu target config entry and first scenarios from this project's own source code, then check the draft with Bajutsu's device-free tools before handing it over. Use when someone asks to write, draft, or bootstrap Bajutsu E2E scenarios or a `bajutsu.config.yaml` target for this app, and no running app is needed to read its identifiers.
---

# Draft Bajutsu scenarios from source

You draft a `targets.<name>` entry of `bajutsu.config.yaml` and the first scenario files for the
app in this repository. You read the app's identifiers from its source, so no Simulator, browser,
or emulator is needed. You then check the draft with four read-only `bajutsu` commands.

Your verdict never goes past **well-formed**. You never call a scenario passing. Only a real run
decides that: `bajutsu doctor --target <name>`, or `bajutsu run` against the running app.

The grammar lives in `references/`, verbatim copies of Bajutsu's own documentation. This playbook
orchestrates; it does not restate their rules. Read the reference you need, when you need it:

| Reference | Read it for |
|---|---|
| `references/onboarding.md` | the identifier naming convention, the `targets.<name>` entry, and the doctor score |
| `references/config.md` | the config file layers and every `targets.<name>` key |
| `references/scenario.md` | the scenario file shape and the pages for each step family |
| `references/steps-input.md`, `references/steps-app-device.md`, `references/steps-data.md` | the step forms, family by family |
| `references/control-flow.md`, `references/waits.md`, `references/assertions.md` | control flow, waits, and assertions |
| `references/selectors.md` | the selector fields and their stability ladder |
| `references/glossary.md` | any term the other pages use without defining |

Links inside the references point at Bajutsu's repository layout, so some do not resolve here. Look
the named page up among these references instead.

The authoritative shapes are those of the `bajutsu` installed in this project. Print them rather
than guessing: `bajutsu schema` for a scenario file, `bajutsu config schema` for the config.

## 1. Identify the backend

Infer it from the project's shape:

- **web**: a `package.json` with a browser framework (React, Vue, Svelte, Angular, and the like)
- **ios**: an `.xcodeproj` or `.xcworkspace`, or a `Package.swift` app target
- **android**: a Gradle module with an `AndroidManifest.xml`

When the repository holds several apps, ask which one to target. Never draft for all of them.

## 2. Find the stable identifiers in source

Search the source for the markers that become an element's `id` (see "Resolution" in
`references/selectors.md`):

- **web**: `data-testid` attributes. A target can name other attributes in `driver.idAttributes`.
- **ios**: `accessibilityIdentifier` assignments, in UIKit and in SwiftUI's
  `.accessibilityIdentifier(...)`.
- **android**: `android:id` / `resource-id` values, read with the package prefix stripped. A
  Compose `testTag` counts only when the app enables `testTagsAsResourceId`.

Record each identifier with the file and line it came from. An identifier built at run time from data
(`list.row.\(item.id)`) becomes an `idMatches` glob or one concrete, data-derived example.

## 3. Draft the target and the scenarios

Write `targets.<name>` per "Add the target" in `references/onboarding.md` and `references/config.md`: the
`platform`, the `subject` (`id`, or `url` for web), and `subject.idNamespaces` from the namespaces
the identifiers actually use.

Write each scenario step only from identifiers found in step 2. Follow the stability ladder of
`references/selectors.md`: an `id` beats a `label`, and a `label` beats an `index`, a coordinate
gesture, or a `css` selector. Wait on a concrete condition, never on time.

When a goal needs an element that carries no identifier, **do not paper over the gap** with a
label, an index, a coordinate, or a `css` selector. Report the gap instead: name the element, the
source file and line where it is built, and the identifier to add, spelled per the identifier naming
convention of `references/onboarding.md` (`<namespace>.<element>`, lowercase). Leave the step
out of the draft until the developer adds the identifier.

## 4. Check the draft, then report

Run these four commands, in this order, on every drafted scenario file. All four are read-only, need
no device, and call no model.

1. `bajutsu lint <scenario> --config <config> --target <name>` must exit 0. Fix every finding and
   run it again. An exit 2 is a config or target error, not a lint finding: fix the config or the
   target name.
2. `bajutsu audit <scenario> --config <config>` must grade no scenario `Fragile`. `audit` exits 0
   even with findings, so read the grade. On a `Fragile` grade, redraft the offending step yourself,
   from a stable identifier or as a reported gap. Never hand a `Fragile` finding to the developer.
3. `bajutsu trace --explain <scenario> --config <config>` must flag no broad heavy capture (`⚠`).
   Tighten the `capturePolicy` match when it does.
4. `bajutsu doctor --target <name> --config <config> --scenario <scenario> --capabilities-only`
   must exit 0, which means the backend supports every construct the draft uses. This mode stops
   before any device, so the missing device is not a failure here. An exit 2 is a config error: fix
   the target entry. A missing tool, such as `adb` on an Android draft, also exits 2; report it to
   the developer rather than working around it.

Report the draft ready only once all four pass. The report lists:

- the files written;
- every identifier gap from step 3;
- the next step, which only the developer can take: `bajutsu doctor --target <name>`, or a first
  `bajutsu run` against the running app. That run, not this draft, decides pass or fail.
