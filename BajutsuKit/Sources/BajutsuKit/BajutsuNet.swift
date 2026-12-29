import Foundation

/// In-app network observation for bajutsu.
///
/// A Simulator app shares the Mac's loopback, so when bajutsu runs a scenario it
/// starts a collector on `127.0.0.1:<port>` and injects its URL into the app via the
/// `BAJUTSU_COLLECTOR` launch env. A real device shares no loopback with the Mac, so there
/// the value lists one URL per host address the device might route to, and the app keeps
/// the first that answers (`reachableCollector`). `BajutsuNet.startIfEnabled()` activates a
/// `URLProtocol` that records each request/response the app makes and POSTs it to the
/// collector, where a step's `request` assertion can check it.
///
/// **Test/debug only.** It captures headers and bodies, so gate it on a launch env
/// that production never sets, and don't ship it in release builds. Activation is a
/// no-op unless `BAJUTSU_COLLECTOR` is present.
public enum BajutsuNet {
    /// Asks one candidate whether it is this run's collector: `completion(true)` on a 204 that, for
    /// a signed probe, carries the collector's signature over this probe's nonce.
    internal typealias CollectorProbe = (
        _ url: URL, _ credential: CollectorCredential?, _ completion: @escaping (Bool) -> Void
    ) -> Void

    /// The collector this app reports to: the one URL on the Simulator, or on a real device the
    /// candidate that answered (nil while the search runs, and after it gives up).
    internal static var collectorURL: URL? { resolution.url }
    /// Every collector URL this run was offered, so the interceptor never reports a probe or a
    /// report sent to one of them, whichever the search ends up choosing.
    internal private(set) static var collectorCandidates: [URL] = []
    /// Where reports go, or wait while a real device's collector is still being found.
    internal static let resolution: CollectorResolution = .init { payload, url, stream in
        switch stream {
        case .exchange:
            exchangeSender.post(payload, to: url, credential: collectorCredential, session: reportSession)

        case .transition:
            // Nothing reads transitions by order, only by when they arrive, so none waits for another.
            postJSON(payload, to: url, credential: collectorCredential, session: reportSession)
        }
    }

    /// Delivers the exchange reports one at a time, in the order they were made.
    private static let exchangeSender: ReportSender = .init()
    /// The per-run token (`BAJUTSU_COLLECTOR_TOKEN`) every request to the collector proves, so the
    /// collector accepts only this run's app — signed when the host announces it
    /// (`BAJUTSU_COLLECTOR_AUTH`, BE-0459), else as a bearer header; nil unless bajutsu injected one.
    internal private(set) static var collectorCredential: CollectorCredential?

    /// One JSON line per exchange is POSTed to the collector.
    ///
    /// The reporting session is kept separate so the report POST is never itself intercepted.
    internal static let reportSession: URLSession = .init(configuration: .ephemeral)

    /// Serializes `startIfEnabled()`.
    ///
    /// The features it starts check-then-set unsynchronized install flags, so two overlapping calls
    /// could both pass a guard, exchange a swizzled method twice, and restore the original. The lock
    /// does not cover reads of `collectorCandidates` and `collectorCredential` (#3345).
    internal static let startLock: NSLock = .init()

    /// The loopback as `URL.host` spells it, lowercased.
    internal static let loopbackHosts: [String] = ["127.0.0.1", "localhost", "::1"]

    private static let millisecondsPerSecond: Double = 1_000
    private static let pingTimeout: TimeInterval = 2
    private static let pingSuccessStatus: Int = 204

    /// Restore the `//` that `xcodebuild` strips out of a forwarded collector URL.
    ///
    /// Measured on the Simulator: Python injects `http://127.0.0.1:<port>` (22 characters) and the
    /// XCTest runner's own environment already holds `http:/127.0.0.1:<port>` (21). `xcodebuild`
    /// path-normalizes `.xctestrun` `TestingEnvironmentVariables` — the same machinery that expands
    /// `__TESTROOT__` — and collapses the empty authority on the way through. `URL(string:)` then
    /// parses the result with a **nil host**, which is not a cosmetic loss: it silently disarmed
    /// `BajutsuURLProtocol.canInit`'s loopback guard, so every report POST was itself intercepted and
    /// re-reported, ~1,200 times a second, each carrying the last payload. Repaired here, at the one
    /// place the value is read, rather than by loosening the guard alone — a collector that cannot be
    /// addressed collects nothing either way. A current runner forwards the launch environment
    /// base64url-encoded and so hands the app the URL intact; this stays for an app driven by a runner
    /// built before that (`RunnerServer.forwardedLaunchEnvironment`).
    internal static func repairedURL(_ raw: String) -> String {
        for scheme in ["http", "https"] where raw.hasPrefix("\(scheme):/") && !raw.hasPrefix("\(scheme)://") {
            return "\(scheme)://" + raw.dropFirst("\(scheme):/".count)
        }
        return raw
    }

    /// Activate capture if `BAJUTSU_COLLECTOR` is set.
    ///
    /// Call once, early (e.g. in the app's `init` / `application(_:didFinishLaunchingWithOptions:)`).
    public static func startIfEnabled(
        environment: [String: String] = ProcessInfo.processInfo.environment
    ) {
        startLock.lock()
        defer { startLock.unlock() }
        BajutsuMocks.shared.load(environment)
        // Ahead of the guard below on purpose: touch visualization needs neither a collector nor a
        // mock rule, and a plain recorded run with no network features at all is the case it is for.
        BajutsuTouch.startIfEnabled(environment: environment)
        // Ahead of the guard for the same reason: the driver asks for a stacking order on any run,
        // and the responder gates itself on the port and token the host injected (BE-0355).
        BajutsuZOrder.startIfEnabled(environment: environment)
        if let raw = environment["BAJUTSU_COLLECTOR"] {
            collectorCredential = CollectorCredential(environment: environment)
            let candidates: [URL] = candidateURLs(raw)
            collectorCandidates = candidates
            if !onLoopback(candidates) {
                // A real device, even with one host address: found in the background, so the launch
                // never waits on the Local Network prompt the search itself raises, and reports made
                // while that prompt holds the connection wait in order (`CollectorResolution`).
                resolution.search(candidates, credential: collectorCredential, policy: .app) { url in
                    #if BAJUTSU_ENABLE_CONTROL_CHANNEL
                        BajutsuControlChannel.startIfEnabled(
                            environment: environment,
                            collector: url,
                            credential: collectorCredential
                        )
                    #else
                        _ = url
                    #endif
                }
            } else {
                resolution.settle(candidates.first)
            }
        }
        #if BAJUTSU_ENABLE_CONTROL_CHANNEL
            // The one inbound direction (BE-0365), and the only feature here that a compilation
            // condition has to select before its launch-env key can reach it. It polls the collector
            // resolved just above, so it is started after that and is inert without it.
            BajutsuControlChannel.startIfEnabled(
                environment: environment,
                collector: collectorURL,
                credential: collectorCredential
            )
        #endif
        // Register the interceptor if there is anything to do: observe and/or stub.
        guard resolution.isExpected || !BajutsuMocks.shared.rules.isEmpty else {
            return
        }
        URLProtocol.registerClass(BajutsuURLProtocol.self)
        BajutsuURLProtocol.installIntoDefaultConfigurations()
        BajutsuWebView.startIfEnabled(environment: environment)
        BajutsuScreen.startIfEnabled()
    }

    internal static func report(_ exchange: CompletedExchange) {
        guard resolution.isExpected else {
            return
        }
        let request: URLRequest = exchange.request
        let http: HTTPURLResponse? = exchange.response as? HTTPURLResponse
        let durationMs: Double = Date().timeIntervalSince(exchange.startedAt) * millisecondsPerSecond
        // Surface the exchange to the host app's UI (same data POSTed below).
        BajutsuExchangeStore.shared.record(
            BajutsuExchange(
                method: request.httpMethod ?? "GET",
                url: request.url?.absoluteString ?? "",
                path: request.url?.path ?? "",
                status: http?.statusCode,
                durationMs: durationMs,
                error: exchange.error.map { String(describing: $0) }
            )
        )
        var payload: [String: Any] = [
            "method": request.httpMethod ?? "GET",
            "url": request.url?.absoluteString ?? "",
            "path": request.url?.path ?? "",
            "durationMs": durationMs,
        ]
        if let http {
            payload["status"] = http.statusCode
        }
        if exchange.mocked {
            payload["mocked"] = true
        }
        if let error = exchange.error {
            payload["error"] = String(describing: error)
        }
        payload["requestHeaders"] = request.allHTTPHeaderFields ?? [:]
        if let http {
            payload["responseHeaders"] = stringHeaders(http.allHeaderFields)
        }
        // Reported whole, deliberately. A cap here looks like cheap insurance and is not: every
        // consumer of these bodies parses them — `responseSchema` and the `request.body` matcher both
        // run `json.loads`, so a body cut mid-object stops being JSON and the assertion fails with
        // "response body is not JSON" about a payload that was valid. That trades a memory bug for a
        // false verdict, which is the worse of the two. The memory this once cost came from the
        // report loop above, not from body size, and `repairedURL` closes that at the source.
        if let reqBody = exchange.requestBody, let text = String(data: reqBody, encoding: .utf8), !text.isEmpty {
            payload["requestBody"] = text
        }
        if let text = String(data: exchange.body, encoding: .utf8), !text.isEmpty {
            payload["responseBody"] = text
        }
        resolution.send(payload, stream: .exchange)
    }

    private static func stringHeaders(_ headers: [AnyHashable: Any]) -> [String: String] {
        var out: [String: String] = [:]
        for (key, value) in headers {
            out[String(describing: key)] = String(describing: value)
        }
        return out
    }

    /// The candidate collector URLs in `BAJUTSU_COLLECTOR`, in the host's preference order.
    ///
    /// One URL on the Simulator; one per host address on a real device. Each is repaired on its own,
    /// since `xcodebuild` collapses the `//` of every URL in the value, not only the first.
    internal static func candidateURLs(_ raw: String) -> [URL] {
        raw.split(separator: ",").compactMap { piece in
            URL(string: repairedURL(piece.trimmingCharacters(in: .whitespaces)))
        }
    }

    /// Whether every candidate is the loopback: the Simulator's one collector, shared with the Mac.
    internal static func onLoopback(_ candidates: [URL]) -> Bool {
        candidates.allSatisfy { loopbackHosts.contains($0.host?.lowercased() ?? "") }
    }

    /// `reachableCollector` as a production round runs it: the real probe and its per-round bound.
    internal static func reachableCollector(
        _ candidates: [URL],
        credential: CollectorCredential?,
        probe: CollectorProbe
    ) -> URL? {
        reachableCollector(candidates, credential: credential, timeout: pingTimeout, probe: probe)
    }

    /// The first candidate, in the host's order, that answers an authenticated `GET /ping`.
    ///
    /// One round of the background search (`CollectorResolution.search`). The Simulator's loopback
    /// collector is taken as is, with no probe. Otherwise every candidate is probed at once, and the round
    /// returns as soon as the choice is settled: a candidate has answered and every one ahead of it
    /// has failed. An unreachable address later in the list therefore costs nothing; one ahead of
    /// the answer costs up to `timeout`. Nil means no candidate answered this round.
    internal static func reachableCollector(
        _ candidates: [URL],
        credential: CollectorCredential?,
        timeout: TimeInterval,
        probe: CollectorProbe
    ) -> URL? {
        guard !onLoopback(candidates) else {
            return candidates.first
        }
        let answers: ProbeAnswers = .init(count: candidates.count)
        for (index, url) in candidates.enumerated() {
            probe(url, credential) { answered in answers.record(index, answered) }
        }
        answers.waitUntilSettled(timeout: timeout)
        return answers.firstAnswered().map { candidates[$0] }
    }

    /// The production probe: an authenticated `GET <url>/ping` on a session nothing intercepts.
    ///
    /// Signed, each candidate gets its own nonce: one shared nonce would let whichever copy reached
    /// the collector first win, and arrival order would replace the host's preference order. The
    /// nonce is also the challenge — only the collector can sign an answer bound to it (BE-0459).
    internal static func pingCollector(
        _ url: URL,
        _ credential: CollectorCredential?,
        _ completion: @escaping (Bool) -> Void
    ) {
        var req: URLRequest = .init(url: url.appendingPathComponent("ping"), timeoutInterval: pingTimeout)
        // A cached answer would carry a signature over an earlier probe's nonce and fail every round.
        req.cachePolicy = .reloadIgnoringLocalCacheData
        let nonce: String? = credential?.authorize(&req)
        let ping: URLSessionDataTask = reportSession.dataTask(with: req) { data, response, _ in
            let http: HTTPURLResponse? = response as? HTTPURLResponse
            let answered: Bool = probeAnswered(http, body: data, credential: credential, nonce: nonce)
            if !answered, http?.statusCode == pingSuccessStatus {
                // Otherwise indistinguishable from an unreachable address once the search gives up.
                NSLog("BajutsuKit: %@ answered the probe without a valid collector signature", url.absoluteString)
            }
            completion(answered)
        }
        ping.resume()
    }

    /// Whether a probe's answer names its candidate as this run's collector.
    ///
    /// A 409 means a copy of this probe reached the collector first; like any other miss, the
    /// search's next round asks again with a fresh nonce.
    internal static func probeAnswered(
        _ response: HTTPURLResponse?,
        body: Data?,
        credential: CollectorCredential?,
        nonce: String?
    ) -> Bool {
        guard response?.statusCode == pingSuccessStatus else {
            return false
        }
        return credential?.accepts(response, body: body, nonce: nonce) ?? true
    }

    /// POST a JSON payload to the collector, fire-and-forget, authenticated with the per-run credential.
    ///
    /// For a payload whose order against others does not matter: a screen transition, or the control
    /// channel's acknowledgement. Exchange reports go through `ReportSender` instead.
    ///
    /// Serialization and the `dataTask` handoff are dispatched off the caller's thread. A screen
    /// report is made from `viewDidAppear`, a main-thread callback XCTest's automation session is
    /// timing-sensitive around.
    internal static func postJSON(
        _ payload: [String: Any],
        to url: URL,
        credential: CollectorCredential?,
        session: URLSession
    ) {
        DispatchQueue.global(qos: .utility).async {
            guard let req = postRequest(payload, to: url, credential: credential) else {
                return
            }
            session.dataTask(with: req).resume()  // fire-and-forget
        }
    }

    /// The authenticated POST of a JSON payload, or nil when the payload cannot be serialized.
    ///
    /// The collector's answer is signed too, but nothing acts on it, so it goes unverified.
    internal static func postRequest(
        _ payload: [String: Any],
        to url: URL,
        credential: CollectorCredential?
    ) -> URLRequest? {
        guard let data = try? JSONSerialization.data(withJSONObject: payload) else {
            return nil
        }
        var req: URLRequest = .init(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        // The body is set first: a signature covers it.
        req.httpBody = data
        _ = credential?.authorize(&req)
        return req
    }
}
