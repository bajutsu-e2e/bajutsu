// swift-tools-version:5.9
import PackageDescription

// SwiftPM tooling that edits a manifest looks for a top-level constant named `package`.
// swiftlint:disable:next prefixed_toplevel_constant
internal let package = Package(
    name: "BajutsuKit",
    platforms: [.iOS(.v15), .macOS(.v11)],
    products: [
        .library(name: "BajutsuKit", targets: ["BajutsuKit"]),
        .library(name: "BajutsuRunner", targets: ["BajutsuRunner"]),
    ],
    // Pinned with `exact:` rather than `from:`: the generator runs as a build-time plugin behind
    // `-skipPackagePluginValidation`, and the runner's .xcodeproj is regenerated and git-ignored, so
    // it carries no resolution of its own — the manifest is the only thing that pins that path.
    //
    // No HTTP framework is declared. Unit 4 of BE-0381 serves the generated handlers over the
    // runner's own socket layer, and Unit 5's cutover to Hummingbird was dropped. Declaring it would
    // link SwiftNIO into the wheel-bundled runner and force the package's iOS floor to 17.
    dependencies: [
        // Both of these declare `swift-tools-version:6.2`, so building BajutsuKit needs Xcode 26 or
        // later even though this manifest declares 5.9. CI selects `latest-stable` Xcode and never
        // exercises that floor.
        .package(url: "https://github.com/apple/swift-openapi-generator", exact: "1.14.4"),
        .package(url: "https://github.com/apple/swift-openapi-runtime", exact: "1.13.4"),
        // Declared even though the OpenAPI runtime already brings it in: `LegacyBackedTransport`
        // spells the `ServerTransport` signature itself, so the runner's own code imports HTTPTypes
        // rather than only the generated code doing so. The version must stay at or above the floor
        // the two pins above require.
        .package(url: "https://github.com/apple/swift-http-types", exact: "1.8.0"),
    ],
    // Every target's `path:` is explicit and points back into BajutsuKit/: the manifest lives at
    // the repo root so this package resolves over `.package(url:)` from another repo (SPM's
    // git-based resolution requires Package.swift at the clone's root), but the Swift sources stay
    // put alongside the rest of BajutsuKit's non-Swift tooling (Runner/, README.md) rather than
    // moving to the repo root themselves.
    targets: [
        .target(name: "BajutsuKit", path: "BajutsuKit/Sources/BajutsuKit"),
        // An Objective-C shim that catches a raised NSException so the resident runner can survive a
        // failed XCUITest interaction instead of aborting; see the header for why Swift needs it.
        .target(name: "ObjCExceptionCatcher", path: "BajutsuKit/Sources/ObjCExceptionCatcher"),
        .target(
            name: "BajutsuRunner",
            dependencies: [
                "ObjCExceptionCatcher",
                .product(name: "OpenAPIRuntime", package: "swift-openapi-runtime"),
                .product(name: "HTTPTypes", package: "swift-http-types"),
            ],
            path: "BajutsuKit/Sources/BajutsuRunner",
            plugins: [.plugin(name: "OpenAPIGenerator", package: "swift-openapi-generator")]
        ),
        .testTarget(name: "BajutsuKitTests", dependencies: ["BajutsuKit"], path: "BajutsuKit/Tests/BajutsuKitTests"),
        .testTarget(
            name: "BajutsuRunnerTests",
            dependencies: ["BajutsuRunner", "ObjCExceptionCatcher"],
            path: "BajutsuKit/Tests/BajutsuRunnerTests"
        ),
    ]
)
