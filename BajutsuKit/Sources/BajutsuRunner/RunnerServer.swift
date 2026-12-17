import Foundation

/// The XCUITest runner's HTTP server (BE-0019).
///
/// Start this from a UI test's `setUp` or a long-lived test method, passing
/// the real XCUITest-backed `ElementProviding` implementation. The server
/// binds to `127.0.0.1` and serves requests from the Python driver until
/// stopped.
///
/// Every route but `GET /health` requires the per-spawn secret the host injected as
/// `BAJUTSU_RUNNER_TOKEN` (`RunnerAuth`). A runner started without one answers `/health` only.
///
/// Every route is answered by a handler generated from `openapi.yaml` (BE-0381): `APIHandler`
/// holds the logic and `LegacyBackedTransport` carries it over `HTTPServer`'s socket layer. The
/// public interface here is what the migration deliberately held still.
public final class RunnerServer {
    /// Why the server's environment could not be used.
    public enum EnvironmentError: Error, CustomStringConvertible {
        /// `BAJUTSU_RUNNER_PORT` does not parse.
        case invalidPort(String)

        /// The message naming the bad value.
        public var description: String {
            switch self {
            case .invalidPort(let raw):
                return "BAJUTSU_RUNNER_PORT is not a valid port number: \(raw)"
            }
        }
    }

    /// The app launch environment forwarded by the Python environment.
    ///
    /// Read from `BAJUTSU_ENCODED_LAUNCH_ENV` when present: `xcodebuild` path-normalizes `.xctestrun`
    /// `TestingEnvironmentVariables`, collapsing the `//` of any URL in a value (`https://host` reaches
    /// the runner as `https:/host`), so the host also sends the whole map as base64url-encoded JSON,
    /// whose alphabet has no `/`. Otherwise each env var whose key starts with `BAJUTSU_LAUNCH_ENV_`
    /// is collected with the prefix stripped — what a host from before the encoded form sends. The
    /// caller sets these on `XCUIApplication.launchEnvironment` before `launch()`.
    public static var forwardedLaunchEnvironment: [String: String] {
        launchEnvironment(from: ProcessInfo.processInfo.environment)
    }

    /// The app launch arguments forwarded by the Python environment.
    ///
    /// Read from `BAJUTSU_ENCODED_LAUNCH_ARGS` when present, for the same reason as
    /// `forwardedLaunchEnvironment`, else from the plain JSON array in `BAJUTSU_LAUNCH_ARGS`. An
    /// absent or malformed value yields `[]`.
    public static var forwardedLaunchArguments: [String] {
        launchArguments(from: ProcessInfo.processInfo.environment)
    }

    /// The deeplink URL forwarded by the Python environment via `BAJUTSU_DEEPLINK`, if any.
    public static var forwardedDeeplink: String? {
        ProcessInfo.processInfo.environment["BAJUTSU_DEEPLINK"]
    }

    /// The bundle id of the app under test, forwarded via `BAJUTSU_BUNDLE_ID`.
    ///
    /// One generic runner drives whatever app the run targets, so the host launches
    /// `XCUIApplication(bundleIdentifier:)` with this rather than its own target app.
    public static var forwardedBundleId: String? {
        ProcessInfo.processInfo.environment["BAJUTSU_BUNDLE_ID"]
    }

    /// Whether to attach to an already-running app instead of launching it, forwarded via
    /// `BAJUTSU_ATTACH=1` (BE-0455).
    ///
    /// `bajutsu repl --attach` sets it only after confirming the app has a live process, so the
    /// runner drives that process as the operator left it rather than replacing it with a fresh one.
    public static var forwardedAttach: Bool {
        ProcessInfo.processInfo.environment["BAJUTSU_ATTACH"] == "1"
    }

    /// Whether to put the device back in `portrait` before launching the app.
    ///
    /// Forwarded via
    /// `BAJUTSU_RESET_ORIENTATION=1` (BE-0585). The host sets it on routes that can rotate, so a
    /// scenario never starts in the orientation an earlier one left.
    public static var forwardedOrientationReset: Bool {
        ProcessInfo.processInfo.environment["BAJUTSU_RESET_ORIENTATION"] == "1"
    }

    private let httpServer: HTTPServer

    private let handler: APIHandler

    private let transport: LegacyBackedTransport

    /// Creates a server answering from `provider`.
    ///
    /// *tapSynthesis* is the mode the provider's taps were built for; `/health` reports it and the
    /// `/scenario` executor tunes itself to it (BE-0409).
    public convenience init(
        provider: ElementProviding,
        tapSynthesis: TapSynthesisMode = .public
    ) {
        self.init(
            provider: provider,
            tapSynthesis: tapSynthesis,
            token: ProcessInfo.processInfo.environment["BAJUTSU_RUNNER_TOKEN"]
        )
    }

    /// Creates a server in `public` tap synthesis that admits *token* alone, for the tests.
    internal convenience init(provider: ElementProviding, token: String?) {
        self.init(provider: provider, tapSynthesis: .public, token: token)
    }

    internal init(provider: ElementProviding, tapSynthesis: TapSynthesisMode, token: String?) {
        self.handler = APIHandler(provider: provider, tapSynthesis: tapSynthesis)
        self.transport = LegacyBackedTransport()
        let auth = RunnerAuth(token: token)
        self.httpServer = HTTPServer { [transport] request in
            // Refused before the transport, so an unauthenticated request never reaches a handler
            // or queues behind the main-thread lock the real driver's calls wait on.
            guard auth.admits(request) else {
                return .error(
                    HTTPStatusCode.unauthorized,
                    "unauthorized: this runner requires its BAJUTSU_RUNNER_TOKEN"
                )
            }
            return transport.respond(to: request)
        }
    }

    internal static func launchEnvironment(from environment: [String: String]) -> [String: String] {
        if let data = decodedForwarded(environment["BAJUTSU_ENCODED_LAUNCH_ENV"]),
            let map = try? JSONSerialization.jsonObject(with: data) as? [String: String]
        {
            return map
        }
        let prefix: String = "BAJUTSU_LAUNCH_ENV_"
        var result: [String: String] = [:]
        for (key, value) in environment where key.hasPrefix(prefix) {
            result[String(key.dropFirst(prefix.count))] = value
        }
        return result
    }

    internal static func launchArguments(from environment: [String: String]) -> [String] {
        if let data = decodedForwarded(environment["BAJUTSU_ENCODED_LAUNCH_ARGS"]),
            let array = try? JSONSerialization.jsonObject(with: data) as? [String]
        {
            return array
        }
        guard let data = environment["BAJUTSU_LAUNCH_ARGS"]?.data(using: .utf8),
            let array = try? JSONSerialization.jsonObject(with: data) as? [String]
        else {
            return []
        }
        return array
    }

    // base64url (RFC 4648 §5), padded, as Python's `base64.urlsafe_b64encode` writes it.
    private static func decodedForwarded(_ raw: String?) -> Data? {
        guard let raw else {
            return nil
        }
        let standard: String = raw.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        return Data(base64Encoded: standard)
    }

    /// Start the server and return the port it is listening on.
    ///
    /// Pass port 0 to let the OS pick an ephemeral port.
    @discardableResult
    public func start(port: UInt16 = 0) throws -> UInt16 {
        // Registration lands here rather than in `init` because the generated call throws and this
        // type's initializer is part of the public surface BE-0381 keeps unchanged. It runs before
        // the socket binds, so no connection can arrive at an empty route table.
        try self.handler.registerHandlers(on: self.transport)
        let bound: UInt16 = try self.httpServer.start(port: port)
        // Only once the socket is bound: the host reads this marker as proof that its log stream
        // sees a runner able to synthesize, so it must not precede a bind that could still throw
        // (BE-0462). Written once, and `log stream` delivers only what follows its attach, so the
        // host's stream must be up before it spawns the runner.
        SynthesisLedger.shared.announceServing()
        return bound
    }

    /// Start the server on the port from `BAJUTSU_RUNNER_PORT`, or an ephemeral port if unset.
    ///
    /// The Python `XcuitestEnvironment` allocates a port and passes it through this env var so
    /// the driver can connect immediately after readiness. A set-but-unparseable value throws
    /// rather than silently falling back to an ephemeral port.
    @discardableResult
    public func startFromEnvironment() throws -> UInt16 {
        guard let raw = ProcessInfo.processInfo.environment["BAJUTSU_RUNNER_PORT"] else {
            return try self.start(port: 0)
        }
        guard let port = UInt16(raw) else {
            throw EnvironmentError.invalidPort(raw)
        }
        return try self.start(port: port)
    }

    /// Stop the server and close the listening socket.
    public func stop() {
        self.httpServer.stop()
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
