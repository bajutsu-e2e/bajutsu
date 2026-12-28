**English** · [日本語](BE-0595-native-code-format-lint-ja.md)

# BE-0595 — Strict formatting and linting for the Swift and Kotlin sources

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0595](BE-0595-native-code-format-lint.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0595%22) |
| Implementing PR | [#3138](https://github.com/bajutsu-e2e/bajutsu/pull/3138), [#3286](https://github.com/bajutsu-e2e/bajutsu/pull/3286) |
| Topic | Codebase quality & technical debt |
<!-- /BE-METADATA -->

## Introduction

This item adds a strict formatter and linter to the two native code bases Bajutsu ships. One is the Swift code under [`BajutsuKit/`](../../BajutsuKit). It holds the in-app library and the XCUITest runner. The other is the Kotlin code. It has three directories:

- [`BajutsuAndroid/`](../../BajutsuAndroid)
- [`BajutsuAndroidUIAutomatorServer/`](../../BajutsuAndroidUIAutomatorServer)
- [`IdentifierTool/`](../../IdentifierTool)

Swift comes first. Kotlin follows the same principles.

## Motivation

The gate runs `ruff` and strict `mypy` over the Python core. We call it `make check`. The native code has no comparable check. Its style and its risky constructs depend on what a reviewer happens to notice. A first run with every SwiftLint rule on reported about 8,200 findings.

Two observations tell whether the change arrived:

- A pull request that introduces a finding in either code base turns a check red.
- On `main`, `make lint-swift` and `make lint-android` report nothing.

## Detailed design

Both languages follow the same principles:

- Every rule the tool offers is on, including opt-in and experimental ones.
- We switch a rule off when it contradicts the formatter or another rule. We also do so when it needs a dependency the project does not take. The configuration file states the reason beside it.
- The bar is zero findings. No baseline file records existing ones.
- The formatter owns layout. The linter must not ask for a different one.
- A suppression in the source is a last resort. A fix would have to break a public API or behavior. The reason sits beside it.
- Each language has one `make` target that reports findings. `make format` rewrites what can be rewritten.
- CI pins every tool version. A new release then cannot turn on new rules under an unrelated pull request.
- The work does not change behavior or any public API of the libraries apps link.

### Unit 1: Swift configuration

SwiftLint runs with `opt_in_rules: all` and `strict` ([`.swiftlint.yml`](../../.swiftlint.yml)). `swift-format`, which ships inside Xcode, runs with every rule on ([`.swift-format`](../../.swift-format)). These SwiftLint rules are off:

| Rule | Reason |
|---|---|
| `contrasted_opening_brace` | contradicts the brace placement of `swift-format` |
| `prefer_nimble` | needs a matcher library the tests do not use |
| `trailing_comma` | `swift-format` owns trailing commas |
| `redundant_self` | the opposite of `explicit_self` |
| `unused_declaration` | reports protocol witnesses and code another build configuration uses |

### Unit 2: Clear the existing Swift findings

Mechanical corrections come from the two tools and from the types `sourcekit-lsp` infers. We edit the rest by hand. These checks prove that the code still builds and behaves:

- `swift test`
- both compile configurations
- an iOS build of the runner

### Unit 3: Swift gate and CI

[`scripts/lint_swift.sh`](../../scripts/lint_swift.sh) runs both tools. `make check` calls it as `lint-swift`. It skips off macOS, because `swift-format` needs the Apple toolchain to match CI. A `lint` job in [`swift.yml`](../../.github/workflows/swift.yml) covers other machines.

### Unit 4: SwiftLint analyzer rules

Analyzer rules, such as unused imports and unused declarations, read the compiler log. `make lint-swift-analyze` builds the package and the runner. It then reads the logs. CI runs it. The step stays out of `make check`, because it needs clean builds. `unused_import` keeps some system imports. One platform needs them although another does not.

### Unit 5: Kotlin configuration

Three tools cover the roles the Swift side splits between two:

| Tool | Role |
|---|---|
| `ktlint` | formatter and style rules, with experimental rules on |
| `detekt` | static analysis, with all rules on |
| Android Lint | platform rules, with every check on and warnings as errors |

Where a `detekt` layout rule disagrees with `ktlint`, we switch it off. `detekt` runs without a classpath, so the rules that need type resolution are skipped. The showcase apps stay outside the scope, as they do for Swift.

### Unit 6: Clear the existing Kotlin findings

The scope is the three directories named in the introduction, tests included. The JVM unit tests and the Android builds prove that the code still builds and behaves.

### Unit 7: Kotlin gate and CI

`make lint-android` runs `ktlint` and `detekt`. Both run on a Java Virtual Machine (JVM) without the Android SDK. They can join `make check` and the Linux job of [`ci.yml`](../../.github/workflows/ci.yml), which is stronger than the Swift arrangement. The target skips on a machine without Java, and CI enforces it. Android Lint needs the SDK and a Gradle build, so it runs in an Android workflow. Two of the libraries have no Gradle build of their own. The showcase build compiles them, and Android Lint runs on them there.

## Alternatives considered

- **Record existing findings in a baseline.** The first change would be small. The old code would stay unchecked, and `swift-format` has no baseline at all.
- **Keep the default rule sets.** The defaults cause less churn. They also leave out most of the rules that catch risky constructs, which is the point of the item.
- **Use `ktfmt` as the Kotlin formatter.** That pure formatter is closer to the role of `swift-format`. Using it would add a second tool next to `ktlint`. We would then have to align the style rules of `ktlint` with it.
- **Run the Swift tools on Linux.** The job would be cheaper and could join the required gate. Its results could differ from those under Xcode, which builds the code.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: Swift configuration
- [x] Unit 2: Clear the existing Swift findings
- [x] Unit 3: Swift gate and CI
- [x] Unit 4: SwiftLint analyzer rules
- [x] Unit 5: Kotlin configuration
- [x] Unit 6: Clear the existing Kotlin findings
- [x] Unit 7: Kotlin gate and CI

Log:

- 2026-12-14: Proposal written. This change implements units 1 to 4.
- 2026-12-22: Units 5 to 7 implemented in [#3286](https://github.com/bajutsu-e2e/bajutsu/pull/3286). `detekt` counts guard clauses out of `ReturnCount`, and
  Android Lint ignores the checks that only report a newer release.

## References

- [SwiftLint rule directory](https://realm.github.io/SwiftLint/rule-directory.html)
- [`swift-format`](https://github.com/swiftlang/swift-format)
- [`ktlint`](https://pinterest.github.io/ktlint/)
- [`detekt`](https://detekt.dev/)
- [Android Lint](https://developer.android.com/studio/write/lint)
