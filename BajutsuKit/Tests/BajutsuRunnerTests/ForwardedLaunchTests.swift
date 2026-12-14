import Foundation
import XCTest

@testable import BajutsuRunner

/// The launch environment and arguments the host forwards through the `.xctestrun`, where `xcodebuild` collapses the
/// `//` of a URL in a plain value; the encoded form must survive intact.
internal final class ForwardedLaunchTests: XCTestCase {
    private func encoded(_ object: Any) throws -> String {
        let json: Data = try JSONSerialization.data(withJSONObject: object)
        return json.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
    }

    internal func testEncodedEnvironmentWinsAndKeepsURLsIntact() throws {
        let env: [String: String] = [
            "BAJUTSU_ENCODED_LAUNCH_ENV": try self.encoded(["SHOWCASE_HTTP_BASE": "https://postman-echo.com"]),
            // The collapsed plain twin an older host also sends; ignored once the encoded form is there.
            "BAJUTSU_LAUNCH_ENV_SHOWCASE_HTTP_BASE": "https:/postman-echo.com",
        ]
        XCTAssertEqual(
            RunnerServer.launchEnvironment(from: env),
            ["SHOWCASE_HTTP_BASE": "https://postman-echo.com"]
        )
    }

    internal func testPrefixedEnvironmentIsTheFallback() {
        let env: [String: String] = ["BAJUTSU_LAUNCH_ENV_DEBUG": "1", "BAJUTSU_RUNNER_PORT": "9000"]
        XCTAssertEqual(RunnerServer.launchEnvironment(from: env), ["DEBUG": "1"])
    }

    internal func testMalformedEncodedEnvironmentFallsBackToPrefixed() {
        let env: [String: String] = ["BAJUTSU_ENCODED_LAUNCH_ENV": "not base64!", "BAJUTSU_LAUNCH_ENV_DEBUG": "1"]
        XCTAssertEqual(RunnerServer.launchEnvironment(from: env), ["DEBUG": "1"])
    }

    internal func testEncodedArgumentsWinOverPlain() throws {
        let env: [String: String] = [
            "BAJUTSU_ENCODED_LAUNCH_ARGS": try self.encoded(["-url", "https://example.com/a"]),
            "BAJUTSU_LAUNCH_ARGS": #"["-url", "https:/example.com/a"]"#,
        ]
        XCTAssertEqual(RunnerServer.launchArguments(from: env), ["-url", "https://example.com/a"])
    }

    internal func testMalformedEncodedArgumentsFallBackToPlain() {
        // An empty value decodes to empty `Data`, not nil, so it has to fail on the JSON parse.
        for bad in ["", "not base64!"] {
            let env: [String: String] = [
                "BAJUTSU_ENCODED_LAUNCH_ARGS": bad, "BAJUTSU_LAUNCH_ARGS": #"["-AppleLocale", "fr_FR"]"#,
            ]
            XCTAssertEqual(RunnerServer.launchArguments(from: env), ["-AppleLocale", "fr_FR"], bad)
        }
    }

    internal func testPlainArgumentsAreTheFallback() {
        XCTAssertEqual(RunnerServer.launchArguments(from: ["BAJUTSU_LAUNCH_ARGS": #"["-reset"]"#]), ["-reset"])
        XCTAssertEqual(RunnerServer.launchArguments(from: [:]), [])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
